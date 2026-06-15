#!/usr/bin/env python3
"""
queries.py — Pre-built investigative queries the agent can invoke directly.

Each function returns structured data and prints human-readable output.
Designed to be called from the SKILL.md instructions so the agent doesn't
have to write raw SQL for common operations.

Usage:
    python scripts/queries.py --db-dir db/ top_spenders [--year 2025] [--limit 20]
    python scripts/queries.py --db-dir db/ search_press "climate change" [--limit 20]
    python scripts/queries.py --db-dir db/ member_profile --member "Pelosi"
    python scripts/queries.py --db-dir db/ client_profile --client "Google"
    python scripts/queries.py --db-dir db/ issue_landscape [--year 2025]
    python scripts/queries.py --db-dir db/ search_lobbying "artificial intelligence"
    python scripts/queries.py --db-dir db/ covered_positions --search "chief of staff"
    python scripts/queries.py --db-dir db/ data_quality [--year 2025]
"""

import argparse
import json
import sqlite3
from pathlib import Path


def get_conns(db_dir: Path):
    conns = {}
    for name in ["press", "senate", "house"]:
        path = db_dir / f"{name}.db"
        if path.exists():
            conns[name] = sqlite3.connect(str(path))
            conns[name].row_factory = sqlite3.Row
    return conns


# ---------------------------------------------------------------------------
# Queries
# ---------------------------------------------------------------------------

def top_spenders(conns, year=None, limit=20):
    """Top lobbying clients by reported income."""
    q = """
        SELECT client_name, registrant_name,
               SUM(COALESCE(income, 0)) as total_income,
               COUNT(*) as num_filings,
               GROUP_CONCAT(DISTINCT filing_period) as periods
        FROM filings
        WHERE income IS NOT NULL
    """
    params = []
    if year:
        q += " AND filing_year = ?"
        params.append(year)
    q += " GROUP BY client_name ORDER BY total_income DESC LIMIT ?"
    params.append(limit)

    rows = conns["senate"].execute(q, params).fetchall()
    print(f"\n{'Client':<40} {'Total Income':>15} {'Filings':>8}")
    print("-" * 65)
    for r in rows:
        print(f"{r['client_name'][:40]:<40} ${r['total_income']:>14,.0f} {r['num_filings']:>8}")
    return [dict(r) for r in rows]


def search_press(conns, query_text, limit=20, member=None, party=None, year=None):
    """Full-text search across press releases."""
    q = """
        SELECT r.id, r.date, r.title, r.member_name, r.party, r.state,
               snippet(releases_fts, 1, '>>>', '<<<', '...', 40) as excerpt
        FROM releases_fts
        JOIN releases r ON releases_fts.rowid = r.id
        WHERE releases_fts MATCH ?
    """
    params = [query_text]
    if member:
        q += " AND r.member_name LIKE ?"
        params.append(f"%{member}%")
    if party:
        q += " AND r.party = ?"
        params.append(party)
    if year:
        q += " AND r.date LIKE ?"
        params.append(f"{year}%")
    q += " ORDER BY r.date DESC LIMIT ?"
    params.append(limit)

    rows = conns["press"].execute(q, params).fetchall()
    for r in rows:
        print(f"\n[{r['date']}] {r['member_name']} ({r['party']}-{r['state']})")
        print(f"  {r['title']}")
        print(f"  ...{r['excerpt']}...")
    return [dict(r) for r in rows]


def member_profile(conns, member_name):
    """Build a profile of a member's press activity and related lobbying."""
    # Press stats
    press_stats = conns["press"].execute("""
        SELECT member_name, party, state, chamber, bioguide_id,
               COUNT(*) as total_releases,
               MIN(date) as first_release,
               MAX(date) as last_release
        FROM releases
        WHERE member_name LIKE ?
        GROUP BY bioguide_id
    """, (f"%{member_name}%",)).fetchall()

    if not press_stats:
        print(f"No member found matching '{member_name}'")
        return None

    for m in press_stats:
        print(f"\n{'='*60}")
        print(f"MEMBER: {m['member_name']} ({m['party']}-{m['state']}, {m['chamber']})")
        print(f"Bioguide: {m['bioguide_id']}")
        print(f"Press releases: {m['total_releases']} ({m['first_release']} to {m['last_release']})")

        # Top topics (word frequency in titles)
        titles = conns["press"].execute("""
            SELECT title FROM releases WHERE bioguide_id = ?
        """, (m['bioguide_id'],)).fetchall()
        from collections import Counter
        import re
        words = Counter()
        stop = set("the a an and or but in on at to for of is it this that with from by as are was".split())
        for t in titles:
            for w in re.findall(r'\b[a-zA-Z]{4,}\b', t['title'].lower()):
                if w not in stop:
                    words[w] += 1
        top_words = words.most_common(15)
        print(f"Top press topics: {', '.join(f'{w}({c})' for w, c in top_words)}")

        # Monthly release frequency
        monthly = conns["press"].execute("""
            SELECT substr(date, 1, 7) as month, COUNT(*) as cnt
            FROM releases WHERE bioguide_id = ?
            GROUP BY month ORDER BY month DESC LIMIT 12
        """, (m['bioguide_id'],)).fetchall()
        print(f"Monthly releases (recent): {', '.join(f'{r['month']}:{r['cnt']}' for r in monthly)}")

    return [dict(m) for m in press_stats]


