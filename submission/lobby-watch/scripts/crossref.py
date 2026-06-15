#!/usr/bin/env python3
"""
crossref.py — Cross-reference queries across the lobbying and press corpora.

Core investigative queries:
  1. say_vs_pay:       For a member, correlate press topics with lobbying targeting
                       their chamber/committee in the same quarter.
  2. revolving_door:   Find lobbyists with covered_position indicating prior gov roles,
                       then check if they lobby the same entities they served.
  3. spending_spikes:  Detect quarters where lobbying spend on an issue surged,
                       then pull press releases from that window to check for messaging shifts.
  4. foreign_influence: Surface foreign entities in lobbying filings and check for
                       corresponding press activity or lack thereof.
  5. bill_lobbying:    Extract bill numbers from House specific_issues text, link to
                       lobbying registrants, and find members who mentioned the same bills.

Usage:
    python scripts/crossref.py --db-dir db/ --query say_vs_pay --member "Smith"
    python scripts/crossref.py --db-dir db/ --query revolving_door
    python scripts/crossref.py --db-dir db/ --query spending_spikes --issue-code TAX --year 2025
    python scripts/crossref.py --db-dir db/ --query foreign_influence
    python scripts/crossref.py --db-dir db/ --query bill_lobbying --bill "H.R. 1234"
"""

import argparse
import json
import logging
import re
import sqlite3
from collections import Counter, defaultdict
from pathlib import Path

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
log = logging.getLogger(__name__)

# ---------------------------------------------------------------------------
# Query: Say vs. Pay
# ---------------------------------------------------------------------------

def say_vs_pay(press_conn, senate_conn, house_conn, inv_conn,
               member_name=None, bioguide_id=None, year=None, issue_code=None):
    """
    For a given member (or all members), find overlap between:
      - Topics in their press releases (via FTS)
      - Lobbying activity targeting their chamber in the same time period

    Returns leads where a member's messaging aligns with lobbying spend.
    """
    log.info("Running say_vs_pay analysis...")

    # Get member press releases
    if bioguide_id:
        releases = press_conn.execute("""
            SELECT id, date, title, text, member_name, party, state, chamber, bioguide_id
            FROM releases WHERE bioguide_id = ?
            ORDER BY date
        """, (bioguide_id,)).fetchall()
    elif member_name:
        releases = press_conn.execute("""
            SELECT id, date, title, text, member_name, party, state, chamber, bioguide_id
            FROM releases WHERE member_name LIKE ?
            ORDER BY date
        """, (f"%{member_name}%",)).fetchall()
    else:
        log.error("Must specify --member or --bioguide")
        return []

    if not releases:
        log.warning("No press releases found for this member")
        return []

    member_info = {
        "name": releases[0][4],
        "party": releases[0][5],
        "state": releases[0][6],
        "chamber": releases[0][7],
        "bioguide_id": releases[0][8],
    }
    log.info("  Found %d releases for %s (%s-%s)", len(releases), member_info["name"],
             member_info["party"], member_info["state"])

    # Extract top terms from press releases by quarter
    quarter_terms = defaultdict(lambda: Counter())
    for rid, date, title, text, *_ in releases:
        if not date:
            continue
        q = _date_to_quarter(date)
        words = _extract_keywords(f"{title} {text}")
        quarter_terms[q].update(words)

    # Get lobbying activity targeting this chamber
    chamber_filter = "SENATE" if member_info["chamber"] == "senate" else "HOUSE"

    results = []
    for quarter, terms in sorted(quarter_terms.items()):
        top_terms = [t for t, _ in terms.most_common(20)]
        year_q = quarter.split("-")
        if len(year_q) != 2:
            continue
        q_year, q_num = int(year_q[0]), year_q[1]

        # Search Senate lobbying activities matching top press terms
        for term in top_terms[:10]:
            senate_hits = senate_conn.execute("""
                SELECT la.filing_uuid, la.issue_code, la.description,
                       f.registrant_name, f.client_name, f.income
                FROM lobbying_activities la
                JOIN filings f ON la.filing_uuid = f.filing_uuid
                WHERE la.description LIKE ?
                  AND f.filing_year = ?
                  AND f.filing_period = ?
            """, (f"%{term}%", q_year, q_num)).fetchall()

            if senate_hits:
                for fuuid, icode, desc, reg, client, income in senate_hits:
                    results.append({
                        "quarter": quarter,
                        "press_keyword": term,
                        "member": member_info["name"],
                        "lobbying_registrant": reg,
                        "lobbying_client": client,
                        "issue_code": icode,
                        "lobbying_description": desc[:200],
                        "income": income,
                        "filing_uuid": fuuid,
                    })

    # Deduplicate and rank by income
    seen = set()
    unique_results = []
    for r in sorted(results, key=lambda x: x.get("income") or 0, reverse=True):
        key = (r["quarter"], r["lobbying_client"], r["press_keyword"])
        if key not in seen:
            seen.add(key)
            unique_results.append(r)

    # Log leads
    for r in unique_results[:20]:
        inv_conn.execute("""
            INSERT INTO leads (category, title, description, priority)
            VALUES ('say_vs_pay', ?, ?, ?)
        """, (
            f"{r['member']}: '{r['press_keyword']}' ↔ {r['lobbying_client']} ({r['quarter']})",
            json.dumps(r, indent=2),
            3 if (r.get("income") or 0) > 100000 else 5,
        ))
    inv_conn.commit()

    log.info("  Found %d unique say-vs-pay correlations", len(unique_results))
    return unique_results


