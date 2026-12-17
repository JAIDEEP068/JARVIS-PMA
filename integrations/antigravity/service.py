"""Antigravity IDE integration for JARVIS.

Provides Antigravity IDE detection, launch, and AI agent chat capabilities.
REQUIREMENT: Must use a SEPARATE new window for JARVIS automation, never reuse
or modify the user's existing Antigravity IDE window.
Note: Antigravity IDE is a VS Code fork by Google with built-in AI agent.

LIMITATION: The `chat` CLI subcommand opens an interactive UI session and does not
support headless/non-interactive execution. For true automation, desktop automation
(pywinauto) must be used to interact with the chat UI in the JARVIS-managed window.
"""

import os, subprocess, tempfile, logging
from dataclasses import dataclass, field
from typing import Optional, Dict, Any, List

logger = logging.getLogger("jarvis.integrations.antigravity")


@dataclass
class AntigravityConfig:
    """Configuration for Antigravity IDE integration."""
    executable: str = ""           # Path to Antigravity IDE.exe
    cli_executable: str = ""       # Path to antigravity-ide.cmd
    default_timeout: int = 120
    working_dir: str = ""


@dataclass
class AntigravityWindow:
    """Information about a running Antigravity IDE window."""
    pid: int
    executable_path: str
    window_handle: int = 0
    window_title: str = ""
    workspace_path: str = ""
    is_jarvis_managed: bool = False


