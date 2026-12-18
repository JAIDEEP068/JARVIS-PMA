"""Error Recovery Manager for Stage 7 autonomous agent.

Diagnoses failures, retries recoverable operations with bounded retries,
selects alternative tools when appropriate, and requests user assistance
when recovery is unsafe or impossible.
"""

import json
import logging
from typing import Dict, Any, Optional, List, Callable, Tuple

from agent.types import Step, StepStatus, AgentStatus

logger = logging.getLogger("jarvis.agent.recovery")


class ErrorRecoveryManager:
    """Handles step failures with bounded retries and alternative tool selection."""

    def __init__(
        self,
        provider,
        model: str,
        max_retries: int = 3,
    ):
        self.provider = provider
        self.model = model
        self.max_retries = max_retries

    async def diagnose_failure(
        self,
        step: Step,
        result: Dict[str, Any],
        available_tools: List[Dict[str, Any]],
    ) -> Dict[str, Any]:
        """Diagnose why a step failed and suggest recovery actions.

        Returns:
            {
                "recoverable": bool,
                "suggested_tool": str or None,
                "suggested_args": dict,
                "reasoning": str,
                "requires_user": bool,
            }
        """
        prompt = self._build_diagnosis_prompt(step, result, available_tools)

        messages = [
            {"role": "system", "content": self._system_prompt()},
            {"role": "user", "content": prompt},
        ]

        try:
            content, _ = await self.provider.chat_complete(messages, self.model, tools=None)
        except Exception as e:
            logger.error("Recovery diagnosis OmniRoute call failed: %s", e)
            return {
                "recoverable": False,
                "suggested_tool": None,
                "suggested_args": {},
                "reasoning": f"Diagnosis error: {e}",
                "requires_user": True,
            }

        return self._parse_diagnosis(content)

    def _system_prompt(self) -> str:
        return (
            "You are an error recovery agent. Given a failed step, the tool "
            "result, and available tools, diagnose the failure and suggest "
            "recovery actions.\n\n"
            "OUTPUT FORMAT: Return ONLY a JSON object:\n"
            "{\n"
            '  "recoverable": true|false,\n'
            '  "suggested_tool": "tool_name_or_null",\n'
            '  "suggested_args": { "arg1": "value1", ... },\n'
            '  "reasoning": "brief explanation",\n'
            '  "requires_user": true|false\n'
            "}\n\n"
            "RULES:\n"
            "1. recoverable=true only if a different approach could succeed.\n"
            "2. suggested_tool must match an available tool name, or null.\n"
            "3. requires_user=true if the failure needs human intervention (e.g., credentials, permissions, physical action).\n"
            "4. Non-recoverable failures should set recoverable=false and requires_user=true.\n"
            "5. Return valid JSON only.\n"
        )

    def _build_diagnosis_prompt(
        self,
        step: Step,
        result: Dict[str, Any],
        available_tools: List[Dict[str, Any]],
    ) -> str:
        tools_summary = []
        for s in available_tools:
            fn = s.get("function", {})
            tools_summary.append(f"- {fn.get('name', 'unknown')}: {fn.get('description', '')}")

        return (
            f"STEP DESCRIPTION: {step.description}\n"
            f"EXPECTED OUTCOME: {step.expected_outcome}\n"
            f"TOOL USED: {step.tool_name}\n"
            f"TOOL ARGUMENTS: {json.dumps(step.tool_args)}\n"
            f"FAILURE RESULT: {json.dumps(result, indent=2)[:2000]}\n"
            f"RETRY COUNT: {step.retry_count}/{step.max_retries}\n"
            f"AVAILABLE TOOLS:\n" + "\n".join(tools_summary) + "\n\n"
            "Diagnose the failure and suggest recovery. Return JSON only."
        )

    def _parse_diagnosis(self, content: str) -> Dict[str, Any]:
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
        except json.JSONDecodeError:
            start = content.find("{")
            end = content.rfind("}") + 1
            if start >= 0 and end > start:
                try:
                    data = json.loads(content[start:end])
                except json.JSONDecodeError:
                    return {
                        "recoverable": False,
                        "suggested_tool": None,
                        "suggested_args": {},
                        "reasoning": "Failed to parse diagnosis.",
                        "requires_user": True,
                    }
            else:
                return {
                    "recoverable": False,
                    "suggested_tool": None,
                    "suggested_args": {},
                    "reasoning": "Failed to parse diagnosis.",
                    "requires_user": True,
                }

        return {
            "recoverable": bool(data.get("recoverable", False)),
            "suggested_tool": data.get("suggested_tool"),
            "suggested_args": data.get("suggested_args", {}) or {},
            "reasoning": data.get("reasoning", ""),
            "requires_user": bool(data.get("requires_user", False)),
        }

    async def recover(
        self,
        step: Step,
        result: Dict[str, Any],
        available_tools: List[Dict[str, Any]],
    ) -> Tuple[bool, Optional[str], Dict[str, Any]]:
        """Attempt to recover from a failed step.

        Returns:
            (recovered, new_tool_name, new_args) - recovered=True if a
            recovery plan was found, False otherwise.
        """
        if step.retry_count >= step.max_retries:
            logger.info("Step %s exceeded max retries (%d)", step.id, step.max_retries)
            return False, None, {}

        diagnosis = await self.diagnose_failure(step, result, available_tools)

        if not diagnosis["recoverable"]:
            logger.info("Step %s not recoverable: %s", step.id, diagnosis["reasoning"])
            return False, None, {}

        if diagnosis["requires_user"]:
            logger.info("Step %s requires user assistance: %s", step.id, diagnosis["reasoning"])
            return False, None, {}

        new_tool = diagnosis["suggested_tool"]
        new_args = diagnosis["suggested_args"]

        logger.info(
            "Step %s recovery: try tool=%s args=%s (reasoning: %s)",
            step.id, new_tool, new_args, diagnosis["reasoning"],
        )

        return True, new_tool, new_args
