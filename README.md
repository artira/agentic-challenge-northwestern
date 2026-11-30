# LobbyWatch: The Revolving Door to Foreign Influence

**An AI-powered investigative journalism skill uncovering how former White House officials, senators, and congressional staff lobby for foreign companies targeting U.S. policy.**

Built for the GAIN Agentic Investigation Challenge, Northwestern University, 2026

---

## For Reviewers

**Option A - Read findings (no setup):**
- submission/findings_report.md - 6 findings with filing UUIDs verified against live Senate LDA API
- Open submission/stats_appendix.html in browser - 10 statistical significance tests
- Open submission/graphs/index.html - gallery of 7 interactive D3.js network graphs
- Open submission/network.html - full combined influence network

**Option B - Run interactive dashboard:**
```
pip install flask flask-cors requests
cd submission
python3 lobby-watch/scripts/ingest.py --data-dir /path/to/data --db-dir db/
python3 lobby-watch/scripts/analyze.py --db-dir db/ --out-dir analysis/
python3 lobby-watch/scripts/server.py --db-dir db/ --port 5001 &
python3 lobby-watch/scripts/server_patch.py --analysis-dir analysis/ --port 5003 &
open lobby-watch/assets/lobby-watch-agent.html
```

**Option C - Verify against live Senate LDA API:**
```
python3 lobby-watch/scripts/verify.py --db-dir db/ --out-dir verification/
```

---

## Key Findings

