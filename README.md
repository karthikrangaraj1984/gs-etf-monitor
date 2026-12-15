# Goldman Sachs ETF Monitor

A standalone data agent and dashboard for **Goldman Sachs Asset Management's US-listed ETFs**. It covers 68 funds, about $104bn: the 48 Goldman Sachs-branded funds (about $69bn) and the 20 NEOS funds (about $35bn), which Goldman acquired with NEOS Investments on 2 December 2026. Every page and tool can show all brands or one. It answers questions about size, fees, yields, fund groups, active against index-based funds, holdings overlap and look-through exposure. It also places the range against Goldman's wider ETF business, which grew after the April 2026 purchase of Innovator Capital Management (171 defined-outcome ETFs, about $31bn).

![Architecture: public data, loaders, SQLite store, one analytics layer, four front ends](docs/architecture.png)

It ships three front ends on one set of tools:

| Front end | Use |
|---|---|
| **Streamlit dashboard** (`app.py`) | Overview, Fund explorer, Compare, Holdings, and an *Ask the analyst* chat |
| **Claude agent** (`python -m gs_etf.agent`) | A command-line chat that answers in plain English and cites a date and source for every figure |
| **MCP server** (`python -m gs_etf.server`) | The same tools in Claude Desktop or Claude Code |

## Questions it answers

- How big is Goldman's ETF range, by brand, how concentrated is it, and what does the average dollar pay?
- How much sits in active funds against index-based funds, and how do their fees compare?
- How large are the GPIX and GPIQ premium income funds next to the core ActiveBeta and MarketBeta funds?
- Which fixed income ETFs cost 0.15% or less? Which funds have the highest yield?
- How much do two funds' top holdings overlap? Which companies do Goldman ETFs own the most of in total?
- How does the own-brand range compare with the Innovator business Goldman acquired?

## Dashboard pages

| Page | What it shows |
|---|---|
| **Overview** | A one-line takeaway, headline tiles, assets by fund group, active against index-based, the ten largest funds, and cost against size |
| **Fund explorer** | Every fund, filtered by group, approach and fee. Select a row to see the fund's figures, its peers and its top holdings |
| **Compare** | Two to six funds side by side: yield against fee, price over time, and holdings overlap |
| **Holdings** | Look-through: each holding's weight times its fund's assets, summed across funds |
| **Ask the analyst** | Chat with Claude using the same tools as the MCP server. *Show working* lists every lookup |

## Quick start (Windows)

```powershell
.\setup.ps1        # venv, packages, database from the bundled snapshot
.\refresh.ps1      # optional: live assets, fees, prices and top holdings from Yahoo Finance
.\run_app.bat      # opens http://localhost:8501
```

macOS or Linux:

```bash
python -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt
python -m gs_etf.cli init
python -m gs_etf.cli refresh          # optional, needs internet access
python -m streamlit run app.py
```

**The chat needs Anthropic credentials.** Run `ant auth login`, or put `ANTHROPIC_API_KEY=sk-ant-...` in a `.env` file in this folder. The `.env` file is git-ignored. The other pages work without credentials. The agent uses `claude-opus-5-5` with adaptive thinking at `medium` effort. Set `GS_ETF_AGENT_MODEL` or `GS_ETF_AGENT_EFFORT` to change these. Each browser session is limited to 30 questions.

## Command line

```bash
python -m gs_etf.cli status                           # what is loaded and how fresh it is
python -m gs_etf.cli summary                          # headline figures and firm facts
python -m gs_etf.cli groups --by approach             # active vs index-based
python -m gs_etf.cli funds --group "Fixed income" --sort expense_ratio
python -m gs_etf.cli fund GPIX
python -m gs_etf.agent -q "Compare GPIX and GPIQ"     # ask Claude
```

## Tools (agent and MCP)

| Tool | Returns |
|---|---|
| `data_status` | Funds loaded, the source and date of each figure, and whether prices and holdings are loaded |
| `franchise_summary` | Total assets, asset-weighted fee, active share, premium income share, concentration, and firm facts (Innovator, NEOS, total ETF assets) |
| `group_breakdown` | Assets, fund count, share and weighted fee by fund group or by approach |
| `list_funds` | A screen by group, approach, minimum assets, maximum fee or minimum yield, sorted by assets, fee, yield or 1-year change |
| `fund_profile` | One fund: its figures, its rank in its group, its peers, and its top holdings and sectors once loaded |
| `compare_funds` | Two to six funds side by side, with pairwise holdings overlap |
| `holdings_overlap` | The shared top holdings of two funds, and the overlap weight |
| `lookthrough_holdings` | The largest securities held across all funds |
| `price_performance` | Month-end prices rebased to 100 |

### Add it to Claude Desktop

Merge `claude_desktop_config.example.json` into your `claude_desktop_config.json` and change the paths.

## Data

```
data/seed/funds_snapshot.csv   48 Goldman Sachs funds: assets, expense ratio, yield, 1-year change (snapshot, 26 Oct 2026)
data/seed/neos_snapshot.csv    20 NEOS funds, same columns (snapshot, 13 Dec 2026)
data/seed/franchise.csv        firm facts from Goldman's releases of 2 Apr 2026 (Innovator) and 2 Dec 2026 (NEOS)
config/fund_groups.csv         fund group and active / index-based, per ticker (this project's own classification)
        │ init
        ▼
data/gs_etf.sqlite   funds · franchise · prices · holdings · sectors · load_log
        ▲
        │ refresh (yfinance): live assets and fees, 3 years of month-end prices, top holdings, sector weights
```

**Rules that matter for the numbers:**
- **Every figure has a date and a source.** Fund rows record whether a value came from the snapshot or from Yahoo Finance, and when. Firm facts come from Goldman's press release and are never added to fund totals.
- **Snapshot.** The bundled figures come from the [stockanalysis.com list of Goldman Sachs ETFs](https://stockanalysis.com/etf/provider/goldman-sachs/), as of 26 October 2026. Run `refresh` for current values.
- **1-year change** is the price change. It excludes distributions, so it understates total return for income and bond funds.
- **Holdings** are each fund's published top holdings, usually ten, so overlap and look-through are lower bounds.
- **Fund groups and approach** are this project's own classification, not Goldman's official categories. Premium income funds count as active because their option overlay is actively managed. Edit `config/fund_groups.csv` and re-run `init` to change them.
- **Scope.** US ETFs under the Goldman Sachs and NEOS brands are included. Innovator funds appear only as firm totals; mutual funds and UCITS funds are out of scope.
- **Different dates.** The Goldman Sachs and NEOS snapshots were taken on different days (26 Oct and 13 Dec 2026). The "Data as of" bar shows both, and `refresh` brings both up to date.

This is factual analysis of public data, not investment advice. It is not affiliated with or endorsed by Goldman Sachs.

## Tests

```bash
python -m pytest -q
```

The tests cover the analytics on the bundled snapshot and on made-up holdings, every agent tool, and the agent loop with a scripted Claude. They also run every dashboard page headless with Streamlit's `AppTest`, including the chat. None of them need network access or an API key.

## Project layout

```
app.py                 Streamlit dashboard
gs_etf/config.py       paths, snapshot date, groups
gs_etf/store.py        SQLite schema and snapshot loader
gs_etf/refresh.py      live refresh from Yahoo Finance (optional)
gs_etf/analytics.py    the questions: one function per tool
gs_etf/agent.py        Claude agent loop (Messages API, streaming, tool use)
gs_etf/server.py       MCP server
gs_etf/cli.py          command line
```
