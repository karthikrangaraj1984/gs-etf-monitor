"""A scripted stand-in for the Anthropic client, so the agent loop and chat page run without an API key."""
from types import SimpleNamespace as NS


class _Stream:
    def __init__(self, msg):
        self.msg = msg
        self.text_stream = [b.text for b in msg.content if b.type == "text"]

    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False

    def get_final_message(self):
        return self.msg


class FakeClient:
    """First reply calls franchise_summary, second reply answers in text."""

    def __init__(self):
        self.requests = []
        self.beta = NS(messages=NS(stream=self._stream))

    def _stream(self, **kw):
        self.requests.append(kw)
        if len(self.requests) % 2 == 1:
            msg = NS(stop_reason="tool_use", content=[
                NS(type="text", text="Checking. "),
                NS(type="tool_use", id="t1", name="franchise_summary", input={})])
        else:
            msg = NS(stop_reason="end_turn", content=[NS(type="text", text="Goldman's own-brand ETFs hold $69.4bn.")])
        return _Stream(msg)