| # | Finding | Spend | Statistical Support |
|---|---------|-------|-------------------|
| 1 | McEntee (Trump's "Assistant to the President") lobbies to delist Tencent from Pentagon blacklist | $7.25M | Mann-Whitney p<0.001, Cohen's d=0.99 |
| 2 | Former Deputy NSA lobbies for Hanwha while Sen. Cotton praises their $1.3B deal | $7.55M | Negative correlation r=-0.684, p<0.001 |
| 3 | One Ballard Partners lobbyist reps BOTH Nippon Steel and Hanwha | $20M+ | Gini=0.755 vs 0.365 (different strategies) |
| 4 | Dick Gephardt personally registered as Nippon Steel lobbyist | $8.17M | Press skew: 69.8% Democrat, p=0.010 |
| 5 | Korea Zinc lobbies while receiving taxpayer equity stakes | $4.49M | Bootstrap CI: $295K-$462K per filing |
| 6 | $180M filing - reparations claims filed as lobbying income | $180M | Z-score=165.3 (extreme anomaly) |

---

## What Statistics Reveal Beyond Traditional Reporting

| Existing interpretation | Statistical evidence | Test |
|---|---|---|
| Foreign companies spend heavily | Per-filing intensity significantly higher: $80K vs $30K (p<0.001, d=0.99) | Mann-Whitney U |
| Revolving door is worse for foreign clients | NOT true by rate (17.5% vs 27.4%) - story is seniority, not frequency | Permutation test |
| Democrats drove the US Steel narrative | 69.8% Democrat is statistically non-random (p=0.010) | Binomial test |
| Companies lobby while being criticized | OPPOSITE: negative correlation - they lobby during quiet periods | Lag correlation |
| $180M filing is probably fake | z=165.3 but filing is real - filer disclaims as "pending" restitution | Z-score |
| Multiple firms retained | Structurally different: Nippon concentrated (Gini=0.755) vs Tencent distributed (0.365) | Gini coefficient |
| Trump deal caused press reaction | Confirmed significant: 0 to 9 mentions, p=0.003 | Event study |

---

## Interactive Network Graphs (graphs/)

| Graph | What it shows |
|-------|---------------|
| graphs/index.html | Gallery linking all 7 network graphs |
| graphs/democrat_network.html | Democratic members connected to foreign clients - which Democrats engage with which companies, through which lobbying firms |
| graphs/republican_network.html | Republican members connected to foreign clients - different engagement patterns around defense and trade |
| graphs/tencent_gov.html | Tencent influence infrastructure: firms, McEntee/Vitter, government entities targeted |
| graphs/hanwha_gov.html | Hanwha 15-firm operation: Deputy NSA/Cotton advisor, Armed Services/DOD/DOE connections |
| graphs/nippon_steel_gov.html | Nippon Steel: Akin Gump, Gephardt, McConnell/Schumer CoS targeting Commerce/USTR |
| graphs/korea_zinc_gov.html | Korea Zinc: Ballard/Mercury targeting natural resources and energy agencies |
| network.html | Combined network - all clients, firms, members, government entities |

Graph interactions: Click node to highlight connections. Double-click to reset. Toggle layers with checkboxes. Hover for details. Drag to rearrange. Scroll to zoom. Revolving door nodes color-coded by seniority (Executive=red, Senior Staff=orange, Committee=yellow).

---

## Dashboard (lobby-watch/assets/lobby-watch-agent.html)

| Tab | Contents |
|-----|----------|
| Overview | Headline stats, verified findings, 7 Chart.js charts (quarterly spend, press vs lobbying, revolving door, issues, party, firm market share) |
| Analysis | State-level engagement, top 25 spender year-over-year trends |
| Findings | Clickable cards with revolving-door details, timelines, legal flags |
| Explorer | Live database search: press releases, lobbying activities, client profiles, revolving door |

---

## Statistical Reports

| File | Contents |
|------|----------|
| stats_appendix.html | Publication-format appendix with 10 tests, key/null/novel finding annotations |
| stats_report.txt | Raw output from all statistical tests |
| scientific_addendum.html | Earlier statistical addendum with descriptive statistics |

---

## Full File Structure

```
submission/
  findings_report.md              Findings with evidence chains
  README.md                       Submission map
  setup.sh                        One-command pipeline
  stats_appendix.html             Statistical appendix (browser)
  stats_report.txt                Raw statistical output
  scientific_addendum.html        Scientific addendum
  network.html                    Combined influence network
  graphs/
    index.html                    Gallery page
    democrat_network.html         Dem members and foreign clients
    republican_network.html       GOP members and foreign clients
    tencent_gov.html              Tencent government infrastructure
    hanwha_gov.html               Hanwha government infrastructure
    nippon_steel_gov.html         Nippon Steel government infrastructure
    korea_zinc_gov.html           Korea Zinc government infrastructure
  analysis/                       Pre-computed chart data (8 JSON)
  verification/                   Live API verification results
  traces/                         Investigation session logs
  lobby-watch/
    SKILL.md                      Agent orchestration playbook
    scripts/
      ingest.py                   Corpus to SQLite + FTS5
      entity_resolve.py           Cross-chamber entity matching
      crossref.py                 5 investigative queries
      queries.py                  Pre-built lookups
      tracker.py                  Lead/evidence/finding tracker
      analyze.py                  Chart data generation
      verify.py                   Live Senate LDA API verification
      advanced_stats.py           10 statistical significance tests
      stats_appendix.py           Statistical appendix generator
      scientific_addendum.py      Scientific addendum generator
      network_graph.py            Combined D3 network graph
      focused_graphs.py           Per-party and per-client graphs
      addendum.py                 Visual addendum generator
      server.py                   Flask API for dashboard
      server_patch.py             Analysis data server
      chat_proxy.py               AI chat proxy
    assets/
      lobby-watch-agent.html      Interactive Chart.js dashboard
    references/
      issue_codes.md              ALI issue code reference
```

## 10 Statistical Tests

| # | Test | Key Result |
|---|------|------------|
| 1 | Permutation test (revolving door rate) | Not significant p=1.0 - rate lower but seniority higher |
| 2 | Mann-Whitney U (spending per filing) | p<0.001, Cohen's d=0.99 (large) |
| 3 | Bootstrap 95% CI (mean spending) | Korea Zinc widest; Tencent tightest |
| 4 | Lag correlation (lobbying predicts press?) | Nippon r=-0.498 p=0.031; Hanwha r=-0.684 p<0.001 |
| 5 | Z-score anomaly detection | LOC z=165.3; Nippon in top 15 3x |
| 6 | Cramer's V (party x company) | V=0.179 moderate association |
| 7 | Binomial test (party skew) | Nippon 69.8% Democrat p=0.010 |
| 8 | Gini coefficient (firm concentration) | Nippon 0.755 vs Tencent 0.365 |
| 9 | Event study (press spikes) | Trump deal p=0.003 significant |
| 10 | Network density | Data limitation - names blank |

## Live Verification

| Client | Local DB | Live API | Match |
|--------|----------|----------|-------|
| Tencent | 52 | 38 (2024-26) | Consistent |
| Hanwha | 149 | 118, 15 firms | Consistent |
| Nippon Steel | 33 | 31, $8.14M | Consistent |
| McEntee | 3 | 3 confirmed | Exact |

## Legal Flags

1. McEntee/Tencent - Possible 18 USC 207 violation (post-employment)
2. Hanwha Deputy NSA - Former Deputy NSA lobbying for foreign defense contractor
3. Ballard Partners/FARA - Former WH trade official repping multiple foreign principals
4. LOC filing - Self-described pending income reported as lobbying income


## Interaction Traces (traces/)

| File | Source | Supports |
|------|--------|----------|
| 01_investigation_log.md | Claude.ai session narrative | All findings — full decision log |
| 02_revolving_door_deep_dive.txt | SQL extraction | Findings 1-4 — covered positions |
| 03_advanced_stats.txt | advanced_stats.py | Statistical appendix (10 tests) |
| 04_live_verification.txt | verify.py | Live API cross-reference |
| 05_analysis_run.txt | analyze.py | Chart data generation |
| 06_tracker_status.txt | tracker.py | Investigation state |
| README.md | — | Maps traces to findings |

## Conflicts of Interest

None.

---

Author: Arti Ramanathan, M.A. Emerging Media Studies, Boston University

License: MIT (code). Underlying data is public record.

## Live Visualizations

Open directly in your browser — no download needed:

- [Network Graph — Full Influence Network](https://artira.github.io/agentic-challenge-northwestern/submission/network.html)
- [Network Graphs — Gallery (by party, by client)](https://artira.github.io/agentic-challenge-northwestern/submission/graphs/index.html)
- [Statistical Appendix — 10 Significance Tests](https://artira.github.io/agentic-challenge-northwestern/submission/stats_appendix.html)
- [Scientific Addendum](https://artira.github.io/agentic-challenge-northwestern/submission/scientific_addendum.html)
- [Interactive Dashboard](https://artira.github.io/agentic-challenge-northwestern/submission/lobby-watch/assets/lobby-watch-agent.html) (charts and findings work; Explorer tab requires local server)
