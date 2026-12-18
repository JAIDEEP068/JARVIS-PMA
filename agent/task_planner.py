"""Task Planner for Stage 7 autonomous agent.

Uses OmniRoute to decompose user objectives into structured task plans.
Does NOT use hardcoded keyword-to-tool mappings. Tool assignment is
delegated to ToolSelector. The planner only defines logical steps with
descriptions and expected outcomes.
"""

import json
import logging
import uuid
from typing import List, Dict, Any, Optional

from agent.types import Task, Step, StepStatus, AgentStatus

logger = logging.getLogger("jarvis.agent.planner")


class TaskPlanner:
    """Decomposes user objectives into structured multi-step plans using OmniRoute."""

    def __init__(self, provider, model: str):
        self.provider = provider
        self.model = model

    async def plan(self, objective: str, tool_schemas: List[Dict[str, Any]]) -> Task:
        """Create a Task plan from a user objective.

        Args:
            objective: The user's natural language goal.
            tool_schemas: Available tool schemas from ToolRegistry.list_schemas(),
                          provided to OmniRoute so it knows what capabilities exist.

        Returns:
            A Task with steps defined (descriptions + expected outcomes,
            but tool_name/tool_args left for ToolSelector).
        """
        task_id = f"task_{uuid.uuid4().hex[:12]}"

        # Build the planning prompt. We give OmniRoute the tool schemas so it
        # knows what capabilities exist, but we do NOT tell it which tool to
        # use for each step - that is ToolSelector's job.
        prompt = self._build_planning_prompt(objective, tool_schemas)

        messages = [
            {"role": "system", "content": self._system_prompt()},
            {"role": "user", "content": prompt},
        ]

        try:
            content, _ = await self.provider.chat_complete(messages, self.model, tools=None)
        except Exception as e:
            logger.error("Planner OmniRoute call failed: %s", e)
            # Fallback: single-step task that just reports the objective
            return Task(
                id=task_id,
                objective=objective,
                steps=[
                    Step(
                        id=f"{task_id}_step_0",
                        description=objective,
                        expected_outcome="Complete the user's objective.",
                        status=StepStatus.PENDING,
                    )
                ],
                status=AgentStatus.PLANNING,
            )

        plan_data = self._parse_plan(content)
        steps = []
        for i, step_info in enumerate(plan_data.get("steps", [])):
            steps.append(
                Step(
                    id=f"{task_id}_step_{i}",
                    description=step_info.get("description", ""),
                    expected_outcome=step_info.get("expected_outcome", ""),
                    status=StepStatus.PENDING,
                )
            )

        if not steps:
            steps.append(
                Step(
                    id=f"{task_id}_step_0",
                    description=objective,
                    expected_outcome="Complete the user's objective.",
                    status=StepStatus.PENDING,
                )
            )

        return Task(
            id=task_id,
            objective=objective,
            steps=steps,
            status=AgentStatus.PLANNING,
        )

    def _system_prompt(self) -> str:
        return (
            "You are a task planning agent. Your job is to decompose a user "
            "objective into a ordered list of discrete, executable steps. "
            "You will be given the objective and a list of available tool "
            "schemas (name, description, parameters).\n\n"
            "OUTPUT FORMAT: Return ONLY a JSON object with this exact structure:\n"
            "{\n"
            '  "steps": [\n'
            "    {\n"
            '      "description": "human-readable description of what this step does",\n'
            '      "expected_outcome": "observable evidence that this step succeeded"\n'
            "    }\n"
            "  ]\n"
            "}\n\n"
            "RULES:\n"
            "1. Break complex objectives into the smallest useful discrete steps.\n"
            "2. Each step must have a clear, observable expected_outcome.\n"
            "3. Do NOT assign specific tools to steps - that is done separately.\n"
            "4. Do NOT include tool names or arguments in step descriptions.\n"
            "5. Order steps logically (dependencies first).\n"
            "6. Keep steps focused and actionable.\n"
            "7. Return valid JSON only - no markdown, no explanation text.\n"
        )

    def _build_planning_prompt(self, objective: str, tool_schemas: List[Dict[str, Any]]) -> str:
        schemas_summary = []
        for s in tool_schemas:
            fn = s.get("function", {})
            name = fn.get("name", "unknown")
            desc = fn.get("description", "")
            params = fn.get("parameters", {})
            schemas_summary.append(f"- {name}: {desc}")

        schemas_text = "\n".join(schemas_summary) if schemas_summary else "(no tools available)"

        return (
            f"OBJECTIVE: {objective}\n\n"
            f"AVAILABLE TOOLS:\n{schemas_text}\n\n"
            "Create a step-by-step plan to achieve the objective using the "
            "available tools where applicable. Return the plan as JSON only."
        )

    def _parse_plan(self, content: str) -> Dict[str, Any]:
        """Parse OmniRoute's JSON plan output, with fallback handling."""
        content = content.strip()

        # Try to extract JSON from markdown code blocks if present
        if "```json" in content:
            start = content.index("```json") + 7
            end = content.index("```", start)
            content = content[start:end].strip()
        elif "```" in content:
            start = content.index("```") + 3
            end = content.index("```", start)
            content = content[start:end].strip()

        try:
            return json.loads(content)
        except json.JSONDecodeError:
            logger.warning("Failed to parse planner JSON, attempting repair")
            # Try to find a JSON object in the text
            start = content.find("{")
            end = content.rfind("}") + 1
            if start >= 0 and end > start:
                try:
                    return json.loads(content[start:end])
                except json.JSONDecodeError:
                    pass
            # Last resort: return empty structure
            return {"steps": []}


def plan_sync(provider, model: str, objective: str, tool_schemas: List[Dict[str, Any]]) -> Task:
    """Synchronous wrapper for TaskPlanner.plan()."""
    import asyncio
    planner = TaskPlanner(provider, model)
    return asyncio.run(planner.plan(objective, tool_schemas))
