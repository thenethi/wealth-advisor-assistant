import pytest
from pydantic import BaseModel

from wealth_advisor.errors import NotFoundError, ToolError, TransientToolError
from wealth_advisor.tools.base import Tool, ToolRegistry


class Params(BaseModel):
    value: int


class ScriptedTool(Tool):
    """Raises or returns each scripted outcome in turn."""

    name = "scripted"
    description = "test"
    input_model = Params

    def __init__(self, *outcomes):
        self.outcomes = list(outcomes)
        self.calls = 0

    def run(self, params):
        self.calls += 1
        outcome = self.outcomes.pop(0)
        if isinstance(outcome, Exception):
            raise outcome
        return outcome


def registry(tool, delays=None):
    return ToolRegistry([tool], sleep=(delays if delays is not None else []).append)


def test_transient_errors_are_retried_with_backoff():
    delays = []
    tool = ScriptedTool(TransientToolError("a"), TransientToolError("b"), "done")
    result = registry(tool, delays).call("scripted", value=1)
    assert (result.ok, result.data, result.attempts) == (True, "done", 3)
    assert delays == [0.2, 0.4]


def test_gives_up_after_max_attempts():
    tool = ScriptedTool(*[TransientToolError("down")] * 5)
    result = registry(tool).call("scripted", value=1)
    assert (result.ok, result.error, tool.calls) == (False, "down", 3)


@pytest.mark.parametrize("error", [ToolError("bad"), RuntimeError("bug")])
def test_permanent_errors_are_not_retried_or_raised(error):
    tool = ScriptedTool(error)
    result = registry(tool).call("scripted", value=1)
    assert not result.ok and tool.calls == 1


def test_not_found_is_distinguishable():
    assert registry(ScriptedTool(NotFoundError("x"))).call("scripted", value=1).not_found


def test_invalid_input_never_reaches_the_tool():
    tool = ScriptedTool("done")
    assert not registry(tool).call("scripted", value="abc").ok
    assert tool.calls == 0


def test_unknown_tool_is_a_failed_result():
    assert not ToolRegistry().call("missing").ok


def test_duplicate_registration_is_rejected():
    with pytest.raises(ValueError):
        ToolRegistry([ScriptedTool(), ScriptedTool()])


def test_scope_blocks_other_tools_and_checks_names():
    tools = registry(ScriptedTool("done"))
    assert not tools.scoped([]).call("scripted", value=1).ok
    assert tools.scoped(["scripted"]).call("scripted", value=1).ok
    with pytest.raises(ValueError):
        tools.scoped(["typo"])
