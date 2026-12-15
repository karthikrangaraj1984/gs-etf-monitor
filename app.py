"""Goldman Sachs ETF Monitor — web app.

    python -m streamlit run app.py

Five pages: Overview, Fund explorer, Compare, Holdings, and Ask the analyst (a chat that answers in plain
English using the same tools as the MCP server and command-line agent).
Reads data/gs_etf.sqlite (GS_ETF_DB), which is built from the bundled snapshot on first run."""
from __future__ import annotations

import html
from contextlib import closing
from pathlib import Path

import altair as alt
import pandas as pd
import streamlit as st

from gs_etf import analytics as an
from gs_etf import config
from gs_etf.agent import DEFAULT_MODEL, ETFTools, make_client, stream_turn
from gs_etf.store import connect_ro, ensure_db

MAX_QUESTIONS = 30          # per browser session, to cap API spend
PAGES = ["Overview", "Fund explorer", "Compare", "Holdings", "Ask the analyst"]
SUGGESTIONS = [
    "How big is Goldman's ETF business, and how much came from Innovator and NEOS?",
    "Which fixed income ETFs cost 0.15% or less, largest first?",
    "Compare GPIX and GPIQ on assets, fees, yield and 1-year change.",
    "How much of the range is active, and what does an active dollar pay versus an index dollar?",
    "Which fund groups are the most concentrated in one fund?",
]

st.set_page_config(page_title="Goldman Sachs ETF Monitor", page_icon="📈", layout="wide",
                   initial_sidebar_state="collapsed")

# ---------------------------------------------------------------------------- look

FG, MUTED, LINE, PANEL = "#141413", "#6F6D66", "#E6E3DA", "#FFFFFF"
OK, BAD = "#4E7D4A", "#B5503A"
NAVY = "#1F3A5F"
GROUP_COLOR = dict(zip(config.GROUPS, ["#1F3A5F", "#D4A24C", "#6A9BCC", "#9B7FC4", "#788C5D", "#B9B5AA"]))
APPROACH_COLOR = {"Index-based": "#6A9BCC", "Active": "#1F3A5F"}

st.markdown(f"""
<style>
@import url('https://fonts.googleapis.com/css2?family=Inter:wght@400;500;600&family=Source+Serif+4:opsz,wght@8..60,400&display=swap');
html, body, .stMarkdown, .stDataFrame, button, input, textarea {{ font-family: Inter, system-ui, -apple-system, "Segoe UI", sans-serif; }}
.block-container {{ padding-top: 1.6rem; padding-bottom: 3rem; max-width: 1180px; }}
header[data-testid="stHeader"] {{ background: transparent; }}
[data-testid="stSidebar"], [data-testid="collapsedControl"], [data-testid="stSidebarCollapsedControl"] {{ display: none; }}
.gs-title {{ font-family: "Source Serif 4", Georgia, serif; font-weight: 400; font-size: 2.1rem; line-height: 1.15;
            color: {FG}; margin: .6rem 0 .35rem; text-wrap: balance; }}
.gs-take {{ font-size: 1.02rem; line-height: 1.6; color: {FG}; max-width: 72ch; margin: 0; }}
.gs-take b {{ font-weight: 600; font-variant-numeric: tabular-nums; }}
.gs-meta {{ color: {MUTED}; font-size: .8rem; line-height: 1.5; margin: .45rem 0 0; max-width: 95ch; }}
.gs-tiles {{ display: grid; grid-template-columns: repeat(auto-fit, minmax(180px, 1fr)); gap: 12px; margin: 1.4rem 0 .6rem; }}
.gs-tile {{ background: {PANEL}; border: 1px solid {LINE}; border-radius: 10px; padding: 16px 18px;
           display: flex; flex-direction: column; gap: 4px; min-width: 0; }}
.gs-tile .lab, .gs-tile .sub {{ color: {MUTED}; font-size: .78rem; line-height: 1.4; }}
.gs-tile .num {{ font-family: "Source Serif 4", Georgia, serif; font-size: 2rem; line-height: 1.1;
                font-variant-numeric: tabular-nums; color: {FG}; }}
.gs-h2 {{ font-size: 1.05rem; font-weight: 600; color: {FG}; margin: 1.4rem 0 .15rem; }}
.gs-note {{ color: {MUTED}; font-size: .8rem; line-height: 1.5; margin: 0 0 .5rem; max-width: 72ch; }}
.gs-fresh {{ display: flex; flex-wrap: wrap; gap: 4px 18px; align-items: center; background: {PANEL}; border: 1px solid {LINE};
             border-left: 3px solid {NAVY}; border-radius: 8px; padding: 8px 12px; margin: .4rem 0 0; font-size: .8rem; color: {MUTED}; }}
.gs-fresh b {{ color: {FG}; font-weight: 600; }}
.gs-legend {{ display: flex; flex-wrap: wrap; gap: 4px 16px; font-size: .78rem; color: {MUTED}; margin: 0 0 .2rem; }}
.gs-legend i {{ width: 10px; height: 10px; border-radius: 50%; display: inline-block; margin-right: 6px; vertical-align: -1px; }}
div[data-testid="stExpander"] details {{ border: 1px solid {LINE}; border-radius: 10px; background: {PANEL}; }}
</style>""", unsafe_allow_html=True)


