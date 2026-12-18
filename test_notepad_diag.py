"""Diagnose Notepad UIA control tree. Reproduces the discovery issue."""
import sys, time, json
sys.path.insert(0, '.')

from pywinauto import Application, Desktop
from pywinauto.timings import Timings

Timings.window_find_timeout = 10
Timings.app_start_timeout = 15


def dump_tree(win, depth=0, max_depth=4, seen=None):
    """Recursively dump the control tree."""
    if seen is None:
        seen = set()
    if depth > max_depth:
        return
    try:
        hwnd = win.handle
        if hwnd in seen:
            print("  " * depth + f"[HANDLE {hwnd} already seen - cycle]")
            return
        seen.add(hwnd)
    except Exception:
        pass

    # Get element info
    ct = "?"
    cls = "?"
    name = "?"
    try:
        ei = win.element_info
        ct = ei.control_type or "?"
        cls = ei.class_name or "?"
    except Exception as e:
        pass
    try:
        name = win.window_text() or "?"
    except Exception:
        pass
    try:
        rect = win.rectangle()
        rectstr = f"({rect.left},{rect.top},{rect.right},{rect.bottom})"
    except Exception:
        rectstr = "?"

    print("  " * depth + f"CT={ct!r} CLASS={cls!r} NAME={name!r} HWND={hwnd if 'hwnd' in dir() else '?'} RECT={rectstr}")

    try:
        children = win.children()
    except Exception as e:
        print("  " * depth + f"  <children() failed: {e}>")
        return
    if not children:
        print("  " * depth + "  <no children>")
        return
    for c in children[:50]:
        dump_tree(c, depth + 1, max_depth, seen)


def main():
    print("=== Launching Notepad ===")
    app = Application(backend="uia").start("notepad.exe")
    time.sleep(3)

    print("=== Connecting and finding window ===")
    # Find the notepad window
    desktop = Desktop(backend="uia")
    wins = desktop.windows()
    target = None
    for w in wins:
        try:
            if "notepad" in (w.window_text() or "").lower():
                target = w
                break
        except Exception:
            continue
    if target is None:
        print("No notepad window found by text. Trying process.")
        # fallback: connect by process
        pid = None
        for w in wins:
            try:
                if w.process_id and w.process_id == app.process_id():
                    target = w
                    break
            except Exception:
                continue

    if target is None:
        print("FAILED: could not find Notepad window")
        return 1

    print(f"Found window: text={target.window_text()!r}")
    print(f"  class={target.class_name()!r} pid={target.process_id()} hwnd={target.handle}")

    print("\n=== Control tree (UIA) ===")
    dump_tree(target, max_depth=5)

    # Also try descendants with element_info
    print("\n=== descendants() summary ===")
    try:
        descs = list(target.descendants())
        print(f"Total descendants: {len(descs)}")
        from collections import Counter
        cts = Counter()
        classes = Counter()
        for d in descs:
            try:
                cts[d.element_info.control_type] += 1
                classes[d.element_info.class_name] += 1
            except Exception:
                pass
        print("Control types:", dict(cts))
        print("Classes:", dict(classes))
    except Exception as e:
        print(f"descendants() failed: {e}")

    print("\n=== Cleaning up ===")
    try:
        target.close()
    except Exception as e:
        print(f"close failed: {e}")
    app.kill()
    return 0


if __name__ == "__main__":
    sys.exit(main())
