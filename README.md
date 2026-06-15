# 🔍 LobbyWatch: The Revolving Door to Foreign Influence

**An AI-powered investigative journalism skill uncovering how former White House officials, senators, and congressional staff lobby for foreign companies targeting U.S. policy.**

Built for the [GAIN Agentic Investigation Challenge](https://www.gainconference.org/) · Northwestern University, 2026

---

## For Reviewers

**Option A — Read the findings (no setup):**
- [`submission/findings_report.md`](submission/findings_report.md) — 6 findings with specific filing UUIDs, verified against the live Senate LDA API
- Open [`submission/scientific_addendum.html`](submission/scientific_addendum.html) in any browser — statistical analysis with Pearson correlations, chi-square tests, HHI concentration, and revolving door rate comparisons
- Open [`submission/lobby-watch/assets/lobby-watch-agent.html`](submission/lobby-watch/assets/lobby-watch-agent.html) in a browser — interactive dashboard with pre-computed charts (no server needed for findings/analysis tabs)

**Option B — Run the full interactive dashboard:**
```bash
pip install flask flask-cors requests
cd submission
python3 lobby-watch/scripts/ingest.py --data-dir /path/to/data --db-dir db/
python3 lobby-watch/scripts/analyze.py --db-dir db/ --out-dir analysis/
python3 lobby-watch/scripts/server.py --db-dir db/ --port 5001 &
python3 lobby-watch/scripts/server_patch.py --analysis-dir analysis/ --port 5003 &
open lobby-watch/assets/lobby-watch-agent.html
```

**Option C — Verify against live Senate LDA API:**
```bash
python3 lobby-watch/scripts/verify.py --db-dir db/ --out-dir verification/
```

---

## Key Findings

| # | Finding | Spend | Evidence |
|---|---------|-------|---------|
| 1 | **McEntee** (Trump's "Assistant to the President") lobbies to delist Tencent from Pentagon blacklist | $7.25M | Filing UUID [`226f6681`](https://lda.senate.gov/filings/public/filing/226f6681-2766-4ad7-8739-cb46e0d6923a/print/) verified via live API |
| 2 | **Former Deputy NSA** lobbies for Hanwha while his former boss **Sen. Cotton** praises their $1.3B deal | $7.55M | 149 filings, 15 firms, confirmed via U.S. Army release |
| 3 | **One Ballard Partners lobbyist** (former WH Trade Official) simultaneously represents **both** Nippon Steel and Hanwha | $20M+ | Same covered-position in filings for both clients |
| 4 | **Dick Gephardt** (House Majority Leader 1977–2005) personally registered as Nippon Steel lobbyist | $8.17M | LDA filing: "Member of Congress, 1977-2005" |
| 5 | **Korea Zinc** lobbies on critical minerals while receiving taxpayer equity stakes | $4.49M | Congressional inquiry Feb 2026 |
| 6 | **$180M filing** — reparations restitution claims filed as lobbying income; filer disclaims "for reporting purposes only" | $180M | Verified on live LDA API, full filing text scraped |

---

## Skill Architecture
## Statistical Analysis

| Test | Purpose | Key Result |
|------|---------|------------|
| Pearson correlation | Lobbying spend ↔ press mentions | Per-company r and p-values |
| Chi-square | Party distribution across companies | χ² with significance |
| Revolving door rate | Foreign vs domestic use of former officials | Rate ratio |
| HHI | Lobbying firm concentration per client | Competitive vs concentrated |

See [`scientific_addendum.html`](submission/scientific_addendum.html) for full results.

## Rubric Alignment

| Dimension | Implementation |
|-----------|---------------|
| **Keeps investigation organized** | `tracker.py` persists leads, evidence, findings across sessions |
| **Efficient with corpus** | SQLite + FTS5 indexing; agent never scans raw files |
| **Human can verify** | Every finding links to a filing UUID on lda.senate.gov; `verify.py` cross-checks live API |
| **Extends agent capabilities** | Entity resolver, 5 cross-reference queries, live API verification, statistical testing, interactive dashboard |

## Legal Flags

1. **McEntee/Tencent** — Possible 18 U.S.C. § 207 violation (post-employment lobbying)
2. **Hanwha Deputy NSA** — Former Deputy NSA lobbying for foreign defense contractor
3. **Ballard Partners** — Former WH trade official representing multiple foreign principals (FARA)
4. **LOC filing** — Self-described "pending" income reported as lobbying income (LDA § 1605)

---

**Author:** Arti Ramanathan · M.A. Emerging Media Studies, Boston University

**License:** MIT (code). Underlying data is public record.
