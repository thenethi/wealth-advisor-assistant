"""The tool interface and the registry that runs tools on behalf of agents."""

import logging
import time
from abc import ABC, abstractmethod
from collections.abc import Callable, Iterable
from dataclasses import dataclass
from typing import Any, Protocol

from pydantic import BaseModel, ValidationError

from wealth_advisor.errors import NotFoundError, ToolError, TransientToolError
from wealth_advisor.observability import get_logger, log_event

logger = get_logger("tools")


class Tool(ABC):
    """A named capability with a validated input."""

    name: str
    description: str
    input_model: type[BaseModel]

    @abstractmethod
    def run(self, params: Any) -> Any:
        """Do the work. `params` is an instance of `input_model`.

        Raise `TransientToolError` for failures worth retrying and `ToolError` otherwise.
        """


@dataclass(frozen=True)
class ToolResult:
    """Outcome of a tool call. Failures are data, so agents choose their own fallback."""

    ok: bool
    data: Any = None
    error: str | None = None
    not_found: bool = False
    attempts: int = 1


class ToolExecutor(Protocol):
    """What agents depend on, instead of concrete tools."""

    def call(self, name: str, **params: Any) -> ToolResult: ...


class ToolRegistry:
    """Looks up tools, validates input, retries transient failures and logs every call."""

    def __init__(
        self,
        tools: Iterable[Tool] = (),
        max_attempts: int = 3,
        backoff_seconds: float = 0.2,
        sleep: Callable[[float], None] = time.sleep,
    ) -> None:
        if max_attempts < 1:
            raise ValueError("max_attempts must be at least 1")
        self._tools: dict[str, Tool] = {}
        self._max_attempts = max_attempts
        self._backoff = backoff_seconds
        self._sleep = sleep
        for tool in tools:
            self.register(tool)

    def register(self, tool: Tool) -> None:
        if tool.name in self._tools:
            raise ValueError(f"Tool already registered: {tool.name}")
        self._tools[tool.name] = tool

    def scoped(self, names: Iterable[str]) -> "ScopedTools":
        """Return a view limited to `names`, failing fast if one is not registered."""
        allowed = frozenset(names)
        missing = allowed - self._tools.keys()
        if missing:
            raise ValueError(f"Unknown tools: {', '.join(sorted(missing))}")
        return ScopedTools(self, allowed)

    def call(self, name: str, **params: Any) -> ToolResult:
        tool = self._tools.get(name)
        if tool is None:
            return self._failure(name, f"Unknown tool: {name}")
        try:
            validated = tool.input_model.model_validate(params)
        except ValidationError as exc:
            return self._failure(name, f"Invalid input: {exc.error_count()} error(s)")

        for attempt in range(1, self._max_attempts + 1):
            started = time.perf_counter()
            try:
                data = tool.run(validated)
            except TransientToolError as exc:
                if attempt == self._max_attempts:
                    return self._failure(name, str(exc), attempts=attempt)
                delay = self._backoff * 2 ** (attempt - 1)
                log_event(
                    logger, "tool_retry", logging.WARNING,
                    tool=name, attempt=attempt, delay_s=delay, error=str(exc),
                )  # fmt: skip
                self._sleep(delay)
            except ToolError as exc:
                return self._failure(
                    name, str(exc), attempts=attempt, not_found=isinstance(exc, NotFoundError)
                )
            except Exception as exc:  # A buggy tool must not take the system down.
                logger.debug("tool_crash", exc_info=True)
                return self._failure(name, f"{type(exc).__name__}: {exc}", attempts=attempt)
            else:
                elapsed = round((time.perf_counter() - started) * 1000, 1)
                log_event(logger, "tool_ok", tool=name, attempts=attempt, duration_ms=elapsed)
                return ToolResult(ok=True, data=data, attempts=attempt)
        raise AssertionError("unreachable")

    @staticmethod
    def _failure(name: str, error: str, attempts: int = 1, not_found: bool = False) -> ToolResult:
        log_event(logger, "tool_failed", logging.WARNING, tool=name, attempts=attempts, error=error)
        return ToolResult(ok=False, error=error, attempts=attempts, not_found=not_found)


class ScopedTools:
    """A least-privilege view of the registry given to one agent."""

    def __init__(self, registry: ToolRegistry, allowed: frozenset[str]) -> None:
        self._registry = registry
        self._allowed = allowed

    def call(self, name: str, **params: Any) -> ToolResult:
        if name not in self._allowed:
            log_event(logger, "tool_denied", logging.ERROR, tool=name)
            return ToolResult(ok=False, error=f"Tool not permitted for this agent: {name}")
        return self._registry.call(name, **params)
