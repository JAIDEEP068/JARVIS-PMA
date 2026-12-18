import time, asyncio, logging, ctypes
from typing import Dict, Any, List, Optional
from dataclasses import dataclass, field
from enum import Enum

import pywinauto
from pywinauto import Application, Desktop
from pywinauto.timings import Timings

from pc_control import app_manager, window_manager

logger = logging.getLogger("jarvis.desktop")

# Configure pywinauto timings for better reliability
Timings.after_click_wait = 0.3
Timings.app_start_timeout = 15
Timings.window_find_timeout = 10


class ControlType(Enum):
    BUTTON = "Button"
    EDIT = "Edit"
    TEXT = "Text"
    CHECKBOX = "CheckBox"
    COMBOBOX = "ComboBox"
    LIST = "List"
    LISTITEM = "ListItem"
    TAB = "Tab"
    TABITEM = "TabItem"
    MENU = "Menu"
    MENUITEM = "MenuItem"
    TREE = "Tree"
    TREEITEM = "TreeItem"
    SCROLLBAR = "ScrollBar"
    PROGRESSBAR = "ProgressBar"
    STATUSBAR = "StatusBar"
    TOOLBAR = "ToolBar"
    PANE = "Pane"
    WINDOW = "Window"
    DIALOG = "Dialog"
    UNKNOWN = "Unknown"


@dataclass
class ControlInfo:
    """Structured representation of a UI control."""
    automation_id: str = ""
    name: str = ""
    class_name: str = ""
    control_type: str = ""
    rectangle: Dict[str, int] = field(default_factory=dict)
    is_enabled: bool = True
    is_visible: bool = True
    is_expanded: bool = False
    children: List["ControlInfo"] = field(default_factory=list)
    native_handle: int = 0


@dataclass
class WindowInfo:
    """Structured representation of a window."""
    title: str = ""
    class_name: str = ""
    process_id: int = 0
    handle: int = 0
    rectangle: Dict[str, int] = field(default_factory=dict)
    is_minimized: bool = False
    is_maximized: bool = False
    is_visible: bool = True
    controls: List[ControlInfo] = field(default_factory=list)