def esc(x) -> str:
    return html.escape(str(x))


def md_safe(text: str) -> str:
    """Streamlit treats text between two $ signs as LaTeX; escape them so "$6.4bn ... $6.3bn" stays text."""
    return text.replace("\\$", "$").replace("$", "\\$")


def title(text: str, take: str | None = None, meta: str | None = None):
    st.markdown(f'<div class="gs-title">{esc(text)}</div>'
                + (f'<p class="gs-take">{take}</p>' if take else "")
                + (f'<p class="gs-meta">{meta}</p>' if meta else ""), unsafe_allow_html=True)


def tiles(items: list[tuple]):
    cells = "".join(f'<div class="gs-tile"><span class="lab">{esc(a)}</span><span class="num">{esc(b)}</span>'
                    f'<span class="sub">{esc(c)}</span></div>' for a, b, c in items)
    st.markdown(f'<div class="gs-tiles">{cells}</div>', unsafe_allow_html=True)


def section(heading: str, note: str | None = None):
    st.markdown(f'<div class="gs-h2">{esc(heading)}</div>'
                + (f'<p class="gs-note">{esc(note)}</p>' if note else ""), unsafe_allow_html=True)


def legend(pairs):
    st.markdown('<div class="gs-legend">' + "".join(
        f'<span><i style="background:{c}"></i>{esc(l)}</span>' for l, c in pairs) + "</div>", unsafe_allow_html=True)


def show(chart, height: int, pad_right: int = 10, pad_left: int = 5):
    # autosize "fit" with contains="padding" keeps long axis labels and end-of-bar labels inside the chart.
    st.altair_chart(chart.properties(height=height, padding={"left": pad_left, "right": pad_right, "top": 5, "bottom": 5},
                                     autosize=alt.AutoSizeParams(type="fit", contains="padding"))
                    .configure(font="Inter")
                    .configure_axis(labelColor=MUTED, titleColor=MUTED, labelFontSize=11, titleFontSize=11,
                                    titleFontWeight="normal", grid=False, ticks=False, domainColor=LINE, labelPadding=6)
                    .configure_view(strokeWidth=0), use_container_width=True)


def usd_bn(v) -> str:
    if v is None or pd.isna(v):
        return "—"
    if v >= 1000:
        return f"${v / 1000:.2f}tn"
    if v >= 1:
        return f"${v:.1f}bn"
    return f"${v * 1000:.0f}m"


def pct(v, d=1) -> str:
    return "—" if v is None or pd.isna(v) else f"{v:.{d}f}%"


def er(v) -> str:
    return "—" if v is None or pd.isna(v) else f"{v:.2f}%"


def hbar(df: pd.DataFrame, cat: str, val: str, label: str, color, tooltip: list, height: int):
    base = alt.Chart(df).encode(
        y=alt.Y(f"{cat}:N", sort=None, title=None, axis=alt.Axis(domain=False, ticks=False, labelLimit=320)),
        x=alt.X(f"{val}:Q", axis=None, scale=alt.Scale(domain=[0, float(df[val].max())])),
        tooltip=tooltip)
    bars = base.mark_bar(cornerRadiusEnd=3, height=18).encode(color=color)
    return show(bars + base.mark_text(align="left", dx=6, fontSize=12, color=FG).encode(text=f"{label}:N"), height,
                pad_right=int(7 * df[label].astype(str).str.len().max()),
                # Vega measures labels before the web font loads, so leave room for the wider rendered text.
                pad_left=int(2 * df[cat].astype(str).str.len().max()))


