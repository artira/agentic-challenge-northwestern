#!/usr/bin/env python3
"""
tracker.py — Investigation state manager.

Keeps track of leads, evidence, findings, and session history so the
journalist doesn't have to re-brief the agent across sessions.

Usage:
    python scripts/tracker.py --db-dir db/ status
    python scripts/tracker.py --db-dir db/ leads [--status open] [--category say_vs_pay]
    python scripts/tracker.py --db-dir db/ add-evidence --lead-id 1 --source-db senate --source-id <uuid> --text "..."
    python scripts/tracker.py --db-dir db/ add-finding --lead-id 1 --headline "..." --summary "..."
    python scripts/tracker.py --db-dir db/ update-lead --lead-id 1 --status confirmed
    python scripts/tracker.py --db-dir db/ export --format markdown
    python scripts/tracker.py --db-dir db/ briefing
"""

import argparse
import json
import sqlite3
import sys
from datetime import datetime
from pathlib import Path
from textwrap import indent


def get_conn(db_dir: Path) -> sqlite3.Connection:
    conn = sqlite3.connect(str(db_dir / "investigation.db"))
    conn.row_factory = sqlite3.Row
    return conn


# ---------------------------------------------------------------------------
# Commands
# ---------------------------------------------------------------------------

def cmd_status(conn):
    """Print a high-level investigation dashboard."""
    stats = {}
    stats["leads"] = dict(conn.execute(
        "SELECT status, COUNT(*) FROM leads GROUP BY status"
    ).fetchall())
    stats["leads_by_category"] = dict(conn.execute(
        "SELECT category, COUNT(*) FROM leads GROUP BY category"
    ).fetchall())
    stats["evidence_count"] = conn.execute("SELECT COUNT(*) FROM evidence").fetchone()[0]
    stats["findings_count"] = conn.execute("SELECT COUNT(*) FROM findings").fetchone()[0]
    stats["entities_count"] = conn.execute("SELECT COUNT(*) FROM entities").fetchone()[0]

    top_priority = conn.execute("""
        SELECT id, title, category, priority, status
        FROM leads WHERE status IN ('open', 'investigating')
        ORDER BY priority ASC LIMIT 10
    """).fetchall()

    print("=" * 70)
    print("INVESTIGATION STATUS")
    print("=" * 70)
    print(f"\nLeads by status:    {dict(stats['leads'])}")
    print(f"Leads by category:  {dict(stats['leads_by_category'])}")
    print(f"Evidence records:   {stats['evidence_count']}")
    print(f"Findings:           {stats['findings_count']}")
    print(f"Resolved entities:  {stats['entities_count']}")

    if top_priority:
        print(f"\nTop priority leads:")
        for row in top_priority:
            print(f"  [{row['id']}] P{row['priority']} ({row['status']}) "
                  f"[{row['category']}] {row['title'][:70]}")

    # Recent sessions
    recent = conn.execute("""
        SELECT timestamp, action, details FROM session_log
        ORDER BY timestamp DESC LIMIT 5
    """).fetchall()
    if recent:
        print(f"\nRecent activity:")
        for row in recent:
            print(f"  {row['timestamp']}: {row['action']} — {(row['details'] or '')[:60]}")

    print()


def cmd_leads(conn, status=None, category=None, limit=50):
    """List leads with optional filters."""
    query = "SELECT * FROM leads WHERE 1=1"
    params = []
    if status:
        query += " AND status = ?"
        params.append(status)
    if category:
        query += " AND category = ?"
        params.append(category)
    query += " ORDER BY priority ASC, updated DESC LIMIT ?"
    params.append(limit)

    leads = conn.execute(query, params).fetchall()

    for lead in leads:
        print(f"\n--- Lead #{lead['id']} ---")
        print(f"Title:    {lead['title']}")
        print(f"Category: {lead['category']}  |  Status: {lead['status']}  |  Priority: {lead['priority']}")
        print(f"Created:  {lead['created']}  |  Updated: {lead['updated']}")
        desc = lead['description']
        if desc and len(desc) > 200:
            desc = desc[:200] + "..."
        print(f"Details:  {desc}")

        # Count evidence
        ev_count = conn.execute(
            "SELECT COUNT(*) FROM evidence WHERE lead_id = ?", (lead['id'],)
        ).fetchone()[0]
        print(f"Evidence: {ev_count} records")


