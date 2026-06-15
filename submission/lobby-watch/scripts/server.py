#!/usr/bin/env python3
"""
server.py — Local API server connecting the interactive agent to SQLite databases.

Exposes the investigation queries as REST endpoints so the React frontend
can query lobbying data, press releases, and investigation state directly.

Usage:
    pip install flask flask-cors
    python server.py --db-dir db/ --port 5001

Endpoints:
    GET /api/top_spenders?year=2025&limit=20
    GET /api/search_press?q=Nippon+Steel&limit=20&member=&party=&year=
    GET /api/client_profile?client=TENCENT
    GET /api/member_profile?member=Pelosi
    GET /api/issue_landscape?year=2025
    GET /api/search_lobbying?q=artificial+intelligence&limit=20
    GET /api/revolving_door?limit=50
    GET /api/covered_positions?search=chief+of+staff&limit=50
    GET /api/foreign_influence
    GET /api/data_quality?year=2025
    GET /api/tracker/status
    GET /api/tracker/leads?status=open&category=revolving_door
    GET /api/tracker/findings
    GET /api/members (list all members with press release counts)
    GET /api/issues  (list all issue codes with descriptions)
"""

import argparse
import json
import re
import sqlite3
from collections import Counter, defaultdict
from pathlib import Path

from flask import Flask, jsonify, request
from flask_cors import CORS

app = Flask(__name__)
CORS(app)

DB_DIR = Path("db")


def get_conn(name):
    conn = sqlite3.connect(str(DB_DIR / f"{name}.db"))
    conn.row_factory = sqlite3.Row
    return conn


def rows_to_dicts(rows):
    return [dict(r) for r in rows]


# ---------------------------------------------------------------------------
# Press release endpoints
# ---------------------------------------------------------------------------

@app.route("/api/search_press")
def search_press():
    q = request.args.get("q", "")
    limit = int(request.args.get("limit", 20))
    member = request.args.get("member", "")
    party = request.args.get("party", "")
    year = request.args.get("year", "")

    if not q:
        return jsonify({"error": "Missing query parameter 'q'"}), 400

    conn = get_conn("press")
    sql = """
        SELECT r.id, r.date, r.title, r.member_name, r.party, r.state, r.chamber,
               r.bioguide_id, r.url,
               snippet(releases_fts, 1, '>>>', '<<<', '...', 50) as excerpt
        FROM releases_fts
        JOIN releases r ON releases_fts.rowid = r.id
        WHERE releases_fts MATCH ?
    """
    params = [q]
    if member:
        sql += " AND r.member_name LIKE ?"
        params.append(f"%{member}%")
    if party:
        sql += " AND r.party = ?"
        params.append(party)
    if year:
        sql += " AND r.date LIKE ?"
        params.append(f"{year}%")
    sql += " ORDER BY r.date DESC LIMIT ?"
    params.append(limit)

    rows = conn.execute(sql, params).fetchall()
    conn.close()
    return jsonify(rows_to_dicts(rows))


@app.route("/api/member_profile")
def member_profile():
    name = request.args.get("member", "")
    if not name:
        return jsonify({"error": "Missing 'member' parameter"}), 400

    conn = get_conn("press")
    members = conn.execute("""
        SELECT member_name, party, state, chamber, bioguide_id,
               COUNT(*) as total_releases,
               MIN(date) as first_release,
               MAX(date) as last_release
        FROM releases WHERE member_name LIKE ?
        GROUP BY bioguide_id
    """, (f"%{name}%",)).fetchall()

    results = []
    for m in members:
        bio_id = m["bioguide_id"]

        # Top topics from titles
        titles = conn.execute(
            "SELECT title FROM releases WHERE bioguide_id = ?", (bio_id,)
        ).fetchall()
        stop = set("the a an and or but in on at to for of is it this that with from by as are was were been have has".split())
        words = Counter()
        for t in titles:
            for w in re.findall(r'\b[a-zA-Z]{4,}\b', t["title"].lower()):
                if w not in stop:
                    words[w] += 1

        # Monthly frequency
        monthly = conn.execute("""
            SELECT substr(date, 1, 7) as month, COUNT(*) as count
            FROM releases WHERE bioguide_id = ?
            GROUP BY month ORDER BY month DESC LIMIT 24
        """, (bio_id,)).fetchall()

        results.append({
            **dict(m),
            "top_topics": [{"word": w, "count": c} for w, c in words.most_common(20)],
            "monthly_activity": rows_to_dicts(monthly)
        })

    conn.close()
    return jsonify(results)


