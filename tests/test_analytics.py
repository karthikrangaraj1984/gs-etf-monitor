import pytest

from gs_etf import analytics as a


def test_snapshot_loaded(conn):
    s = a.data_status(conn=conn)
    assert s["funds"] == 48
    assert s["funds_with_holdings"] == 0


def test_franchise_summary(conn):
    s = a.franchise_summary(conn=conn)
    assert s["funds"] == 48
    assert 69 < s["total_aum_usd_bn"] < 70
    assert s["largest_fund"]["ticker"] == "GSLC"
    assert 0.1 < s["asset_weighted_expense_ratio_pct"] < 0.3
    facts = {f["metric"]: f for f in s["firm_facts"]}
    assert facts["innovator_etfs"]["value"] == 171
    assert facts["innovator_aus_usd"]["as_of"] == "2026-02-28"


def test_group_breakdown_adds_up(conn):
    total = a.franchise_summary(conn=conn)["total_aum_usd_bn"]
    for by in ("fund_group", "approach"):
        g = a.group_breakdown(by, conn=conn)["groups"]
        assert abs(sum(x["aum_usd_bn"] for x in g) - total) < 0.01
        assert abs(sum(x["share_pct"] for x in g) - 100) < 0.5
    with pytest.raises(ValueError):
        a.group_breakdown("bad", conn=conn)


def test_list_funds_filters(conn):
    r = a.list_funds(fund_group="Fixed income", max_expense_ratio_pct=0.15, sort_by="expense_ratio", conn=conn)["results"]
    assert r and all(f["fund_group"] == "Fixed income" and f["expense_ratio_pct"] <= 0.15 for f in r)
    assert [f["expense_ratio_pct"] for f in r] == sorted(f["expense_ratio_pct"] for f in r)
    top_yield = a.list_funds(sort_by="dividend_yield", limit=1, conn=conn)["results"][0]
    assert top_yield["ticker"] == "GPIQ"


def test_fund_profile_by_ticker_and_name(conn):
    assert a.fund_profile("gpix", conn=conn)["ticker"] == "GPIX"
    assert a.fund_profile("Physical Gold", conn=conn)["ticker"] == "AAAU"
    with pytest.raises(LookupError):
        a.fund_profile("ZZZZ", conn=conn)


def test_without_holdings_tools_say_so(conn):
    assert a.lookthrough_holdings(conn=conn)["loaded"] is False
    assert a.holdings_overlap("GPIX", "GPIQ", conn=conn)["loaded"] is False
    assert a.price_performance(["GPIX"], conn=conn)["loaded"] is False


def test_overlap_lookthrough_performance(conn_with_holdings):
    c = conn_with_holdings
    ov = a.holdings_overlap("GPIX", "GPIQ", conn=c)
    assert ov["overlap_weight_pct"] == 7.0 and [h["symbol"] for h in ov["common_holdings"]] == ["AAPL"]
    lt = a.lookthrough_holdings(conn=c)
    assert lt["loaded"] and lt["results"][0]["symbol"] in {"AAPL", "MSFT", "NVDA"}
    msft = next(r for r in lt["results"] if r["symbol"] == "MSFT")
    assert msft["funds_holding"] == 2
    perf = a.price_performance(["GPIX"], conn=c)
    assert perf["series"][0]["points"][0]["index"] == 100.0
    cmp = a.compare_funds(["GPIX", "GPIQ", "GSLC"], conn=c)
    assert len(cmp["funds"]) == 3 and len(cmp["overlap"]) == 3


def test_firm_facts_include_neos_and_resync(tmp_path):
    from gs_etf import store
    db = tmp_path / "old.sqlite"
    store.ensure_db(db)
    with store.connect(db) as c:
        c.execute("UPDATE franchise SET value = 90000000000, as_of = '2026-02-28' WHERE metric = 'gsam_etf_aus_usd'")
        c.execute("UPDATE funds SET aum_usd = 1 WHERE ticker = 'GSLC'")
    store.ensure_db(db)  # an existing database picks up newer bundled firm facts, and keeps its fund data
    c = store.connect(db)
    facts = {f["metric"]: f for f in a.franchise_summary(conn=c)["firm_facts"]}
    assert facts["gsam_etf_aus_usd"]["value"] == 148e9
    assert facts["gsam_etfs_global"]["value"] == 270 and facts["gsam_etfs_global"]["as_of"] == "2026-11-25"
    assert facts["neos_aus_usd"]["value"] == 36e9
    assert c.execute("SELECT aum_usd FROM funds WHERE ticker = 'GSLC'").fetchone()[0] == 1
    assert store.sync_firm_facts(c) is False