# ---------------------------------------------------------------------------- data

DB_PATH = ensure_db()


def db_version() -> float:
    try:
        return Path(DB_PATH).stat().st_mtime
    except OSError:
        return 0.0


def q(fn, *args, **kwargs):
    with closing(connect_ro(DB_PATH)) as c:
        return fn(*args, **kwargs, conn=c)


@st.cache_data(show_spinner=False)
def load(_v: float, name: str, *args):
    return q(getattr(an, name), *args)


@st.cache_data(show_spinner=False)
def funds_df(_v: float) -> pd.DataFrame:
    return pd.DataFrame(q(an.list_funds, limit=1000)["results"])


V = db_version()
S = load(V, "franchise_summary")
STATUS = load(V, "data_status")
F = funds_df(V)
FACTS = {f["metric"]: f for f in S["firm_facts"]}
src = STATUS["fund_sources"]
AS_OF = max(s["to_date"] for s in src) if src else "—"
SOURCE_LINE = ("Fund figures from " + "; ".join(f"{esc(s['source'])} ({s['funds']} {esc(s['brand'])} funds, as of {esc(s['to_date'])})" for s in src)
               + ". US-listed ETFs under the Goldman Sachs and NEOS brands. Fund groups and the active/index split are this "
                 "tool's own classification. Factual analysis of public data, not investment advice.")

st.session_state.setdefault("page", PAGES[0])
if hasattr(st, "segmented_control"):
    st.segmented_control("Page", PAGES, key="page", label_visibility="collapsed")
else:
    st.radio("Page", PAGES, key="page", horizontal=True, label_visibility="collapsed")
page = st.session_state.page or st.session_state.get("last_page", PAGES[0])
st.session_state.last_page = page


def nice_date(iso: str | None) -> str:
    """'2026-10-26' or '2026-12-15T03:01:02+00:00' -> '26 Oct 2026'; '2026-12' -> 'Dec 2026'."""
    if not iso:
        return "—"
    try:
        if len(iso) == 7:
            return pd.Timestamp(iso + "-01").strftime("%b %Y")
        t = pd.Timestamp(iso)
        return f"{t.day} {t.strftime('%b %Y')}"   # no %-d: Windows strftime does not support it
    except ValueError:
        return esc(iso)


def freshness_bar():
    """One line on every page saying how current each kind of data is."""
    parts = []
    for s in src:
        label = "bundled snapshot" if s["source"] in (config.SNAPSHOT_SOURCE, config.NEOS_SOURCE) else "live refresh"
        when = nice_date(s["to_date"]) if s["from_date"] == s["to_date"] else f"{nice_date(s['from_date'])} to {nice_date(s['to_date'])}"
        parts.append(f"<span>{esc(s['brand'])} funds: <b>{when}</b> ({label}, {esc(s['source'])}, {s['funds']} funds)</span>")
    parts.append(f"<span>Prices: <b>{'through ' + nice_date(STATUS['prices_through']) if STATUS['prices_through'] else 'not loaded'}</b></span>")
    parts.append(f"<span>Holdings: <b>{nice_date(STATUS['holdings_as_of']) if STATUS['holdings_as_of'] else 'not loaded'}</b></span>")
    parts.append(f"<span>Firm facts: <b>{nice_date(STATUS['firm_facts_as_of'])}</b> (Goldman Sachs press releases)</span>")
    parts.append(f"<span>Last loaded: <b>{nice_date(STATUS['last_loaded_at'])}</b></span>")
    st.markdown('<div class="gs-fresh"><span><b>Data as of</b></span>' + "".join(parts) + "</div>", unsafe_allow_html=True)


freshness_bar()

# ---------------------------------------------------------------------------- Overview

