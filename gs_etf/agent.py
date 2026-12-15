"""Claude-powered ETF analyst over the local Goldman Sachs ETF database.

    set ANTHROPIC_API_KEY=...            (or put it in a .env file in this folder, or run `ant auth login`)
    python -m gs_etf.agent                                         # interactive chat
    python -m gs_etf.agent -q "Which Goldman fixed income ETFs cost under 0.15%?"
"""
from __future__ import annotations

import argparse
import json
import os
import sqlite3
import sys
from datetime import date

from . import analytics as a
from . import config
from .store import connect_ro, ensure_db

DEFAULT_MODEL = os.environ.get("GS_ETF_AGENT_MODEL", "claude-opus-5-5")
EFFORT = os.environ.get("GS_ETF_AGENT_EFFORT", "medium")

SYSTEM_PROMPT = """You are the Goldman Sachs ETF Analyst. You answer questions about Goldman Sachs Asset \
Management's US-listed ETFs, under the Goldman Sachs brand and the NEOS brand: assets, fees, yields, performance, fund groups, active versus index-based \
funds, holdings and overlap, and how the range fits Goldman's wider ETF business (including the Innovator \
defined-outcome ETFs acquired in April 2026 and NEOS Investments, acquired in December 2026). Use ONLY the tools provided.

Rules:
1. Every number you state must come from a tool result in this conversation. Never use remembered AUM, \
fees, flows or deal figures.
2. Say how current a figure is: give its as_of date and source. Fund figures and firm facts have different \
dates; never add them together as if they were one total without saying so.
3. "1-year change" is the price change and excludes distributions, so it understates total return for \
income funds. Say so when you compare income funds on it.
4. Holdings, overlap and look-through use each fund's published top holdings only (usually 10). Say so.
5. Fund groups and the active/index split are this tool's own classification (config/fund_groups.csv), \
not Goldman's official categories.
6. This is factual analysis of public data, not investment advice. Do not recommend buying or selling.
7. Be concise: lead with the answer, then a small table if it helps, then a one-line "Source" note.

Today's date: {today}."""

_TICKER = {"type": "string", "description": "Ticker (e.g. GPIX) or words from the fund name"}
_GROUP = {"type": "string", "enum": config.GROUPS}
_BRAND = {"type": "string", "enum": config.BRANDS, "description": "Limit to one brand; leave out for all brands"}

TOOL_SPECS = [
    {"name": "data_status",
     "description": "What is loaded and how fresh it is: fund count, sources and dates, whether prices and holdings are loaded.",
     "input_schema": {"type": "object", "properties": {}}},
    {"name": "franchise_summary",
     "description": "Headline figures for the ETF range, all brands or one (total assets, split by brand, asset-weighted "
                    "fee, active share, premium income share, concentration) plus firm-level facts such as the "
                    "Innovator and NEOS deals and Goldman's total ETF assets.",
     "input_schema": {"type": "object", "properties": {"brand": _BRAND}}},
    {"name": "group_breakdown",
     "description": "Assets, fund count, share and asset-weighted fee by fund group, by approach (active vs "
                    "index-based) or by brand (Goldman Sachs, NEOS), optionally within one brand.",
     "input_schema": {"type": "object", "properties": {
         "by": {"type": "string", "enum": ["fund_group", "approach", "brand"]}, "brand": _BRAND}}},
    {"name": "list_funds",
     "description": "Screen and rank funds. Filter by brand, group, approach, minimum assets, maximum fee, minimum yield.",
     "input_schema": {"type": "object", "properties": {
         "brand": _BRAND,
         "fund_group": _GROUP,
         "approach": {"type": "string", "enum": config.APPROACHES},
         "sort_by": {"type": "string", "enum": ["aum", "expense_ratio", "dividend_yield", "change_1y"]},
         "min_aum_usd_m": {"type": "number"},
         "max_expense_ratio_pct": {"type": "number", "description": "e.g. 0.15 for 0.15%"},
         "min_dividend_yield_pct": {"type": "number"},
         "limit": {"type": "integer"}}}},
    {"name": "fund_profile",
     "description": "One fund in detail: figures, rank in its group, peers, top holdings and sector weights if loaded.",
     "input_schema": {"type": "object", "properties": {"query": _TICKER}, "required": ["query"]}},
    {"name": "compare_funds",
     "description": "Side-by-side figures for 2 to 6 funds, with holdings overlap for each pair where loaded.",
     "input_schema": {"type": "object", "properties": {
         "tickers": {"type": "array", "items": {"type": "string"}, "minItems": 2, "maxItems": 6}},
         "required": ["tickers"]}},
    {"name": "holdings_overlap",
     "description": "How much two funds' top holdings overlap (sum of the smaller weight of each shared security).",
     "input_schema": {"type": "object", "properties": {"ticker_a": _TICKER, "ticker_b": _TICKER},
                      "required": ["ticker_a", "ticker_b"]}},
    {"name": "lookthrough_holdings",
     "description": "Largest securities held across all the funds: holding weight times fund assets, summed.",
     "input_schema": {"type": "object", "properties": {"top_n": {"type": "integer"}, "fund_group": _GROUP}}},
    {"name": "price_performance",
     "description": "Month-end price paths rebased to 100 for chosen funds (default: the five largest).",
     "input_schema": {"type": "object", "properties": {
         "tickers": {"type": "array", "items": {"type": "string"}}, "months": {"type": "integer"}}}},
]
TOOL_NAMES = {t["name"] for t in TOOL_SPECS}


