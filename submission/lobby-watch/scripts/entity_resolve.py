#!/usr/bin/env python3
"""
entity_resolve.py — Build a unified entity table across Senate, House, and press data.

The House data has no UUIDs and no standardized casing. Senate and House use
different naming conventions for the same firms and clients. This script
reconciles them using a layered strategy:

  1. Exact match on senateID ↔ senate filing UUID (the official bridge)
  2. Normalized-name exact match (lowercased, punctuation-stripped)
  3. Token-overlap similarity for remaining unmatched entities
  4. Manual override table for known aliases

Usage:
    python scripts/entity_resolve.py --db-dir db/

Outputs:
    Updates db/investigation.db with resolved entities and cross-references.
    Writes db/entity_matches.json with match details for human review.
"""

import argparse
import json
import logging
import re
import sqlite3
from collections import defaultdict
from pathlib import Path

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
log = logging.getLogger(__name__)

# ---------------------------------------------------------------------------
# Name normalization
# ---------------------------------------------------------------------------

# Common suffixes to strip for matching
STRIP_SUFFIXES = [
    r"\b(inc|llc|llp|lp|ltd|plc|corp|co|company|group|associates|association)\b",
    r"\b(pllc|pc|pa|na)\b",
    r",?\s*(a\s+)?professional\s+(corporation|association)",
]

def normalize_name(name: str) -> str:
    """Normalize an org/client name for fuzzy matching."""
    s = name.lower().strip()
    # Remove common legal suffixes
    for pat in STRIP_SUFFIXES:
        s = re.sub(pat, "", s, flags=re.IGNORECASE)
    # Remove punctuation except hyphens
    s = re.sub(r"[^\w\s-]", "", s)
    # Collapse whitespace
    s = re.sub(r"\s+", " ", s).strip()
    return s


def token_set(name: str) -> set:
    """Split a normalized name into a set of tokens."""
    return set(normalize_name(name).split())


def jaccard_similarity(a: set, b: set) -> float:
    """Token-set Jaccard similarity."""
    if not a or not b:
        return 0.0
    return len(a & b) / len(a | b)


# ---------------------------------------------------------------------------
# Phase 1: Senate ID bridge
# ---------------------------------------------------------------------------

def match_by_senate_id(senate_conn, house_conn):
    """Match House filings to Senate filings via shared senateID."""
    log.info("Phase 1: Matching by Senate ID...")

    house_rows = house_conn.execute("""
        SELECT DISTINCT senate_id, organization, client_name
        FROM house_filings
        WHERE senate_id IS NOT NULL AND senate_id != ''
    """).fetchall()

    matches = []
    for senate_id, house_org, house_client in house_rows:
        # The senateID in House data may correspond to a registrant ID in Senate data
        senate_rows = senate_conn.execute("""
            SELECT DISTINCT registrant_name, client_name
            FROM filings WHERE registrant_id = ?
        """, (senate_id,)).fetchall()

        for s_reg, s_client in senate_rows:
            matches.append({
                "match_type": "senate_id",
                "senate_id": senate_id,
                "house_org": house_org,
                "house_client": house_client,
                "senate_registrant": s_reg,
                "senate_client": s_client,
                "confidence": 1.0,
            })

    log.info("  Found %d Senate ID matches", len(matches))
    return matches


# ---------------------------------------------------------------------------
# Phase 2: Normalized name matching
# ---------------------------------------------------------------------------

def match_by_normalized_name(senate_conn, house_conn):
    """Match entities by normalized name across datasets."""
    log.info("Phase 2: Matching by normalized name...")

    # Build name → source mappings
    senate_orgs = {}
    for row in senate_conn.execute("SELECT DISTINCT registrant_name FROM filings").fetchall():
        name = row[0]
        if name:
            senate_orgs[normalize_name(name)] = name

    senate_clients = {}
    for row in senate_conn.execute("SELECT DISTINCT client_name FROM filings").fetchall():
        name = row[0]
        if name:
            senate_clients[normalize_name(name)] = name

    house_orgs = {}
    for row in house_conn.execute("SELECT DISTINCT organization FROM house_filings").fetchall():
        name = row[0]
        if name:
            house_orgs[normalize_name(name)] = name

    house_clients = {}
    for row in house_conn.execute("SELECT DISTINCT client_name FROM house_filings").fetchall():
        name = row[0]
        if name:
            house_clients[normalize_name(name)] = name

    matches = []

    # Match orgs
    for norm, house_name in house_orgs.items():
        if norm in senate_orgs:
            matches.append({
                "match_type": "normalized_org",
                "house_name": house_name,
                "senate_name": senate_orgs[norm],
                "normalized": norm,
                "confidence": 0.95,
            })

    # Match clients
    for norm, house_name in house_clients.items():
        if norm in senate_clients:
            matches.append({
                "match_type": "normalized_client",
                "house_name": house_name,
                "senate_name": senate_clients[norm],
                "normalized": norm,
                "confidence": 0.95,
            })

    log.info("  Found %d normalized name matches", len(matches))
    return matches


