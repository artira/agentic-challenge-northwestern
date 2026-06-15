#!/usr/bin/env python3
"""
analyze.py — Generate detailed analysis data for the LobbyWatch dashboard.

Run this after ingest.py. Outputs JSON files that the HTML dashboard reads.

Usage:
    python3 lobby-watch/scripts/analyze.py --db-dir db/ --out-dir analysis/
"""

import argparse
import json
import re
import sqlite3
from collections import Counter, defaultdict
from pathlib import Path


def conn(db_dir, name):
    c = sqlite3.connect(str(db_dir / f"{name}.db"))
    c.row_factory = sqlite3.Row
    return c


def run(db_dir, out_dir):
    out_dir.mkdir(parents=True, exist_ok=True)
    senate = conn(db_dir, "senate")
    press = conn(db_dir, "press")

    print("1/8  Quarterly foreign spend trends...")
    foreign_quarterly(senate, out_dir)

    print("2/8  Revolving door depth chart...")
    revolving_door_stats(senate, out_dir)

    print("3/8  Issue area breakdown by foreign client...")
    issue_breakdown(senate, out_dir)

    print("4/8  Press vs lobbying timeline...")
    press_vs_lobbying(senate, press, out_dir)

    print("5/8  Party breakdown of press mentions...")
    party_press(press, out_dir)

    print("6/8  State-level member engagement...")
    state_engagement(press, out_dir)

    print("7/8  Top 20 spenders year-over-year...")
    spender_trends(senate, out_dir)

    print("8/8  Lobbying firm market share...")
    firm_market_share(senate, out_dir)

    senate.close()
    press.close()
    print(f"Done. Analysis files in {out_dir}/")


# ── 1. Quarterly foreign spend ──────────────────────────────────────────

def foreign_quarterly(senate, out_dir):
    clients = ["NIPPON STEEL", "TENCENT", "HANWHA", "KOREA ZINC"]
    result = {}
    for client in clients:
        rows = senate.execute("""
            SELECT filing_year, filing_period,
                   SUM(COALESCE(income, 0)) as spend,
                   COUNT(*) as filings
            FROM filings
            WHERE client_name LIKE ?
            GROUP BY filing_year, filing_period
            ORDER BY filing_year, filing_period
        """, (f"%{client}%",)).fetchall()
        quarters = []
        for r in rows:
            period = r["filing_period"] or ""
            label = f"{r['filing_year']}-{period}" if period else str(r["filing_year"])
            quarters.append({"quarter": label, "spend": r["spend"], "filings": r["filings"]})
        result[client] = quarters

    with open(out_dir / "foreign_quarterly.json", "w") as f:
        json.dump(result, f, indent=2)


# ── 2. Revolving door stats ─────────────────────────────────────────────

def revolving_door_stats(senate, out_dir):
    clients = {
        "TENCENT": "TENCENT",
        "HANWHA": "HANWHA",
        "NIPPON STEEL": "NIPPON STEEL",
        "KOREA ZINC": "KOREA ZINC",
    }
    result = {}
    for label, pattern in clients.items():
        rows = senate.execute("""
            SELECT DISTINCT l.covered_position, f.registrant_name, f.client_name
            FROM lobbyists l
            JOIN filings f ON l.filing_uuid = f.filing_uuid
            WHERE f.client_name LIKE ? AND l.covered_position IS NOT NULL AND l.covered_position != ''
        """, (f"%{pattern}%",)).fetchall()

        positions = []
        categories = Counter()
        for r in rows:
            pos = r["covered_position"]
            positions.append({"position": pos, "firm": r["registrant_name"], "client": r["client_name"]})
            # Categorize
            pl = pos.lower()
            if "president" in pl or "white house" in pl or "executive office" in pl:
                categories["White House"] += 1
            elif "member of congress" in pl or "member of the u.s. house" in pl:
                categories["Former Member of Congress"] += 1
            elif "chief of staff" in pl:
                categories["Chief of Staff"] += 1
            elif "committee" in pl or "subcommittee" in pl:
                categories["Committee Staff"] += 1
            elif "senator" in pl or "sen." in pl:
                categories["Senate Staff"] += 1
            elif "rep." in pl or "representative" in pl or "congressman" in pl:
                categories["House Staff"] += 1
            elif "department" in pl or "agency" in pl or "administration" in pl or "epa" in pl or "dod" in pl or "doe" in pl or "ustr" in pl:
                categories["Executive Branch"] += 1
            else:
                categories["Other Government"] += 1

        result[label] = {
            "total_positions": len(positions),
            "categories": dict(categories.most_common()),
            "top_positions": positions[:15]
        }

    with open(out_dir / "revolving_door.json", "w") as f:
        json.dump(result, f, indent=2)


