"""Exceptions shared across the system."""


class WealthAdvisorError(Exception):
    """Base class for all expected errors."""


class ToolError(WealthAdvisorError):
    """A tool failed in a way that retrying will not fix."""


class TransientToolError(ToolError):
    """A tool failed in a way that may succeed if retried (timeouts, 5xx, ...)."""


class NotFoundError(ToolError):
    """The requested record does not exist."""


class AgentError(WealthAdvisorError):
    """An agent could not complete its task."""


class MemoryStoreError(WealthAdvisorError):
    """Long-term memory could not be read or written."""
