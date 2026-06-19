---
name: lobby-watch
description: >
  Investigative journalism skill for analyzing the relationship between congressional
  lobbying and legislative messaging. Use this skill when investigating lobbying
  disclosure data (Senate LDA, House LDA), congressional press releases, revolving-door
  lobbyists, foreign influence, lobbying spending spikes, or correlations between
  lobbying money and legislators' public statements. Triggers on any mention of
  lobbying, LDA filings, congressional press, campaign contributions, revolving door,
  K Street, or government influence.
---

# Lobby Watch: Congressional Lobbying Investigation Skill

An investigative toolkit that connects **who is paying** (lobbying filings) with **what legislators say** (press releases) to surface newsworthy patterns in federal influence campaigns.

## Architecture

```
lobby-watch/
├── SKILL.md              ← You are here. Orchestration instructions.
├── scripts/
│   ├── ingest.py         ← Builds SQLite databases from raw corpus (run once)
│   ├── entity_resolve.py ← Fuzzy-matches entities across Senate/House data
│   ├── crossref.py       ← Core investigative cross-reference queries
│   ├── queries.py        ← Pre-built lookup helpers for common operations
│   └── tracker.py        ← Investigation state: leads, evidence, findings
└── references/
    └── issue_codes.md    ← ALI lobbying issue code reference
```

## Getting Started

### Step 0: Ingest the corpus (one-time setup)

Before any analysis, build the SQLite databases. This takes raw JSON/XML off the
critical path so every subsequent query is fast SQL, not full-corpus scans.

```bash
python scripts/ingest.py --data-dir data/ --db-dir db/
```

This creates four databases:
- `db/press.db` — Press releases with FTS5 full-text search
- `db/senate.db` — Senate LDA filings, activities, lobbyists, contributions
- `db/house.db` — House LDA registrations and quarterly reports
- `db/investigation.db` — Investigation state tracker

The ingest typically takes 10–20 minutes for the full corpus. You can ingest
datasets individually with `--only press`, `--only senate`, `--only house`.

### Step 1: Resolve entities

The House and Senate data use different naming conventions for the same firms.
Run entity resolution to build a unified entity table:

```bash
python scripts/entity_resolve.py --db-dir db/
```

This writes match results to `db/entity_matches.json` for human review. Check
the `sample_matches` section — mismatches here contaminate everything downstream.

### Step 2: Orient with landscape queries

Before chasing specific leads, get the lay of the land:

```bash
# Who's spending the most?
python scripts/queries.py --db-dir db/ top_spenders --year 2025

# What issues attract the most lobbying?
python scripts/queries.py --db-dir db/ issue_landscape --year 2025

# How complete is the data?
python scripts/queries.py --db-dir db/ data_quality --year 2025
```

### Step 3: Run investigative queries

The five core cross-reference queries in `crossref.py`:

```bash
# "Say vs. Pay" — does a member's messaging align with lobbying targeting them?
python scripts/crossref.py --db-dir db/ --query say_vs_pay --member "Smith"

# Revolving door — former staffers now lobbying their old bosses
python scripts/crossref.py --db-dir db/ --query revolving_door

# Spending spikes — sudden surges in lobbying on specific issues
python scripts/crossref.py --db-dir db/ --query spending_spikes --year 2025

# Foreign influence — foreign entities in lobbying filings
python scripts/crossref.py --db-dir db/ --query foreign_influence

# Bill-level lobbying — who's lobbying on specific legislation?
python scripts/crossref.py --db-dir db/ --query bill_lobbying --bill "H.R. 1234"
```

Each query automatically logs leads to `db/investigation.db`.

### Step 4: Track findings

```bash
# Check investigation status
python scripts/tracker.py --db-dir db/ status

# Review leads by category
python scripts/tracker.py --db-dir db/ leads --category revolving_door --status open

# Attach evidence to a lead
python scripts/tracker.py --db-dir db/ add-evidence \
    --lead-id 1 \
    --source-db senate \
    --source-id "abc-123-uuid" \
    --text "Filing shows $2.4M income from XYZ Corp"

# Record a confirmed finding
python scripts/tracker.py --db-dir db/ add-finding \
    --lead-id 1 \
    --headline "Former staffer lobbies old committee on same bill" \
    --summary "..." \
    --confidence high

# Generate a session briefing (for resuming work later)
python scripts/tracker.py --db-dir db/ briefing

# Export findings report
python scripts/tracker.py --db-dir db/ export --format markdown
```

---

## Investigation Playbook

Follow this sequence for a thorough investigation. Each phase builds on the last.

### Phase 1: Landscape Scan (30 min)

Goal: understand what's in the data before hunting for stories.

1. Run `top_spenders` for each year to see who dominates
2. Run `issue_landscape` to see which policy areas get the most activity
3. Run `data_quality` to understand gaps — gaps themselves can be stories
4. Run `covered_positions` to see the scale of the revolving door
5. Note anything surprising and create initial leads via the tracker

### Phase 2: Revolving Door Audit (1–2 hours)

The revolving door is reliably newsworthy and the data supports it well.

1. Run `crossref.py --query revolving_door` to get the full list
2. Sort by total income — the highest-paid revolvers are the best leads
3. For each top hit, parse the `covered_position` text to identify:
   - Which member/committee/agency they served
   - Whether they now lobby the same entity
4. Cross-reference with press releases: does the former boss mention the
   lobbyist's current client? `search_press` with the client name.
5. Verify externally: check OpenSecrets, LinkedIn, and news archives.

