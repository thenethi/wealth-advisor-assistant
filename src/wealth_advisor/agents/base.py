"""The agent interface."""

from abc import ABC, abstractmethod
from typing import ClassVar

from wealth_advisor.memory.session import SessionContext
from wealth_advisor.tools.base import ToolExecutor


class Agent(ABC):
    """Reads from and writes to the session, reaching the outside world only via tools."""

    name: ClassVar[str]
    required_tools: ClassVar[tuple[str, ...]]
    """The only tools this agent is allowed to call."""

    def __init__(self, tools: ToolExecutor) -> None:
        self._tools = tools

    @abstractmethod
    def run(self, session: SessionContext) -> None:
        """Do the job, or raise `AgentError` if it cannot be done even with fallbacks."""
