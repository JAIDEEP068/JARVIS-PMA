"""Observation and Verification Engine for Stage 7 autonomous agent.

Compares observed tool results against expected outcomes using OmniRoute.
Verification is based on observable evidence (file existence, script output,
window state, etc.), never on the mere fact that a tool returned success.
"""

import json
import logging
from typing import Dict, Any, Optional, List

from agent.types import Step, StepStatus

logger = logging.getLogger("jarvis.agent.observation")


class ObservationEngine:
    """Verifies step execution results against expected outcomes."""

    def __init__(self, provider, model: str):
        self.provider = provider
        self.model = model

    async def verify_step(
        self,
        step: Step,
        result: Dict[str, Any],
        observable_evidence: Optional[Dict[str, Any]] = None,
    ) -> bool:
        """Verify that a step's result matches its expected outcome.

        Args:
            step: The step that was executed (has expected_outcome).
            result: The raw result dict from the tool execution.
            observable_evidence: Additional evidence gathered after execution
                (e.g., file contents, window titles, process list). This is
                critical - verification must not rely solely on the tool's
                'success' flag.

        Returns:
            True if the step is verified as complete, False otherwise.
        """
        # If the tool itself reported failure, we can't verify success
        if not result.get("success", False):
            logger.info("Step %s failed at tool level: %s", step.id, result.get("error"))
            step.verified = False
            step.verification_notes = f"Tool failure: {result.get('error', 'unknown')}"
            return False

        # Build the verification prompt for OmniRoute
        prompt = self._build_verification_prompt(step, result, observable_evidence or {})

        messages = [
            {"role": "system", "content": self._system_prompt()},
            {"role": "user", "content": prompt},
        ]

        try:
            content, _ = await self.provider.chat_complete(messages, self.model, tools=None)
        except Exception as e:
            logger.error("Observation engine OmniRoute call failed: %s", e)
            # On error, err on the side of caution - not verified
            step.verified = False
            step.verification_notes = f"Verification error: {e}"
            return False

        verified = self._parse_verification(content)
        step.verified = verified
        step.verification_notes = content.strip()[:200] if content else ""
        return verified

    def _system_prompt(self) -> str:
        return (
            "You are a verification agent. Given a step's expected outcome, "
            "the tool execution result, and any observable evidence, determine "
            "whether the step was successfully completed.\n\n"
            "CRITICAL: Do NOT assume success just because the tool returned "
            "'success': true. Look at the actual observable evidence.\n\n"
            "OUTPUT FORMAT: Return ONLY a JSON object:\n"
            "{\n"
            '  "verified": true|false,\n'
            '  "reasoning": "brief explanation"\n'
            "}\n\n"
            "RULES:\n"
            "1. verified=true only if observable evidence confirms the expected outcome.\n"
            "2. verified=false if evidence is missing, ambiguous, or contradicts the outcome.\n"
            "3. For file operations: check that file contents match what was expected.\n"
            "4. For script execution: check that output contains expected results.\n"
            "5. For UI operations: check that window/control state changed as expected.\n"
            "6. Return valid JSON only - no markdown.\n"
        )

    def _build_verification_prompt(
        self,
        step: Step,
        result: Dict[str, Any],
        observable_evidence: Dict[str, Any],
    ) -> str:
        return (
            f"STEP DESCRIPTION: {step.description}\n"
            f"EXPECTED OUTCOME: {step.expected_outcome}\n"
            f"TOOL RESULT: {json.dumps(result, indent=2)[:2000]}\n"
            f"OBSERVABLE EVIDENCE: {json.dumps(observable_evidence, indent=2)[:2000]}\n\n"
            "Based on the observable evidence, has the expected outcome been "
            "achieved? Return JSON only."
        )

    def _parse_verification(self, content: str) -> bool:
        content = content.strip()

        if "```json" in content:
            start = content.index("```json") + 7
            end = content.index("```", start)
            content = content[start:end].strip()
        elif "```" in content:
            start = content.index("```") + 3
            end = content.index("```", start)
            content = content[start:end].strip()

        try:
            data = json.loads(content)
            return bool(data.get("verified", False))
        except json.JSONDecodeError:
            start = content.find("{")
            end = content.rfind("}") + 1
            if start >= 0 and end > start:
                try:
                    data = json.loads(content[start:end])
                    return bool(data.get("verified", False))
                except json.JSONDecodeError:
                    pass
            return False

    @staticmethod
    def gather_file_evidence(file_path: str) -> Dict[str, Any]:
        """Gather observable evidence about a file (existence, size, first bytes)."""
        import os
        evidence = {"path": file_path, "exists": False}
        if os.path.exists(file_path):
            evidence["exists"] = True
            evidence["size"] = os.path.getsize(file_path)
            try:
                with open(file_path, "r", encoding="utf-8", errors="replace") as f:
                    evidence["first_200_chars"] = f.read(200)
            except Exception as e:
                evidence["read_error"] = str(e)
        return evidence

    @staticmethod
    def gather_command_evidence(result: Dict[str, Any]) -> Dict[str, Any]:
        """Gather observable evidence from a command execution result."""
        return {
            "returncode": result.get("returncode"),
            "stdout": result.get("stdout", "")[:500],
            "stderr": result.get("stderr", "")[:500],
            "success": result.get("success", False),
        }

    @staticmethod
    def gather_window_evidence(window_info: Dict[str, Any]) -> Dict[str, Any]:
        """Gather observable evidence from a window inspection."""
        return {
            "title": window_info.get("title", ""),
            "class_name": window_info.get("class_name", ""),
            "is_visible": window_info.get("is_visible", False),
            "process_id": window_info.get("process_id"),
            "control_count": len(window_info.get("controls", [])),
        }