class DesktopAutomation:
    """Main desktop automation service using pywinauto with UIA backend."""

    def __init__(self):
        self._connected_apps: Dict[int, Application] = {}
        self._window_cache: Dict[int, pywinauto.WindowSpecification] = {}

    def _get_app(self, pid: int) -> Optional[Application]:
        """Get or create a pywinauto Application connection for a process."""
        if pid in self._connected_apps:
            return self._connected_apps[pid]
        try:
            app = Application(backend="uia").connect(process=pid, timeout=5)
            self._connected_apps[pid] = app
            return app
        except Exception as e:
            logger.warning(f"Failed to connect to process {pid}: {e}")
            return None

    def _get_window(self, hwnd: int) -> Optional[pywinauto.WindowSpecification]:
        """Get a window specification by handle."""
        if hwnd in self._window_cache:
            return self._window_cache[hwnd]
        try:
            win = Desktop(backend="uia").window(handle=hwnd)
            self._window_cache[hwnd] = win
            return win
        except Exception as e:
            logger.warning(f"Failed to get window {hwnd}: {e}")
            return None

    async def list_windows(self) -> Dict[str, Any]:
        """List all visible windows with basic info."""
        result = window_manager.list_windows()
        return result

    async def launch_application(self, name: str, timeout: int = 10) -> Dict[str, Any]:
        """Launch an application using the existing app_manager."""
        return await app_manager.launch_app(name, timeout=timeout)

    def close_application(self, name: str, force: bool = False) -> Dict[str, Any]:
        """Close an application using the existing app_manager."""
        return app_manager.close_app(name, force=force)

    def _control_to_info(self, control: pywinauto.WindowSpecification, depth: int = 0, max_depth: int = 3) -> ControlInfo:
        """Convert a pywinauto control to ControlInfo."""
        if depth > max_depth:
            return ControlInfo()
        try:
            info = ControlInfo()
            info.automation_id = getattr(control, "automation_id", "") or ""
            if callable(info.automation_id):
                try:
                    info.automation_id = str(info.automation_id()) or ""
                except Exception:
                    info.automation_id = ""
            
            info.name = getattr(control, "window_text", lambda: "")() or ""
            if callable(info.name):
                try:
                    info.name = str(info.name()) or ""
                except Exception:
                    info.name = ""
            
            info.class_name = getattr(control, "class_name", lambda: "")() or ""
            # control_type is in element_info for UIA backend
            try:
                ct = control.element_info.control_type
                info.control_type = str(ct) if ct else ""
            except Exception:
                info.control_type = ""
            
            try:
                rect = control.rectangle()
                info.rectangle = {"left": rect.left, "top": rect.top, "right": rect.right, "bottom": rect.bottom}
            except Exception:
                pass
            
            try:
                info.is_enabled = control.is_enabled()
            except Exception:
                pass
            
            try:
                info.is_visible = control.is_visible()
            except Exception:
                pass
            
            try:
                info.is_expanded = control.get_expand_collapse_state() == "Expanded"
            except Exception:
                pass
            
            info.native_handle = getattr(control, "handle", 0) or 0
            
            # Recursively get children
            try:
                children = control.children()
                for child in children[:30]:  # Limit children to avoid explosion
                    info.children.append(self._control_to_info(child, depth + 1, max_depth))
            except Exception:
                pass
            
            return info
        except Exception as e:
            logger.warning(f"Failed to convert control to info: {e}")
            return ControlInfo()

    async def inspect_window(self, hwnd: int, max_depth: int = 3) -> Dict[str, Any]:
        """Inspect a window and return its control tree."""
        win = self._get_window(hwnd)
        if not win:
            return {"success": False, "error": f"Window {hwnd} not found or inaccessible"}
        
        try:
            # Get basic window info
            rect = win.rectangle()
            window_info = WindowInfo(
                title=win.window_text() or "",
                class_name=win.class_name() or "",
                process_id=win.process_id() or 0,
                handle=win.handle or 0,
                rectangle={"left": rect.left, "top": rect.top, "right": rect.right, "bottom": rect.bottom},
                is_minimized=win.is_minimized() if hasattr(win, 'is_minimized') else False,
                is_maximized=win.is_maximized() if hasattr(win, 'is_maximized') else False,
                is_visible=win.is_visible() if hasattr(win, 'is_visible') else True,
            )
            
            # Get control tree - use descendants() to get all nested controls
            all_controls = []
            try:
                for c in win.descendants():
                    try:
                        info = self._control_to_info(c, max_depth=0)
                        if info.control_type or info.name or info.automation_id:
                            all_controls.append({
                                "automation_id": info.automation_id,
                                "name": info.name,
                                "class_name": info.class_name,
                                "control_type": info.control_type,
                                "rectangle": info.rectangle,
                                "is_enabled": info.is_enabled,
                                "is_visible": info.is_visible,
                                "is_expanded": info.is_expanded,
                                "native_handle": info.native_handle,
                            })
                    except Exception:
                        continue
            except Exception as e:
                logger.warning(f"Failed to enumerate descendants: {e}")
            
            return {
                "success": True,
                "window": {
                    "title": window_info.title,
                    "class_name": window_info.class_name,
                    "process_id": window_info.process_id,
                    "handle": window_info.handle,
                    "rectangle": window_info.rectangle,
                    "is_minimized": window_info.is_minimized,
                    "is_maximized": window_info.is_maximized,
                    "is_visible": window_info.is_visible,
                },
                "controls": all_controls,
            }
        except Exception as e:
            logger.error(f"Failed to inspect window {hwnd}: {e}")
            return {"success": False, "error": str(e)}

    def _controls_to_list(self, control: ControlInfo) -> List[Dict[str, Any]]:
        """Flatten control tree to list for JSON serialization."""
        result = []
        def flatten(c):
            result.append({
                "automation_id": c.automation_id,
                "name": c.name,
                "class_name": c.class_name,
                "control_type": c.control_type,
                "rectangle": c.rectangle,
                "is_enabled": c.is_enabled,
                "is_visible": c.is_visible,
                "is_expanded": c.is_expanded,
                "native_handle": c.native_handle,
            })
            for child in c.children:
                flatten(child)
        flatten(control)
        return result

    async def get_controls(self, hwnd: int, control_type: Optional[str] = None, name_contains: Optional[str] = None) -> Dict[str, Any]:
        """Get controls matching criteria."""
        win = self._get_window(hwnd)
        if not win:
            return {"success": False, "error": f"Window {hwnd} not found"}
        
        try:
            controls = []
            # Use descendants() to get all nested controls
            for c in win.descendants():
                try:
                    # Some elements might not be proper wrappers, skip them
                    ct = ""
                    try:
                        ct = c.element_info.control_type
                    except Exception:
                        continue
                    
                    if control_type and ct != control_type:
                        continue
                    if name_contains and name_contains.lower() not in (c.window_text() or "").lower():
                        continue
                    
                    info = self._control_to_info(c, max_depth=0)
                    controls.append({
                        "automation_id": info.automation_id,
                        "name": info.name,
                        "class_name": info.class_name,
                        "control_type": info.control_type,
                        "rectangle": info.rectangle,
                        "is_enabled": info.is_enabled,
                        "is_visible": info.is_visible,
                        "native_handle": info.native_handle,
                    })
                except Exception:
                    continue
            return {"success": True, "controls": controls}
        except Exception as e:
            logger.error(f"Failed to get controls: {e}")
            return {"success": False, "error": str(e)}

    async def click_control(self, hwnd: int, automation_id: str = "", name: str = "", class_name: str = "", control_type: str = "") -> Dict[str, Any]:
        """Click a control by matching criteria."""
        win = self._get_window(hwnd)
        if not win:
            return {"success": False, "error": f"Window {hwnd} not found"}
        
        try:
            # Find the control
            control = self._find_control(win, automation_id, name, class_name, control_type)
            if not control:
                return {"success": False, "error": "Control not found matching criteria"}
            
            # Ensure window is foreground
            win.set_focus()
            await asyncio.sleep(0.2)
            
            # Click
            control.click_input()
            await asyncio.sleep(0.3)
            
            return {"success": True, "message": f"Clicked control: {automation_id or name or 'unknown'}"}
        except Exception as e:
            logger.error(f"Failed to click control: {e}")
            return {"success": False, "error": str(e)}

    async def enter_text(self, hwnd: int, text: str, automation_id: str = "", name: str = "", class_name: str = "", control_type: str = "", clear_first: bool = True) -> Dict[str, Any]:
        """Enter text into an edit/document control. If control_type is empty,
        auto-detects the best text-entry control (Document/RichEditD2DPT or Edit)."""
        win = self._get_window(hwnd)
        if not win:
            return {"success": False, "error": f"Window {hwnd} not found"}

        # Known text-entry control types. Modern Notepad (Win11) exposes the
        # document as "Document" / RichEditD2DPT; classic Notepad uses "Edit".
        text_types = ("Document", "Edit") if not control_type else (control_type,)
        text_classes = ("RichEditD2DPT", "RichEdit20W", "RichEdit20A", "Edit")

        try:
            control = None
            if automation_id or name or class_name:
                control = self._find_control(win, automation_id, name, class_name, control_type)

            if control is None and not (automation_id or name or class_name):
                # Pass 1: prefer a Document/Edit control whose class is a known text-entry class
                for c in win.descendants():
                    try:
                        ct = c.element_info.control_type
                        cls = c.element_info.class_name
                    except Exception:
                        continue
                    if ct in text_types and cls in text_classes:
                        control = c
                        break
                # Pass 2: any Document/Edit control
                if control is None:
                    for c in win.descendants():
                        try:
                            ct = c.element_info.control_type
                        except Exception:
                            continue
                        if ct in text_types:
                            control = c
                            break

            if control is None:
                # Fallback: Win32 child-window enumeration + WM_SETTEXT/WM_GETTEXT
                # (non-coordinate; only used when UIA cannot expose the control).
                return self._win32_enter_text(hwnd, text, clear_first)

            win.set_focus()
            await asyncio.sleep(0.3)
            # Ensure the control itself has focus
            try:
                control.set_focus()
            except Exception:
                pass
            await asyncio.sleep(0.2)

            # Clear: prefer atomic set_edit_text("") over keystrokes
            if clear_first:
                await self._clear_control(control)

            # Set: prefer atomic set_edit_text(text) over keystrokes
            set_ok = await self._set_control_text(control, text)
            if not set_ok:
                # Fallback to keystrokes if atomic set didn't stick
                try:
                    control.type_keys(text, with_spaces=True)
                    await asyncio.sleep(0.3)
                except Exception as e:
                    logger.error(f"type_keys fallback failed: {e}")

            await asyncio.sleep(0.3)

            # Read back and verify
            readback = self._read_control_text(control)
            return {
                "success": True,
                "message": "Entered text into control",
                "readback": readback,
                "expected": text,
                "matched": (readback == text),
            }
        except Exception as e:
            logger.error(f"Failed to enter text: {e}")
            return {"success": False, "error": str(e)}

    async def _clear_control(self, control: pywinauto.WindowSpecification) -> bool:
        """Clear a text control. Prefers atomic Win32 SetWindowTextW('') via the
        control handle (reliable for Edit/RichEdit, non-coordinate), with a
        type_keys fallback."""
        # Win32 atomic clear (WM_SETTEXT "")
        try:
            hwnd = int(control.handle)
            if hwnd:
                self._win32_set_text(hwnd, "")
                await asyncio.sleep(0.15)
                if self._read_control_text(control) == "":
                    return True
        except Exception as e:
            logger.warning(f"Win32 clear failed: {e}")
        # UIA/other set_edit_text attempt
        try:
            control.set_edit_text("")
            await asyncio.sleep(0.15)
            if self._read_control_text(control) == "":
                return True
        except Exception:
            pass
        # Fallback: select all + delete
        try:
            control.type_keys("^a{DELETE}")
            await asyncio.sleep(0.2)
            return self._read_control_text(control) == ""
        except Exception:
            return False

    async def _set_control_text(self, control: pywinauto.WindowSpecification, text: str) -> bool:
        """Set text atomically. Prefers Win32 SetWindowTextW via the control handle,
        then UIA set_edit_text; verifies the result stuck."""
        # Win32 atomic set (WM_SETTEXT)
        try:
            hwnd = int(control.handle)
            if hwnd:
                self._win32_set_text(hwnd, text)
                await asyncio.sleep(0.2)
                if self._read_control_text(control) == text:
                    return True
        except Exception as e:
            logger.warning(f"Win32 set failed: {e}")
        # UIA set_edit_text attempt
        try:
            control.set_edit_text(text)
            await asyncio.sleep(0.2)
            if self._read_control_text(control) == text:
                return True
        except Exception:
            pass
        return False

    _TEXT_CLASS_NAMES = ("RichEditD2DPT", "RichEdit20W", "RichEdit20A", "Edit", "RICHEDIT50W")

    def _win32_find_text_control(self, hwnd: int):
        """Enumerate Win32 child windows to find a text-entry control. Returns hwnd or 0."""
        import win32gui
        found = []

        def _enum(child, _):
            try:
                cls = win32gui.GetClassName(child)
                if cls in self._TEXT_CLASS_NAMES:
                    found.append(child)
            except Exception:
                pass
            return True

        try:
            win32gui.EnumChildWindows(hwnd, _enum, 0)
        except Exception as e:
            logger.warning(f"EnumChildWindows failed: {e}")
        # Prefer RichEditD2DPT / RichEdit classes over plain Edit
        for cls in ("RichEditD2DPT", "RichEdit20W", "RichEdit20A", "RICHEDIT50W"):
            for h in found:
                try:
                    if win32gui.GetClassName(h) == cls:
                        return h
                except Exception:
                    continue
        return found[0] if found else 0

    def _win32_set_text(self, hwnd: int, text: str) -> bool:
        try:
            import ctypes
            user32 = ctypes.windll.user32
            user32.SetWindowTextW(int(hwnd), text)
            return True
        except Exception as e:
            logger.warning(f"SetWindowTextW failed: {e}")
            return False

    def _win32_get_text(self, hwnd: int) -> str:
        """Read window text via ctypes GetWindowTextW (non-blocking, no SendMessage).
        Avoids SendMessageW which can deadlock/crash on cross-thread RichEdit windows."""
        try:
            import ctypes
            user32 = ctypes.windll.user32
            hwnd = int(hwnd)
            return user32.GetWindowTextW(hwnd) or ""
        except Exception as e:
            logger.warning(f"GetWindowTextW failed: {e}")
            return ""

    async def _win32_enter_text(self, hwnd: int, text: str, clear_first: bool = True) -> Dict[str, Any]:
        """Win32 fallback: find the text control by class and set/read text."""
        target = self._win32_find_text_control(hwnd)
        if not target:
            return {"success": False, "error": "Win32 fallback: no text-entry child control found"}
        if clear_first:
            self._win32_set_text(target, "")
        ok = self._win32_set_text(target, text)
        readback = self._win32_get_text(target)
        return {
            "success": ok,
            "message": "Entered text via Win32 fallback",
            "readback": readback,
            "expected": text,
            "matched": (readback == text),
            "control_hwnd": target,
        }

    def _read_control_text(self, control: pywinauto.WindowSpecification) -> str:
        """Read the current text from a text-entry control, trying UIA then Win32."""
        # 1) UIA window_text (often returns document text for RichEdit/Document)
        try:
            val = control.window_text()
            if val:
                return val
        except Exception:
            pass
        # 2) UIA Value pattern via element_info
        try:
            val = control.element_info.value
            if val:
                return str(val)
        except Exception:
            pass
        # 3) Win32 WM_GETTEXT via ctypes (works for classic Edit and RichEdit)
        try:
            hwnd = int(control.handle)
            if hwnd:
                text = self._win32_get_text(hwnd)
                if text:
                    return text
        except Exception:
            pass
        return ""

    async def _find_control_by_type(self, win: pywinauto.WindowSpecification, control_type: str) -> Optional[pywinauto.WindowSpecification]:
        """Find a control by control_type using descendants."""
        try:
            for c in win.descendants():
                try:
                    ct = c.element_info.control_type
                    if ct == control_type:
                        return c
                except Exception:
                    continue
        except Exception:
            pass
        return None

    async def select_menu_item(self, hwnd: int, menu_path: str) -> Dict[str, Any]:
        """Select a menu item by path (e.g., 'File -> Save As')."""
        win = self._get_window(hwnd)
        if not win:
            return {"success": False, "error": f"Window {hwnd} not found"}
        
        try:
            win.set_focus()
            await asyncio.sleep(0.2)
            
            parts = [p.strip() for p in menu_path.split("->")]
            menu = win.menu()
            for i, part in enumerate(parts):
                try:
                    if i == len(parts) - 1:
                        menu.click_input(part)
                    else:
                        menu = menu[part]
                except Exception:
                    return {"success": False, "error": f"Menu item '{part}' not found in path"}
            
            await asyncio.sleep(0.3)
            return {"success": True, "message": f"Selected menu: {menu_path}"}
        except Exception as e:
            logger.error(f"Failed to select menu item: {e}")
            return {"success": False, "error": str(e)}

    async def scroll(self, hwnd: int, direction: str = "down", amount: int = 3, automation_id: str = "", name: str = "") -> Dict[str, Any]:
        """Scroll a scrollable control."""
        win = self._get_window(hwnd)
        if not win:
            return {"success": False, "error": f"Window {hwnd} not found"}
        
        try:
            control = None
            if automation_id or name:
                control = self._find_control(win, automation_id, name, "", "List")
            else:
                # Try to find any list/scrollable control
                for c in win.descendants():
                    ct = c.control_type() or ""
                    if "List" in ct or "Scroll" in ct:
                        control = c
                        break
            
            if not control:
                return {"success": False, "error": "No scrollable control found"}
            
            win.set_focus()
            await asyncio.sleep(0.2)
            
            for _ in range(amount):
                if direction.lower() in ("down", "right"):
                    control.type_keys("{DOWN}")
                else:
                    control.type_keys("{UP}")
                await asyncio.sleep(0.1)
            
            return {"success": True, "message": f"Scrolled {direction} {amount} times"}
        except Exception as e:
            logger.error(f"Failed to scroll: {e}")
            return {"success": False, "error": str(e)}

    def _find_control(self, win: pywinauto.WindowSpecification, automation_id: str = "", name: str = "", class_name: str = "", control_type: str = "") -> Optional[pywinauto.WindowSpecification]:
        """Find a control matching the given criteria."""
        try:
            criteria = {}
            if automation_id:
                criteria["auto_id"] = automation_id
            if name:
                criteria["title"] = name
            if class_name:
                criteria["class_name"] = class_name
            if control_type:
                criteria["control_type"] = control_type
            
            if criteria:
                return win.child_window(**criteria)
            return None
        except Exception as e:
            logger.warning(f"Control find failed: {e}")
            return None