if page == "Overview":
    head = st.container()   # the title goes above the brand switch but depends on it
    brand_opts = ["All brands"] + config.BRANDS
    brand_pick = st.radio("Brand", brand_opts, horizontal=True, key="ov_brand", label_visibility="collapsed")
    B = None if brand_pick == "All brands" else brand_pick
    SB = load(V, "franchise_summary", B)
    FB = F if B is None else F[F.brand == B]
    inn_bn = FACTS.get("innovator_aus_usd", {}).get("value", 0) / 1e9
    inn_n = int(FACTS.get("innovator_etfs", {}).get("value", 0))
    firm_bn = FACTS.get("gsam_etf_aus_usd", {}).get("value", 0) / 1e9
    firm_n = int(FACTS.get("gsam_etfs_global", {}).get("value", 0))
    neos_bn = FACTS.get("neos_aus_usd", {}).get("value", 0) / 1e9
    lead = (f"The <b>{SB['funds']}</b> US ETFs here hold <b>{usd_bn(SB['total_aum_usd_bn'])}</b>: "
            + " and ".join(f"<b>{b['funds']}</b> {esc(b['brand'])} funds with <b>{usd_bn(b['aum_usd_bn'])}</b>" for b in SB["by_brand"])
            + ". " if B is None else
            f"The <b>{SB['funds']}</b> {esc(B)}-branded US ETFs hold <b>{usd_bn(SB['total_aum_usd_bn'])}</b>. ")
    take = (lead +
            f"The largest, {esc(SB['largest_fund']['ticker'])}, holds <b>{pct(SB['largest_fund']['share_pct'], 0)}</b> of that, "
            f"and premium income funds hold <b>{pct(SB['premium_income_share_pct'], 0)}</b>. "
            f"Goldman bought Innovator in April 2026 (<b>{inn_n}</b> defined-outcome ETFs, about <b>{usd_bn(inn_bn)}</b>) and "
            f"NEOS in December 2026 (about <b>{usd_bn(neos_bn)}</b>), and now reports <b>{usd_bn(firm_bn)}</b> of ETF assets "
            f"across <b>{firm_n}</b> ETFs worldwide.")
    with head:
        title("Goldman Sachs ETF Monitor", take, SOURCE_LINE + " Firm totals: Goldman Sachs press releases of 2 April 2026 "
          "(Innovator, as of 28 February 2026) and 2 December 2026 (NEOS assets as of 31 October 2026, 270 ETFs as of "
          "25 November 2026; the $148bn total has no as-of date in the release). Fund figures for the two brands have "
          "different dates. Innovator funds are counted only in the firm totals, not fund by fund.")
    tiles([
        ("ETF assets here", usd_bn(SB["total_aum_usd_bn"]), f"{SB['funds']} funds · {esc(brand_pick)}"),
        ("Asset-weighted expense ratio", f"{SB['asset_weighted_expense_ratio_pct']:.3f}%", "What the average dollar pays per year"),
        ("Active share of assets", pct(SB["active_share_of_assets_pct"]), "Active funds ÷ all funds, by assets"),
        ("Innovator defined-outcome ETFs", usd_bn(inn_bn), f"{inn_n} funds, acquired April 2026"),
    ])

    left, right = st.columns(2, gap="large")
    with left:
        section("Where the assets sit", "Total net assets by fund group.")
        g = pd.DataFrame(load(V, "group_breakdown", "fund_group", B)["groups"])
        g["label"] = g.apply(lambda r: f"{usd_bn(r.aum_usd_bn)} · {r.share_pct:.0f}%", axis=1)
        hbar(g, "name", "aum_usd_bn", "label",
             alt.Color("name:N", scale=alt.Scale(domain=list(GROUP_COLOR), range=list(GROUP_COLOR.values())), legend=None),
             [alt.Tooltip("name:N", title="Group"), alt.Tooltip("label:N", title="Assets"), alt.Tooltip("funds:Q", title="Funds"),
              alt.Tooltip("asset_weighted_expense_ratio_pct:Q", title="Weighted fee %", format=".3f"),
              alt.Tooltip("largest_fund:N", title="Largest fund")], 40 + 30 * len(g))
    with right:
        section("Active versus index-based", "Assets and what each dollar pays. Active funds include the options-based premium income funds.")
        ap = pd.DataFrame(load(V, "group_breakdown", "approach", B)["groups"])
        ap["label"] = ap.apply(lambda r: f"{usd_bn(r.aum_usd_bn)} · {r.funds} funds · {r.asset_weighted_expense_ratio_pct:.2f}% fee", axis=1)
        hbar(ap, "name", "aum_usd_bn", "label",
             alt.Color("name:N", scale=alt.Scale(domain=list(APPROACH_COLOR), range=list(APPROACH_COLOR.values())), legend=None),
             [alt.Tooltip("name:N", title="Approach"), alt.Tooltip("label:N", title="Assets")], 110)
        section("Largest ten funds")
        top = FB.head(10).copy()
        top["label"] = top.aum_usd_bn.map(usd_bn)
        hbar(top, "ticker", "aum_usd_bn", "label",
             alt.Color("fund_group:N", scale=alt.Scale(domain=list(GROUP_COLOR), range=list(GROUP_COLOR.values())), legend=None),
             [alt.Tooltip("ticker:N"), alt.Tooltip("name:N", title="Fund"), alt.Tooltip("label:N", title="Assets"),
              alt.Tooltip("fund_group:N", title="Group")], 40 + 24 * len(top))

    section("Cost versus size", "Each dot is a fund: expense ratio across, assets up (log scale). Point at a dot to see the fund.")
    legend(list(GROUP_COLOR.items()))
    sc = FB.dropna(subset=["aum_usd_bn", "expense_ratio_pct"])
    show(alt.Chart(sc).mark_circle(size=90, opacity=.85).encode(
        x=alt.X("expense_ratio_pct:Q", title="Expense ratio per year (%)"),
        y=alt.Y("aum_usd_bn:Q", title="Assets ($bn, log)", scale=alt.Scale(type="log")),
        color=alt.Color("fund_group:N", scale=alt.Scale(domain=list(GROUP_COLOR), range=list(GROUP_COLOR.values())), legend=None),
        tooltip=["ticker", "name", alt.Tooltip("aum_usd_bn:Q", title="Assets $bn", format=",.2f"),
                 alt.Tooltip("expense_ratio_pct:Q", title="Fee %", format=".2f"), "brand", "fund_group", "approach"])
         + alt.Chart(sc[sc.ticker.isin(["GSLC", "GBIL", "GPIX", "GSUS", "QQQI", "BTCI", "NLSI"])]).mark_text(align="left", dx=8, fontSize=11, color=FG)
         .encode(x="expense_ratio_pct:Q", y=alt.Y("aum_usd_bn:Q", scale=alt.Scale(type="log")), text="ticker:N"), 320)

    with st.expander("How these figures are worked out"):
        st.markdown(f"""
- **Funds**: US-listed ETFs under the Goldman Sachs brand, and under the NEOS brand (NEOS Investments was acquired on 2 December 2026 and its funds keep the NEOS name). Innovator's defined-outcome ETFs are shown only as the firm-level figures from Goldman's release, not fund by fund.
- **Assets and fees**: from the bundled snapshots ({config.SNAPSHOT_SOURCE}, as of {config.SNAPSHOT_AS_OF}; {config.NEOS_SOURCE}, as of {config.NEOS_AS_OF}), or from Yahoo Finance for any fund updated with `refresh`. The two brands' figures have different dates. Each fund shows its own date and source in the explorer.
- **Asset-weighted expense ratio**: each fund's expense ratio weighted by its assets.
- **1-year change**: price change over a year. It excludes distributions, so it understates total return for income and bond funds.
- **Fund groups and approach**: assigned by this tool from each fund's name and strategy (`config/fund_groups.csv`). Premium income funds are counted as active because their option overlay is actively managed. All NEOS funds are active; NEOS's option-income funds on equity indexes and sectors are in Premium income, its option-enhanced bond funds in Fixed income, and its commodity and crypto income funds in Gold & alternatives.
- **Firm totals**: Goldman Sachs press releases. Innovator (171 ETFs, about $31bn, as of 28 February 2026) is from the release of 2 April 2026. The release of 2 December 2026, on closing the NEOS purchase, gives NEOS assets under supervision of $36bn (as of 31 October 2026), 270 ETFs globally (as of 25 November 2026) and total ETF assets under supervision of $148bn (no as-of date given, so the release date is shown). They are not added to the fund figures.
""")

