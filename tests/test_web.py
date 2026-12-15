"""Runs every page of the Streamlit app headless, including the chat with a scripted Claude."""
from unittest import mock

from streamlit.testing.v1 import AppTest

from tests.fake_claude import FakeClient

APP = str(__import__("pathlib").Path(__file__).resolve().parent.parent / "app.py")


def run(page: str, **state):
    at = AppTest.from_file(APP, default_timeout=60)
    at.session_state["page"] = page
    for k, v in state.items():
        at.session_state[k] = v
    at.run()
    assert not at.exception, [e.value for e in at.exception]
    return at


def test_overview():
    at = run("Overview")
    text = " ".join(m.value for m in at.markdown)
    assert "Goldman Sachs ETF Monitor" in text and "$69.4bn" in text and "171" in text and "$148.0bn" in text and "270" in text and "$36.0bn" in text
    assert "Data as of" in text and "26 Oct 2026" in text and "2 Dec 2026" in text and "Prices: <b>not loaded" in text


def test_explorer_compare_holdings():
    run("Fund explorer")
    at = run("Compare")
    assert at.multiselect[0].value == ["GPIX", "SPYI", "GPIQ", "QQQI"]
    at = run("Holdings")
    assert any("not loaded" in i.value for i in at.info)


def test_chat_with_scripted_claude():
    with mock.patch("gs_etf.agent.make_client", return_value=FakeClient()):
        at = run("Ask the analyst")
        at.chat_input[0].set_value("How big is the range?").run()
    assert not at.exception, [e.value for e in at.exception]
    msgs = at.session_state["transcript"]
    assert msgs[-1]["role"] == "assistant" and "$69.4bn" in msgs[-1]["text"] and len(msgs[-1]["tools"]) == 1