def cmd_add_evidence(conn, lead_id, source_db, source_id, text, notes=None):
    """Attach evidence to a lead."""
    conn.execute("""
        INSERT INTO evidence (lead_id, source_db, source_id, source_text, notes)
        VALUES (?,?,?,?,?)
    """, (lead_id, source_db, source_id, text, notes))
    conn.execute(
        "UPDATE leads SET updated = datetime('now') WHERE id = ?", (lead_id,)
    )
    conn.execute("""
        INSERT INTO session_log (action, details)
        VALUES ('add_evidence', ?)
    """, (f"Lead #{lead_id}: {source_db}/{source_id}",))
    conn.commit()
    print(f"Evidence added to lead #{lead_id}")


def cmd_add_finding(conn, lead_id, headline, summary, evidence_ids=None, confidence="medium"):
    """Record a finding."""
    conn.execute("""
        INSERT INTO findings (lead_id, headline, summary, evidence_ids, confidence)
        VALUES (?,?,?,?,?)
    """, (lead_id, headline, summary, evidence_ids or "", confidence))
    conn.execute(
        "UPDATE leads SET status = 'confirmed', updated = datetime('now') WHERE id = ?",
        (lead_id,)
    )
    conn.execute("""
        INSERT INTO session_log (action, details)
        VALUES ('add_finding', ?)
    """, (f"Lead #{lead_id}: {headline}",))
    conn.commit()
    print(f"Finding recorded for lead #{lead_id}: {headline}")


def cmd_update_lead(conn, lead_id, status=None, priority=None, title=None):
    """Update a lead's status, priority, or title."""
    updates = []
    params = []
    if status:
        updates.append("status = ?")
        params.append(status)
    if priority is not None:
        updates.append("priority = ?")
        params.append(priority)
    if title:
        updates.append("title = ?")
        params.append(title)
    updates.append("updated = datetime('now')")

    if not params:
        print("Nothing to update")
        return

    params.append(lead_id)
    conn.execute(f"UPDATE leads SET {', '.join(updates)} WHERE id = ?", params)
    conn.execute("""
        INSERT INTO session_log (action, details)
        VALUES ('update_lead', ?)
    """, (f"Lead #{lead_id}: status={status}, priority={priority}",))
    conn.commit()
    print(f"Lead #{lead_id} updated")


def cmd_briefing(conn):
    """
    Generate a briefing document summarizing the current investigation state.
    Designed to be fed into an LLM at the start of a new session.
    """
    print("# Investigation Briefing")
    print(f"Generated: {datetime.now().isoformat()}\n")

    # Active leads
    active = conn.execute("""
        SELECT * FROM leads WHERE status IN ('open', 'investigating')
        ORDER BY priority ASC
    """).fetchall()

    print(f"## Active Leads ({len(active)})\n")
    for lead in active:
        print(f"### Lead #{lead['id']}: {lead['title']}")
        print(f"- Category: {lead['category']}")
        print(f"- Priority: {lead['priority']} | Status: {lead['status']}")
        print(f"- Created: {lead['created']}")

        # Evidence
        evidence = conn.execute(
            "SELECT * FROM evidence WHERE lead_id = ?", (lead['id'],)
        ).fetchall()
        if evidence:
            print(f"- Evidence ({len(evidence)} items):")
            for ev in evidence:
                print(f"  - [{ev['source_db']}/{ev['source_id']}] {(ev['source_text'] or '')[:100]}")
        print()

    # Confirmed findings
    findings = conn.execute("""
        SELECT * FROM findings ORDER BY created DESC
    """).fetchall()

    if findings:
        print(f"\n## Confirmed Findings ({len(findings)})\n")
        for f in findings:
            print(f"### {f['headline']}")
            print(f"- Confidence: {f['confidence']}")
            print(f"- Lead: #{f['lead_id']}")
            print(f"- Summary: {f['summary'][:300]}")
            print()

    # Dead leads (lessons learned)
    dead = conn.execute(
        "SELECT id, title, category FROM leads WHERE status = 'dead'"
    ).fetchall()
    if dead:
        print(f"\n## Dead Leads ({len(dead)})")
        print("These were investigated and ruled out:\n")
        for d in dead:
            print(f"- #{d['id']}: {d['title']} [{d['category']}]")

    # Key entities
    entities = conn.execute("""
        SELECT canonical_name, entity_type, aliases
        FROM entities ORDER BY canonical_name LIMIT 50
    """).fetchall()
    if entities:
        print(f"\n## Key Entities ({len(entities)})\n")
        for e in entities:
            aliases = json.loads(e['aliases'] or "[]")
            alias_str = f" (aka: {', '.join(aliases[:3])})" if aliases else ""
            print(f"- [{e['entity_type']}] {e['canonical_name']}{alias_str}")