class AntigravityService:
    """Antigravity IDE integration service.

    CRITICAL: Must use a SEPARATE new window for JARVIS automation.
    Never reuse, modify, or close the user's existing Antigravity IDE window.
    """

    def __init__(self, config: Optional[AntigravityConfig] = None):
        self.config = config or AntigravityConfig()
        if not self.config.executable or not self.config.cli_executable:
            self.config.executable, self.config.cli_executable = self._detect_antigravity()
        if not self.config.working_dir:
            self.config.working_dir = tempfile.gettempdir()
        
        # Track JARVIS-managed window separately
        self._jarvis_window_hwnd: int = 0
        self._jarvis_window_pid: int = 0
        self._jarvis_workspace: str = ""
        
        # Track user's original window (identified on first detect)
        self._user_window_hwnd: int = 0
        self._user_window_identified: bool = False

    def _detect_antigravity(self) -> tuple[str, str]:
        """Detect Antigravity IDE installation (GUI executable and CLI)."""
        gui_paths = [
            os.path.expandvars(r"%LOCALAPPDATA%\Programs\Antigravity IDE\Antigravity IDE.exe"),
            os.path.expandvars(r"%LOCALAPPDATA%\Programs\Antigravity\Antigravity.exe"),
            os.path.expandvars(r"%APPDATA%\Antigravity IDE\Antigravity IDE.exe"),
            os.path.expandvars(r"%APPDATA%\Antigravity\Antigravity.exe"),
            r"C:\Program Files\Antigravity IDE\Antigravity IDE.exe",
            r"C:\Program Files (x86)\Antigravity IDE\Antigravity IDE.exe",
            r"C:\Program Files\Antigravity\Antigravity.exe",
            r"C:\Program Files (x86)\Antigravity\Antigravity.exe",
        ]
        cli_paths = [
            os.path.expandvars(r"%LOCALAPPDATA%\Programs\Antigravity IDE\bin\antigravity-ide.cmd"),
            os.path.expandvars(r"%LOCALAPPDATA%\Programs\Antigravity\bin\antigravity-ide.cmd"),
            os.path.expandvars(r"%APPDATA%\Antigravity IDE\bin\antigravity-ide.cmd"),
            os.path.expandvars(r"%APPDATA%\Antigravity\bin\antigravity-ide.cmd"),
            r"C:\Program Files\Antigravity IDE\bin\antigravity-ide.cmd",
            r"C:\Program Files (x86)\Antigravity IDE\bin\antigravity-ide.cmd",
            r"C:\Program Files\Antigravity\bin\antigravity-ide.cmd",
            r"C:\Program Files (x86)\Antigravity\bin\antigravity-ide.cmd",
        ]

        gui_exe = ""
        cli_exe = ""

        for p in gui_paths:
            if os.path.exists(p):
                logger.info(f"Detected Antigravity IDE GUI: {p}")
                gui_exe = p
                break

        for p in cli_paths:
            if os.path.exists(p):
                logger.info(f"Detected Antigravity IDE CLI: {p}")
                cli_exe = p
                break

        return gui_exe, cli_exe

    def is_available(self) -> bool:
        """Check if Antigravity IDE CLI is available."""
        return bool(self.config.cli_executable and os.path.exists(self.config.cli_executable))

    def get_version(self) -> Optional[str]:
        """Get Antigravity IDE version."""
        if not self.is_available():
            return None
        try:
            r = subprocess.run(
                [self.config.cli_executable, '--version'],
                capture_output=True, text=True, timeout=10,
                encoding='utf-8', errors='replace'
            )
            if r.returncode == 0:
                lines = r.stdout.strip().split('\n')
                return lines[0] if lines else None
        except Exception as e:
            logger.warning(f"Failed to get Antigravity IDE version: {e}")
        return None

    def get_all_antigravity_windows(self) -> List[AntigravityWindow]:
        """Get ALL Antigravity IDE windows (not processes) using pywinauto.

        Returns list of AntigravityWindow with PID, window handle, title, and workspace.
        """
        instances = []
        try:
            import pywinauto
            from pywinauto import Desktop
            app = Desktop(backend="uia")
            windows = app.windows()
            for win in windows:
                try:
                    title = win.window_text() or ""
                    pid = win.process_id() or 0
                    # Check if this is an Antigravity IDE window
                    if "antigravity ide" in title.lower() or (pid > 0 and self._is_antigravity_process(pid)):
                        # Extract workspace path from title if possible
                        workspace = self._extract_workspace_from_title(title)
                        is_jarvis = (win.handle == self._jarvis_window_hwnd)
                        instances.append(AntigravityWindow(
                            pid=pid,
                            executable_path=self.config.executable,
                            window_handle=win.handle,
                            window_title=title,
                            workspace_path=workspace,
                            is_jarvis_managed=is_jarvis
                        ))
                except Exception:
                    continue
        except Exception as e:
            logger.warning(f"Failed to enumerate windows: {e}")
        
        return instances

    def _is_antigravity_process(self, pid: int) -> bool:
        """Check if a PID belongs to Antigravity IDE main process."""
        try:
            import psutil
            proc = psutil.Process(pid)
            name = proc.name().lower()
            return "antigravity" in name
        except Exception:
            return False

    def _extract_workspace_from_title(self, title: str) -> str:
        """Extract workspace/folder name from window title."""
        # Title format: "folder - Antigravity IDE" or "file - folder - Antigravity IDE"
        if " - Antigravity IDE" in title:
            return title.replace(" - Antigravity IDE", "").strip()
        return ""

    def _identify_user_window(self, windows: List[AntigravityWindow]) -> Optional[AntigravityWindow]:
        """Identify the user's original window (the one NOT created by JARVIS).
        
        Strategy: The user's window is the one that was open BEFORE JARVIS started.
        Since we can't know that exactly, we use heuristics:
        - Not a JARVIS workspace (temp directories)
        - Not the most recently created window
        - Prefer the one with a "real" project path
        """
        if not windows:
            return None
        
        # If we already identified it, return it
        if self._user_window_identified and self._user_window_hwnd > 0:
            for win in windows:
                if win.window_handle == self._user_window_hwnd:
                    return win
        
        # Filter out JARVIS-managed windows
        non_jarvis = [w for w in windows if not w.is_jarvis_managed]
        if not non_jarvis:
            return None
        
        # Prefer windows that are NOT in temp directories
        non_temp = [w for w in non_jarvis if not self._is_temp_path(w.workspace_path)]
        if non_temp:
            # Pick the first non-temp window as user's
            self._user_window_hwnd = non_temp[0].window_handle
            self._user_window_identified = True
            return non_temp[0]
        
        # Fallback: pick the first non-JARVIS window
        self._user_window_hwnd = non_jarvis[0].window_handle
        self._user_window_identified = True
        return non_jarvis[0]

    def _is_temp_path(self, path: str) -> bool:
        """Check if path is a temporary/test directory."""
        if not path:
            return True
        path_lower = path.lower()
        temp_indicators = ["jarvis_test_", "temp", "tmp", "appdata\\local\\temp"]
        return any(indicator in path_lower for indicator in temp_indicators)

    def get_user_window(self) -> Optional[AntigravityWindow]:
        """Get the user's original (non-JARVIS) Antigravity window."""
        windows = self.get_all_antigravity_windows()
        return self._identify_user_window(windows)

    def get_jarvis_window(self) -> Optional[AntigravityWindow]:
        """Get the JARVIS-managed Antigravity window."""
        if self._jarvis_window_hwnd == 0:
            return None
        windows = self.get_all_antigravity_windows()
        for win in windows:
            if win.window_handle == self._jarvis_window_hwnd:
                return win
        # Window may have been closed
        self._jarvis_window_hwnd = 0
        self._jarvis_window_pid = 0
        self._jarvis_workspace = ""
        return None

    def ensure_jarvis_window(self, workspace_path: str) -> Dict[str, Any]:
        """Ensure a SEPARATE JARVIS-managed Antigravity window exists for the workspace.

        Uses --new-window to create a distinct window. Never reuses user's window.
        """
        if not self.is_available():
            return {"success": False, "error": "Antigravity IDE CLI not available"}

        # Check if we already have a JARVIS window for this workspace
        existing = self.get_jarvis_window()
        if existing and existing.workspace_path == workspace_path:
            logger.info(f"Reusing existing JARVIS-managed window (HWND: {existing.window_handle})")
            return {
                "success": True,
                "reused_jarvis_window": True,
                "window": {
                    "pid": existing.pid,
                    "window_handle": existing.window_handle,
                    "window_title": existing.window_title,
                    "workspace_path": existing.workspace_path,
                },
                "message": "Reused existing JARVIS-managed window"
            }

        # Launch new window with --new-window
        logger.info(f"Launching NEW JARVIS-managed Antigravity window for: {workspace_path}")
        args = [self.config.cli_executable, '--new-window', workspace_path]

        try:
            r = subprocess.run(
                args, capture_output=True, text=True, timeout=30,
                encoding='utf-8', errors='replace',
                cwd=self.config.working_dir
            )
            if r.returncode != 0:
                return {"success": False, "error": r.stderr.strip()}

            # Wait for window to appear and identify it
            import time
            time.sleep(2)
            
            new_window = self._find_new_window(workspace_path)
            if new_window:
                self._jarvis_window_hwnd = new_window.window_handle
                self._jarvis_window_pid = new_window.pid
                self._jarvis_workspace = workspace_path
                return {
                    "success": True,
                    "reused_jarvis_window": False,
                    "window": {
                        "pid": new_window.pid,
                        "window_handle": new_window.window_handle,
                        "window_title": new_window.window_title,
                        "workspace_path": new_window.workspace_path,
                    },
                    "message": "Created new JARVIS-managed Antigravity window"
                }
            else:
                return {"success": False, "error": "Failed to identify new window after launch"}

        except Exception as e:
            logger.error(f"Failed to launch JARVIS window: {e}")
            return {"success": False, "error": str(e)}

    def _find_new_window(self, workspace_path: str) -> Optional[AntigravityWindow]:
        """Find the newly created window for the workspace."""
        windows = self.get_all_antigravity_windows()
        # Look for window matching workspace and not already tracked as user or JARVIS
        for win in windows:
            if win.is_jarvis_managed:
                continue
            if win.window_handle == self._user_window_hwnd:
                continue
            # Match by workspace path or title containing the path
            if (win.workspace_path == workspace_path or 
                workspace_path in win.window_title or
                os.path.basename(workspace_path) in win.window_title):
                return win
        # If we can't find exact match, return the newest non-user, non-jarvis window
        candidates = [w for w in windows if not w.is_jarvis_managed and w.window_handle != self._user_window_hwnd]
        if candidates:
            return candidates[0]
        return None

    def launch_new_window(self, workspace_path: str) -> Dict[str, Any]:
        """Explicitly launch a new JARVIS-managed window (for testing/manual use)."""
        return self.ensure_jarvis_window(workspace_path)

    def close_jarvis_window(self, force: bool = False) -> Dict[str, Any]:
        """Close the JARVIS-managed window if it exists."""
        jarvis_win = self.get_jarvis_window()
        if not jarvis_win:
            return {"success": True, "message": "No JARVIS window to close"}

        try:
            import pywinauto
            from pywinauto import Desktop
            win = Desktop(backend="uia").window(handle=jarvis_win.window_handle)
            if force:
                win.close()
            else:
                win.close()
            self._jarvis_window_hwnd = 0
            self._jarvis_window_pid = 0
            self._jarvis_workspace = ""
            return {"success": True, "message": "Closed JARVIS-managed window"}
        except Exception as e:
            return {"success": False, "error": str(e)}

    def open_chat_in_jarvis_window(self, prompt: str, working_dir: Optional[str] = None,
                                   mode: str = "agent") -> Dict[str, Any]:
        """Open a chat session in the JARVIS-managed window.

        NOTE: This opens an interactive chat UI in the JARVIS window.
        The CLI returns immediately after opening the chat - it does not wait for
        the agent to complete. For true automation, use desktop_automation tools
        to interact with the chat UI in the JARVIS window (hwnd tracked internally).
        """
        if not self.is_available():
            return {"success": False, "error": "Antigravity IDE CLI not available"}

        # Ensure we have a JARVIS window for the working directory
        cwd = working_dir or self.config.working_dir
        ensure_result = self.ensure_jarvis_window(cwd)
        if not ensure_result.get("success"):
            return ensure_result

        jarvis_win = self.get_jarvis_window()
        if not jarvis_win:
            return {"success": False, "error": "JARVIS window not found"}

        # Use --new-window to ensure chat opens in JARVIS window
        args = [self.config.cli_executable, 'chat', '--mode', mode, '--new-window', prompt]

        try:
            r = subprocess.run(
                args, capture_output=True, text=True, timeout=10,
                encoding='utf-8', errors='replace',
                cwd=cwd
            )
            return {
                "success": r.returncode == 0,
                "returncode": r.returncode,
                "stdout": r.stdout.strip(),
                "stderr": r.stderr.strip(),
                "jarvis_window_hwnd": jarvis_win.window_handle,
                "note": "Chat UI opened in JARVIS window. Use desktop automation to interact."
            }
        except Exception as e:
            logger.error(f"Antigravity IDE chat error: {e}")
            return {"success": False, "error": str(e)}

    def list_extensions(self) -> Dict[str, Any]:
        """List installed extensions."""
        if not self.is_available():
            return {"success": False, "error": "Antigravity IDE CLI not available"}
        try:
            r = subprocess.run(
                [self.config.cli_executable, '--list-extensions'],
                capture_output=True, text=True, timeout=30,
                encoding='utf-8', errors='replace'
            )
            if r.returncode == 0:
                extensions = [e for e in r.stdout.strip().split('\n') if e]
                return {"success": True, "extensions": extensions}
            return {"success": False, "error": r.stderr.strip()}
        except Exception as e:
            return {"success": False, "error": str(e)}

    def install_extension(self, extension_id: str) -> Dict[str, Any]:
        """Install an extension."""
        if not self.is_available():
            return {"success": False, "error": "Antigravity IDE CLI not available"}
        try:
            r = subprocess.run(
                [self.config.cli_executable, '--install-extension', extension_id],
                capture_output=True, text=True, timeout=60,
                encoding='utf-8', errors='replace'
            )
            return {
                "success": r.returncode == 0,
                "returncode": r.returncode,
                "stdout": r.stdout.strip(),
                "stderr": r.stderr.strip(),
            }
        except Exception as e:
            return {"success": False, "error": str(e)}