class ETFTools:
    """Runs the analytics functions on one connection and returns JSON strings for the model."""

    def __init__(self, conn: sqlite3.Connection):
        self.conn = conn

    def call(self, name: str, args: dict) -> str:
        fn = getattr(a, name, None)
        if name not in TOOL_NAMES or fn is None:
            return json.dumps({"error": f"Unknown tool {name}"})
        try:
            return json.dumps(fn(**(args or {}), conn=self.conn), default=str)
        except (LookupError, ValueError, TypeError) as exc:
            return json.dumps({"error": str(exc)})
        except Exception as exc:  # report, don't crash: the model can then explain the failure
            return json.dumps({"error": f"{type(exc).__name__}: {exc}"})


def _request(model: str, messages: list) -> dict:
    system = [{"type": "text", "text": SYSTEM_PROMPT.format(today=date.today().isoformat()),
               "cache_control": {"type": "ephemeral"}}]
    tools = [dict(t) for t in TOOL_SPECS]
    tools[-1] = {**tools[-1], "cache_control": {"type": "ephemeral"}}
    return dict(model=model, max_tokens=16000, system=system, tools=tools, messages=messages,
                thinking={"type": "adaptive"}, output_config={"effort": EFFORT},
                # If a safety classifier declines, the API retries on a fallback model instead of failing.
                betas=["server-side-fallback-2026-07-01"], fallbacks="default")


def stream_turn(client, tools: ETFTools, messages: list, model: str = DEFAULT_MODEL, max_steps: int = 12):
    """Answer the last user message, yielding events as they happen:

    {"type": "text", "text": ...}                     a piece of the answer, as Claude writes it
    {"type": "tool", "name", "input", "result"}       a tool call and its parsed JSON result
    {"type": "stopped", "text": ...}                  gave up (too many steps, or the request was declined)

    `messages` is updated in place, so the conversation continues on the next call."""
    for _ in range(max_steps):
        with client.beta.messages.stream(**_request(model, messages)) as stream:
            for text in stream.text_stream:
                yield {"type": "text", "text": text}
            final = stream.get_final_message()
        messages.append({"role": "assistant", "content": final.content})
        if final.stop_reason == "refusal":
            yield {"type": "stopped", "text": "The model declined this request. Try rephrasing the question."}
            return
        if final.stop_reason != "tool_use":
            return
        results = []
        for block in final.content:
            if block.type != "tool_use":
                continue
            out = tools.call(block.name, block.input)
            try:
                parsed = json.loads(out)
            except ValueError:
                parsed = {"raw": out}
            yield {"type": "tool", "name": block.name, "input": block.input, "result": parsed}
            results.append({"type": "tool_result", "tool_use_id": block.id, "content": out})
        messages.append({"role": "user", "content": results})
    yield {"type": "stopped", "text": "Stopped after too many tool steps; try a narrower question."}


def answer(client, tools: ETFTools, messages: list, model: str = DEFAULT_MODEL, verbose: bool = False) -> str:
    parts = []
    for ev in stream_turn(client, tools, messages, model):
        if ev["type"] == "text":
            parts.append(ev["text"])
        elif ev["type"] == "tool" and verbose:
            print(f"  → {ev['name']}({json.dumps(ev['input'])})", file=sys.stderr)
        elif ev["type"] == "stopped":
            parts.append(ev["text"])
    return "".join(parts)


def find_api_key() -> str | None:
    """ANTHROPIC_API_KEY from the environment, else from a .env file in the current or project folder.
    None means: let the SDK find credentials itself (for example a profile from `ant auth login`)."""
    key = os.environ.get("ANTHROPIC_API_KEY", "").strip().strip('"').strip("'")
    if key:
        return key
    for folder in (os.getcwd(), str(config.PROJECT_ROOT)):
        env_file = os.path.join(folder, ".env")
        if os.path.exists(env_file):
            with open(env_file, encoding="utf-8-sig") as fh:
                for line in fh:
                    name, _, value = line.partition("=")
                    if name.strip() == "ANTHROPIC_API_KEY" and value.strip():
                        return value.strip().strip('"').strip("'")
    return None


def make_client():
    import anthropic
    key = find_api_key()
    return anthropic.Anthropic(api_key=key) if key else anthropic.Anthropic()


def main(argv=None):
    ap = argparse.ArgumentParser(description="Goldman Sachs ETF Analyst (Claude)")
    ap.add_argument("--model", default=DEFAULT_MODEL)
    ap.add_argument("-q", "--question")
    ap.add_argument("-v", "--verbose", action="store_true", help="Print tool calls")
    args = ap.parse_args(argv)
    try:
        client = make_client()
    except ImportError:
        sys.exit("Install the Anthropic SDK first: pip install anthropic")
    tools = ETFTools(connect_ro(ensure_db()))
    messages: list = []
    if args.question:
        messages.append({"role": "user", "content": args.question})
        print(answer(client, tools, messages, args.model, args.verbose))
        return 0
    print("Goldman Sachs ETF Analyst. Ctrl-C to quit.\n")
    while True:
        try:
            q = input("you › ").strip()
        except (EOFError, KeyboardInterrupt):
            print()
            return 0
        if q:
            messages.append({"role": "user", "content": q})
            print("\nanalyst › " + answer(client, tools, messages, args.model, args.verbose) + "\n")


if __name__ == "__main__":
    sys.exit(main())
