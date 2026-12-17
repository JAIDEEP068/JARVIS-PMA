"""VS Code integration for JARVIS.

Provides VS Code detection and workspace/file operations.
"""

import os, subprocess, logging
from dataclasses import dataclass
from typing import Optional, Dict, Any

logger = logging.getLogger("jarvis.integrations.vscode")


@dataclass
class VscodeConfig:
    """Configuration for VS Code integration."""
    executable: str = ""
    default_timeout: int = 30


class VscodeService:
    """VS Code integration service."""

    def __init__(self, config: Optional[VscodeConfig] = None):
        self.config = config or VscodeConfig()
        if not self.config.executable:
            self.config.executable = self._detect_vscode()

    def _detect_vscode(self) -> str:
        """Detect VS Code installation."""
        # Check PATH for 'code' command
        try:
            r = subprocess.run(['code', '--version'], capture_output=True, text=True, timeout=5)
            if r.returncode == 0:
                logger.info("Detected VS Code in PATH")
                return 'code'
        except Exception:
            pass

        # Check common Windows locations
        common_paths = [
            # User-specific installations
            os.path.expandvars(r"%LOCALAPPDATA%\Programs\Microsoft VS Code\bin\code.cmd"),
            os.path.expandvars(r"%LOCALAPPDATA%\Programs\Microsoft VS Code\Code.exe"),
            os.path.expandvars(r"%APPDATA%\Microsoft VS Code\bin\code.cmd"),
            # System-wide installations
            os.path.expandvars(r"%PROGRAMFILES%\Microsoft VS Code\bin\code.cmd"),
            os.path.expandvars(r"%PROGRAMFILES%\Microsoft VS Code\Code.exe"),
            os.path.expandvars(r"%PROGRAMFILES(X86)%\Microsoft VS Code\bin\code.cmd"),
            os.path.expandvars(r"%PROGRAMFILES(X86)%\Microsoft VS Code\Code.exe"),
            # Portable/custom installations (like E:\Microsoft VS Code)
            r"E:\Microsoft VS Code\bin\code.cmd",
            r"E:\Microsoft VS Code\Code.exe",
            r"D:\Microsoft VS Code\bin\code.cmd",
            r"D:\Microsoft VS Code\Code.exe",
        ]
        for p in common_paths:
            if os.path.exists(p):
                logger.info(f"Detected VS Code: {p}")
                return p

        # Check if VS Code is installed via winget/scoop/chocolatey
        try:
            import winreg
            for root in (winreg.HKEY_CURRENT_USER, winreg.HKEY_LOCAL_MACHINE):
                try:
                    with winreg.OpenKey(root, r"SOFTWARE\Microsoft\Windows\CurrentVersion\Uninstall") as key:
                        for i in range(winreg.QueryInfoKey(key)[0]):
                            subkey_name = winreg.EnumKey(key, i)
                            with winreg.OpenKey(key, subkey_name) as subkey:
                                try:
                                    display_name = winreg.QueryValueEx(subkey, "DisplayName")[0]
                                    if "Visual Studio Code" in display_name:
                                        install_location = winreg.QueryValueEx(subkey, "InstallLocation")[0]
                                        code_cmd = os.path.join(install_location, "bin", "code.cmd")
                                        code_exe = os.path.join(install_location, "Code.exe")
                                        if os.path.exists(code_cmd):
                                            logger.info(f"Detected VS Code via registry: {code_cmd}")
                                            return code_cmd
                                        if os.path.exists(code_exe):
                                            logger.info(f"Detected VS Code via registry: {code_exe}")
                                            return code_exe
                                except Exception:
                                    continue
                except Exception:
                    continue
        except Exception:
            pass

        return ""

    def is_available(self) -> bool:
        """Check if VS Code is available."""
        if not self.config.executable:
            return False
        try:
            r = subprocess.run([self.config.executable, '--version'], capture_output=True, text=True, timeout=5)
            return r.returncode == 0
        except Exception:
            return False

    def get_version(self) -> Optional[str]:
        """Get VS Code version."""
        if not self.is_available():
            return None
        try:
            r = subprocess.run([self.config.executable, '--version'], capture_output=True, text=True, timeout=5)
            if r.returncode == 0:
                return r.stdout.strip().split('\n')[0]
        except Exception:
            pass
        return None

    def open_workspace(self, path: str, wait: bool = False) -> Dict[str, Any]:
        """Open a workspace or folder in VS Code."""
        if not self.is_available():
            return {"success": False, "error": "VS Code not available"}

        args = [self.config.executable]
        if wait:
            args.append('--wait')
        args.append(path)

        try:
            r = subprocess.run(args, capture_output=True, text=True, timeout=30)
            return {
                "success": r.returncode == 0,
                "returncode": r.returncode,
                "stdout": r.stdout.strip(),
                "stderr": r.stderr.strip(),
            }
        except Exception as e:
            return {"success": False, "error": str(e)}

    def open_file(self, file_path: str, line: int = 0, column: int = 0) -> Dict[str, Any]:
        """Open a specific file at position."""
        if not self.is_available():
            return {"success": False, "error": "VS Code not available"}

        if not os.path.exists(file_path):
            return {"success": False, "error": f"File not found: {file_path}"}

        loc = f"--goto {file_path}"
        if line > 0:
            loc += f":{line}"
            if column > 0:
                loc += f":{column}"

        try:
            r = subprocess.run([self.config.executable, loc], capture_output=True, text=True, timeout=30)
            return {
                "success": r.returncode == 0,
                "returncode": r.returncode,
                "stdout": r.stdout.strip(),
                "stderr": r.stderr.strip(),
            }
        except Exception as e:
            return {"success": False, "error": str(e)}

    def list_extensions(self) -> Dict[str, Any]:
        """List installed extensions."""
        if not self.is_available():
            return {"success": False, "error": "VS Code not available"}

        try:
            r = subprocess.run([self.config.executable, '--list-extensions'], capture_output=True, text=True, timeout=30)
            if r.returncode == 0:
                extensions = [e for e in r.stdout.strip().split('\n') if e]
                return {"success": True, "extensions": extensions}
            return {"success": False, "error": r.stderr.strip()}
        except Exception as e:
            return {"success": False, "error": str(e)}

    def install_extension(self, extension_id: str) -> Dict[str, Any]:
        """Install a VS Code extension."""
        if not self.is_available():
            return {"success": False, "error": "VS Code not available"}

        try:
            r = subprocess.run([self.config.executable, '--install-extension', extension_id], capture_output=True, text=True, timeout=60)
            return {
                "success": r.returncode == 0,
                "returncode": r.returncode,
                "stdout": r.stdout.strip(),
                "stderr": r.stderr.strip(),
            }
        except Exception as e:
            return {"success": False, "error": str(e)}


