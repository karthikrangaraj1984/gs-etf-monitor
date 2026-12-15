"""Command line.

    python -m gs_etf.cli init                 # build data/gs_etf.sqlite from the bundled snapshot
    python -m gs_etf.cli refresh [--tickers GPIX GPIQ]   # live assets, fees, prices, holdings (needs yfinance)
    python -m gs_etf.cli status
    python -m gs_etf.cli summary
    python -m gs_etf.cli groups [--by approach]
    python -m gs_etf.cli funds [--group "Fixed income"] [--sort expense_ratio]
    python -m gs_etf.cli fund GPIX
"""
from __future__ import annotations

import argparse
import json
import sys

from . import analytics as a
from . import config, store


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(prog="gs-etf")
    sub = ap.add_subparsers(dest="cmd", required=True)
    sub.add_parser("init")
    r = sub.add_parser("refresh"); r.add_argument("--tickers", nargs="*")
    sub.add_parser("status")
    sub.add_parser("summary")
    g = sub.add_parser("groups"); g.add_argument("--by", default="fund_group", choices=["fund_group", "approach", "brand"])
    f = sub.add_parser("funds")
    f.add_argument("--brand", choices=config.BRANDS); f.add_argument("--group", choices=config.GROUPS); f.add_argument("--approach", choices=config.APPROACHES)
    f.add_argument("--sort", default="aum", choices=["aum", "expense_ratio", "dividend_yield", "change_1y"])
    f.add_argument("--limit", type=int, default=50)
    p = sub.add_parser("fund"); p.add_argument("query")
    args = ap.parse_args(argv)

    if args.cmd == "init":
        conn = store.connect()
        n = store.load_snapshot(conn)
        print(f"Loaded {n} funds into {config.DB_PATH}")
        return 0
    if args.cmd == "refresh":
        from .refresh import refresh
        store.ensure_db()
        refresh(store.connect(), args.tickers)
        return 0

    store.ensure_db()
    out = {
        "status": lambda: a.data_status(),
        "summary": lambda: a.franchise_summary(),
        "groups": lambda: a.group_breakdown(args.by),
        "funds": lambda: a.list_funds(args.group, args.approach, args.sort, limit=args.limit, brand=args.brand),
        "fund": lambda: a.fund_profile(args.query),
    }[args.cmd]()
    print(json.dumps(out, indent=1, default=str))
    return 0


if __name__ == "__main__":
    sys.exit(main())
