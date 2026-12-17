"""MATLAB integration for JARVIS.

Provides MATLAB detection, launch, and script execution capabilities.
"""

import os, subprocess, json, logging, tempfile
from dataclasses import dataclass
from typing import Optional, Dict, Any, List

logger = logging.getLogger("jarvis.integrations.matlab")


@dataclass
class MatlabConfig:
    """Configuration for MATLAB integration."""
    executable: str = ""
    default_timeout: int = 60
    working_dir: str = ""


class MatlabService:
    """MATLAB integration service."""

    def __init__(self, config: Optional[MatlabConfig] = None):
        self.config = config or MatlabConfig()
        if not self.config.executable:
            self.config.executable = self._detect_matlab()
        if not self.config.working_dir:
            self.config.working_dir = tempfile.gettempdir()

    def _detect_matlab(self) -> str:
        """Detect MATLAB installation."""
        # Check common locations
        common_paths = [
            r"C:\Program Files\MATLAB",
            r"C:\Program Files (x86)\MATLAB",
        ]
        for base in common_paths:
            if os.path.exists(base):
                for item in os.listdir(base):
                    if item.startswith("R"):
                        exe = os.path.join(base, item, "bin", "matlab.exe")
                        if os.path.exists(exe):
                            logger.info(f"Detected MATLAB: {exe}")
                            return exe
        return ""

    def is_available(self) -> bool:
        """Check if MATLAB is available."""
        return bool(self.config.executable and os.path.exists(self.config.executable))

    def get_version(self) -> Optional[str]:
        """Get MATLAB version."""
        if not self.is_available():
            return None
        try:
            r = subprocess.run(
                [self.config.executable, "-batch", "version"],
                capture_output=True, text=True, timeout=30,
                encoding='utf-8', errors='replace'
            )
            if r.returncode == 0:
                return r.stdout.strip()
        except Exception as e:
            logger.warning(f"Failed to get MATLAB version: {e}")
        return None

    def execute_script(self, script: str, timeout: Optional[int] = None) -> Dict[str, Any]:
        """Execute a MATLAB script string."""
        if not self.is_available():
            return {"success": False, "error": "MATLAB not available"}

        # Write script to temp file
        with tempfile.NamedTemporaryFile(mode='w', suffix='.m', delete=False, encoding='utf-8') as f:
            f.write(script)
            script_path = f.name

        try:
            result = self._run_batch(f"run('{script_path}')", timeout=timeout)
            return result
        finally:
            try:
                os.unlink(script_path)
            except Exception:
                pass

    def execute_file(self, file_path: str, timeout: Optional[int] = None) -> Dict[str, Any]:
        """Execute a MATLAB .m file."""
        if not self.is_available():
            return {"success": False, "error": "MATLAB not available"}
        if not os.path.exists(file_path):
            return {"success": False, "error": f"File not found: {file_path}"}

        return self._run_batch(f"run('{file_path}')", timeout=timeout)

    def execute_code(self, code: str, timeout: Optional[int] = None) -> Dict[str, Any]:
        """Execute a MATLAB code snippet directly."""
        if not self.is_available():
            return {"success": False, "error": "MATLAB not available"}

        # Write code to temp file for reliable execution
        with tempfile.NamedTemporaryFile(mode='w', suffix='.m', delete=False, encoding='utf-8') as f:
            f.write(code)
            script_path = f.name

        try:
            result = self._run_batch(f"run('{script_path}')", timeout=timeout)
            return result
        finally:
            try:
                os.unlink(script_path)
            except Exception:
                pass

    def _run_batch(self, command: str, timeout: Optional[int] = None) -> Dict[str, Any]:
        """Run a MATLAB command in batch mode."""
        t = timeout or self.config.default_timeout
        try:
            r = subprocess.run(
                [self.config.executable, "-batch", command],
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
            return {"success": False, "error": f"MATLAB execution timed out after {t}s"}
        except Exception as e:
            logger.error(f"MATLAB execution error: {e}")
            return {"success": False, "error": str(e)}


def register_matlab_tools(registry, permission_manager):
    """Register MATLAB tools with the tool registry."""
    from pc_control.tool_registry import Tool, PermissionLevel

    service = MatlabService()

    async def _detect(args):
        return {
            "available": service.is_available(),
            "executable": service.config.executable,
            "version": service.get_version(),
        }

    async def _execute(args):
        if not service.is_available():
            return {"success": False, "error": "MATLAB not available"}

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
        "matlab_detect",
        "Detect MATLAB installation and version",
        {"type": "object", "properties": {}},
        PermissionLevel.READ_ONLY,
        _detect_args
    ))

    registry.register(Tool(
        "matlab_execute",
        "Execute MATLAB code or script file",
        {
            "type": "object",
            "properties": {
                "code": {"type": "string", "description": "MATLAB code to execute directly"},
                "file": {"type": "string", "description": "Path to .m file to execute"},
                "timeout": {"type": "integer", "description": "Execution timeout in seconds"}
            }
        },
        PermissionLevel.LOW_RISK,  # Execution requires validation
        _execute_args
    ))