### Phase 3: Say-vs-Pay Correlation (2–3 hours)

The hardest but most impactful query. For a given member:

1. Run `member_profile` to understand their press activity and top topics
2. Run `say_vs_pay` to find overlaps with lobbying targeting their chamber
3. For each hit, check temporal ordering:
   - Did the lobbying spike come *before* the press shift? (influence)
   - Did the press shift come *before* the lobbying? (signaling)
4. Run `client_profile` on the matching lobbying client
5. Check contribution data: did the client's lobbyists fund the member?
6. Document everything with evidence links in the tracker

### Phase 4: Foreign Influence Mapping (1 hour)

1. Run `crossref.py --query foreign_influence`
2. Aggregate by country — which nations have the most lobbying presence?
3. Cross-reference with FARA (external) for completeness
4. Search press releases for mentions of the countries/entities found
5. Check for members who both receive lobbying attention from foreign-linked
   clients AND issue press releases on related policy areas

### Phase 5: Bill-Level Deep Dives (1–2 hours)

Pick 3–5 specific bills that appear in both lobbying and press data:

1. Run `bill_lobbying` for each bill to see the full lobbying landscape
2. Run `search_press` with the bill number to see which members mention it
3. Compare: who's lobbying vs. who's talking, and what are they saying?
4. Check vote records (external: Congress.gov) — did messaging match votes?

---

## When Resuming a Session

At the start of each new session, run:

```bash
python scripts/tracker.py --db-dir db/ briefing
```

This generates a full summary of:
- Active leads and their current status
- Confirmed findings so far
- Dead leads (so you don't re-investigate them)
- Key resolved entities

Feed this briefing into context to avoid re-doing prior work.

---

## Efficiency Principles

This skill is designed to keep the expensive LLM budget on reasoning, not scanning:

1. **All data access through SQLite with indexes.** Never iterate raw JSON/XML in the agent loop.
2. **FTS5 for text search.** Press releases and lobbying descriptions are pre-indexed.
3. **Entity resolution is batch, not per-query.** Run once, reference everywhere.
4. **Pre-built queries for common operations.** The agent calls scripts, not writes SQL.
5. **The tracker persists state.** No re-briefing from scratch between sessions.

## Verification Principles

Every finding must trace back to source records:

1. **Evidence IDs link to specific filings.** Senate `filing_uuid`, House `file_id`, press release `id`.
2. **The tracker records provenance.** Each evidence record says which database and which record.
3. **Cross-dataset claims require cross-dataset evidence.** A "say vs. pay" finding needs both a press release ID and a lobbying filing UUID.
4. **The export command produces an auditable report.** An editor can trace each claim.

## External Enrichment

For findings that clear the initial bar, validate with external sources:

- **Congress.gov API** — bill text, vote records, committee assignments. Join on `bioguide_id`.
- **FEC data** — campaign finance to validate lobbyist contribution claims.
- **FARA filings** — foreign agent registrations to complement `foreign_entities`.
- **OpenSecrets** — lobbying profiles for cross-validation.
- **Federal Register API** — regulatory outcomes of lobbied rules.
- **LinkedIn / news archives** — for revolving-door position verification.

## Known Issues

- `entity_resolve.py` Phase 1 (Senate ID matching) runs slowly on the full corpus due to per-row SQL queries. For initial investigation, skip entity resolution and proceed directly to queries. Entity resolution can be run overnight if cross-chamber reconciliation is needed.
- Lobbyist names are blank in many Senate LDA records, preventing automated network density analysis. The covered_position field is populated even when names are missing, so revolving-door analysis works but shared-lobbyist detection requires manual verification.


## Additional Scripts (added during investigation)

| Script | Purpose |
|--------|---------|
| analyze.py | Generates 8 chart-ready JSON datasets from databases |
| verify.py | Scrapes live Senate LDA API to cross-check findings |
| advanced_stats.py | 10 statistical significance tests (permutation, Mann-Whitney, bootstrap CI, lag correlation, z-score, chi-square, binomial, Gini, event study, network density) |
| network_graph.py | Generates combined D3.js force-directed influence network |
| focused_graphs.py | Generates per-party and per-client government entity network graphs |
| server.py | Flask API exposing database queries to the interactive dashboard |
| stats_appendix.py | Generates publication-format statistical appendix HTML |
| assets/lobby-watch-agent.html | Interactive dashboard with Chart.js visualizations |

## Known Issues

- entity_resolve.py Phase 1 runs slowly on the full corpus. Skip it for initial investigation.
- Lobbyist names are blank in many Senate LDA records. covered_position field is populated even when names are missing.

---

## Additional Scripts

These scripts were developed during the investigation and extend the core skill:

| Script | Purpose |
|--------|---------|
| `analyze.py` | Generates 8 chart-ready JSON datasets from databases |
| `verify.py` | Scrapes live Senate LDA API to cross-check findings |
| `advanced_stats.py` | 10 statistical significance tests |
| `network_graph.py` | Combined D3.js influence network graph |
| `focused_graphs.py` | Per-party and per-client government entity graphs |
| `server.py` | Flask API for interactive dashboard |
| `stats_appendix.py` | Publication-format statistical appendix |
| `assets/lobby-watch-agent.html` | Interactive Chart.js dashboard |

## Known Issues

- `entity_resolve.py` Phase 1 runs slowly on the full corpus. Skip for initial investigation — all core queries work without it.
- Lobbyist names are blank in many Senate LDA records. The `covered_position` field is populated even when names are missing.
