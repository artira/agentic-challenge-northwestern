#!/usr/bin/env python3
"""
verify.py — Scrape live data to verify and enrich findings.

Pulls from:
  - Senate LDA API (lda.senate.gov/api/v1/)
  - Congress.gov API (bills, members)
  - News search

Usage:
    pip install requests
    python3 lobby-watch/scripts/verify.py --db-dir db/ --out-dir verification/
"""

import argparse
import json
import sqlite3
import time
from pathlib import Path

try:
    import requests
except ImportError:
    print("Install requests: pip install requests")
    exit(1)

LDA_API = "https://lda.senate.gov/api/v1"
CONGRESS_API = "https://api.congress.gov/v3"


def run(db_dir, out_dir):
    out_dir.mkdir(parents=True, exist_ok=True)
    senate = sqlite3.connect(str(db_dir / "senate.db"))
    senate.row_factory = sqlite3.Row

    print("=" * 70)
    print("LIVE VERIFICATION — Scraping Senate LDA API + external sources")
    print("=" * 70)

    results = {}

    # 1. Verify McEntee filings via Senate LDA API
    print("\n1/6  Verifying McEntee/Tencent filings via Senate LDA API...")
    results["mcentee"] = verify_registrant_lda("JOHN MCENTEE", out_dir)

    # 2. Verify Tencent full filing list
    print("\n2/6  Pulling all Tencent filings from Senate LDA API...")
    results["tencent"] = verify_client_lda("TENCENT", out_dir)

    # 3. Verify Hanwha filings
    print("\n3/6  Pulling Hanwha filings from Senate LDA API...")
    results["hanwha"] = verify_client_lda("HANWHA", out_dir)

    # 4. Verify Nippon Steel filings
    print("\n4/6  Pulling Nippon Steel filings from Senate LDA API...")
    results["nippon"] = verify_client_lda("NIPPON STEEL", out_dir)

    # 5. Verify LOC Community Association
    print("\n5/6  Verifying LOC Community Association filing...")
    results["loc"] = verify_registrant_lda("LOC COMMUNITY ASSOCIATION", out_dir)

    # 6. Pull HR 40 bill info from Congress.gov
    print("\n6/6  Checking HR 40 on Congress.gov...")
    results["hr40"] = verify_bill("hr", 40, 118)

    # Cross-reference: compare our DB counts with live API counts
    print("\n" + "=" * 70)
    print("CROSS-REFERENCE: Local DB vs Live API")
    print("=" * 70)

    for label, client in [("Tencent", "TENCENT"), ("Hanwha", "HANWHA"), ("Nippon Steel", "NIPPON STEEL")]:
        db_count = senate.execute(
            "SELECT COUNT(*) FROM filings WHERE client_name LIKE ?", (f"%{client}%",)
        ).fetchone()[0]
        api_count = results.get(label.lower().replace(" ", ""), {}).get("count", "?")
        match = "✓" if db_count == api_count else "✗ MISMATCH"
        print(f"  {label}: DB={db_count}, API={api_count} {match}")

    # Save full results
    with open(out_dir / "verification_results.json", "w") as f:
        json.dump(results, f, indent=2, default=str)

    print(f"\nVerification data saved to {out_dir}/")
    senate.close()


def verify_registrant_lda(name, out_dir):
    """Search Senate LDA API for a registrant."""
    result = {"registrant": name, "filings": [], "count": 0}
    try:
        url = f"{LDA_API}/filings/"
        params = {"registrant_name": name, "filing_year": 2025}
        headers = {"Accept": "application/json"}
        resp = requests.get(url, params=params, headers=headers, timeout=30)

        if resp.status_code == 200:
            data = resp.json()
            result["count"] = data.get("count", 0)
            result["api_status"] = "success"

            for filing in data.get("results", [])[:20]:
                result["filings"].append({
                    "filing_uuid": filing.get("filing_uuid"),
                    "filing_type": filing.get("filing_type"),
                    "filing_period": filing.get("filing_period"),
                    "filing_year": filing.get("filing_year"),
                    "income": filing.get("income"),
                    "expenses": filing.get("expenses"),
                    "registrant": filing.get("registrant", {}).get("name"),
                    "client": filing.get("client", {}).get("name"),
                    "url": filing.get("filing_url") or f"https://lda.senate.gov/filings/public/filing/{filing.get('filing_uuid')}/print/",
                })
                print(f"    {filing.get('filing_period', '')} {filing.get('filing_year', '')}: "
                      f"{filing.get('registrant', {}).get('name', '')} → {filing.get('client', {}).get('name', '')} "
                      f"| ${filing.get('income') or 0:,.0f}")
        else:
            result["api_status"] = f"error_{resp.status_code}"
            print(f"    API returned {resp.status_code}")

    except Exception as e:
        result["api_status"] = f"error: {str(e)}"
        print(f"    Error: {e}")

    time.sleep(1)  # Rate limiting
    return result


