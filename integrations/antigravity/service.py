"""Antigravity integration for JARVIS.

Provides Antigravity detection and JavaScript execution capabilities.
Note: Antigravity is an Electron/Node.js application.
"""

import os, subprocess, tempfile, logging
from dataclasses import dataclass
from typing import Optional, Dict, Any

logger = logging.getLogger("jarvis.integrations.antigravity")


@dataclass
class AntigravityConfig:
    """Configuration for Antigravity integration."""
    executable: str = ""
    default_timeout: int = 30
    working_dir: str = ""


class AntigravityService:
    """Antigravity integration service."""

    def __init__(self, config: Optional[AntigravityConfig] = None):
        self.config = config or AntigravityConfig()
        if not self.config.executable:
            self.config.executable = self._detect_antigravity()
        if not self.config.working_dir:
            self.config.working_dir = tempfile.gettempdir()

    def _detect_antigravity(self) -> str:
        """Detect Antigravity installation."""
        # Check common locations
        possible_paths = [
            os.path.expandvars(r"%LOCALAPPDATA%\Programs\Antigravity\Antigravity.exe"),
            os.path.expandvars(r"%APPDATA%\Antigravity\Antigravity.exe"),
            r"C:\Program Files\Antigravity\Antigravity.exe",
            r"C:\Program Files (x86)\Antigravity\Antigravity.exe",
        ]
        for p in possible_paths:
            if os.path.exists(p):
                logger.info(f"Detected Antigravity: {p}")
                return p
        return ""

    def is_available(self) -> bool:
        """Check if Antigravity is available."""
        return bool(self.config.executable and os.path.exists(self.config.executable))

    def get_version(self) -> Optional[str]:
        """Get Antigravity/Node version."""
        if not self.is_available():
            return None
        try:
            r = subprocess.run(
                [self.config.executable, '--version'],
                capture_output=True, text=True, timeout=10,
                encoding='utf-8', errors='replace'
            )
            if r.returncode == 0:
                return r.stdout.strip()
        except Exception as e:
            logger.warning(f"Failed to get Antigravity version: {e}")
        return None

    def execute_script(self, script: str, timeout: Optional[int] = None) -> Dict[str, Any]:
        """Execute a JavaScript script string."""
        if not self.is_available():
            return {"success": False, "error": "Antigravity not available"}

        # Write script to temp file
        with tempfile.NamedTemporaryFile(mode='w', suffix='.js', delete=False, encoding='utf-8') as f:
            f.write(script)
            script_path = f.name

        try:
            return self._run_script(script_path, timeout=timeout)
        finally:
            try:
                os.unlink(script_path)
            except Exception:
                pass

    def execute_file(self, file_path: str, timeout: Optional[int] = None) -> Dict[str, Any]:
        """Execute a JavaScript file."""
        if not self.is_available():
            return {"success": False, "error": "Antigravity not available"}
        if not os.path.exists(file_path):
            return {"success": False, "error": f"File not found: {file_path}"}

        return self._run_script(file_path, timeout=timeout)

    def execute_code(self, code: str, timeout: Optional[int] = None) -> Dict[str, Any]:
        """Execute JavaScript code directly via -e flag."""
        if not self.is_available():
            return {"success": False, "error": "Antigravity not available"}

        # Use -e flag for inline code
        t = timeout or self.config.default_timeout
        try:
            r = subprocess.run(
                [self.config.executable, '-e', code],
                capture_output=True, text=True, timeout=t,
                encoding='utf-8', errors='replace',
                cwd=self.config.working_dir
            )
            return {
                "success": r.returncode == 0,
                "returncode": r.returncode,
                "stdout": r.stdout.strip(),
                "stderr": r.stderr.strip(),
            }
        except subprocess.TimeoutExpired:
            return {"success": False, "error": f"Antigravity execution timed out after {t}s"}
        except Exception as e:
            logger.error(f"Antigravity execution error: {e}")
            return {"success": False, "error": str(e)}

    def _run_script(self, script_path: str, timeout: Optional[int] = None) -> Dict[str, Any]:
        """Run a JavaScript file."""
        t = timeout or self.config.default_timeout
        try:
            r = subprocess.run(
                [self.config.executable, script_path],
                capture_output=True, text=True, timeout=t,
                encoding='utf-8', errors='replace',
                cwd=self.config.working_dir
            )
            return {
                "success": r.returncode == 0,
                "returncode": r.returncode,
                "stdout": r.stdout.strip(),
                "stderr": r.stderr.strip(),
            }
        except subprocess.TimeoutExpired:
            return {"success": False, "error": f"Antigravity execution timed out after {t}s"}
        except Exception as e:
            logger.error(f"Antigravity execution error: {e}")
            return {"success": False, "error": str(e)}


def register_antigravity_tools(registry, permission_manager):
    """Register Antigravity tools with the tool registry."""
    from pc_control.tool_registry import Tool, PermissionLevel

    service = AntigravityService()

    async def _detect(args):
        return {
            "available": service.is_available(),
            "executable": service.config.executable,
            "version": service.get_version(),
        }

    async def _execute(args):
        if not service.is_available():
            return {"success": False, "error": "Antigravity not available"}

        code = args.get("code", "")
        file_path = args.get("file", "")
        timeout = args.get("timeout", service.config.default_timeout)

        if code:
            return service.execute_code(code, timeout)
        elif file_path:
            return service.execute_file(file_path, timeout)
        else:
            return {"success": False, "error": "Either 'code' or 'file' must be provided"}

    async def _detect_args(args):
        return await _detect(args)

    async def _execute_args(args):
        return await _execute(args)

    registry.register(Tool(
        "antigravity_detect",
        "Detect Antigravity installation and version",
        {"type": "object", "properties": {}},
        PermissionLevel.READ_ONLY,
        _detect_args
    ))

    registry.register(Tool(
        "antigravity_execute",
        "Execute JavaScript code or script file in Antigravity",
        {
            "type": "object",
            "properties": {
                "code": {"type": "string", "description": "JavaScript code to execute"},
                "file": {"type": "string", "description": "Path to .js script file"},
                "timeout": {"type": "integer", "description": "Execution timeout in seconds"}
            }
        },
        PermissionLevel.LOW_RISK,
        _execute_args
    ))