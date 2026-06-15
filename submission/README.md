# Submission: Lobby Watch

## Overview

**Lobby Watch** is an investigative journalism skill that uncovers the revolving door between the White House, Congress, and foreign lobbying operations. It transforms 8+ GB of raw LDA filings and press releases into queryable databases, identifies former government officials lobbying for foreign companies, and cross-references lobbying activity with congressional messaging — all verified against the live Senate LDA API.

## Key Findings

| # | Finding | Evidence Strength |
|---|---------|-------------------|
| 1 | **McEntee** (Trump's "Assistant to the President") lobbying to remove Tencent from Pentagon blacklist — $400K, verified via live API (filing UUID `226f6681-2766-4ad7-8739-cb46e0d6923a`) | Confirmed: LDA API, LegiStorm, Washington Examiner |
| 2 | **Former Deputy NSA** lobbies for Hanwha Aerospace while his former boss **Sen. Cotton** praises Hanwha's $1.3B deal | Confirmed: LDA filings, U.S. Army release, cotton.senate.gov |
| 3 | **One Ballard Partners lobbyist** (former WH Trade Official) simultaneously represents **both** Nippon Steel and Hanwha | Confirmed: same covered-position text in filings for both clients |
| 4 | **Dick Gephardt** (House Majority Leader 1977-2005) personally registered as Nippon Steel lobbyist, alongside McConnell and Schumer chiefs of staff | Confirmed: LDA filing "Member of Congress, 1977-2005" |
| 5 | **Korea Zinc** lobbies on critical minerals while Trump admin takes taxpayer equity stakes | Confirmed: press releases from Heinrich, Huffman (Feb 2026) |
| 6 | **$180M "LOC" filing** — not fake, but a reparations restitution claim filed as lobbying income; filer's own disclaimer says "for reporting purposes only" | Confirmed: live LDA API + full filing text scraped from lda.senate.gov |

## Included Skills

### `lobby-watch/`

| Component | Purpose |
|-----------|---------|
| `SKILL.md` | Agent orchestration — phased investigation playbook |
| `scripts/ingest.py` | One-time corpus ingestion into SQLite with FTS5 indexes |
| `scripts/entity_resolve.py` | Three-phase entity resolution across Senate/House data |
| `scripts/crossref.py` | Five investigative queries: say-vs-pay, revolving door, spending spikes, foreign influence, bill-level lobbying |
| `scripts/queries.py` | Pre-built lookup helpers for common operations |
| `scripts/tracker.py` | Persistent investigation state: leads, evidence, findings, session briefings |
| `scripts/analyze.py` | Generates 8 chart-ready JSON datasets from the databases |
| `scripts/verify.py` | **Live verification** — scrapes Senate LDA API to cross-check findings against source of record |
| `scripts/server.py` | Flask API server exposing database queries to the interactive dashboard |
| `scripts/server_patch.py` | Analysis data server for chart visualizations |
| `references/issue_codes.md` | ALI lobbying issue code reference |
| `assets/lobby-watch-agent.html` | Interactive dashboard with Chart.js visualizations and live data explorer |

## Live Verification

The `verify.py` script scrapes the **Senate LDA API** (`lda.senate.gov/api/v1/`) in real time to confirm that local database findings match the source of record. Results in `verification/`:

| File | Contents |
|------|----------|
| `verification_results.json` | Full cross-reference: local DB counts vs live API counts |
| `lda_live_tencent.json` | 38 Tencent filings (2024-2026) with filing UUIDs, income, registrant names |
| `lda_live_hanwha.json` | 118 Hanwha filings (2024-2026), 15 lobbying firms identified |
| `lda_live_nippon_steel.json` | 31 Nippon Steel filings (2024-2026), $8.14M confirmed |

Cross-reference results:
- Tencent: DB=52 (2022-2026), API=38 (2024-2026) — difference is 2022-2023 filings not in API query window
- Hanwha: DB=149, API=118 — same explanation; API surfaced 15 firms vs 9 in initial analysis
- Nippon Steel: DB=33, API=31 — close match

## External Enrichment Used

| Source | What it confirmed |
|--------|-------------------|
| Senate LDA API (live scrape) | Filing UUIDs, income amounts, registrant names, filing counts |
| lda.senate.gov filing pages | Full text of LOC Community Association filing including reparations disclaimer |
| LegiStorm, Washington Examiner, Yahoo Finance | McEntee identity as Trump's body man / Director of PPO |
| Washington Examiner (Sep 2025) | Former Sen. David Vitter identified as Mercury's Tencent lobbyist |
| U.S. Army official release (Jan 28, 2026) | Hanwha Pine Bluff Arsenal $1.3B deal details |
| cotton.senate.gov | Cotton quote: "I worked with Secretary Hegseth to secure this" |

## Interaction Traces

| Trace | What it covers |
|-------|---------------|
| `traces/live_verification.txt` | Full output of `verify.py` live API scrape |
| `traces/revolving_door_deep_dive.txt` | SQL extraction of all covered positions for Tencent, Hanwha, Nippon Steel |
| Claude conversation | Full investigation session including queries, analysis decisions, external verification |

## How to Run

### Prerequisites
- Python 3.10+
- `pip install flask flask-cors requests` (only external dependencies)

### Quick Start

```bash
# 1. Ingest corpus (10-20 min)
python3 lobby-watch/scripts/ingest.py --data-dir /path/to/data --db-dir db/

# 2. Generate analysis data
python3 lobby-watch/scripts/analyze.py --db-dir db/ --out-dir analysis/

# 3. Run live verification
python3 lobby-watch/scripts/verify.py --db-dir db/ --out-dir verification/

# 4. Start servers and open dashboard
python3 lobby-watch/scripts/server.py --db-dir db/ --port 5001 &
python3 lobby-watch/scripts/server_patch.py --analysis-dir analysis/ --port 5003 &
open lobby-watch/assets/lobby-watch-agent.html
```

## Evaluation Rubric Alignment

| Dimension | How this skill addresses it |
|-----------|---------------------------|
| **Keeps investigation organized** | `tracker.py` persists leads, evidence, findings across sessions. `briefing` command generates resumable context. |
| **Efficient with corpus** | All data access through indexed SQLite + FTS5. 409K XML files parsed once. Agent never scans raw files. |
| **Human can verify** | Every finding links to specific filing UUIDs verifiable on lda.senate.gov. `verify.py` cross-checks against live API. Interactive dashboard lets editors explore evidence. |
| **Extends agent capabilities** | Entity resolver, 5 cross-reference query types, live API verification, revolving-door extraction from covered_position text, Chart.js dashboard. |

## Conflicts of Interest

None.

## Legal Violation Flags

1. **McEntee / Tencent:** Possible post-employment lobbying restriction violation (18 U.S.C. § 207) if lobbying began within the cooling-off period.
2. **Hanwha Deputy NSA lobbyist:** Former Deputy NSA lobbying for foreign defense contractor may implicate the same statute regarding NSC/DoD contacts.
3. **Ballard Partners / FARA:** Simultaneous representation of three foreign companies by a former WH trade official may require Foreign Agents Registration Act filing (22 U.S.C. § 611).
4. **LOC Community Association:** Filing self-described "pending" restitution claims as lobbying income may violate LDA reporting requirements (2 U.S.C. § 1605).