@app.route("/api/members")
def list_members():
    conn = get_conn("press")
    rows = conn.execute("""
        SELECT member_name, party, state, chamber, bioguide_id,
               COUNT(*) as release_count
        FROM releases
        WHERE member_name != ''
        GROUP BY bioguide_id
        ORDER BY release_count DESC
    """).fetchall()
    conn.close()
    return jsonify(rows_to_dicts(rows))


# ---------------------------------------------------------------------------
# Senate lobbying endpoints
# ---------------------------------------------------------------------------

@app.route("/api/top_spenders")
def top_spenders():
    year = request.args.get("year")
    limit = int(request.args.get("limit", 20))

    conn = get_conn("senate")
    sql = """
        SELECT client_name, registrant_name,
               SUM(COALESCE(income, 0)) as total_income,
               COUNT(*) as num_filings,
               GROUP_CONCAT(DISTINCT filing_period) as periods
        FROM filings WHERE income IS NOT NULL
    """
    params = []
    if year:
        sql += " AND filing_year = ?"
        params.append(int(year))
    sql += " GROUP BY client_name ORDER BY total_income DESC LIMIT ?"
    params.append(limit)

    rows = conn.execute(sql, params).fetchall()
    conn.close()
    return jsonify(rows_to_dicts(rows))


@app.route("/api/client_profile")
def client_profile():
    name = request.args.get("client", "")
    if not name:
        return jsonify({"error": "Missing 'client' parameter"}), 400

    conn = get_conn("senate")

    # Filings summary
    filings = conn.execute("""
        SELECT filing_year, filing_period, registrant_name, income, expenses, client_state
        FROM filings WHERE client_name LIKE ?
        ORDER BY filing_year DESC, filing_period
    """, (f"%{name}%",)).fetchall()

    total_income = sum(r["income"] or 0 for r in filings)
    registrants = sorted(set(r["registrant_name"] for r in filings if r["registrant_name"]))

    # Issues
    issues = conn.execute("""
        SELECT la.issue_code, ic.name as issue_name, COUNT(*) as count,
               GROUP_CONCAT(DISTINCT la.description) as descriptions
        FROM lobbying_activities la
        JOIN filings f ON la.filing_uuid = f.filing_uuid
        LEFT JOIN issue_codes ic ON la.issue_code = ic.code
        WHERE f.client_name LIKE ?
        GROUP BY la.issue_code ORDER BY count DESC LIMIT 15
    """, (f"%{name}%",)).fetchall()

    # Lobbyists with covered positions
    lobbyists = conn.execute("""
        SELECT DISTINCT l.name, l.covered_position
        FROM lobbyists l
        JOIN filings f ON l.filing_uuid = f.filing_uuid
        WHERE f.client_name LIKE ? AND l.name IS NOT NULL AND l.name != ''
        ORDER BY l.covered_position DESC
    """, (f"%{name}%",)).fetchall()

    # Yearly spend
    yearly = conn.execute("""
        SELECT filing_year, SUM(COALESCE(income, 0)) as spend, COUNT(*) as filings
        FROM filings WHERE client_name LIKE ?
        GROUP BY filing_year ORDER BY filing_year
    """, (f"%{name}%",)).fetchall()

    # Foreign entities
    foreign = conn.execute("""
        SELECT DISTINCT fe.name, fe.country, fe.contribution, fe.ownership_pct
        FROM foreign_entities fe
        JOIN filings f ON fe.filing_uuid = f.filing_uuid
        WHERE f.client_name LIKE ?
    """, (f"%{name}%",)).fetchall()

    conn.close()

    # House filings count
    try:
        hconn = get_conn("house")
        house_count = hconn.execute(
            "SELECT COUNT(*) as cnt FROM house_filings WHERE client_name LIKE ?",
            (f"%{name}%",)
        ).fetchone()["cnt"]
        hconn.close()
    except Exception:
        house_count = 0

    return jsonify({
        "client_name": name,
        "senate_filings": len(filings),
        "house_filings": house_count,
        "total_income": total_income,
        "registrants": registrants,
        "issues": rows_to_dicts(issues),
        "lobbyists": rows_to_dicts(lobbyists),
        "yearly_spend": rows_to_dicts(yearly),
        "foreign_entities": rows_to_dicts(foreign)
    })


