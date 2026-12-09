import subprocess, psutil, os, asyncio

from . import window_manager

APP_MAP = {
    "chrome": "chrome.exe",
    "vscode": "code",
    "notepad": "notepad.exe",
    "calculator": "calc.exe",
    "explorer": "explorer.exe",
    "terminal": "wt.exe",
}

LAUNCH_SUCCESS = "LAUNCH_SUCCESS"
PROCESS_STARTED_NO_WINDOW = "PROCESS_STARTED_NO_WINDOW"
LAUNCH_FAILED = "LAUNCH_FAILED"
LAUNCH_TIMEOUT = "LAUNCH_TIMEOUT"


def resolve_executable(name):
    return APP_MAP.get(name.lower(), name)


def _snapshot_windows():
    """Return a set of visible window titles."""
    result = window_manager.list_windows()
    return {w["title"] for w in result["windows"]}


def _find_new_window(before, timeout=5):
    """Poll for a window title not present in the before snapshot."""
    import time
    deadline = time.time() + timeout
    while time.time() < deadline:
        result = window_manager.list_windows()
        for w in result["windows"]:
            if w["title"] not in before:
                return {"success": True, "window": w}
        time.sleep(0.25)
    return {"success": False, "error": "no new window detected"}


async def launch_app(name, timeout=10):
    exe = resolve_executable(name)
    try:
        proc = subprocess.Popen(exe, shell=True)
    except Exception as e:
        return {
            "status": LAUNCH_FAILED,
            "success": False,
            "error": f"Failed to start '{name}': {e}",
            "app": name,
            "exe": exe,
            "pid": None,
        }

    pid = proc.pid

    # Snapshot existing windows before launch
    before = _snapshot_windows()

    # Poll for a new window appearing after launch
    window_result = await asyncio.to_thread(
        _find_new_window, before, timeout=timeout
    )

    if window_result["success"]:
        return {
            "status": LAUNCH_SUCCESS,
            "success": True,
            "app": name,
            "exe": exe,
            "pid": pid,
            "window": window_result["window"],
        }

    # No new window title appeared — check if an app-matching window now exists
    # (handles cases where launching brings an existing app window to front)
    app_hint = exe.lower().replace(".exe", "")
    result = window_manager.list_windows()
    for w in result["windows"]:
        if app_hint in w["title"].lower():
            return {
                "status": LAUNCH_SUCCESS,
                "success": True,
                "app": name,
                "exe": exe,
                "pid": pid,
                "window": w,
            }

    # No new window appeared within timeout — check process state
    try:
        proc.poll()
        if proc.returncode is not None:
            if proc.returncode == 0:
                # Stub process exited successfully (common with Windows App Execution Aliases)
                # but no window was detected
                return {
                    "status": PROCESS_STARTED_NO_WINDOW,
                    "success": True,
                    "app": name,
                    "exe": exe,
                    "pid": pid,
                    "error": "Process exited with code 0 but no visible window detected",
                }
            else:
                return {
                    "status": LAUNCH_FAILED,
                    "success": False,
                    "error": f"'{name}' (pid {pid}) exited with code {proc.returncode}",
                    "app": name,
                    "exe": exe,
                    "pid": pid,
                }
    except Exception:
        pass

    # Process may still be running but no window detected
    try:
        p = psutil.Process(pid)
        if p.is_running():
            return {
                "status": PROCESS_STARTED_NO_WINDOW,
                "success": True,
                "app": name,
                "exe": exe,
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
        "exe": exe,
        "pid": pid,
    }


def is_running(name):
    exe = resolve_executable(name)
    for p in psutil.process_iter(["name"]):
        if p.info["name"] and exe.lower() in p.info["name"].lower():
            return {"success": True, "running": True, "pid": p.pid}
    return {"success": True, "running": False}


def close_app(name, force=False):
    exe = resolve_executable(name)
    killed = []
    for p in psutil.process_iter(["pid", "name"]):
        if p.info["name"] and exe.lower() in p.info["name"].lower():
            if force:
                p.kill()
            else:
                p.terminate()
            killed.append(p.pid)
    return {"success": True, "terminated": killed}