def cmd_export(conn, fmt="markdown"):
    """Export findings report."""
    findings = conn.execute("""
        SELECT f.*, l.category, l.title as lead_title
        FROM findings f
        LEFT JOIN leads l ON f.lead_id = l.id
        ORDER BY f.created
    """).fetchall()

    if fmt == "markdown":
        print("# Investigative Findings Report")
        print(f"\nGenerated: {datetime.now().isoformat()}")
        print(f"Total findings: {len(findings)}\n")
        print("---\n")

        for f in findings:
            print(f"## {f['headline']}\n")
            print(f"**Confidence:** {f['confidence']}  ")
            print(f"**Category:** {f['category']}  ")
            print(f"**Lead:** #{f['lead_id']} — {f['lead_title']}\n")
            print(f"{f['summary']}\n")

            # Linked evidence
            if f['evidence_ids']:
                ev_ids = [int(x.strip()) for x in f['evidence_ids'].split(",") if x.strip()]
                if ev_ids:
                    placeholders = ",".join("?" * len(ev_ids))
                    evidence = conn.execute(
                        f"SELECT * FROM evidence WHERE id IN ({placeholders})", ev_ids
                    ).fetchall()
                    if evidence:
                        print("### Supporting Evidence\n")
                        for ev in evidence:
                            print(f"- **Source:** {ev['source_db']}/{ev['source_id']}")
                            print(f"  > {(ev['source_text'] or '')[:200]}")
                            if ev['notes']:
                                print(f"  *Note: {ev['notes']}*")
                            print()

            print("---\n")

    elif fmt == "json":
        output = []
        for f in findings:
            output.append({
                "id": f['id'],
                "headline": f['headline'],
                "summary": f['summary'],
                "confidence": f['confidence'],
                "category": f['category'],
                "lead_id": f['lead_id'],
                "created": f['created'],
            })
        print(json.dumps(output, indent=2))


# ---------------------------------------------------------------------------
# Main
# ---------------------------------------------------------------------------

def main():
    parser = argparse.ArgumentParser(description="Investigation state tracker")
    parser.add_argument("--db-dir", type=Path, default=Path("db"))
    sub = parser.add_subparsers(dest="command")

    sub.add_parser("status")
    sub.add_parser("briefing")

    leads_p = sub.add_parser("leads")
    leads_p.add_argument("--status", choices=["open", "investigating", "confirmed", "dead"])
    leads_p.add_argument("--category")
    leads_p.add_argument("--limit", type=int, default=50)

    ev_p = sub.add_parser("add-evidence")
    ev_p.add_argument("--lead-id", type=int, required=True)
    ev_p.add_argument("--source-db", required=True)
    ev_p.add_argument("--source-id", required=True)
    ev_p.add_argument("--text", required=True)
    ev_p.add_argument("--notes")

    find_p = sub.add_parser("add-finding")
    find_p.add_argument("--lead-id", type=int, required=True)
    find_p.add_argument("--headline", required=True)
    find_p.add_argument("--summary", required=True)
    find_p.add_argument("--evidence-ids")
    find_p.add_argument("--confidence", default="medium", choices=["low", "medium", "high"])

    up_p = sub.add_parser("update-lead")
    up_p.add_argument("--lead-id", type=int, required=True)
    up_p.add_argument("--status", choices=["open", "investigating", "confirmed", "dead"])
    up_p.add_argument("--priority", type=int)
    up_p.add_argument("--title")

    exp_p = sub.add_parser("export")
    exp_p.add_argument("--format", default="markdown", choices=["markdown", "json"])

    args = parser.parse_args()

    if not args.command:
        parser.print_help()
        return

    conn = get_conn(args.db_dir)

    if args.command == "status":
        cmd_status(conn)
    elif args.command == "briefing":
        cmd_briefing(conn)
    elif args.command == "leads":
        cmd_leads(conn, status=args.status, category=args.category, limit=args.limit)
    elif args.command == "add-evidence":
        cmd_add_evidence(conn, args.lead_id, args.source_db, args.source_id, args.text, args.notes)
    elif args.command == "add-finding":
        cmd_add_finding(conn, args.lead_id, args.headline, args.summary, args.evidence_ids, args.confidence)
    elif args.command == "update-lead":
        cmd_update_lead(conn, args.lead_id, status=args.status, priority=args.priority, title=args.title)
    elif args.command == "export":
        cmd_export(conn, fmt=args.format)

    conn.close()


if __name__ == "__main__":
    main()