# ---------------------------------------------------------------------------- Fund explorer

elif page == "Fund explorer":
    title("Fund explorer", "Every Goldman Sachs and NEOS US ETF, with filters. Select a row to see the fund in detail.", SOURCE_LINE)
    c0, c1, c2, c3, c4 = st.columns(5)
    brd = c0.selectbox("Brand", ["All brands"] + config.BRANDS)
    grp = c1.selectbox("Fund group", ["All groups"] + config.GROUPS)
    appr = c2.selectbox("Approach", ["All"] + config.APPROACHES)
    max_er = c3.selectbox("Expense ratio", [None, 0.10, 0.15, 0.25, 0.50], format_func=lambda v: "Any" if v is None else f"≤ {v:.2f}%")
    sort = c4.selectbox("Sort by", ["aum", "expense_ratio", "dividend_yield", "change_1y"],
                        format_func={"aum": "Assets", "expense_ratio": "Lowest fee", "dividend_yield": "Highest yield",
                                     "change_1y": "1-year change"}.get)
    res = q(an.list_funds, None if grp == "All groups" else grp, None if appr == "All" else appr, sort, 0, max_er, None, 200, None if brd == "All brands" else brd)
    df = pd.DataFrame(res["results"])
    if df.empty:
        st.info("No funds match these filters.")
    else:
        tiles([("Funds", f"{len(df)}", "Matching the filters"),
               ("Assets", usd_bn(df.aum_usd_bn.sum()), f"{100 * df.aum_usd_bn.sum() / S['total_aum_usd_bn']:.0f}% of the range"),
               ("Asset-weighted fee", f"{(df.aum_usd_bn * df.expense_ratio_pct).sum() / df.dropna(subset=['expense_ratio_pct']).aum_usd_bn.sum():.3f}%", "Across these funds")])
        view = df.rename(columns={"ticker": "Ticker", "name": "Fund", "brand": "Brand", "fund_group": "Group", "approach": "Approach",
                                  "aum_usd_bn": "Assets ($bn)", "expense_ratio_pct": "Expense ratio", "dividend_yield_pct": "Yield",
                                  "change_1y_pct": "1-year change", "as_of": "As of", "source": "Source"})
        sel = st.dataframe(view, hide_index=True, use_container_width=True, height=460, on_select="rerun",
                           selection_mode="single-row", key="fx_table", column_config={
                               "Assets ($bn)": st.column_config.NumberColumn(format="$%.2f bn"),
                               "Expense ratio": st.column_config.NumberColumn(format="%.2f%%"),
                               "Yield": st.column_config.NumberColumn(format="%.2f%%"),
                               "1-year change": st.column_config.NumberColumn(format="%+.1f%%"),
                               "Fund": st.column_config.TextColumn(width="large")})
        rows = sel.selection.rows if hasattr(sel, "selection") else []
        if rows:
            p = q(an.fund_profile, df.iloc[rows[0]].ticker)
            section(f"{p['ticker']} · {p['name']}",
                    f"{p['brand']} · {p['fund_group']} · {p['approach']} · #{p['rank_in_group_by_assets']} in its group by assets · as of {p['as_of']} ({p['source']})")
            tiles([("Assets", usd_bn(p["aum_usd_bn"]), "Total net assets"), ("Expense ratio", er(p["expense_ratio_pct"]), "Per year"),
                   ("Yield", pct(p["dividend_yield_pct"], 2), "Trailing distribution yield"),
                   ("1-year change", pct(p["change_1y_pct"]), "Price only, excludes distributions")])
            left, right = st.columns(2, gap="large")
            with left:
                section("Peers in the same group")
                st.dataframe(pd.DataFrame(p["group_peers"]).rename(columns={"ticker": "Ticker", "aum_usd_bn": "Assets ($bn)",
                                                                            "expense_ratio_pct": "Expense ratio"}),
                             hide_index=True, use_container_width=True)
            with right:
                section("Top holdings")
                if isinstance(p["top_holdings"], list):
                    st.dataframe(pd.DataFrame(p["top_holdings"]), hide_index=True, use_container_width=True)
                else:
                    st.markdown(f'<p class="gs-note">{esc(p["top_holdings"])}</p>', unsafe_allow_html=True)