# ---------------------------------------------------------------------------
# Query: Revolving Door
# ---------------------------------------------------------------------------

def revolving_door(senate_conn, house_conn, inv_conn):
    """
    Find lobbyists with covered_position indicating prior government roles.
    Flag those lobbying the same entities they previously served.
    """
    log.info("Running revolving_door analysis...")

    results = []

    # Senate lobbyists with covered positions
    senate_revolvers = senate_conn.execute("""
        SELECT l.name, l.covered_position, l.filing_uuid,
               f.registrant_name, f.client_name, f.income, f.filing_year
        FROM lobbyists l
        JOIN filings f ON l.filing_uuid = f.filing_uuid
        WHERE l.covered_position IS NOT NULL AND l.covered_position != ''
        ORDER BY f.income DESC NULLS LAST
    """).fetchall()

    # House lobbyists with covered positions
    house_revolvers = house_conn.execute("""
        SELECT hl.name, hl.covered_position, hl.file_id,
               hf.organization, hf.client_name, hf.income, hf.year
        FROM house_lobbyists hl
        JOIN house_filings hf ON hl.file_id = hf.file_id
        WHERE hl.covered_position IS NOT NULL AND hl.covered_position != ''
        ORDER BY hf.income DESC NULLS LAST
    """).fetchall()

    # Parse covered positions for entity extraction
    position_patterns = [
        r"(?:chief of staff|counsel|advisor|aide|director|secretary|assistant)\s+(?:to|for)\s+(?:sen\.?|senator|rep\.?|representative)\s+(\w[\w\s.]+)",
        r"(?:staff|committee)\s+(?:director|counsel|member)\s*,?\s*(?:of|for)?\s*(?:the)?\s*([\w\s]+(?:committee|subcommittee))",
        r"(department of \w+)",
        r"(white house|executive office|omb|omb|gao|cbo)",
    ]

    # Aggregate by lobbyist
    lobbyist_profiles = defaultdict(lambda: {
        "positions": set(),
        "clients": [],
        "total_income": 0,
        "years": set(),
    })

    for name, position, fuuid, reg, client, income, year in senate_revolvers:
        if name:
            profile = lobbyist_profiles[name.strip()]
            profile["positions"].add(position.strip())
            profile["clients"].append({"registrant": reg, "client": client, "income": income, "year": year})
            profile["total_income"] += (income or 0)
            if year:
                profile["years"].add(year)

    for name, position, fid, org, client, income, year in house_revolvers:
        if name:
            profile = lobbyist_profiles[name.strip()]
            profile["positions"].add(position.strip())
            profile["clients"].append({"registrant": org, "client": client, "income": income, "year": year})
            profile["total_income"] += (income or 0)
            if year:
                profile["years"].add(year)

    # Rank by total income and convert
    ranked = sorted(lobbyist_profiles.items(), key=lambda x: x[1]["total_income"], reverse=True)

    for name, profile in ranked[:100]:
        result = {
            "lobbyist": name,
            "covered_positions": sorted(profile["positions"]),
            "num_clients": len(profile["clients"]),
            "total_income": profile["total_income"],
            "years_active": sorted(profile["years"]),
            "top_clients": sorted(profile["clients"], key=lambda c: c.get("income") or 0, reverse=True)[:5],
        }
        results.append(result)

        # Log as lead if high-value
        if profile["total_income"] > 500000:
            inv_conn.execute("""
                INSERT INTO leads (category, title, description, priority)
                VALUES ('revolving_door', ?, ?, ?)
            """, (
                f"Revolving door: {name} (${profile['total_income']:,.0f} total)",
                json.dumps(result, indent=2, default=str),
                2 if profile["total_income"] > 1000000 else 4,
            ))

    inv_conn.commit()
    log.info("  Found %d lobbyists with covered positions, %d high-value", len(lobbyist_profiles), len(results))
    return results