def client_profile(conns, client_name):
    """Build a profile of a lobbying client across Senate and House data."""
    # Senate
    s_rows = conns["senate"].execute("""
        SELECT filing_year, filing_period, registrant_name, income, expenses
        FROM filings WHERE client_name LIKE ?
        ORDER BY filing_year DESC, filing_period
    """, (f"%{client_name}%",)).fetchall()

    print(f"\n{'='*60}")
    print(f"CLIENT PROFILE: {client_name}")
    print(f"Senate filings: {len(s_rows)}")

    if s_rows:
        total = sum(r['income'] or 0 for r in s_rows)
        print(f"Total reported income: ${total:,.0f}")
        registrants = set(r['registrant_name'] for r in s_rows)
        print(f"Lobbying firms used: {', '.join(sorted(registrants)[:10])}")

    # Senate issues
    issues = conns["senate"].execute("""
        SELECT la.issue_code, ic.name, COUNT(*) as cnt
        FROM lobbying_activities la
        JOIN filings f ON la.filing_uuid = f.filing_uuid
        LEFT JOIN issue_codes ic ON la.issue_code = ic.code
        WHERE f.client_name LIKE ?
        GROUP BY la.issue_code ORDER BY cnt DESC LIMIT 10
    """, (f"%{client_name}%",)).fetchall()
    if issues:
        print(f"Top issue areas:")
        for i in issues:
            print(f"  {i['issue_code']} ({i['name'] or '?'}): {i['cnt']} activities")

    # House
    if "house" in conns:
        h_rows = conns["house"].execute("""
            SELECT year, period, organization, income
            FROM house_filings WHERE client_name LIKE ?
            ORDER BY year DESC
        """, (f"%{client_name}%",)).fetchall()
        print(f"\nHouse filings: {len(h_rows)}")

    return {"senate_filings": len(s_rows), "total_income": total if s_rows else 0}


def issue_landscape(conns, year=None):
    """Overview of lobbying by issue area."""
    q = """
        SELECT la.issue_code, ic.name,
               COUNT(DISTINCT la.filing_uuid) as filings,
               SUM(COALESCE(f.income, 0)) as total_income,
               COUNT(DISTINCT f.client_name) as unique_clients
        FROM lobbying_activities la
        JOIN filings f ON la.filing_uuid = f.filing_uuid
        LEFT JOIN issue_codes ic ON la.issue_code = ic.code
    """
    params = []
    if year:
        q += " WHERE f.filing_year = ?"
        params.append(year)
    q += " GROUP BY la.issue_code ORDER BY total_income DESC LIMIT 30"

    rows = conns["senate"].execute(q, params).fetchall()
    print(f"\n{'Issue':<6} {'Name':<30} {'Income':>15} {'Filings':>8} {'Clients':>8}")
    print("-" * 70)
    for r in rows:
        print(f"{r['issue_code']:<6} {(r['name'] or '?')[:30]:<30} "
              f"${r['total_income']:>14,.0f} {r['filings']:>8} {r['unique_clients']:>8}")
    return [dict(r) for r in rows]


def search_lobbying(conns, query_text, limit=20):
    """Full-text search across Senate lobbying activity descriptions."""
    rows = conns["senate"].execute("""
        SELECT la.filing_uuid, la.issue_code, la.description,
               f.registrant_name, f.client_name, f.income, f.filing_year, f.filing_period
        FROM activities_fts
        JOIN lobbying_activities la ON activities_fts.rowid = la.id
        JOIN filings f ON la.filing_uuid = f.filing_uuid
        WHERE activities_fts MATCH ?
        ORDER BY f.income DESC NULLS LAST
        LIMIT ?
    """, (query_text, limit)).fetchall()

    for r in rows:
        print(f"\n[{r['filing_year']}-{r['filing_period']}] {r['registrant_name']} → {r['client_name']}")
        print(f"  Issue: {r['issue_code']} | Income: ${r['income'] or 0:,.0f}")
        print(f"  {r['description'][:200]}")
    return [dict(r) for r in rows]


def covered_positions(conns, search=None, limit=50):
    """List lobbyists with prior government positions."""
    q = """
        SELECT name, covered_position, COUNT(DISTINCT filing_uuid) as filings
        FROM lobbyists
        WHERE covered_position IS NOT NULL AND covered_position != ''
    """
    params = []
    if search:
        q += " AND covered_position LIKE ?"
        params.append(f"%{search}%")
    q += " GROUP BY name, covered_position ORDER BY filings DESC LIMIT ?"
    params.append(limit)

    rows = conns["senate"].execute(q, params).fetchall()
    print(f"\n{'Lobbyist':<35} {'Covered Position':<50} {'Filings':>8}")
    print("-" * 95)
    for r in rows:
        print(f"{r['name'][:35]:<35} {r['covered_position'][:50]:<50} {r['filings']:>8}")
    return [dict(r) for r in rows]