@app.route("/api/issue_landscape")
def issue_landscape():
    year = request.args.get("year")
    conn = get_conn("senate")
    sql = """
        SELECT la.issue_code, ic.name as issue_name,
               COUNT(DISTINCT la.filing_uuid) as filings,
               SUM(COALESCE(f.income, 0)) as total_income,
               COUNT(DISTINCT f.client_name) as unique_clients
        FROM lobbying_activities la
        JOIN filings f ON la.filing_uuid = f.filing_uuid
        LEFT JOIN issue_codes ic ON la.issue_code = ic.code
    """
    params = []
    if year:
        sql += " WHERE f.filing_year = ?"
        params.append(int(year))
    sql += " GROUP BY la.issue_code ORDER BY total_income DESC LIMIT 30"

    rows = conn.execute(sql, params).fetchall()
    conn.close()
    return jsonify(rows_to_dicts(rows))


@app.route("/api/issues")
def list_issues():
    conn = get_conn("senate")
    rows = conn.execute("SELECT code, name FROM issue_codes ORDER BY code").fetchall()
    conn.close()
    return jsonify(rows_to_dicts(rows))


@app.route("/api/search_lobbying")
def search_lobbying():
    q = request.args.get("q", "")
    limit = int(request.args.get("limit", 20))
    if not q:
        return jsonify({"error": "Missing query parameter 'q'"}), 400

    conn = get_conn("senate")
    rows = conn.execute("""
        SELECT la.filing_uuid, la.issue_code, la.description,
               f.registrant_name, f.client_name, f.income, f.filing_year, f.filing_period
        FROM activities_fts
        JOIN lobbying_activities la ON activities_fts.rowid = la.id
        JOIN filings f ON la.filing_uuid = f.filing_uuid
        WHERE activities_fts MATCH ?
        ORDER BY f.income DESC NULLS LAST LIMIT ?
    """, (q, limit)).fetchall()
    conn.close()
    return jsonify(rows_to_dicts(rows))


@app.route("/api/revolving_door")
def revolving_door():
    limit = int(request.args.get("limit", 50))
    conn = get_conn("senate")

    rows = conn.execute("""
        SELECT l.name, l.covered_position,
               f.registrant_name, f.client_name, f.income, f.filing_year,
               COUNT(*) OVER (PARTITION BY l.name) as total_filings
        FROM lobbyists l
        JOIN filings f ON l.filing_uuid = f.filing_uuid
        WHERE l.covered_position IS NOT NULL AND l.covered_position != ''
        ORDER BY f.income DESC NULLS LAST
    """).fetchall()
    conn.close()

    # Aggregate by lobbyist
    profiles = defaultdict(lambda: {
        "positions": set(), "clients": set(), "registrants": set(),
        "total_income": 0, "filing_count": 0, "years": set()
    })
    for r in rows:
        p = profiles[r["name"]]
        p["positions"].add(r["covered_position"])
        p["clients"].add(r["client_name"])
        p["registrants"].add(r["registrant_name"])
        p["total_income"] += (r["income"] or 0)
        p["filing_count"] += 1
        if r["filing_year"]:
            p["years"].add(r["filing_year"])

    results = []
    for name, p in sorted(profiles.items(), key=lambda x: x[1]["total_income"], reverse=True)[:limit]:
        results.append({
            "name": name,
            "covered_positions": sorted(p["positions"]),
            "clients": sorted(p["clients"])[:10],
            "registrants": sorted(p["registrants"])[:5],
            "total_income": p["total_income"],
            "filing_count": p["filing_count"],
            "years": sorted(p["years"])
        })

    return jsonify(results)


@app.route("/api/covered_positions")
def covered_positions():
    search = request.args.get("search", "")
    limit = int(request.args.get("limit", 50))

    conn = get_conn("senate")
    sql = """
        SELECT name, covered_position, COUNT(DISTINCT filing_uuid) as filings
        FROM lobbyists
        WHERE covered_position IS NOT NULL AND covered_position != ''
    """
    params = []
    if search:
        sql += " AND covered_position LIKE ?"
        params.append(f"%{search}%")
    sql += " GROUP BY name, covered_position ORDER BY filings DESC LIMIT ?"
    params.append(limit)

    rows = conn.execute(sql, params).fetchall()
    conn.close()
    return jsonify(rows_to_dicts(rows))


