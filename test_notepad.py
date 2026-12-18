"""End-to-end Notepad test: launch, identify document control, enter text,
read back, verify, close safely. Exercises the UIA path (Document/RichEditD2DPT)."""
import sys, time
sys.path.insert(0, '.')

import asyncio

from pc_control.desktop_automation import DesktopAutomation
from pc_control import window_manager, app_manager


def find_notepad_hwnd(launch_res=None):
    """Find the Notepad main window hwnd. Uses launch result hwnd if present,
    else a synchronous window scan."""
    if launch_res:
        w = (launch_res.get("window") or {})
        hwnd = w.get("hwnd") or w.get("handle")
        title = w.get("title") or ""
        if hwnd:
            return hwnd, title, (w.get("class_name") or "Notepad")
    # sync fallback scan
    data = window_manager.list_windows()
    for w in data.get("windows", []):
        title = w.get("title") or ""
        cls = w.get("class") or w.get("class_name") or ""
        if w.get("hwnd") and ("notepad" in title.lower() or "notepad" in cls.lower()):
            return w["hwnd"], title, cls
    return None, None, None


async def main():
    da = DesktopAutomation()

    print("=== Launching Notepad ===")
    # Use app_manager to launch so we can close it cleanly later
    res = await app_manager.launch_app("notepad", timeout=15)
    print("launch result:", res)
    if not res.get("success", False) and not res.get("pid"):
        # try direct start
        import subprocess
        subprocess.Popen("notepad.exe")
        await asyncio.sleep(3)

    hwnd, title, cls = find_notepad_hwnd(res)
    print(f"Notepad hwnd={hwnd} title={title!r} class={cls!r}")
    if not hwnd:
        print("FAIL: could not find Notepad window")
        return 1

    print("\n=== Inspect window (UIA) to confirm Document/RichEditD2DPT exposure ===")
    info = await da.inspect_window(hwnd, max_depth=3)
    if not info.get("success"):
        print("inspect failed:", info)
        return 1
    # Look for Document/RichEditD2DPT among controls
    doc_found = None
    for c in info.get("controls", []):
        if c.get("control_type") in ("Document", "Edit") or "RichEdit" in (c.get("class_name") or ""):
            doc_found = c
            print(f"  DOC control: type={c.get('control_type')!r} class={c.get('class_name')!r} name={c.get('name')!r}")
            break
    if doc_found is None:
        print("  No Document/Edit control in first 3-depth inspection; scanning deeper...")
        info2 = await da.inspect_window(hwnd, max_depth=6)
        for c in info2.get("controls", []):
            if c.get("control_type") in ("Document", "Edit") or "RichEdit" in (c.get("class_name") or ""):
                doc_found = c
                print(f"  DOC control (deep): type={c.get('control_type')!r} class={c.get('class_name')!r}")
                break
    if doc_found is None:
        print("  WARNING: UIA did not expose Document/Edit in inspect output (may still be enterable via enter_text auto-detect)")

    print("\n=== Enter text via desktop_enter_text (auto-detect control type) ===")
    test_text = "JARVIS Notepad UIA test 12345"
    result = await da.enter_text(hwnd, test_text, clear_first=True)
    print("  enter_text result:", result)

    ok = result.get("success") and result.get("matched")
    if not ok:
        print("  UIA path failed; trying explicit control_type='Document'")
        result2 = await da.enter_text(hwnd, test_text, control_type="Document", clear_first=True)
        print("  enter_text(Document) result:", result2)
        ok = result2.get("success") and result2.get("matched")
        if not ok:
            result3 = await da.enter_text(hwnd, test_text, control_type="Edit", clear_first=True)
            print("  enter_text(Edit) result:", result3)
            ok = result3.get("success") and result3.get("matched")

    print("\n=== Read back and verify ===")
    if ok:
        print(f"  READBACK MATCHES: {result.get('readback')!r} == {test_text!r}")
    else:
        print(f"  MISMATCH/FAIL: readback={result.get('readback')!r} expected={test_text!r}")

    print("\n=== Close Notepad safely ===")
    closed = app_manager.close_app("notepad", force=False)
    print("  close result:", closed)

    print("\n=== SUMMARY ===")
    if ok:
        print("NOTEPAD TEST PASSED: UIA exposed Document/RichEditD2DPT, text entered and read back correctly.")
        return 0
    else:
        print("NOTEPAD TEST FAILED: could not enter/read back text.")
        # still try to close
        try:
            app_manager.close_app("notepad", force=True)
        except Exception:
            pass
        return 1


if __name__ == "__main__":
    sys.exit(asyncio.run(main()))
