import subprocess, psutil, os, asyncio, time, winreg
import win32com.client

from . import window_manager

APP_MAP = {
    "chrome": "chrome.exe",
    "vscode": "code",
    "notepad": "notepad.exe",
    "calculator": "calc.exe",
    "explorer": "explorer.exe",
    "terminal": "wt.exe",
    "brave": "brave.exe",
    "steam": "steam.exe",
    "edge": "msedge.exe",
    "firefox": "firefox.exe",
    "word": "winword.exe",
    "excel": "excel.exe",
    "powerpoint": "powerpnt.exe",
    "outlook": "outlook.exe",
}

LAUNCH_SUCCESS = "LAUNCH_SUCCESS"
PROCESS_STARTED_NO_WINDOW = "PROCESS_STARTED_NO_WINDOW"
LAUNCH_FAILED = "LAUNCH_FAILED"
LAUNCH_TIMEOUT = "LAUNCH_TIMEOUT"

APP_PATHS_REGKEY = r"SOFTWARE\Microsoft\Windows\CurrentVersion\App Paths"

START_MENU_DIRS = [
    os.path.expandvars(r"%ProgramData%\Microsoft\Windows\Start Menu\Programs"),
    os.path.expandvars(r"%APPDATA%\Microsoft\Windows\Start Menu\Programs"),
]

# Common installation directories to search as fallback
KNOWN_INSTALL_DIRS = [
    os.path.expandvars(r"%ProgramFiles%"),
    os.path.expandvars(r"%ProgramFiles(x86)%"),
    os.path.expandvars(r"%LocalAppData%\Programs"),
    os.path.expandvars(r"%LocalAppData%"),
]


# ---------------------------------------------------------------------------
# Windows application resolution (layered strategy)
# ---------------------------------------------------------------------------

def _app_paths_lookup(exe_name):
    """Look up an executable in the Windows App Paths registry."""
    try:
        key = winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, APP_PATHS_REGKEY)
    except OSError:
        return None
    try:
        for i in range(winreg.QueryInfoKey(key)[0]):
            subkey_name = winreg.EnumKey(key, i)
            if subkey_name.lower() == exe_name.lower():
                try:
                    subkey = winreg.OpenKey(key, subkey_name)
                    try:
                        path, _ = winreg.QueryValueEx(subkey, "")
                        return path
                    finally:
                        subkey.Close()
                except OSError:
                    continue
    finally:
        key.Close()
    return None


def _resolve_lnk(lnk_path):
    """Resolve a Windows .lnk shortcut to (target, arguments, working_dir)."""
    try:
        shell = win32com.client.Dispatch("WScript.Shell")
        shortcut = shell.CreateShortCut(lnk_path)
        target = shortcut.Targetpath or ""
        arguments = shortcut.Arguments or ""
        workdir = shortcut.WorkingDirectory or ""
        return target, arguments, workdir
    except Exception:
        return "", "", ""


def _search_start_menu(name):
    """Search Start Menu shortcuts for a matching application."""
    name_lower = name.lower()
    exact_matches = []
    substring_matches = []
    for menu_dir in START_MENU_DIRS:
        if not os.path.isdir(menu_dir):
            continue
        for root, _dirs, files in os.walk(menu_dir):
            for f in files:
                if not f.lower().endswith(".lnk"):
                    continue
                lnk_name = os.path.splitext(f)[0].lower()
                if lnk_name == name_lower:
                    exact_matches.append(os.path.join(root, f))
                elif name_lower in lnk_name or lnk_name in name_lower:
                    substring_matches.append(os.path.join(root, f))

    # Try exact matches first, then substring matches
    for lnk_path in exact_matches + substring_matches:
        target, args, workdir = _resolve_lnk(lnk_path)
        if target and os.path.exists(target):
            # Verify the resolved target's basename is plausibly related
            target_base = os.path.basename(target).lower().replace(".exe", "")
            if target_base == name_lower or name_lower in target_base or target_base in name_lower:
                return target, args, workdir
    return None, None, None


def _path_lookup(exe_name):
    """Look up an executable in PATH."""
    import shutil
    result = shutil.which(exe_name)
    return result


def _search_known_dirs(exe_name):
    """Search known installation directories for the executable."""
    name_lower = exe_name.lower()
    for base in KNOWN_INSTALL_DIRS:
        if not os.path.isdir(base):
            continue
        for root, dirs, files in os.walk(base):
            # Limit depth to avoid searching the entire drive
            depth = root[len(base):].count(os.sep)
            if depth > 3:
                dirs[:] = []
                continue
            for f in files:
                if f.lower() == name_lower:
                    full = os.path.join(root, f)
                    return full, "", ""
    return None, "", ""


def resolve_application(name):
    """
    Layered Windows application resolution.
    Returns (exe_path, arguments, working_dir) or (None, None, None).
    """
    exe_name = name
    if not exe_name.lower().endswith(".exe"):
        exe_name = name + ".exe"

    # 1. Check APP_MAP for known names
    mapped = APP_MAP.get(name.lower())
    if mapped:
        exe_name = mapped

    # 2. Windows App Paths registry
    path = _app_paths_lookup(exe_name)
    if path and os.path.exists(path):
        return path, "", ""

    # 3. Start Menu shortcuts
    target, args, workdir = _search_start_menu(name)
    if target:
        return target, args, workdir

    # 4. Known installation directories
    target, args, workdir = _search_known_dirs(exe_name)
    if target:
        return target, args, workdir

    # 5. PATH lookup as fallback
    path = _path_lookup(exe_name)
    if path:
        return path, "", ""

    return None, None, None