# ---------------------------------------------------------------------------- Compare

elif page == "Compare":
    title("Compare funds", "Pick two to six funds to see them side by side, with how much their top holdings overlap.", SOURCE_LINE)
    picks = st.multiselect("Funds", list(F.ticker), default=["GPIX", "SPYI", "GPIQ", "QQQI"], max_selections=6,
                           format_func=lambda t: f"{t} · {F.set_index('ticker').name[t]}")
    if len(picks) < 2:
        st.info("Pick at least two funds.")
    else:
        cmp = q(an.compare_funds, picks)
        cf = pd.DataFrame(cmp["funds"])
        section("Side by side")
        side = cf.set_index("ticker")[["name", "brand", "fund_group", "approach", "aum_usd_bn", "expense_ratio_pct",
                                       "dividend_yield_pct", "change_1y_pct", "as_of"]].copy()
        for col, fmt in [("aum_usd_bn", "${:,.2f} bn"), ("expense_ratio_pct", "{:.2f}%"),
                         ("dividend_yield_pct", "{:.2f}%"), ("change_1y_pct", "{:+.2f}%")]:
            side[col] = side[col].map(lambda v, f=fmt: "—" if v is None or pd.isna(v) else f.format(v))
        side = side.rename(columns={"name": "Fund", "brand": "Brand", "fund_group": "Group", "approach": "Approach", "aum_usd_bn": "Assets",
                                    "expense_ratio_pct": "Expense ratio", "dividend_yield_pct": "Yield",
                                    "change_1y_pct": "1-year change", "as_of": "Figures as of"})
        st.dataframe(side.T.astype(str), use_container_width=True)
        left, right = st.columns(2, gap="large")
        with left:
            section("Yield versus fee", "Trailing distribution yield and expense ratio, per fund.")
            long = cf.melt(id_vars="ticker", value_vars=["dividend_yield_pct", "expense_ratio_pct"], var_name="measure", value_name="pct").dropna()
            long["measure"] = long.measure.map({"dividend_yield_pct": "Yield", "expense_ratio_pct": "Expense ratio"})
            show(alt.Chart(long).mark_bar(cornerRadiusEnd=3).encode(
                y=alt.Y("ticker:N", title=None), x=alt.X("pct:Q", title="% per year"), yOffset="measure:N",
                color=alt.Color("measure:N", scale=alt.Scale(domain=["Yield", "Expense ratio"], range=[NAVY, "#D4A24C"]),
                                legend=alt.Legend(orient="top", title=None)),
                tooltip=["ticker", "measure", alt.Tooltip("pct:Q", format=".2f")]), 60 + 50 * len(cf))
        with right:
            section("Price over time", "Month-end price rebased to 100. Excludes distributions.")
            perf = q(an.price_performance, picks, 36)
            if not perf.get("loaded"):
                st.markdown(f'<p class="gs-note">{esc(perf["note"])}</p>', unsafe_allow_html=True)
            else:
                pts = pd.DataFrame([{"ticker": s["ticker"], **p} for s in perf["series"] for p in s["points"]])
                pts["date"] = pd.to_datetime(pts.month + "-01")
                show(alt.Chart(pts).mark_line(strokeWidth=2).encode(
                    x=alt.X("date:T", title=None), y=alt.Y("index:Q", title=None, scale=alt.Scale(zero=False)),
                    color=alt.Color("ticker:N", legend=alt.Legend(orient="top", title=None)),
                    tooltip=["ticker", alt.Tooltip("month:N"), alt.Tooltip("index:Q", format=".1f")]), 280)
        section("Holdings overlap", "Sum of the smaller weight of each security two funds both hold, using top holdings only.")
        if cmp["overlap"]:
            st.dataframe(pd.DataFrame([{"Pair": f"{o['a']} / {o['b']}", "Overlap": o["overlap_weight_pct"],
                                        "Shared holdings": ", ".join(h["symbol"] for h in o["common_holdings"]) or "None"}
                                       for o in cmp["overlap"]]), hide_index=True, use_container_width=True,
                         column_config={"Overlap": st.column_config.NumberColumn(format="%.1f%%")})
        else:
            st.markdown('<p class="gs-note">Holdings are not loaded yet. Run <code>refresh.ps1</code> (or '
                        '<code>python -m gs_etf.cli refresh</code>) to fetch them.</p>', unsafe_allow_html=True)