@app.route("/api/foreign_influence")
def foreign_influence():
    conn = get_conn("senate")
    rows = conn.execute("""
        SELECT fe.name as entity_name, fe.country, fe.contribution, fe.ownership_pct,
               f.registrant_name, f.client_name, f.income, f.filing_year
        FROM foreign_entities fe
        JOIN filings f ON fe.filing_uuid = f.filing_uuid
        WHERE fe.name IS NOT NULL AND fe.name != ''
        ORDER BY f.income DESC NULLS LAST LIMIT 200
    """).fetchall()
    conn.close()

    # Aggregate by country
    by_country = defaultdict(lambda: {"total_income": 0, "entities": set(), "clients": set(), "count": 0})
    for r in rows:
        c = r["country"] or "Unknown"
        by_country[c]["total_income"] += (r["income"] or 0)
        by_country[c]["entities"].add(r["entity_name"])
        by_country[c]["clients"].add(r["client_name"])
        by_country[c]["count"] += 1

    summary = []
    for country, info in sorted(by_country.items(), key=lambda x: x[1]["total_income"], reverse=True):
        summary.append({
            "country": country,
            "total_income": info["total_income"],
            "entity_count": len(info["entities"]),
            "client_count": len(info["clients"]),
            "filing_count": info["count"],
            "entities": sorted(info["entities"])[:10],
            "clients": sorted(info["clients"])[:10]
        })

    return jsonify({"records": rows_to_dicts(rows), "by_country": summary})


@app.route("/api/data_quality")
def data_quality():
    year = request.args.get("year")

    results = {}
    conn = get_conn("senate")

    where = f" WHERE filing_year = {int(year)}" if year else ""

    total = conn.execute(f"SELECT COUNT(*) as n FROM filings{where}").fetchone()["n"]
    missing_income = conn.execute(f"SELECT COUNT(*) as n FROM filings{where}{' AND' if year else ' WHERE'} income IS NULL").fetchone()["n"]
    missing_expenses = conn.execute(f"SELECT COUNT(*) as n FROM filings{where}{' AND' if year else ' WHERE'} expenses IS NULL").fetchone()["n"]
    missing_state = conn.execute(f"SELECT COUNT(*) as n FROM filings{where}{' AND' if year else ' WHERE'} (client_state IS NULL OR client_state = '')").fetchone()["n"]

    results["senate"] = {
        "total_filings": total,
        "missing_income": missing_income,
        "missing_income_pct": round(100 * missing_income / max(total, 1), 1),
        "missing_expenses": missing_expenses,
        "missing_state": missing_state
    }
    conn.close()

    try:
        hconn = get_conn("house")
        h_total = hconn.execute("SELECT COUNT(*) as n FROM house_filings").fetchone()["n"]
        h_empty = hconn.execute("SELECT COUNT(*) as n FROM house_filings WHERE specific_issues IS NULL OR specific_issues = ''").fetchone()["n"]
        results["house"] = {"total_filings": h_total, "empty_issues": h_empty}
        hconn.close()
    except Exception:
        results["house"] = {"error": "house.db not available"}

    try:
        pconn = get_conn("press")
        low = pconn.execute("""
            SELECT member_name, party, state, COUNT(*) as cnt
            FROM releases GROUP BY bioguide_id HAVING cnt < 5
            ORDER BY cnt ASC
        """).fetchall()
        results["press"] = {"low_activity_members": len(low)}
        pconn.close()
    except Exception:
        results["press"] = {"error": "press.db not available"}

    return jsonify(results)


# ---------------------------------------------------------------------------
# Tracker endpoints
# ---------------------------------------------------------------------------

@app.route("/api/tracker/status")
def tracker_status():
    try:
        conn = get_conn("investigation")
    except Exception:
        return jsonify({"error": "investigation.db not found — run ingest.py --only tracker first"})

    leads_by_status = dict(conn.execute(
        "SELECT status, COUNT(*) FROM leads GROUP BY status"
    ).fetchall())
    leads_by_category = dict(conn.execute(
        "SELECT category, COUNT(*) FROM leads GROUP BY category"
    ).fetchall())
    evidence_count = conn.execute("SELECT COUNT(*) FROM evidence").fetchone()[0]
    findings_count = conn.execute("SELECT COUNT(*) FROM findings").fetchone()[0]
    entities_count = conn.execute("SELECT COUNT(*) FROM entities").fetchone()[0]

    top_priority = conn.execute("""
        SELECT id, title, category, priority, status
        FROM leads WHERE status IN ('open', 'investigating')
        ORDER BY priority ASC LIMIT 15
    """).fetchall()

    conn.close()
    return jsonify({
        "leads_by_status": leads_by_status,
        "leads_by_category": leads_by_category,
        "evidence_count": evidence_count,
        "findings_count": findings_count,
        "entities_count": entities_count,
        "top_priority_leads": rows_to_dicts(top_priority)
    })


