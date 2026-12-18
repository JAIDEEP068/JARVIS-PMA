"""Tool Selector for Stage 7 autonomous agent.

Selects tools dynamically from the existing ToolRegistry using OmniRoute.
Never invents unavailable tools. OmniRoute drives tool selection based on
the tool schemas provided by ToolRegistry.list_schemas().
"""

import json
import logging
import uuid
from typing import List, Dict, Any, Optional, Tuple

from agent.types import Step, StepStatus, AgentStatus

logger = logging.getLogger("jarvis.agent.tool_selector")


class ToolSelector:
    """Maps task steps to available registry tools using OmniRoute.

    The selector asks OmniRoute to pick the best tool and arguments for
    each step, based on the schemas from ToolRegistry. It never invents
    tools and never uses hardcoded keyword-to-tool mappings.
    """

    def __init__(self, provider, model: str):
        self.provider = provider
        self.model = model

    async def select_tool(
        self,
        step: Step,
        available_tools: List[Dict[str, Any]],
        context: Optional[Dict[str, Any]] = None,
    ) -> Tuple[Optional[str], Dict[str, Any], str]:
        """Select a tool and arguments for a step.

        Args:
            step: The step to execute (has description + expected_outcome).
            available_tools: Tool schemas from ToolRegistry.list_schemas().
            context: Optional context from previous step results (outputs
                     of completed steps, workspace paths, etc.).

        Returns:
            (tool_name, tool_args, reasoning) - tool_name is None if no
            suitable tool exists or the step should be skipped.
        """
        if not available_tools:
            return None, {}, "No tools available."

        prompt = self._build_selection_prompt(step, available_tools, context or {})

        messages = [
            {"role": "system", "content": self._system_prompt()},
            {"role": "user", "content": prompt},
        ]

        try:
            content, _ = await self.provider.chat_complete(messages, self.model, tools=None)
        except Exception as e:
            logger.error("Tool selector OmniRoute call failed: %s", e)
            return None, {}, f"Selector error: {e}"

        return self._parse_selection(content, available_tools)

    def _system_prompt(self) -> str:
        return (
            "You are a tool selection agent. Given a step description, expected "
            "outcome, and a list of available tools with their schemas, select "
            "the single best tool and arguments to execute that step.\n\n"
            "OUTPUT FORMAT: Return ONLY a JSON object:\n"
            "{\n"
            '  "tool_name": "exact_tool_name_or_null",\n'
            '  "arguments": { "arg1": "value1", ... },\n'
            '  "reasoning": "brief explanation of why this tool was chosen"\n'
            "}\n\n"
            "RULES:\n"
            "1. tool_name must exactly match one of the available tool names, or null if no tool fits.\n"
            "2. Arguments must match the tool's parameter schema exactly.\n"
            "3. Do NOT invent tools that are not in the available list.\n"
            "4. If the step is purely informational (e.g. 'explain the result'), return null.\n"
            "5. Use context values from previous steps when appropriate (e.g. file paths created earlier).\n"
            "6. Return valid JSON only - no markdown, no explanation text.\n"
        )

    def _build_selection_prompt(
        self,
        step: Step,
        available_tools: List[Dict[str, Any]],
        context: Dict[str, Any],
    ) -> str:
        tools_summary = []
        for s in available_tools:
            fn = s.get("function", {})
            name = fn.get("name", "unknown")
            desc = fn.get("description", "")
            params = fn.get("parameters", {})
            props = params.get("properties", {}) if isinstance(params, dict) else {}
            required = params.get("required", []) if isinstance(params, dict) else []
            tools_summary.append(
                f"- {name}: {desc}\n  Parameters: {json.dumps(props)}\n  Required: {json.dumps(required)}"
            )

        tools_text = "\n".join(tools_summary) if tools_summary else "(no tools available)"

        context_text = ""
        if context:
            context_text = f"\nCONTEXT FROM PREVIOUS STEPS:\n{json.dumps(context, indent=2)}\n"

        return (
            f"STEP DESCRIPTION: {step.description}\n"
            f"EXPECTED OUTCOME: {step.expected_outcome}"
            f"{context_text}\n"
            f"AVAILABLE TOOLS:\n{tools_text}\n\n"
            "Select the best tool and arguments for this step. Return JSON only."
        )

    def _parse_selection(
        self,
        content: str,
        available_tools: List[Dict[str, Any]],
    ) -> Tuple[Optional[str], Dict[str, Any], str]:
        """Parse OmniRoute's tool selection output and validate against available tools."""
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
                    return None, {}, "Failed to parse tool selection."
            else:
                return None, {}, "Failed to parse tool selection."

        tool_name = data.get("tool_name")
        arguments = data.get("arguments", {}) or {}
        reasoning = data.get("reasoning", "")

        # Validate tool_name against available tools
        available_names = {
            s.get("function", {}).get("name") for s in available_tools
        }
        if tool_name is not None and tool_name not in available_names:
            logger.warning(
                "Selected tool '%s' not in available tools: %s",
                tool_name,
                available_names,
            )
            return None, {}, f"Tool '{tool_name}' not available. {reasoning}"

        return tool_name, arguments, reasoning

    @staticmethod
    def validate_args(
        tool_name: str,
        arguments: Dict[str, Any],
        available_tools: List[Dict[str, Any]],
    ) -> Tuple[bool, str]:
        """Validate that arguments match the tool's schema.

        Returns (is_valid, error_message).
        """
        for s in available_tools:
            fn = s.get("function", {})
            if fn.get("name") != tool_name:
                continue
            params = fn.get("parameters", {})
            if not isinstance(params, dict):
                return True, ""
            required = params.get("required", [])
            props = params.get("properties", {})

            # Check required fields
            for req in required:
                if req not in arguments:
                    return False, f"Missing required parameter: {req}"

            # Check that provided args are known properties (warning only)
            for key in arguments:
                if key not in props:
                    logger.warning("Unknown parameter '%s' for tool '%s'", key, tool_name)

            return True, ""

        return False, f"Tool '{tool_name}' not found in available tools."