# ---------------------------------------------------------------------------- Holdings

elif page == "Holdings":
    title("Look-through holdings", "The securities Goldman Sachs ETFs own the most of in total: each holding's weight "
          "in a fund times the fund's assets, summed across funds.", SOURCE_LINE)
    grp = st.selectbox("Fund group", ["All groups"] + config.GROUPS, key="lt_grp")
    lt = q(an.lookthrough_holdings, 25, None if grp == "All groups" else grp)
    if not lt.get("loaded"):
        st.info("Holdings are not loaded yet. Run `refresh.ps1` (or `python -m gs_etf.cli refresh`) on a machine with "
                "internet access to fetch each fund's top holdings, then reload this page.")
    else:
        d = pd.DataFrame(lt["results"])
        d["label"] = d.exposure_usd_bn.map(usd_bn)
        d["name_s"] = d.apply(lambda r: f"{r['name']} ({r.symbol})", axis=1)
        section("Largest combined holdings", lt["note"] + f" Holdings loaded for {lt['funds_with_holdings']} funds.")
        hbar(d, "name_s", "exposure_usd_bn", "label", alt.value(NAVY),
             [alt.Tooltip("name_s:N", title="Security"), alt.Tooltip("label:N", title="Held"),
              alt.Tooltip("funds_holding:Q", title="Funds"), alt.Tooltip("fund_list:N", title="Which funds")], 40 + 24 * len(d))