# Global instance
_desktop_automation = DesktopAutomation()


# Tool functions for registry integration

async def desktop_list_windows(args: Dict[str, Any]) -> Dict[str, Any]:
    return await _desktop_automation.list_windows()


async def desktop_launch_application(args: Dict[str, Any]) -> Dict[str, Any]:
    return await _desktop_automation.launch_application(args.get("name", ""), args.get("timeout", 10))


async def desktop_close_application(args: Dict[str, Any]) -> Dict[str, Any]:
    return await asyncio.to_thread(
        _desktop_automation.close_application,
        args.get("name", ""),
        args.get("force", False)
    )


async def desktop_inspect_window(args: Dict[str, Any]) -> Dict[str, Any]:
    hwnd = args.get("hwnd")
    if not hwnd:
        return {"success": False, "error": "hwnd is required"}
    return await _desktop_automation.inspect_window(hwnd, args.get("max_depth", 3))


async def desktop_get_controls(args: Dict[str, Any]) -> Dict[str, Any]:
    hwnd = args.get("hwnd")
    if not hwnd:
        return {"success": False, "error": "hwnd is required"}
    return await _desktop_automation.get_controls(
        hwnd,
        args.get("control_type"),
        args.get("name_contains")
    )


async def desktop_click_control(args: Dict[str, Any]) -> Dict[str, Any]:
    hwnd = args.get("hwnd")
    if not hwnd:
        return {"success": False, "error": "hwnd is required"}
    return await _desktop_automation.click_control(
        hwnd,
        args.get("automation_id", ""),
        args.get("name", ""),
        args.get("class_name", ""),
        args.get("control_type", "")
    )


