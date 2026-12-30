import json
import threading
from http.server import BaseHTTPRequestHandler, HTTPServer

import pytest

from wealth_advisor.errors import ToolError, TransientToolError
from wealth_advisor.tools.summary import ChatCompletionsClient, LLMSummaryTool, SummaryInput

FACTS = SummaryInput(facts=["high: Large transfer of 48,000.00 USD, 10.0% of the portfolio"])


class FakeLLM:
    def __init__(self, reply):
        self.reply = reply

    def complete(self, system, user):
        if isinstance(self.reply, Exception):
            raise self.reply
        return self.reply


def test_faithful_summary_is_accepted():
    text = "A transfer of 48,000 USD moved 10% of the portfolio."
    assert LLMSummaryTool(FakeLLM(text)).run(FACTS) == text


@pytest.mark.parametrize("reply", ["A transfer of 84,000 USD.", "", None, KeyError("choices")])
def test_unusable_replies_are_rejected(reply):
    with pytest.raises(ToolError):
        LLMSummaryTool(FakeLLM(reply)).run(FACTS)


def test_network_errors_are_retryable():
    with pytest.raises(TransientToolError):
        LLMSummaryTool(FakeLLM(TimeoutError())).run(FACTS)


def test_client_needs_all_settings():
    env = {"LLM_BASE_URL": "https://llm.example/v1", "LLM_API_KEY": "k"}
    assert ChatCompletionsClient.from_env(env) is None
    assert ChatCompletionsClient.from_env({**env, "LLM_MODEL": "m"}) is not None


@pytest.fixture
def llm_server():
    """A local chat-completions endpoint that records requests."""
    seen = []

    class Handler(BaseHTTPRequestHandler):
        def do_POST(self):
            body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
            seen.append((self.path, self.headers["Authorization"], body))
            reply = json.dumps({"choices": [{"message": {"content": "Hello"}}]}).encode()
            self.send_response(200 if body["model"] == "good" else 503)
            self.end_headers()
            self.wfile.write(reply)

        def log_message(self, *args): ...

    server = HTTPServer(("127.0.0.1", 0), Handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    yield f"http://127.0.0.1:{server.server_port}/v1", seen
    server.shutdown()
    server.server_close()


def test_client_speaks_chat_completions(llm_server):
    url, seen = llm_server
    assert ChatCompletionsClient(url, "key", "good").complete("sys", "user") == "Hello"
    path, auth, body = seen[0]
    assert (path, auth) == ("/v1/chat/completions", "Bearer key")
    assert [m["content"] for m in body["messages"]] == ["sys", "user"]


def test_http_errors_are_retryable(llm_server):
    client = ChatCompletionsClient(llm_server[0], "key", "overloaded")
    with pytest.raises(TransientToolError):
        LLMSummaryTool(client).run(FACTS)