def register_antigravity_tools(registry, permission_manager):
    """Register Antigravity IDE tools with the tool registry."""
    from pc_control.tool_registry import Tool, PermissionLevel

    service = AntigravityService()

    async def _detect(args):
        all_windows = service.get_all_antigravity_windows()
        user_win = service.get_user_window()
        jarvis_win = service.get_jarvis_window()
        return {
            "available": service.is_available(),
            "gui_executable": service.config.executable,
            "cli_executable": service.config.cli_executable,
            "version": service.get_version(),
            "all_windows": [
                {
                    "pid": win.pid,
                    "executable_path": win.executable_path,
                    "window_handle": win.window_handle,
                    "window_title": win.window_title,
                    "workspace_path": win.workspace_path,
                    "is_jarvis_managed": win.is_jarvis_managed,
                }
                for win in all_windows
            ],
            "user_window": {
                "pid": user_win.pid,
                "window_handle": user_win.window_handle,
                "window_title": user_win.window_title,
                "workspace_path": user_win.workspace_path,
            } if user_win else None,
            "jarvis_window": {
                "pid": jarvis_win.pid,
                "window_handle": jarvis_win.window_handle,
                "window_title": jarvis_win.window_title,
                "workspace_path": jarvis_win.workspace_path,
            } if jarvis_win else None,
        }

    async def _ensure_jarvis_window(args):
        if not service.is_available():
            return {"success": False, "error": "Antigravity IDE not available"}
        workspace_path = args.get("workspace_path", "") or args.get("path", "")
        if not workspace_path:
            return {"success": False, "error": "workspace_path required"}
        return service.ensure_jarvis_window(workspace_path)

    async def _launch_new_window(args):
        if not service.is_available():
            return {"success": False, "error": "Antigravity IDE not available"}
        workspace_path = args.get("workspace_path", "") or args.get("path", "")
        if not workspace_path:
            return {"success": False, "error": "workspace_path required"}
        return service.launch_new_window(workspace_path)

    async def _close_jarvis_window(args):
        force = args.get("force", False)
        return service.close_jarvis_window(force)

    async def _open_chat(args):
        if not service.is_available():
            return {"success": False, "error": "Antigravity IDE not available"}
        prompt = args.get("prompt", "")
        if not prompt:
            return {"success": False, "error": "Prompt required"}
        working_dir = args.get("working_dir", "") or None
        mode = args.get("mode", "agent")
        return service.open_chat_in_jarvis_window(prompt, working_dir, mode)

    async def _list_extensions(args):
        return service.list_extensions()

    async def _install_extension(args):
        ext_id = args.get("extension_id", "")
        if not ext_id:
            return {"success": False, "error": "extension_id required"}
        return service.install_extension(ext_id)

    registry.register(Tool(
        "antigravity_detect",
        "Detect Antigravity IDE installation, version, and all windows (user + JARVIS)",
        {"type": "object", "properties": {}},
        PermissionLevel.READ_ONLY,
        _detect
    ))

    registry.register(Tool(
        "antigravity_ensure_jarvis_window",
        "Ensure a SEPARATE JARVIS-managed Antigravity window exists for a workspace (never touches user's window)",
        {
            "type": "object",
            "properties": {
                "workspace_path": {"type": "string", "description": "Workspace/folder path for JARVIS window"}
            },
            "required": ["workspace_path"]
        },
        PermissionLevel.LOW_RISK,
        _ensure_jarvis_window
    ))

    registry.register(Tool(
        "antigravity_launch_new_window",
        "Explicitly launch a NEW separate JARVIS-managed Antigravity window",
        {
            "type": "object",
            "properties": {
                "workspace_path": {"type": "string", "description": "Workspace/folder path for new window"}
            },
            "required": ["workspace_path"]
        },
        PermissionLevel.LOW_RISK,
        _launch_new_window
    ))

    registry.register(Tool(
        "antigravity_close_jarvis_window",
        "Close the JARVIS-managed Antigravity window (never closes user's window)",
        {
            "type": "object",
            "properties": {
                "force": {"type": "boolean", "description": "Force close"}
            }
        },
        PermissionLevel.LOW_RISK,
        _close_jarvis_window
    ))

    registry.register(Tool(
        "antigravity_open_chat",
        "Open a chat session in the JARVIS-managed Antigravity window (interactive UI). Returns window handle for desktop automation.",
        {
            "type": "object",
            "properties": {
                "prompt": {"type": "string", "description": "Initial prompt for the chat session"},
                "working_dir": {"type": "string", "description": "Working directory for the task"},
                "mode": {"type": "string", "enum": ["ask", "edit", "agent"], "description": "Chat mode (default: agent)"}
            },
            "required": ["prompt"]
        },
        PermissionLevel.SENSITIVE,
        _open_chat
    ))

    registry.register(Tool(
        "antigravity_list_extensions",
        "List installed Antigravity IDE extensions",
        {"type": "object", "properties": {}},
        PermissionLevel.READ_ONLY,
        _list_extensions
    ))

    registry.register(Tool(
        "antigravity_install_extension",
        "Install an Antigravity IDE extension",
        {
            "type": "object",
            "properties": {
                "extension_id": {"type": "string", "description": "Extension identifier (publisher.name)"}
            },
            "required": ["extension_id"]
        },
        PermissionLevel.LOW_RISK,
        _install_extension
    ))