async def desktop_enter_text(args: Dict[str, Any]) -> Dict[str, Any]:
    hwnd = args.get("hwnd")
    if not hwnd:
        return {"success": False, "error": "hwnd is required"}
    text = args.get("text", "")
    if not text:
        return {"success": False, "error": "text is required"}
    return await _desktop_automation.enter_text(
        hwnd,
        text,
        args.get("automation_id", ""),
        args.get("name", ""),
        args.get("class_name", ""),
        args.get("control_type", ""),  # empty => auto-detect Document/Edit
        args.get("clear_first", True)
    )


async def desktop_select_menu_item(args: Dict[str, Any]) -> Dict[str, Any]:
    hwnd = args.get("hwnd")
    if not hwnd:
        return {"success": False, "error": "hwnd is required"}
    menu_path = args.get("menu_path", "")
    if not menu_path:
        return {"success": False, "error": "menu_path is required"}
    return await _desktop_automation.select_menu_item(hwnd, menu_path)


async def desktop_scroll(args: Dict[str, Any]) -> Dict[str, Any]:
    hwnd = args.get("hwnd")
    if not hwnd:
        return {"success": False, "error": "hwnd is required"}
    return await _desktop_automation.scroll(
        hwnd,
        args.get("direction", "down"),
        args.get("amount", 3),
        args.get("automation_id", ""),
        args.get("name", "")
    )