# ── 3. Issue breakdown by foreign client ─────────────────────────────────

def issue_breakdown(senate, out_dir):
    clients = ["NIPPON STEEL", "TENCENT", "HANWHA", "KOREA ZINC"]
    result = {}
    # Load issue names
    issue_names = {}
    for r in senate.execute("SELECT code, name FROM issue_codes").fetchall():
        issue_names[r["code"]] = r["name"]

    for client in clients:
        rows = senate.execute("""
            SELECT la.issue_code, COUNT(*) as count,
                   SUM(COALESCE(f.income, 0)) as total_income
            FROM lobbying_activities la
            JOIN filings f ON la.filing_uuid = f.filing_uuid
            WHERE f.client_name LIKE ? AND la.issue_code IS NOT NULL
            GROUP BY la.issue_code
            ORDER BY count DESC
        """, (f"%{client}%",)).fetchall()
        result[client] = [
            {"code": r["issue_code"], "name": issue_names.get(r["issue_code"], r["issue_code"]),
             "count": r["count"], "income": r["total_income"]}
            for r in rows
        ]

    with open(out_dir / "issue_breakdown.json", "w") as f:
        json.dump(result, f, indent=2)


# ── 4. Press mentions vs lobbying spend timeline ─────────────────────────

def press_vs_lobbying(senate, press, out_dir):
    companies = {
        "Nippon Steel": ["Nippon Steel", "Nippon", "US Steel"],
        "Tencent": ["Tencent"],
        "Hanwha": ["Hanwha"],
        "Korea Zinc": ["Korea Zinc"],
    }
    result = {}
    for company, terms in companies.items():
        # Lobbying by quarter
        lobby_q = {}
        for r in senate.execute("""
            SELECT filing_year, filing_period, SUM(COALESCE(income, 0)) as spend
            FROM filings WHERE client_name LIKE ?
            GROUP BY filing_year, filing_period
            ORDER BY filing_year, filing_period
        """, (f"%{company.split()[0]}%",)).fetchall():
            key = f"{r['filing_year']}-{r['filing_period'] or 'RR'}"
            lobby_q[key] = r["spend"]

        # Press by month
        press_m = Counter()
        for term in terms:
            for r in press.execute("""
                SELECT substr(date, 1, 7) as month, COUNT(*) as cnt
                FROM releases WHERE text LIKE ? OR title LIKE ?
                GROUP BY month
            """, (f"%{term}%", f"%{term}%")).fetchall():
                press_m[r["month"]] += r["cnt"]

        # Press by quarter
        press_q = Counter()
        for month, cnt in press_m.items():
            try:
                y, m = month.split("-")
                q = f"{y}-Q{(int(m)-1)//3+1}"
                press_q[q] += cnt
            except (ValueError, IndexError):
                pass

        # Merge
        all_quarters = sorted(set(list(lobby_q.keys()) + list(press_q.keys())))
        timeline = []
        for q in all_quarters:
            timeline.append({
                "quarter": q,
                "lobbying_spend": lobby_q.get(q, 0),
                "press_mentions": press_q.get(q, 0)
            })
        result[company] = timeline

    with open(out_dir / "press_vs_lobbying.json", "w") as f:
        json.dump(result, f, indent=2)


# ── 5. Party breakdown of press mentions ─────────────────────────────────