def data_quality(conns, year=None):
    """Report on data gaps and quality issues — gaps are themselves stories."""
    print(f"\n{'='*60}")
    print("DATA QUALITY REPORT")
    print(f"{'='*60}")

    # Senate: filings missing income
    q = "SELECT COUNT(*) FROM filings WHERE income IS NULL"
    params = []
    if year:
        q = "SELECT COUNT(*) FROM filings WHERE income IS NULL AND filing_year = ?"
        params = [year]
    missing_income = conns["senate"].execute(q, params).fetchone()[0]
    total_filings = conns["senate"].execute(
        "SELECT COUNT(*) FROM filings" + (f" WHERE filing_year = {year}" if year else "")
    ).fetchone()[0]
    print(f"\nSenate filings missing income: {missing_income}/{total_filings} "
          f"({100*missing_income/max(total_filings,1):.1f}%)")

    # Senate: filings missing expenses
    q2 = "SELECT COUNT(*) FROM filings WHERE expenses IS NULL"
    if year:
        q2 += f" AND filing_year = {year}"
    missing_expenses = conns["senate"].execute(q2).fetchone()[0]
    print(f"Senate filings missing expenses: {missing_expenses}/{total_filings}")

    # Empty client states
    missing_state = conns["senate"].execute(
        "SELECT COUNT(*) FROM filings WHERE client_state IS NULL OR client_state = ''"
    ).fetchone()[0]
    print(f"Senate filings missing client state: {missing_state}/{total_filings}")

    # House: empty specific issues
    if "house" in conns:
        h_total = conns["house"].execute("SELECT COUNT(*) FROM house_filings").fetchone()[0]
        h_empty = conns["house"].execute(
            "SELECT COUNT(*) FROM house_filings WHERE specific_issues IS NULL OR specific_issues = ''"
        ).fetchone()[0]
        print(f"\nHouse filings with empty specific_issues: {h_empty}/{h_total}")

    # Press: members with very few releases (possible scraping gaps)
    low_activity = conns["press"].execute("""
        SELECT member_name, party, state, COUNT(*) as cnt
        FROM releases
        GROUP BY bioguide_id
        HAVING cnt < 5
        ORDER BY cnt ASC
    """).fetchall()
    print(f"\nPress: {len(low_activity)} members with <5 releases (possible scraping gaps)")


# ---------------------------------------------------------------------------
# Main
# ---------------------------------------------------------------------------

def main():
    parser = argparse.ArgumentParser(description="Pre-built investigative queries")
    parser.add_argument("--db-dir", type=Path, default=Path("db"))
    sub = parser.add_subparsers(dest="query")

    ts = sub.add_parser("top_spenders")
    ts.add_argument("--year", type=int)
    ts.add_argument("--limit", type=int, default=20)

    sp = sub.add_parser("search_press")
    sp.add_argument("text", type=str)
    sp.add_argument("--limit", type=int, default=20)
    sp.add_argument("--member")
    sp.add_argument("--party")
    sp.add_argument("--year", type=int)

    mp = sub.add_parser("member_profile")
    mp.add_argument("--member", required=True)

    cp = sub.add_parser("client_profile")
    cp.add_argument("--client", required=True)

    il = sub.add_parser("issue_landscape")
    il.add_argument("--year", type=int)

    sl = sub.add_parser("search_lobbying")
    sl.add_argument("text", type=str)
    sl.add_argument("--limit", type=int, default=20)

    cv = sub.add_parser("covered_positions")
    cv.add_argument("--search")
    cv.add_argument("--limit", type=int, default=50)

    dq = sub.add_parser("data_quality")
    dq.add_argument("--year", type=int)

    args = parser.parse_args()
    if not args.query:
        parser.print_help()
        return

    conns = get_conns(args.db_dir)

    if args.query == "top_spenders":
        top_spenders(conns, year=args.year, limit=args.limit)
    elif args.query == "search_press":
        search_press(conns, args.text, limit=args.limit, member=args.member,
                     party=args.party, year=args.year)
    elif args.query == "member_profile":
        member_profile(conns, args.member)
    elif args.query == "client_profile":
        client_profile(conns, args.client)
    elif args.query == "issue_landscape":
        issue_landscape(conns, year=args.year)
    elif args.query == "search_lobbying":
        search_lobbying(conns, args.text, limit=args.limit)
    elif args.query == "covered_positions":
        covered_positions(conns, search=args.search, limit=args.limit)
    elif args.query == "data_quality":
        data_quality(conns, year=args.year)

    for c in conns.values():
        c.close()


if __name__ == "__main__":
    main()