# ---------------------------------------------------------------------------
# Window verification helpers
# ---------------------------------------------------------------------------

def _snapshot_windows():
    """Return a dict of window title -> window info for visible windows."""
    result = window_manager.list_windows()
    return {w["title"]: w for w in result["windows"]}


def _find_new_window(before, timeout=5):
    """Poll for a window title not present in the before snapshot."""
    deadline = time.time() + timeout
    while time.time() < deadline:
        result = window_manager.list_windows()
        for w in result["windows"]:
            if w["title"] not in before:
                return {"success": True, "window": w}
        time.sleep(0.25)
    return {"success": False, "error": "no new window detected"}


def _find_app_window(app_hint, timeout=2):
    """Poll for a window whose title contains the app hint."""
    deadline = time.time() + timeout
    while time.time() < deadline:
        result = window_manager.list_windows()
        for w in result["windows"]:
            if app_hint.lower() in w["title"].lower():
                return {"success": True, "window": w}
        time.sleep(0.25)
    return {"success": False, "error": "no app window found"}


# ---------------------------------------------------------------------------
# Launch
# ---------------------------------------------------------------------------

async def launch_app(name, timeout=10):
    exe_path, arguments, workdir = resolve_application(name)
    if not exe_path:
        return {
            "status": LAUNCH_FAILED,
            "success": False,
            "error": f"Could not resolve application '{name}'",
            "app": name,
            "exe": None,
            "pid": None,
        }

    app_hint = os.path.basename(exe_path).lower().replace(".exe", "")

    # Snapshot existing windows before launch
    before = _snapshot_windows()

    # Launch the process
    try:
        kwargs = {}
        if arguments:
            kwargs["args"] = f'"{exe_path}" {arguments}'
        else:
            kwargs["args"] = f'"{exe_path}"'
        if workdir and os.path.isdir(workdir):
            kwargs["cwd"] = workdir
        proc = subprocess.Popen(**kwargs)
    except Exception as e:
        return {
            "status": LAUNCH_FAILED,
            "success": False,
            "error": f"Failed to start '{name}': {e}",
            "app": name,
            "exe": exe_path,
            "pid": None,
        }

    pid = proc.pid

    # Poll for either a new window or an app-matching window appearing after launch.
    # This handles both first-time launches and single-instance apps that bring
    # an existing window to the front.
    deadline = time.time() + timeout
    while time.time() < deadline:
        result = window_manager.list_windows()
        for w in result["windows"]:
            if w["title"] not in before:
                return {
                    "status": LAUNCH_SUCCESS,
                    "success": True,
                    "app": name,
                    "exe": exe_path,
                    "pid": pid,
                    "window": w,
                }
            if app_hint.lower() in w["title"].lower():
                return {
                    "status": LAUNCH_SUCCESS,
                    "success": True,
                    "app": name,
                    "exe": exe_path,
                    "pid": pid,
                    "window": w,
                }
        time.sleep(0.25)

    # No window detected within timeout — check process state
    try:
        proc.poll()
        if proc.returncode is not None:
            if proc.returncode == 0:
                return {
                    "status": PROCESS_STARTED_NO_WINDOW,
                    "success": True,
                    "app": name,
                    "exe": exe_path,
                    "pid": pid,
                    "error": "Process exited with code 0 but no visible window detected",
                }
            else:
                return {
                    "status": LAUNCH_FAILED,
                    "success": False,
                    "error": f"'{name}' (pid {pid}) exited with code {proc.returncode}",
                    "app": name,
                    "exe": exe_path,
                    "pid": pid,
                }
    except Exception:
        pass

    try:
        p = psutil.Process(pid)
        if p.is_running():
            return {
                "status": PROCESS_STARTED_NO_WINDOW,
                "success": True,
                "app": name,
                "exe": exe_path,
                "pid": pid,
                "error": "Process started but no visible window detected",
            }
    except psutil.NoSuchProcess:
        pass

    return {
        "status": LAUNCH_TIMEOUT,
        "success": False,
        "error": f"Launch verification timed out for '{name}'",
        "app": name,
        "exe": exe_path,
        "pid": pid,
    }


def is_running(name):
    exe_path, _, _ = resolve_application(name)
    if exe_path:
        target = os.path.basename(exe_path).lower()
    else:
        target = name.lower()
    for p in psutil.process_iter(["name"]):
        if p.info["name"] and target in p.info["name"].lower():
            return {"success": True, "running": True, "pid": p.pid}
    return {"success": True, "running": False}


def close_app(name, force=False):
    exe_path, _, _ = resolve_application(name)
    if exe_path:
        target = os.path.basename(exe_path).lower()
    else:
        target = name.lower()
    killed = []
    for p in psutil.process_iter(["pid", "name"]):
        if p.info["name"] and target in p.info["name"].lower():
            if force:
                p.kill()
            else:
                p.terminate()
            killed.append(p.pid)
    return {"success": True, "terminated": killed}