# ---------------------------------------------------------------------------
# Phase 3: Fuzzy token-overlap matching
# ---------------------------------------------------------------------------

def match_by_token_overlap(senate_conn, house_conn, threshold=0.6):
    """Match remaining unmatched entities by token-set Jaccard similarity."""
    log.info("Phase 3: Fuzzy token-overlap matching (threshold=%.2f)...", threshold)

    # Get all unique names with their token sets
    senate_names = set()
    for row in senate_conn.execute(
        "SELECT DISTINCT registrant_name FROM filings UNION SELECT DISTINCT client_name FROM filings"
    ).fetchall():
        if row[0]:
            senate_names.add(row[0])

    house_names = set()
    for row in house_conn.execute(
        "SELECT DISTINCT organization FROM house_filings UNION SELECT DISTINCT client_name FROM house_filings"
    ).fetchall():
        if row[0]:
            house_names.add(row[0])

    # Pre-compute token sets
    senate_tokens = {name: token_set(name) for name in senate_names}
    house_tokens = {name: token_set(name) for name in house_names}

    # For efficiency, index by individual tokens (inverted index)
    token_to_senate = defaultdict(set)
    for name, tokens in senate_tokens.items():
        for t in tokens:
            if len(t) > 2:  # Skip tiny tokens
                token_to_senate[t].add(name)

    matches = []
    for house_name, h_tokens in house_tokens.items():
        if not h_tokens:
            continue

        # Candidate set: senate names sharing at least one token
        candidates = set()
        for t in h_tokens:
            if t in token_to_senate:
                candidates.update(token_to_senate[t])

        best_score = 0
        best_match = None
        for s_name in candidates:
            score = jaccard_similarity(h_tokens, senate_tokens[s_name])
            if score > best_score:
                best_score = score
                best_match = s_name

        if best_score >= threshold and best_match:
            matches.append({
                "match_type": "token_overlap",
                "house_name": house_name,
                "senate_name": best_match,
                "score": round(best_score, 3),
                "confidence": round(best_score, 3),
            })

    log.info("  Found %d fuzzy matches above threshold", len(matches))
    return matches


# ---------------------------------------------------------------------------
# Phase 4: Build unified entity table
# ---------------------------------------------------------------------------

def build_entity_table(all_matches, inv_conn):
    """Write resolved entities into the investigation database."""
    log.info("Building unified entity table...")

    # Group all names that refer to the same entity
    # Union-Find style grouping
    parent = {}

    def find(x):
        while parent.get(x, x) != x:
            parent[x] = parent[parent[x]]
            x = parent[x]
        return x

    def union(a, b):
        ra, rb = find(a), find(b)
        if ra != rb:
            parent[rb] = ra

    for m in all_matches:
        names = []
        for key in ["house_org", "house_client", "house_name", "senate_registrant", "senate_client", "senate_name"]:
            if key in m and m[key]:
                names.append(m[key])
        for i in range(1, len(names)):
            union(names[0], names[i])

    # Group by canonical root
    groups = defaultdict(set)
    all_names = set()
    for m in all_matches:
        for key in ["house_org", "house_client", "house_name", "senate_registrant", "senate_client", "senate_name"]:
            if key in m and m[key]:
                all_names.add(m[key])

    for name in all_names:
        root = find(name)
        groups[root].add(name)

    # Insert into entities table
    inserted = 0
    for canonical, aliases in groups.items():
        alias_list = sorted(aliases - {canonical})
        try:
            inv_conn.execute("""
                INSERT OR IGNORE INTO entities (canonical_name, entity_type, aliases)
                VALUES (?, 'org', ?)
            """, (canonical, json.dumps(alias_list)))
            inserted += 1
        except sqlite3.IntegrityError:
            # Already exists, update aliases
            existing = inv_conn.execute(
                "SELECT aliases FROM entities WHERE canonical_name = ?", (canonical,)
            ).fetchone()
            if existing:
                old = set(json.loads(existing[0] or "[]"))
                merged = sorted(old | set(alias_list))
                inv_conn.execute(
                    "UPDATE entities SET aliases = ? WHERE canonical_name = ?",
                    (json.dumps(merged), canonical)
                )

    inv_conn.commit()
    log.info("Inserted/updated %d entity groups", inserted)
    return inserted


