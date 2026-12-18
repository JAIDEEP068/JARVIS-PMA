"""Core data structures for the Stage 7 autonomous agent.

Defines Task, Step, ExecutionState, and status enums used by the agent
orchestration layer. These structures are persisted separately from
conversation history to avoid corrupting existing chat data.
"""

import time
import json
import os
from dataclasses import dataclass, field, asdict
from enum import Enum
from typing import Optional, Dict, Any, List


class AgentStatus(Enum):
    """Overall agent execution state."""
    IDLE = "idle"
    PLANNING = "planning"
    EXECUTING = "executing"
    WAITING_APPROVAL = "waiting_approval"
    COMPLETED = "completed"
    FAILED = "failed"
    PAUSED = "paused"
    CANCELLED = "cancelled"


class StepStatus(Enum):
    """Individual step execution state."""
    PENDING = "pending"
    IN_PROGRESS = "in_progress"
    COMPLETED = "completed"
    FAILED = "failed"
    SKIPPED = "skipped"


@dataclass
class Step:
    """A single executable step in a task plan."""
    id: str
    description: str
    tool_name: Optional[str] = None
    tool_args: Dict[str, Any] = field(default_factory=dict)
    expected_outcome: str = ""
    status: StepStatus = StepStatus.PENDING
    result: Optional[Dict[str, Any]] = None
    error: Optional[str] = None
    retry_count: int = 0
    max_retries: int = 3
    verified: bool = False
    verification_notes: str = ""

    def to_dict(self) -> Dict[str, Any]:
        d = asdict(self)
        d["status"] = self.status.value
        return d

    @classmethod
    def from_dict(cls, d: Dict[str, Any]) -> "Step":
        d = dict(d)
        d["status"] = StepStatus(d.get("status", "pending"))
        return cls(**d)


@dataclass
class Task:
    """A multi-step task created from a user objective."""
    id: str
    objective: str
    steps: List[Step] = field(default_factory=list)
    current_step_index: int = 0
    status: AgentStatus = AgentStatus.IDLE
    created_at: float = field(default_factory=time.time)
    updated_at: float = field(default_factory=time.time)
    final_result: Optional[str] = None
    cancel_requested: bool = False

    def to_dict(self) -> Dict[str, Any]:
        return {
            "id": self.id,
            "objective": self.objective,
            "steps": [s.to_dict() for s in self.steps],
            "current_step_index": self.current_step_index,
            "status": self.status.value,
            "created_at": self.created_at,
            "updated_at": self.updated_at,
            "final_result": self.final_result,
            "cancel_requested": self.cancel_requested,
        }

    @classmethod
    def from_dict(cls, d: Dict[str, Any]) -> "Task":
        return cls(
            id=d["id"],
            objective=d["objective"],
            steps=[Step.from_dict(s) for s in d.get("steps", [])],
            current_step_index=d.get("current_step_index", 0),
            status=AgentStatus(d.get("status", "idle")),
            created_at=d.get("created_at", time.time()),
            updated_at=d.get("updated_at", time.time()),
            final_result=d.get("final_result"),
            cancel_requested=d.get("cancel_requested", False),
        )

    def current_step(self) -> Optional[Step]:
        if 0 <= self.current_step_index < len(self.steps):
            return self.steps[self.current_step_index]
        return None

    def completed_steps(self) -> List[Step]:
        return [s for s in self.steps if s.status == StepStatus.COMPLETED]

    def pending_steps(self) -> List[Step]:
        return [s for s in self.steps if s.status == StepStatus.PENDING]

    def failed_steps(self) -> List[Step]:
        return [s for s in self.steps if s.status == StepStatus.FAILED]

    @property
    def progress(self) -> float:
        if not self.steps:
            return 0.0
        completed = len(self.completed_steps())
        return completed / len(self.steps)


@dataclass
class ExecutionState:
    """Persistable snapshot of agent execution state."""
    task: Optional[Task] = None
    agent_status: AgentStatus = AgentStatus.IDLE
    last_update: float = field(default_factory=time.time)

    def to_dict(self) -> Dict[str, Any]:
        return {
            "task": self.task.to_dict() if self.task else None,
            "agent_status": self.agent_status.value,
            "last_update": self.last_update,
        }

    @classmethod
    def from_dict(cls, d: Dict[str, Any]) -> "ExecutionState":
        task = Task.from_dict(d["task"]) if d.get("task") else None
        return cls(
            task=task,
            agent_status=AgentStatus(d.get("agent_status", "idle")),
            last_update=d.get("last_update", time.time()),
        )


class AgentPersistence:
    """File-based persistence for agent execution state.

    Stores state in a separate directory from conversation history to
    avoid any risk of corrupting existing chat data.
    """

    def __init__(self, base_dir: str = "data/agent_state"):
        self.base_dir = base_dir
        os.makedirs(self.base_dir, exist_ok=True)

    def _path(self, task_id: str) -> str:
        return os.path.join(self.base_dir, f"{task_id}.json")

    def save(self, state: ExecutionState) -> None:
        if not state.task:
            return
        path = self._path(state.task.id)
        tmp = path + ".tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(state.to_dict(), f, indent=2)
        os.replace(tmp, path)

    def load(self, task_id: str) -> Optional[ExecutionState]:
        path = self._path(task_id)
        if not os.path.exists(path):
            return None
        try:
            with open(path, "r", encoding="utf-8") as f:
                return ExecutionState.from_dict(json.load(f))
        except Exception:
            return None

    def list(self) -> List[str]:
        if not os.path.isdir(self.base_dir):
            return []
        return [f[:-5] for f in os.listdir(self.base_dir) if f.endswith(".json")]

    def delete(self, task_id: str) -> bool:
        path = self._path(task_id)
        if os.path.exists(path):
            os.remove(path)
            return True
        return False
