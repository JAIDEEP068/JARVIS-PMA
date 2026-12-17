"""Claude Code integration for JARVIS.

Provides Claude Code detection and task execution capabilities.
"""

import os, subprocess, tempfile, logging
from dataclasses import dataclass
from typing import Optional, Dict, Any

logger = logging.getLogger("jarvis.integrations.claude_code")


@dataclass
class ClaudeCodeConfig:
    """Configuration for Claude Code integration."""
    executable: str = ""
    default_timeout: int = 120


class ClaudeCodeService:
    """Claude Code integration service."""

    def __init__(self, config: Optional[ClaudeCodeConfig] = None):
        self.config = config or ClaudeCodeConfig()
        if not self.config.executable:
            self.config.executable = self._detect_claude_code()

    def _detect_claude_code(self) -> str:
        """Detect Claude Code installation."""
        # Check PATH
        try:
            r = subprocess.run(['claude', '--version'], capture_output=True, text=True, timeout=5)
            if r.returncode == 0:
                logger.info("Detected Claude Code in PATH")
                return 'claude'
        except Exception:
            pass

        # Check common locations
        common_paths = [
            os.path.expandvars(r"%LOCALAPPDATA%\Programs\Claude Code\claude.exe"),
            os.path.expandvars(r"%APPDATA%\Claude Code\claude.exe"),
            r"C:\Program Files\Claude Code\claude.exe",
        ]
        for p in common_paths:
            if os.path.exists(p):
                logger.info(f"Detected Claude Code: {p}")
                return p

        return ""

    def is_available(self) -> bool:
        """Check if Claude Code is available."""
        if not self.config.executable:
            return False
        try:
            r = subprocess.run([self.config.executable, '--version'], capture_output=True, text=True, timeout=5)
            return r.returncode == 0
        except Exception:
            return False

    def get_version(self) -> Optional[str]:
        """Get Claude Code version."""
        if not self.is_available():
            return None
        try:
            r = subprocess.run([self.config.executable, '--version'], capture_output=True, text=True, timeout=5)
            if r.returncode == 0:
                return r.stdout.strip()
        except Exception:
            pass
        return None

    def execute_task(self, prompt: str, working_dir: Optional[str] = None, timeout: Optional[int] = None) -> Dict[str, Any]:
        """Execute a task through Claude Code."""
        if not self.is_available():
            return {"success": False, "error": "Claude Code not available"}

        # Write prompt to temp file for complex prompts
        with tempfile.NamedTemporaryFile(mode='w', suffix='.txt', delete=False, encoding='utf-8') as f:
            f.write(prompt)
            prompt_path = f.name

        try:
            args = [self.config.executable, '--prompt-file', prompt_path]
            if working_dir:
                args.extend(['--working-dir', working_dir])

            t = timeout or 120
            r = subprocess.run(
                args,
                capture_output=True, text=True, timeout=t,
                encoding='utf-8', errors='replace'
            )
            return {
                "success": r.returncode == 0,
                "returncode": r.returncode,
                "stdout": r.stdout.strip(),
                "stderr": r.stderr.strip(),
            }
        except subprocess.TimeoutExpired:
            return {"success": False, "error": f"Claude Code execution timed out after {t}s"}
        except Exception as e:
            logger.error(f"Claude Code execution error: {e}")
            return {"success": False, "error": str(e)}
        finally:
            try:
                os.unlink(prompt_path)
            except Exception:
                pass


def register_claude_code_tools(registry, permission_manager):
    """Register Claude Code tools with the tool registry."""
    from pc_control.tool_registry import Tool, PermissionLevel

    service = ClaudeCodeService()

    async def _detect(args):
        return {
            "available": service.is_available(),
            "executable": service.config.executable,
            "version": service.get_version(),
        }

    async def _execute(args):
        if not service.is_available():
            return {"success": False, "error": "Claude Code not available"}

        prompt = args.get("prompt", "")
        working_dir = args.get("working_dir", "")
        timeout = args.get("timeout", 120)

        if not prompt:
            return {"success": False, "error": "Prompt required"}

        return service.execute_task(prompt, working_dir or None, args.get("timeout", 120))

    async def _detect_args(args):
        return await _detect(args)

    async def _execute_args(args):
        return await _execute(args)

    from pc_control.tool_registry import Tool, PermissionLevel

    registry.register(Tool(
        "claude_code_detect",
        "Detect Claude Code installation and version",
        {"type": "object", "properties": {}},
        PermissionLevel.READ_ONLY,
        _detect_args
    ))

    registry.register(Tool(
        "claude_code_execute",
        "Execute a task through Claude Code",
        {
            "type": "object",
            "properties": {
                "prompt": {"type": "string", "description": "Task prompt for Claude Code"},
                "working_dir": {"type": "string", "description": "Working directory for the task"},
                "timeout": {"type": "integer", "description": "Execution timeout in seconds"}
            },
            "required": ["prompt"]
        },
        PermissionLevel.SENSITIVE,  # AI coding agent - requires approval
        _execute_args
    ))