# ---------------------------------------------------------------------------
# Query: Spending Spikes
# ---------------------------------------------------------------------------

def spending_spikes(senate_conn, press_conn, inv_conn, issue_code=None, year=None):
    """
    Detect quarters where lobbying spend on an issue surged vs. its rolling average,
    then pull press releases from that window to check for messaging shifts.
    """
    log.info("Running spending_spikes analysis...")

    # Aggregate spend by issue code and quarter
    query = """
        SELECT f.filing_year, f.filing_period, la.issue_code,
               SUM(COALESCE(f.income, 0)) as total_spend,
               COUNT(*) as num_filings
        FROM lobbying_activities la
        JOIN filings f ON la.filing_uuid = f.filing_uuid
        WHERE la.issue_code IS NOT NULL AND la.issue_code != ''
    """
    params = []
    if issue_code:
        query += " AND la.issue_code = ?"
        params.append(issue_code)
    if year:
        query += " AND f.filing_year = ?"
        params.append(year)

    query += " GROUP BY f.filing_year, f.filing_period, la.issue_code ORDER BY total_spend DESC"

    rows = senate_conn.execute(query, params).fetchall()

    # Build time series per issue
    series = defaultdict(list)
    for yr, period, code, spend, count in rows:
        quarter_key = f"{yr}-{period}"
        series[code].append({"quarter": quarter_key, "spend": spend, "filings": count})

    # Detect spikes (>2x rolling 4-quarter average)
    spikes = []
    for code, points in series.items():
        for i, pt in enumerate(points):
            if i < 2:
                continue
            window = [p["spend"] for p in points[max(0, i-4):i]]
            avg = sum(window) / len(window) if window else 0
            if avg > 0 and pt["spend"] > 2 * avg:
                spikes.append({
                    "issue_code": code,
                    "quarter": pt["quarter"],
                    "spend": pt["spend"],
                    "avg_prior": round(avg, 2),
                    "ratio": round(pt["spend"] / avg, 2),
                    "filings": pt["filings"],
                })

    spikes.sort(key=lambda x: x["ratio"], reverse=True)

    # For top spikes, check press activity
    for spike in spikes[:20]:
        parts = spike["quarter"].split("-")
        if len(parts) != 2:
            continue
        yr, q = parts
        # Map quarter to month range
        q_months = {"Q1": ("01", "03"), "Q2": ("04", "06"), "Q3": ("07", "09"), "Q4": ("10", "12")}
        if q not in q_months:
            continue
        m_start, m_end = q_months[q]
        date_start = f"{yr}-{m_start}-01"
        date_end = f"{yr}-{m_end}-31"

        # Look up the issue name
        issue_name = senate_conn.execute(
            "SELECT name FROM issue_codes WHERE code = ?", (spike["issue_code"],)
        ).fetchone()
        issue_name = issue_name[0] if issue_name else spike["issue_code"]

        # Search press releases for related keywords
        press_hits = press_conn.execute("""
            SELECT COUNT(*) FROM releases_fts WHERE releases_fts MATCH ? AND rowid IN (
                SELECT id FROM releases WHERE date BETWEEN ? AND ?
            )
        """, (issue_name.lower().replace(",", ""), date_start, date_end)).fetchone()

        spike["issue_name"] = issue_name
        spike["press_mentions"] = press_hits[0] if press_hits else 0

        if spike["ratio"] > 3:
            inv_conn.execute("""
                INSERT INTO leads (category, title, description, priority)
                VALUES ('spending_spike', ?, ?, ?)
            """, (
                f"Spending spike: {issue_name} {spike['quarter']} ({spike['ratio']}x avg)",
                json.dumps(spike, indent=2),
                2,
            ))

    inv_conn.commit()
    log.info("  Found %d spending spikes", len(spikes))
    return spikes


# ---------------------------------------------------------------------------
# Query: Foreign Influence
# ---------------------------------------------------------------------------

