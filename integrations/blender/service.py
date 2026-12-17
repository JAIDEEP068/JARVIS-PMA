"""Blender integration for JARVIS.

Provides Blender detection, launch, and Python script execution capabilities.
"""

import os, subprocess, tempfile, logging
from dataclasses import dataclass
from typing import Optional, Dict, Any

logger = logging.getLogger("jarvis.integrations.blender")


@dataclass
class BlenderConfig:
    """Configuration for Blender integration."""
    executable: str = ""
    default_timeout: int = 120
    working_dir: str = ""


class BlenderService:
    """Blender integration service."""

    def __init__(self, config: Optional[BlenderConfig] = None):
        self.config = config or BlenderConfig()
        if not self.config.executable:
            self.config.executable = self._detect_blender()
        if not self.config.working_dir:
            self.config.working_dir = tempfile.gettempdir()

    def _detect_blender(self) -> str:
        """Detect Blender installation."""
        common_paths = [
            r"C:\Program Files\Blender Foundation",
            r"C:\Program Files (x86)\Blender Foundation",
        ]
        for base in common_paths:
            if os.path.exists(base):
                for item in sorted(os.listdir(base), reverse=True):  # Newer versions first
                    if item.startswith("Blender"):
                        exe = os.path.join(base, item, "blender.exe")
                        if os.path.exists(exe):
                            logger.info(f"Detected Blender: {exe}")
                            return exe
        return ""

    def is_available(self) -> bool:
        """Check if Blender is available."""
        return bool(self.config.executable and os.path.exists(self.config.executable))

    def get_version(self) -> Optional[str]:
        """Get Blender version."""
        if not self.is_available():
            return None
        try:
            r = subprocess.run(
                [self.config.executable, '-b', '--version'],
                capture_output=True, text=True, timeout=30,
                encoding='utf-8', errors='replace'
            )
            if r.returncode == 0:
                # First line contains version
                return r.stdout.strip().split('\n')[0]
        except Exception as e:
            logger.warning(f"Failed to get Blender version: {e}")
        return None

    def execute_script(self, script: str, timeout: Optional[int] = None) -> Dict[str, Any]:
        """Execute a Blender Python script string."""
        if not self.is_available():
            return {"success": False, "error": "Blender not available"}

        # Write script to temp file
        with tempfile.NamedTemporaryFile(mode='w', suffix='.py', delete=False, encoding='utf-8') as f:
            f.write(script)
            script_path = f.name

        try:
            result = self._run_background(script_path, timeout=timeout)
            return result
        finally:
            try:
                os.unlink(script_path)
            except Exception:
                pass

    def execute_file(self, file_path: str, timeout: Optional[int] = None) -> Dict[str, Any]:
        """Execute a Blender Python script file."""
        if not self.is_available():
            return {"success": False, "error": "Blender not available"}
        if not os.path.exists(file_path):
            return {"success": False, "error": f"File not found: {file_path}"}

        return self._run_background(file_path, timeout=timeout)

    def execute_code(self, code: str, timeout: Optional[int] = None) -> Dict[str, Any]:
        """Execute a Blender Python code snippet directly."""
        return self.execute_script(code, timeout)

    def _run_background(self, script_path: str, timeout: Optional[int] = None) -> Dict[str, Any]:
        """Run a Blender script in background mode."""
        t = timeout or self.config.default_timeout
        try:
            r = subprocess.run(
                [self.config.executable, '-b', '-P', script_path],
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
            return {"success": False, "error": f"Blender execution timed out after {t}s"}
        except Exception as e:
            logger.error(f"Blender execution error: {e}")
            return {"success": False, "error": str(e)}


def register_blender_tools(registry, permission_manager):
    """Register Blender tools with the tool registry."""
    from pc_control.tool_registry import Tool, PermissionLevel

    service = BlenderService()

    async def _detect(args):
        return {
            "available": service.is_available(),
            "executable": service.config.executable,
            "version": service.get_version(),
        }

    async def _execute(args):
        if not service.is_available():
            return {"success": False, "error": "Blender not available"}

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
        "blender_detect",
        "Detect Blender installation and version",
        {"type": "object", "properties": {}},
        PermissionLevel.READ_ONLY,
        _detect_args
    ))

    registry.register(Tool(
        "blender_execute",
        "Execute Blender Python script or code",
        {
            "type": "object",
            "properties": {
                "code": {"type": "string", "description": "Blender Python code to execute"},
                "file": {"type": "string", "description": "Path to .py script file"},
                "timeout": {"type": "integer", "description": "Execution timeout in seconds"}
            }
        },
        PermissionLevel.LOW_RISK,  # Execution requires validation
        _execute_args
    ))