def register_desktop_tools(registry, permission_manager, desktop_automation=None):
    """Register desktop automation tools with the tool registry."""
    from pc_control.tool_registry import Tool, PermissionLevel
    
    registry.register(Tool(
        "desktop_list_windows",
        "List all visible desktop windows",
        {"type": "object", "properties": {}},
        PermissionLevel.READ_ONLY,
        desktop_list_windows
    ))
    
    registry.register(Tool(
        "desktop_launch_application",
        "Launch a desktop application",
        {"type": "object", "properties": {"name": {"type": "string"}, "timeout": {"type": "integer"}}, "required": ["name"]},
        PermissionLevel.LOW_RISK,
        desktop_launch_application
    ))
    
    registry.register(Tool(
        "desktop_close_application",
        "Close a running desktop application",
        {"type": "object", "properties": {"name": {"type": "string"}, "force": {"type": "boolean"}}, "required": ["name"]},
        PermissionLevel.LOW_RISK,
        desktop_close_application
    ))
    
    registry.register(Tool(
        "desktop_inspect_window",
        "Inspect a window and return its UI control tree",
        {"type": "object", "properties": {"hwnd": {"type": "integer"}, "max_depth": {"type": "integer"}}, "required": ["hwnd"]},
        PermissionLevel.READ_ONLY,
        desktop_inspect_window
    ))
    
    registry.register(Tool(
        "desktop_get_controls",
        "Get controls matching criteria in a window",
        {"type": "object", "properties": {"hwnd": {"type": "integer"}, "control_type": {"type": "string"}, "name_contains": {"type": "string"}}, "required": ["hwnd"]},
        PermissionLevel.READ_ONLY,
        desktop_get_controls
    ))
    
    registry.register(Tool(
        "desktop_click_control",
        "Click a control in a window",
        {"type": "object", "properties": {"hwnd": {"type": "integer"}, "automation_id": {"type": "string"}, "name": {"type": "string"}, "class_name": {"type": "string"}, "control_type": {"type": "string"}}, "required": ["hwnd"]},
        PermissionLevel.LOW_RISK,
        desktop_click_control
    ))
    
    registry.register(Tool(
        "desktop_enter_text",
        "Enter text into an edit control",
        {"type": "object", "properties": {"hwnd": {"type": "integer"}, "text": {"type": "string"}, "automation_id": {"type": "string"}, "name": {"type": "string"}, "class_name": {"type": "string"}, "control_type": {"type": "string"}, "clear_first": {"type": "boolean"}}, "required": ["hwnd", "text"]},
        PermissionLevel.LOW_RISK,
        desktop_enter_text
    ))
    
    registry.register(Tool(
        "desktop_select_menu_item",
        "Select a menu item by path (e.g., 'File -> Save As')",
        {"type": "object", "properties": {"hwnd": {"type": "integer"}, "menu_path": {"type": "string"}}, "required": ["hwnd", "menu_path"]},
        PermissionLevel.LOW_RISK,
        desktop_select_menu_item
    ))
    
    registry.register(Tool(
        "desktop_scroll",
        "Scroll a scrollable control in a window",
        {"type": "object", "properties": {"hwnd": {"type": "integer"}, "direction": {"type": "string"}, "amount": {"type": "integer"}, "automation_id": {"type": "string"}, "name": {"type": "string"}}, "required": ["hwnd"]},
        PermissionLevel.LOW_RISK,
        desktop_scroll
    ))