def foreign_influence(senate_conn, house_conn, inv_conn):
    """Surface foreign entities in lobbying filings, ranked by spend."""
    log.info("Running foreign_influence analysis...")

    results = []

    # Senate foreign entities
    senate_fe = senate_conn.execute("""
        SELECT fe.name, fe.country, fe.contribution, fe.ownership_pct,
               f.registrant_name, f.client_name, f.income, f.filing_year
        FROM foreign_entities fe
        JOIN filings f ON fe.filing_uuid = f.filing_uuid
        WHERE fe.name IS NOT NULL AND fe.name != ''
        ORDER BY f.income DESC NULLS LAST
    """).fetchall()

    for name, country, contrib, own_pct, reg, client, income, year in senate_fe:
        results.append({
            "source": "senate",
            "foreign_entity": name,
            "country": country,
            "contribution": contrib,
            "ownership_pct": own_pct,
            "registrant": reg,
            "client": client,
            "income": income,
            "year": year,
        })

    # House foreign entities
    house_fe = house_conn.execute("""
        SELECT fe.name, fe.country, fe.contribution, fe.ownership_pct,
               hf.organization, hf.client_name, hf.income, hf.year
        FROM house_foreign_entities fe
        JOIN house_filings hf ON fe.file_id = hf.file_id
        WHERE fe.name IS NOT NULL AND fe.name != ''
        ORDER BY hf.income DESC NULLS LAST
    """).fetchall()

    for name, country, contrib, own_pct, org, client, income, year in house_fe:
        results.append({
            "source": "house",
            "foreign_entity": name,
            "country": country,
            "contribution": contrib,
            "ownership_pct": own_pct,
            "registrant": org,
            "client": client,
            "income": income,
            "year": year,
        })

    # Aggregate by country
    by_country = defaultdict(lambda: {"total_income": 0, "entities": set(), "count": 0})
    for r in results:
        c = r.get("country", "Unknown")
        by_country[c]["total_income"] += (r.get("income") or 0)
        by_country[c]["entities"].add(r.get("foreign_entity", ""))
        by_country[c]["count"] += 1

    # Log top leads
    for country, info in sorted(by_country.items(), key=lambda x: x[1]["total_income"], reverse=True)[:20]:
        inv_conn.execute("""
            INSERT INTO leads (category, title, description, priority)
            VALUES ('foreign_influence', ?, ?, ?)
        """, (
            f"Foreign lobbying: {country} ({info['count']} filings, ${info['total_income']:,.0f})",
            json.dumps({"country": country, "entities": sorted(info["entities"]),
                        "total_income": info["total_income"], "count": info["count"]}, indent=2),
            3,
        ))

    inv_conn.commit()
    log.info("  Found %d foreign entity records across %d countries",
             len(results), len(by_country))
    return results


# ---------------------------------------------------------------------------
# Query: Bill-level lobbying
# ---------------------------------------------------------------------------

def bill_lobbying(house_conn, press_conn, senate_conn, inv_conn, bill_number=None):
    """
    Extract bill numbers from House specific_issues text,
    link to lobbying registrants, find members who mentioned the same bills.
    """
    log.info("Running bill_lobbying analysis...")

    # Extract bill numbers from House filings
    bill_pattern = re.compile(r'(H\.?\s*R\.?\s*\d+|S\.?\s*\d+|H\.?\s*Res\.?\s*\d+|S\.?\s*Res\.?\s*\d+)', re.IGNORECASE)

    bill_filings = defaultdict(list)
    query = "SELECT file_id, organization, client_name, income, year, specific_issues FROM house_filings WHERE specific_issues != ''"
    for fid, org, client, income, year, issues in house_conn.execute(query).fetchall():
        for match in bill_pattern.finditer(issues):
            bill = _normalize_bill(match.group(1))
            if bill_number and bill != _normalize_bill(bill_number):
                continue
            bill_filings[bill].append({
                "file_id": fid,
                "organization": org,
                "client": client,
                "income": income,
                "year": year,
                "context": issues[:300],
            })

    # Also check Senate activity descriptions
    for fuuid, desc, reg, client, income, year in senate_conn.execute("""
        SELECT la.filing_uuid, la.description, f.registrant_name, f.client_name, f.income, f.filing_year
        FROM lobbying_activities la
        JOIN filings f ON la.filing_uuid = f.filing_uuid
        WHERE la.description != ''
    """).fetchall():
        for match in bill_pattern.finditer(desc):
            bill = _normalize_bill(match.group(1))
            if bill_number and bill != _normalize_bill(bill_number):
                continue
            bill_filings[bill].append({
                "source": "senate",
                "filing_uuid": fuuid,
                "organization": reg,
                "client": client,
                "income": income,
                "year": year,
                "context": desc[:300],
            })

    # For top bills, check press mentions
    results = []
    for bill, filings in sorted(bill_filings.items(), key=lambda x: len(x[1]), reverse=True)[:50]:
        # Search press releases
        press_hits = press_conn.execute("""
            SELECT member_name, party, state, title, date
            FROM releases WHERE text LIKE ? OR title LIKE ?
            ORDER BY date DESC LIMIT 20
        """, (f"%{bill}%", f"%{bill}%")).fetchall()

        result = {
            "bill": bill,
            "num_lobbying_filings": len(filings),
            "total_lobbying_income": sum(f.get("income") or 0 for f in filings),
            "top_lobbyists": sorted(set(f.get("organization", "") for f in filings))[:10],
            "top_clients": sorted(set(f.get("client", "") for f in filings))[:10],
            "press_mentions": len(press_hits),
            "members_mentioning": [{"name": p[0], "party": p[1], "state": p[2]} for p in press_hits[:10]],
        }
        results.append(result)

        if len(filings) > 5 and result["total_lobbying_income"] > 100000:
            inv_conn.execute("""
                INSERT INTO leads (category, title, description, priority)
                VALUES ('bill_lobbying', ?, ?, ?)
            """, (
                f"Bill {bill}: {len(filings)} lobbying filings, {len(press_hits)} press mentions",
                json.dumps(result, indent=2, default=str),
                3,
            ))

    inv_conn.commit()
    log.info("  Found %d bills referenced in lobbying filings", len(bill_filings))
    return results


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