@app.route("/api/tracker/leads")
def tracker_leads():
    status = request.args.get("status")
    category = request.args.get("category")
    limit = int(request.args.get("limit", 50))

    try:
        conn = get_conn("investigation")
    except Exception:
        return jsonify([])

    sql = "SELECT * FROM leads WHERE 1=1"
    params = []
    if status:
        sql += " AND status = ?"
        params.append(status)
    if category:
        sql += " AND category = ?"
        params.append(category)
    sql += " ORDER BY priority ASC, updated DESC LIMIT ?"
    params.append(limit)

    rows = conn.execute(sql, params).fetchall()
    conn.close()
    return jsonify(rows_to_dicts(rows))


@app.route("/api/tracker/findings")
def tracker_findings():
    try:
        conn = get_conn("investigation")
    except Exception:
        return jsonify([])

    rows = conn.execute("""
        SELECT f.*, l.category, l.title as lead_title
        FROM findings f
        LEFT JOIN leads l ON f.lead_id = l.id
        ORDER BY f.created DESC
    """).fetchall()
    conn.close()
    return jsonify(rows_to_dicts(rows))


# ---------------------------------------------------------------------------
# Health check
# ---------------------------------------------------------------------------

@app.route("/api/health")
def health():
    dbs = {}
    for name in ["press", "senate", "house", "investigation"]:
        path = DB_DIR / f"{name}.db"
        dbs[name] = path.exists()
    return jsonify({"status": "ok", "databases": dbs, "db_dir": str(DB_DIR)})


# ---------------------------------------------------------------------------
# Main
# ---------------------------------------------------------------------------

if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Lobby Watch API server")
    parser.add_argument("--db-dir", type=Path, default=Path("db"))
    parser.add_argument("--port", type=int, default=5001)
    parser.add_argument("--host", default="127.0.0.1")
    args = parser.parse_args()

    DB_DIR = args.db_dir

    print(f"\n  LOBBY WATCH API SERVER")
    print(f"  Database dir: {DB_DIR.resolve()}")
    print(f"  Endpoints:    http://{args.host}:{args.port}/api/health")
    print(f"                http://{args.host}:{args.port}/api/top_spenders?year=2025")
    print(f"                http://{args.host}:{args.port}/api/search_press?q=Nippon+Steel")
    print(f"                http://{args.host}:{args.port}/api/client_profile?client=TENCENT")
    print(f"  Docs:         See server.py header for all endpoints\n")

    app.run(host=args.host, port=args.port, debug=True)

import requests as http_requests

@app.route("/api/chat", methods=["POST"])
def chat_proxy():
    """Proxy AI chat to Anthropic API with server-side API key."""
    import os
    api_key = os.environ.get("ANTHROPIC_API_KEY", "")
    if not api_key:
        return jsonify({"error": "Set ANTHROPIC_API_KEY environment variable"}), 500

    body = request.get_json()
    messages = body.get("messages", [])

    system = """You are an investigative journalism assistant analyzing congressional lobbying data (2022-2026). You know about: Tencent ($7.25M, McEntee revolving door), Hanwha ($7.55M, say-vs-pay, SHIPS Act, Pine Bluff), Nippon Steel ($8.17M, Gephardt Group, US Steel), Ballard Partners (hub for 3 foreign clients $20M+), Korea Zinc ($4.49M, gov equity stakes), $180M data anomaly. Be specific with names, amounts, filing counts. Keep answers concise and journalistic."""

    try:
        resp = http_requests.post(
            "https://api.anthropic.com/v1/messages",
            headers={
                "x-api-key": api_key,
                "anthropic-version": "2023-06-01",
                "content-type": "application/json"
            },
            json={
                "model": "claude-sonnet-4-20250514",
                "max_tokens": 1000,
                "system": system,
                "messages": messages
            }
        )
        return jsonify(resp.json())
    except Exception as e:
        return jsonify({"error": str(e)}), 500
