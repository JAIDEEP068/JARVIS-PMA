import subprocess, psutil, os
CREATE_NO_WINDOW = 0x08000000

APP_MAP = {
    "chrome": "chrome.exe",
    "vscode": "code",
    "notepad": "notepad.exe",
    "calculator": "calc.exe",
    "explorer": "explorer.exe",
    "terminal": "wt.exe",
}


def launch_app(name):
    exe = APP_MAP.get(name.lower(), name)
    try:
        proc = subprocess.Popen(exe, shell=True, creationflags=CREATE_NO_WINDOW)
        return {"success": True, "app": name, "pid": proc.pid}
    except Exception as e:
        return {"success": False, "error": str(e)}


def is_running(name):
    exe = APP_MAP.get(name.lower(), name)
    for p in psutil.process_iter(["name"]):
        if p.info["name"] and exe.lower() in p.info["name"].lower():
            return {"success": True, "running": True, "pid": p.pid}
    return {"success": True, "running": False}


def close_app(name, force=False):
    exe = APP_MAP.get(name.lower(), name)
    killed = []
    for p in psutil.process_iter(["pid", "name"]):
        if p.info["name"] and exe.lower() in p.info["name"].lower():
            if force:
                p.kill()
            else:
                p.terminate()
            killed.append(p.pid)
    return {"success": True, "terminated": killed}