def party_press(press, out_dir):
    companies = {
        "Nippon Steel": "Nippon",
        "Tencent": "Tencent",
        "Hanwha": "Hanwha",
        "Korea Zinc": "Korea Zinc",
    }
    result = {}
    for company, term in companies.items():
        rows = press.execute("""
            SELECT party, COUNT(*) as cnt,
                   COUNT(DISTINCT bioguide_id) as unique_members
            FROM releases
            WHERE (text LIKE ? OR title LIKE ?) AND party IS NOT NULL
            GROUP BY party
        """, (f"%{term}%", f"%{term}%")).fetchall()

        members = press.execute("""
            SELECT member_name, party, state, COUNT(*) as mentions
            FROM releases
            WHERE (text LIKE ? OR title LIKE ?) AND member_name IS NOT NULL
            GROUP BY bioguide_id
            ORDER BY mentions DESC LIMIT 10
        """, (f"%{term}%", f"%{term}%")).fetchall()

        result[company] = {
            "by_party": [{"party": r["party"], "mentions": r["cnt"], "unique_members": r["unique_members"]} for r in rows],
            "top_members": [{"name": r["member_name"], "party": r["party"], "state": r["state"], "mentions": r["mentions"]} for r in members]
        }

    with open(out_dir / "party_press.json", "w") as f:
        json.dump(result, f, indent=2)


# ── 6. State-level member engagement ─────────────────────────────────────

def state_engagement(press, out_dir):
    companies = ["Nippon", "Tencent", "Hanwha", "Korea Zinc"]
    result = {}
    for term in companies:
        rows = press.execute("""
            SELECT state, COUNT(*) as mentions, COUNT(DISTINCT bioguide_id) as members
            FROM releases
            WHERE (text LIKE ? OR title LIKE ?) AND state IS NOT NULL
            GROUP BY state ORDER BY mentions DESC
        """, (f"%{term}%", f"%{term}%")).fetchall()
        result[term] = [{"state": r["state"], "mentions": r["mentions"], "members": r["members"]} for r in rows]

    with open(out_dir / "state_engagement.json", "w") as f:
        json.dump(result, f, indent=2)


# ── 7. Top 20 spender trends ────────────────────────────────────────────

def spender_trends(senate, out_dir):
    # Get top 20 clients by total spend
    top = senate.execute("""
        SELECT client_name, SUM(COALESCE(income,0)) as total
        FROM filings WHERE income IS NOT NULL
        GROUP BY client_name ORDER BY total DESC LIMIT 25
    """).fetchall()

    result = []
    for t in top:
        yearly = senate.execute("""
            SELECT filing_year, SUM(COALESCE(income,0)) as spend, COUNT(*) as filings
            FROM filings WHERE client_name = ?
            GROUP BY filing_year ORDER BY filing_year
        """, (t["client_name"],)).fetchall()
        result.append({
            "client": t["client_name"],
            "total": t["total"],
            "yearly": [{"year": r["filing_year"], "spend": r["spend"], "filings": r["filings"]} for r in yearly]
        })

    with open(out_dir / "spender_trends.json", "w") as f:
        json.dump(result, f, indent=2)


# ── 8. Lobbying firm market share ────────────────────────────────────────

def firm_market_share(senate, out_dir):
    rows = senate.execute("""
        SELECT registrant_name,
               SUM(COALESCE(income,0)) as total_income,
               COUNT(DISTINCT client_name) as unique_clients,
               COUNT(*) as filings
        FROM filings
        WHERE income IS NOT NULL AND filing_year = 2025
        GROUP BY registrant_name
        ORDER BY total_income DESC
        LIMIT 25
    """).fetchall()

    # For each firm, check if they have foreign clients
    result = []
    foreign_clients = {"NIPPON", "TENCENT", "HANWHA", "KOREA ZINC", "SAMSUNG", "HUAWEI"}
    for r in rows:
        clients = senate.execute("""
            SELECT DISTINCT client_name FROM filings
            WHERE registrant_name = ? AND filing_year = 2025
        """, (r["registrant_name"],)).fetchall()

        has_foreign = False
        foreign_list = []
        for c in clients:
            for fc in foreign_clients:
                if fc in (c["client_name"] or "").upper():
                    has_foreign = True
                    foreign_list.append(c["client_name"])

        result.append({
            "firm": r["registrant_name"],
            "income": r["total_income"],
            "clients": r["unique_clients"],
            "filings": r["filings"],
            "has_foreign_clients": has_foreign,
            "foreign_clients": foreign_list[:5]
        })

    with open(out_dir / "firm_market_share.json", "w") as f:
        json.dump(result, f, indent=2)


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--db-dir", type=Path, default=Path("db"))
    parser.add_argument("--out-dir", type=Path, default=Path("analysis"))
    args = parser.parse_args()
    run(args.db_dir, args.out_dir)