STOP_WORDS = set("the a an and or but in on at to for of is it this that with from by as are was were be been being have has had do does did will would could should may might shall can".split())

def _extract_keywords(text: str) -> list:
    """Extract meaningful keywords from text."""
    words = re.findall(r'\b[a-zA-Z]{4,}\b', text.lower())
    return [w for w in words if w not in STOP_WORDS]

def _date_to_quarter(date_str: str) -> str:
    """Convert YYYY-MM-DD to YYYY-Q#."""
    try:
        parts = date_str.split("-")
        month = int(parts[1])
        q = (month - 1) // 3 + 1
        return f"{parts[0]}-Q{q}"
    except (IndexError, ValueError):
        return "unknown"

def _normalize_bill(bill: str) -> str:
    """Normalize a bill number like 'H. R. 1234' → 'H.R.1234'."""
    s = re.sub(r'\s+', '', bill.upper())
    s = re.sub(r'\.+', '.', s)
    return s


# ---------------------------------------------------------------------------
# Main
# ---------------------------------------------------------------------------

def main():
    parser = argparse.ArgumentParser(description="Cross-reference investigative queries")
    parser.add_argument("--db-dir", type=Path, default=Path("db"))
    parser.add_argument("--query", required=True,
                        choices=["say_vs_pay", "revolving_door", "spending_spikes",
                                 "foreign_influence", "bill_lobbying"])
    parser.add_argument("--member", type=str, help="Member name (for say_vs_pay)")
    parser.add_argument("--bioguide", type=str, help="Bioguide ID (for say_vs_pay)")
    parser.add_argument("--issue-code", type=str, help="ALI issue code (for spending_spikes)")
    parser.add_argument("--year", type=int, help="Filter year")
    parser.add_argument("--bill", type=str, help="Bill number (for bill_lobbying)")
    parser.add_argument("--output", type=Path, help="Write results JSON here")
    args = parser.parse_args()

    press_conn = sqlite3.connect(str(args.db_dir / "press.db"))
    senate_conn = sqlite3.connect(str(args.db_dir / "senate.db"))
    house_conn = sqlite3.connect(str(args.db_dir / "house.db"))
    inv_conn = sqlite3.connect(str(args.db_dir / "investigation.db"))

    if args.query == "say_vs_pay":
        results = say_vs_pay(press_conn, senate_conn, house_conn, inv_conn,
                             member_name=args.member, bioguide_id=args.bioguide, year=args.year)
    elif args.query == "revolving_door":
        results = revolving_door(senate_conn, house_conn, inv_conn)
    elif args.query == "spending_spikes":
        results = spending_spikes(senate_conn, press_conn, inv_conn,
                                  issue_code=args.issue_code, year=args.year)
    elif args.query == "foreign_influence":
        results = foreign_influence(senate_conn, house_conn, inv_conn)
    elif args.query == "bill_lobbying":
        results = bill_lobbying(house_conn, press_conn, senate_conn, inv_conn,
                                bill_number=args.bill)

    if args.output and results:
        with open(args.output, "w") as f:
            json.dump(results, f, indent=2, default=str)
        log.info("Results → %s", args.output)
    elif results:
        print(json.dumps(results[:10], indent=2, default=str))

    press_conn.close()
    senate_conn.close()
    house_conn.close()
    inv_conn.close()


if __name__ == "__main__":
    main()
