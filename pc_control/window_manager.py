import win32gui, win32con


def list_windows():
    out = []
    def cb(hwnd, _):
        if win32gui.IsWindowVisible(hwnd):
            title = win32gui.GetWindowText(hwnd)
            if title:
                out.append({"hwnd": hwnd, "title": title})
    win32gui.EnumWindows(cb, None)
    return {"success": True, "windows": out}


def find_window(title_substr):
    for w in list_windows()["windows"]:
        if title_substr.lower() in w["title"].lower():
            return {"success": True, "window": w}
    return {"success": False, "error": "not found"}


def focus_window(hwnd):
    try:
        win32gui.ShowWindow(hwnd, win32con.SW_RESTORE)
        win32gui.SetForegroundWindow(hwnd)
        return {"success": True}
    except Exception as e:
        return {"success": False, "error": str(e)}


def minimize_window(hwnd):
    win32gui.ShowWindow(hwnd, win32con.SW_MINIMIZE)
    return {"success": True}


def maximize_window(hwnd):
    win32gui.ShowWindow(hwnd, win32con.SW_MAXIMIZE)
    return {"success": True}