def verify_client_lda(client_name, out_dir):
    """Search Senate LDA API for a client."""
    result = {"client": client_name, "filings": [], "count": 0, "total_income": 0,
              "registrants": set(), "years": set()}
    try:
        # Search across recent years
        for year in [2024, 2025, 2026]:
            url = f"{LDA_API}/filings/"
            params = {"client_name": client_name, "filing_year": year}
            headers = {"Accept": "application/json"}
            resp = requests.get(url, params=params, headers=headers, timeout=30)

            if resp.status_code == 200:
                data = resp.json()
                year_count = data.get("count", 0)
                result["count"] += year_count

                for filing in data.get("results", [])[:50]:
                    income = filing.get("income") or 0
                    if isinstance(income, str):
                        income = float(income.replace(",", "").replace("$", "")) if income else 0
                    result["total_income"] += income
                    reg_name = filing.get("registrant", {}).get("name", "")
                    result["registrants"].add(reg_name)
                    result["years"].add(year)

                    # Get lobbyists with covered positions
                    lobbyists_with_positions = []
                    for activity in filing.get("lobbying_activities", []):
                        for lob in activity.get("lobbyists", []):
                            cp = lob.get("covered_position", "")
                            if cp and cp.strip():
                                lobbyist_info = lob.get("lobbyist", {})
                                name = lobbyist_info.get("name", "") if isinstance(lobbyist_info, dict) else str(lobbyist_info)
                                lobbyists_with_positions.append({
                                    "name": name,
                                    "covered_position": cp
                                })

                    result["filings"].append({
                        "filing_uuid": filing.get("filing_uuid"),
                        "year": year,
                        "period": filing.get("filing_period"),
                        "registrant": reg_name,
                        "income": income,
                        "revolving_door_lobbyists": lobbyists_with_positions[:5],
                    })

                print(f"    {year}: {year_count} filings")
            else:
                print(f"    {year}: API error {resp.status_code}")

            time.sleep(1)

    except Exception as e:
        result["api_status"] = f"error: {str(e)}"
        print(f"    Error: {e}")

    result["registrants"] = sorted(result["registrants"])
    result["years"] = sorted(result["years"])

    print(f"    Total: {result['count']} filings, ${result['total_income']:,.0f}, "
          f"{len(result['registrants'])} firms")

    # Save individual client file
    safe_name = client_name.lower().replace(" ", "_")
    with open(out_dir / f"lda_live_{safe_name}.json", "w") as f:
        json.dump(result, f, indent=2, default=list)

    return result


def verify_bill(bill_type, bill_number, congress):
    """Check a bill on Congress.gov API."""
    result = {"bill": f"{bill_type.upper()} {bill_number}", "congress": congress}
    try:
        url = f"{CONGRESS_API}/bill/{congress}/{bill_type}/{bill_number}"
        resp = requests.get(url, params={"format": "json"}, timeout=15)
        if resp.status_code == 200:
            data = resp.json()
            bill = data.get("bill", {})
            result["title"] = bill.get("title", "")
            result["status"] = bill.get("latestAction", {}).get("text", "")
            result["introduced"] = bill.get("introducedDate", "")
            result["sponsors"] = bill.get("sponsors", [])
            result["api_status"] = "success"
            print(f"    {result['title'][:80]}")
            print(f"    Status: {result['status'][:80]}")
        else:
            result["api_status"] = f"error_{resp.status_code}"
            print(f"    API returned {resp.status_code}")
    except Exception as e:
        result["api_status"] = f"error: {str(e)}"
        print(f"    Error: {e}")
    return result


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Live verification of findings")
    parser.add_argument("--db-dir", type=Path, default=Path("db"))
    parser.add_argument("--out-dir", type=Path, default=Path("verification"))
    args = parser.parse_args()
    run(args.db_dir, args.out_dir)