# ---------------------------------------------------------------------------- Ask the analyst

elif page == "Ask the analyst":
    title("Ask the analyst", "Ask about Goldman Sachs ETFs in plain English: size, fees, yields, groups, overlap and the Innovator deal.",
          "Answers use only the loaded data and give the as-of date of each figure. Open <i>Show working</i> under an "
          "answer to see every data lookup behind it.")
    try:
        client = make_client()
    except Exception as exc:  # no SDK or no credentials
        st.warning("Chat needs Anthropic credentials. Run `ant auth login`, or put `ANTHROPIC_API_KEY=sk-ant-...` in a "
                   f"`.env` file in this folder, then refresh this page. ({type(exc).__name__})")
        st.stop()

    st.session_state.setdefault("api_messages", [])
    st.session_state.setdefault("transcript", [])

    def render_tool(call: dict):
        r = call["result"]
        args = ", ".join(f"{k}={v!r}" for k, v in call["input"].items())
        st.markdown(f"`{call['name']}({args})`")
        if "error" in r:
            st.caption(f"Returned an error: {r['error']}")
            return
        for key in ("results", "groups", "funds", "series"):
            val = r.get(key)
            if isinstance(val, list) and val and isinstance(val[0], dict):
                t = pd.DataFrame(val)
                t = t[[c for c in t.columns if not t[c].map(lambda x: isinstance(x, (list, dict))).any()]]
                st.dataframe(t.head(25), hide_index=True, use_container_width=True)
                return
        st.json(r, expanded=False)

    for msg in st.session_state.transcript:
        with st.chat_message(msg["role"]):
            st.markdown(md_safe(msg["text"]))
            if msg.get("tools"):
                with st.expander(f"Show working ({len(msg['tools'])} data lookup{'s' if len(msg['tools']) != 1 else ''})"):
                    for call in msg["tools"]:
                        render_tool(call)

    asked = sum(1 for m in st.session_state.transcript if m["role"] == "user")
    question = None
    if not st.session_state.transcript:
        section("Try one of these")
        for i, s in enumerate(SUGGESTIONS):
            if st.button(s, key=f"sug{i}"):
                question = s
    typed = st.chat_input("Ask about Goldman Sachs ETFs…", disabled=asked >= MAX_QUESTIONS)
    question = typed or question
    if asked >= MAX_QUESTIONS:
        st.caption(f"This session has reached its {MAX_QUESTIONS}-question limit. Reload the page to start again.")

    if question:
        st.session_state.transcript.append({"role": "user", "text": question})
        with st.chat_message("user"):
            st.markdown(md_safe(question))
        st.session_state.api_messages.append({"role": "user", "content": question})
        with st.chat_message("assistant"):
            box, text, calls = st.empty(), "", []
            status = st.status("Looking up the data…", expanded=False)
            try:
                for ev in stream_turn(client, ETFTools(connect_ro(DB_PATH)), st.session_state.api_messages, DEFAULT_MODEL):
                    if ev["type"] == "text":
                        text += ev["text"]
                        box.markdown(md_safe(text))
                    elif ev["type"] == "tool":
                        calls.append(ev)
                        status.update(label=f"Looked up {len(calls)} thing{'s' if len(calls) != 1 else ''}…")
                    elif ev["type"] == "stopped":
                        text += ("\n\n" if text else "") + ev["text"]
                        box.markdown(md_safe(text))
            except Exception as exc:
                text += f"\n\nThe request failed: {type(exc).__name__}: {exc}"
                box.markdown(md_safe(text))
            status.update(label=f"Done · {len(calls)} data lookup{'s' if len(calls) != 1 else ''}", state="complete")
        st.session_state.transcript.append({"role": "assistant", "text": text, "tools": calls})
        st.rerun()