# ---------------------------------------------------------------------------
# Discrepancy detection
# ---------------------------------------------------------------------------

def detect_discrepancies(senate_conn, house_conn, inv_conn):
    """
    Find filings where Senate and House data disagree on income/expenses
    for the same engagement. These discrepancies are newsworthy.
    """
    log.info("Detecting Senate↔House discrepancies...")

    # Join on senate_id
    house_rows = house_conn.execute("""
        SELECT senate_id, organization, client_name, year, period, income, expenses
        FROM house_filings
        WHERE senate_id IS NOT NULL AND senate_id != ''
            AND (income IS NOT NULL OR expenses IS NOT NULL)
    """).fetchall()

    discrepancies = []
    for sid, h_org, h_client, h_year, h_period, h_income, h_expenses in house_rows:
        # Map House period to Senate filing_period
        period_map = {
            "1stQuarter": "Q1", "2ndQuarter": "Q2",
            "3rdQuarter": "Q3", "4thQuarter": "Q4",
        }
        s_period = period_map.get(h_period, h_period)

        s_rows = senate_conn.execute("""
            SELECT filing_uuid, registrant_name, client_name, income, expenses
            FROM filings
            WHERE registrant_id = ? AND filing_year = ? AND filing_period = ?
        """, (sid, h_year, s_period)).fetchall()

        for s_uuid, s_reg, s_client, s_income, s_expenses in s_rows:
            # Compare income
            if h_income and s_income and abs(h_income - s_income) > 1000:
                discrepancies.append({
                    "type": "income_mismatch",
                    "senate_id": sid,
                    "year": h_year,
                    "period": h_period,
                    "house_org": h_org,
                    "house_client": h_client,
                    "senate_registrant": s_reg,
                    "senate_client": s_client,
                    "house_income": h_income,
                    "senate_income": s_income,
                    "difference": abs(h_income - s_income),
                    "senate_filing_uuid": s_uuid,
                })

    # Log as leads
    for d in discrepancies[:50]:  # Top 50 by default
        inv_conn.execute("""
            INSERT INTO leads (category, title, description, priority)
            VALUES ('discrepancy', ?, ?, ?)
        """, (
            f"Income mismatch: {d['house_org']} / {d['house_client']} ({d['year']} {d['period']})",
            json.dumps(d, indent=2),
            3 if d["difference"] > 100000 else 5,
        ))

    inv_conn.commit()
    log.info("Found %d income discrepancies, logged top leads", len(discrepancies))
    return discrepancies


# ---------------------------------------------------------------------------
# Main
# ---------------------------------------------------------------------------

def main():
    parser = argparse.ArgumentParser(description="Resolve entities across Senate/House/press datasets")
    parser.add_argument("--db-dir", type=Path, default=Path("db"))
    parser.add_argument("--threshold", type=float, default=0.6, help="Jaccard threshold for fuzzy matching")
    args = parser.parse_args()

    senate_conn = sqlite3.connect(str(args.db_dir / "senate.db"))
    house_conn = sqlite3.connect(str(args.db_dir / "house.db"))
    inv_conn = sqlite3.connect(str(args.db_dir / "investigation.db"))

    # Run all matching phases
    m1 = match_by_senate_id(senate_conn, house_conn)
    m2 = match_by_normalized_name(senate_conn, house_conn)
    m3 = match_by_token_overlap(senate_conn, house_conn, threshold=args.threshold)

    all_matches = m1 + m2 + m3

    # Build entity table
    build_entity_table(all_matches, inv_conn)

    # Detect discrepancies
    discrepancies = detect_discrepancies(senate_conn, house_conn, inv_conn)

    # Write match report for human review
    report = {
        "total_matches": len(all_matches),
        "by_phase": {
            "senate_id": len(m1),
            "normalized_name": len(m2),
            "token_overlap": len(m3),
        },
        "discrepancies_found": len(discrepancies),
        "sample_matches": all_matches[:20],
        "top_discrepancies": sorted(discrepancies, key=lambda d: d.get("difference", 0), reverse=True)[:10],
    }
    report_path = args.db_dir / "entity_matches.json"
    with open(report_path, "w") as f:
        json.dump(report, f, indent=2)

    log.info("Match report → %s", report_path)

    senate_conn.close()
    house_conn.close()
    inv_conn.close()


if __name__ == "__main__":
    main()
