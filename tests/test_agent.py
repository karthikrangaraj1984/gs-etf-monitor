import json

from gs_etf import agent
from gs_etf.agent import ETFTools, TOOL_SPECS, stream_turn
from tests.fake_claude import FakeClient


def test_every_tool_runs(conn):
    tools = ETFTools(conn)
    args = {"fund_profile": {"query": "GPIX"}, "compare_funds": {"tickers": ["GPIX", "GPIQ"]},
            "holdings_overlap": {"ticker_a": "GPIX", "ticker_b": "GPIQ"}}
    for spec in TOOL_SPECS:
        out = json.loads(tools.call(spec["name"], args.get(spec["name"], {})))
        assert "error" not in out, (spec["name"], out)
    assert "error" in json.loads(tools.call("nope", {}))
    assert "error" in json.loads(tools.call("fund_profile", {"query": "ZZZZ"}))


def test_loop_with_scripted_claude(conn):
    client, messages = FakeClient(), [{"role": "user", "content": "How big?"}]
    events = list(stream_turn(client, ETFTools(conn), messages))
    kinds = [e["type"] for e in events]
    assert kinds.count("tool") == 1 and events[-1]["type"] == "text"
    assert events[kinds.index("tool")]["result"]["funds"] == 48
    req = client.requests[0]
    assert req["model"] == agent.DEFAULT_MODEL and req["thinking"] == {"type": "adaptive"}
    assert [m["role"] for m in messages] == ["user", "assistant", "user", "assistant"]