def register_vscode_tools(registry, permission_manager):
    """Register VS Code tools with the tool registry."""
    from pc_control.tool_registry import Tool, PermissionLevel

    service = VscodeService()

    async def _detect(args):
        return {
            "available": service.is_available(),
            "executable": service.config.executable,
            "version": service.get_version(),
        }

    async def _open_workspace(args):
        path = args.get("path", "")
        wait = args.get("wait", False)
        if not path:
            return {"success": False, "error": "Path required"}
        return service.open_workspace(path, wait)

    async def _open_file(args):
        path = args.get("path", "")
        line = args.get("line", 0)
        column = args.get("column", 0)
        if not path:
            return {"success": False, "error": "Path required"}
        return service.open_file(path, line, column)

    async def _list_extensions(args):
        return service.list_extensions()

    async def _install_extension(args):
        ext_id = args.get("extension_id", "")
        if not ext_id:
            return {"success": False, "error": "extension_id required"}
        return service.install_extension(ext_id)

    registry.register(Tool(
        "vscode_detect",
        "Detect VS Code installation and version",
        {"type": "object", "properties": {}},
        PermissionLevel.READ_ONLY,
        _detect
    ))

    registry.register(Tool(
        "vscode_open_workspace",
        "Open a folder or workspace in VS Code",
        {
            "type": "object",
            "properties": {
                "path": {"type": "string", "description": "Workspace or folder path"},
                "wait": {"type": "boolean", "description": "Wait for window to close"}
            },
            "required": ["path"]
        },
        PermissionLevel.LOW_RISK,
        _open_workspace
    ))

    registry.register(Tool(
        "vscode_open_file",
        "Open a file at specific line/column",
        {
            "type": "object",
            "properties": {
                "path": {"type": "string", "description": "File path"},
                "line": {"type": "integer", "description": "Line number (1-indexed)"},
                "column": {"type": "integer", "description": "Column number"}
            },
            "required": ["path"]
        },
        PermissionLevel.READ_ONLY,
        _open_file
    ))

    registry.register(Tool(
        "vscode_list_extensions",
        "List installed VS Code extensions",
        {"type": "object", "properties": {}},
        PermissionLevel.READ_ONLY,
        _list_extensions
    ))

    registry.register(Tool(
        "vscode_install_extension",
        "Install a VS Code extension",
        {
            "type": "object",
            "properties": {
                "extension_id": {"type": "string", "description": "Extension identifier"}
            },
            "required": ["extension_id"]
        },
        PermissionLevel.LOW_RISK,
        _install_extension
    ))
