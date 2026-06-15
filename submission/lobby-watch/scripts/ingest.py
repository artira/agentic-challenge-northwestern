#!/usr/bin/env python3
"""
ingest.py — Build SQLite databases from the raw corpus.

Pushes heavy lifting (parsing, filtering, aggregation) to deterministic SQL
so the LLM agent spends its token budget on reasoning, not scanning.

Usage:
    python scripts/ingest.py --data-dir data/ --db-dir db/

Outputs:
    db/press.db        — Congress press releases with FTS5 full-text search
    db/senate.db       — Senate LDA filings and contributions
    db/house.db        — House LDA registrations and quarterly reports
    db/investigation.db — Investigation tracker (leads, findings, evidence)
"""

import argparse
import json
import logging
import sqlite3
import xml.etree.ElementTree as ET
from pathlib import Path

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
log = logging.getLogger(__name__)

# ---------------------------------------------------------------------------
# Press releases
# ---------------------------------------------------------------------------

def ingest_press(data_dir: Path, db_path: Path):
    """Parse all JSONL press-release files into a searchable SQLite DB."""
    log.info("Ingesting press releases → %s", db_path)
    conn = sqlite3.connect(str(db_path))
    conn.execute("PRAGMA journal_mode=WAL")
    conn.execute("PRAGMA synchronous=NORMAL")

    conn.executescript("""
        CREATE TABLE IF NOT EXISTS releases (
            id          INTEGER PRIMARY KEY AUTOINCREMENT,
            url         TEXT,
            title       TEXT,
            date        TEXT,
            date_source TEXT,
            source      TEXT,
            domain      TEXT,
            bioguide_id TEXT,
            member_name TEXT,
            party       TEXT,
            state       TEXT,
            chamber     TEXT,
            text        TEXT
        );
        CREATE INDEX IF NOT EXISTS idx_releases_date ON releases(date);
        CREATE INDEX IF NOT EXISTS idx_releases_bioguide ON releases(bioguide_id);
        CREATE INDEX IF NOT EXISTS idx_releases_party ON releases(party);
        CREATE INDEX IF NOT EXISTS idx_releases_state ON releases(state);
    """)

    # FTS5 virtual table for full-text search
    conn.execute("""
        CREATE VIRTUAL TABLE IF NOT EXISTS releases_fts USING fts5(
            title, text, member_name, state, party,
            content=releases,
            content_rowid=id
        )
    """)

    press_root = data_dir / "congress_press"
    jsonl_files = sorted(press_root.rglob("*.jsonl"))
    log.info("Found %d JSONL files", len(jsonl_files))

    total = 0
    for path in jsonl_files:
        batch = []
        with open(path, encoding="utf-8") as f:
            for line_num, line in enumerate(f, 1):
                line = line.strip()
                if not line:
                    continue
                try:
                    rec = json.loads(line)
                except json.JSONDecodeError:
                    log.warning("Bad JSON in %s line %d", path.name, line_num)
                    continue

                member = rec.get("member") or {}
                batch.append((
                    rec.get("url"),
                    rec.get("title", ""),
                    rec.get("date", ""),
                    rec.get("date_source", ""),
                    rec.get("source", ""),
                    rec.get("domain", ""),
                    member.get("bioguide_id", ""),
                    member.get("name", ""),
                    member.get("party", ""),
                    member.get("state", ""),
                    member.get("chamber", ""),
                    rec.get("text", ""),
                ))

        if batch:
            conn.executemany("""
                INSERT INTO releases
                    (url, title, date, date_source, source, domain,
                     bioguide_id, member_name, party, state, chamber, text)
                VALUES (?,?,?,?,?,?,?,?,?,?,?,?)
            """, batch)

            # Populate FTS index
            conn.executemany("""
                INSERT INTO releases_fts(rowid, title, text, member_name, state, party)
                SELECT id, title, text, member_name, state, party
                FROM releases WHERE id > ?
            """, [(total,)])

            total += len(batch)
            log.info("  %s: %d records (running total: %d)", path.name, len(batch), total)

    conn.commit()
    log.info("Press releases done: %d total records", total)
    conn.close()


# ---------------------------------------------------------------------------
# Senate LDA filings
# ---------------------------------------------------------------------------

def ingest_senate(data_dir: Path, db_path: Path):
    """Parse Senate LDA filings and contributions into SQLite."""
    log.info("Ingesting Senate LDA data → %s", db_path)
    conn = sqlite3.connect(str(db_path))
    conn.execute("PRAGMA journal_mode=WAL")
    conn.execute("PRAGMA synchronous=NORMAL")

    conn.executescript("""
        CREATE TABLE IF NOT EXISTS filings (
            filing_uuid     TEXT PRIMARY KEY,
            filing_type     TEXT,
            filing_period   TEXT,
            filing_year     INTEGER,
            income          REAL,
            expenses        REAL,
            registrant_id   TEXT,
            registrant_name TEXT,
            client_id       TEXT,
            client_name     TEXT,
            client_state    TEXT,
            client_country  TEXT
        );
        CREATE INDEX IF NOT EXISTS idx_filings_year ON filings(filing_year);
        CREATE INDEX IF NOT EXISTS idx_filings_registrant ON filings(registrant_name);
        CREATE INDEX IF NOT EXISTS idx_filings_client ON filings(client_name);

        CREATE TABLE IF NOT EXISTS lobbying_activities (
            id              INTEGER PRIMARY KEY AUTOINCREMENT,
            filing_uuid     TEXT,
            issue_code      TEXT,
            description     TEXT,
            FOREIGN KEY (filing_uuid) REFERENCES filings(filing_uuid)
        );
        CREATE INDEX IF NOT EXISTS idx_activities_issue ON lobbying_activities(issue_code);
        CREATE INDEX IF NOT EXISTS idx_activities_filing ON lobbying_activities(filing_uuid);

        CREATE TABLE IF NOT EXISTS lobbyists (
            id              INTEGER PRIMARY KEY AUTOINCREMENT,
            filing_uuid     TEXT,
            activity_id     INTEGER,
            name            TEXT,
            covered_position TEXT,
            FOREIGN KEY (filing_uuid) REFERENCES filings(filing_uuid)
        );
        CREATE INDEX IF NOT EXISTS idx_lobbyists_name ON lobbyists(name);
        CREATE INDEX IF NOT EXISTS idx_lobbyists_covered ON lobbyists(covered_position);

        CREATE TABLE IF NOT EXISTS gov_entities (
            id              INTEGER PRIMARY KEY AUTOINCREMENT,
            filing_uuid     TEXT,
            activity_id     INTEGER,
            entity_name     TEXT,
            FOREIGN KEY (filing_uuid) REFERENCES filings(filing_uuid)
        );

        CREATE TABLE IF NOT EXISTS foreign_entities (
            id              INTEGER PRIMARY KEY AUTOINCREMENT,
            filing_uuid     TEXT,
            name            TEXT,
            country         TEXT,
            contribution    REAL,
            ownership_pct   REAL
        );

        CREATE TABLE IF NOT EXISTS contributions (
            id              INTEGER PRIMARY KEY AUTOINCREMENT,
            filing_uuid     TEXT,
            filer_type      TEXT,
            registrant_name TEXT,
            lobbyist_name   TEXT
        );

        CREATE TABLE IF NOT EXISTS contribution_items (
            id              INTEGER PRIMARY KEY AUTOINCREMENT,
            contribution_id INTEGER,
            type            TEXT,
            amount          REAL,
            payee           TEXT,
            honoree         TEXT,
            contributor_name TEXT,
            date            TEXT,
            FOREIGN KEY (contribution_id) REFERENCES contributions(id)
        );
        CREATE INDEX IF NOT EXISTS idx_contribitems_payee ON contribution_items(payee);
        CREATE INDEX IF NOT EXISTS idx_contribitems_honoree ON contribution_items(honoree);

        CREATE TABLE IF NOT EXISTS pacs (
            id              INTEGER PRIMARY KEY AUTOINCREMENT,
            contribution_id INTEGER,
            pac_name        TEXT
        );
    """)

    # Also create FTS for lobbying activity descriptions
    conn.execute("""
        CREATE VIRTUAL TABLE IF NOT EXISTS activities_fts USING fts5(
            description, issue_code,
            content=lobbying_activities,
            content_rowid=id
        )
    """)

    senate_root = data_dir / "senate"

    # Load filings per year
    total_filings = 0
    total_activities = 0
    for year_dir in sorted(senate_root.iterdir()):
        if not year_dir.is_dir() or year_dir.name == "constants":
            continue
        filings_path = year_dir / "filings" / f"filings_{year_dir.name}.json"
        if not filings_path.exists():
            log.warning("Missing %s", filings_path)
            continue

        log.info("  Loading %s", filings_path.name)
        with open(filings_path, encoding="utf-8") as f:
            filings = json.load(f)

        for filing in filings:
            reg = filing.get("registrant", {})
            cli = filing.get("client", {})

            conn.execute("""
                INSERT OR IGNORE INTO filings VALUES (?,?,?,?,?,?,?,?,?,?,?,?)
            """, (
                filing.get("filing_uuid", ""),
                filing.get("filing_type", ""),
                filing.get("filing_period", ""),
                filing.get("filing_year"),
                _parse_money(filing.get("income")),
                _parse_money(filing.get("expenses")),
                str(reg.get("id", "")),
                reg.get("name", ""),
                str(cli.get("id", "")),
                cli.get("name", ""),
                cli.get("state", ""),
                cli.get("country", ""),
            ))

            fuuid = filing.get("filing_uuid", "")

            # Lobbying activities
            for act in filing.get("lobbying_activities", []):
                cur = conn.execute("""
                    INSERT INTO lobbying_activities (filing_uuid, issue_code, description)
                    VALUES (?,?,?)
                """, (fuuid, act.get("general_issue_code", ""), act.get("description", "")))
                act_id = cur.lastrowid

                # FTS
                conn.execute("""
                    INSERT INTO activities_fts(rowid, description, issue_code)
                    VALUES (?,?,?)
                """, (act_id, act.get("description", ""), act.get("general_issue_code", "")))

                total_activities += 1

                for lob in act.get("lobbyists", []):
                    conn.execute("""
                        INSERT INTO lobbyists (filing_uuid, activity_id, name, covered_position)
                        VALUES (?,?,?,?)
                    """, (fuuid, act_id,
                          lob.get("lobbyist", {}).get("name", "") if isinstance(lob.get("lobbyist"), dict) else str(lob.get("lobbyist", "")),
                          lob.get("covered_position", "")))

                for ge in act.get("government_entities", []):
                    ename = ge.get("name", "") if isinstance(ge, dict) else str(ge)
                    conn.execute("""
                        INSERT INTO gov_entities (filing_uuid, activity_id, entity_name)
                        VALUES (?,?,?)
                    """, (fuuid, act_id, ename))

            # Foreign entities
            for fe in filing.get("foreign_entities", []):
                if isinstance(fe, dict):
                    conn.execute("""
                        INSERT INTO foreign_entities (filing_uuid, name, country, contribution, ownership_pct)
                        VALUES (?,?,?,?,?)
                    """, (fuuid, fe.get("name", ""), fe.get("country", ""),
                          _parse_money(fe.get("contribution")),
                          _parse_float(fe.get("ownership_percentage"))))

            total_filings += 1

        conn.commit()

    log.info("Senate filings done: %d filings, %d activities", total_filings, total_activities)

    # Load contributions per year
    total_contribs = 0
    for year_dir in sorted(senate_root.iterdir()):
        if not year_dir.is_dir() or year_dir.name == "constants":
            continue
        contrib_path = year_dir / "contributions" / f"contributions_{year_dir.name}.json"
        if not contrib_path.exists():
            continue

        log.info("  Loading %s", contrib_path.name)
        with open(contrib_path, encoding="utf-8") as f:
            contribs = json.load(f)

        for c in contribs:
            cur = conn.execute("""
                INSERT INTO contributions (filing_uuid, filer_type, registrant_name, lobbyist_name)
                VALUES (?,?,?,?)
            """, (
                c.get("filing_uuid", ""),
                c.get("filer_type", ""),
                c.get("registrant", {}).get("name", "") if isinstance(c.get("registrant"), dict) else "",
                c.get("lobbyist", {}).get("name", "") if isinstance(c.get("lobbyist"), dict) else "",
            ))
            cid = cur.lastrowid

            for item in c.get("contribution_items", []):
                if isinstance(item, dict):
                    conn.execute("""
                        INSERT INTO contribution_items
                            (contribution_id, type, amount, payee, honoree, contributor_name, date)
                        VALUES (?,?,?,?,?,?,?)
                    """, (cid, item.get("type", ""), _parse_money(item.get("amount")),
                          item.get("payee", ""), item.get("honoree", ""),
                          item.get("contributor_name", ""), item.get("date", "")))

            for pac in c.get("pacs", []):
                pname = pac.get("name", "") if isinstance(pac, dict) else str(pac)
                conn.execute("""
                    INSERT INTO pacs (contribution_id, pac_name) VALUES (?,?)
                """, (cid, pname))

            total_contribs += 1

        conn.commit()

    log.info("Senate contributions done: %d records", total_contribs)

    # Load constants
    _load_senate_constants(senate_root / "constants", conn)
    conn.close()


def _load_senate_constants(constants_dir: Path, conn: sqlite3.Connection):
    """Load Senate constant lookup tables."""
    conn.execute("""
        CREATE TABLE IF NOT EXISTS issue_codes (
            code TEXT PRIMARY KEY,
            name TEXT
        )
    """)
    issues_path = constants_dir / "lobbying_activity_issues.json"
    if issues_path.exists():
        with open(issues_path) as f:
            for item in json.load(f):
                conn.execute("INSERT OR IGNORE INTO issue_codes VALUES (?,?)",
                             (item.get("value", ""), item.get("name", "")))

    conn.execute("""
        CREATE TABLE IF NOT EXISTS filing_types (
            code TEXT PRIMARY KEY,
            name TEXT
        )
    """)
    ft_path = constants_dir / "filing_types.json"
    if ft_path.exists():
        with open(ft_path) as f:
            for item in json.load(f):
                conn.execute("INSERT OR IGNORE INTO filing_types VALUES (?,?)",
                             (item.get("value", ""), item.get("name", "")))

    conn.execute("""
        CREATE TABLE IF NOT EXISTS gov_entity_names (
            id INTEGER PRIMARY KEY,
            name TEXT
        )
    """)
    ge_path = constants_dir / "government_entities.json"
    if ge_path.exists():
        with open(ge_path) as f:
            for item in json.load(f):
                conn.execute("INSERT OR IGNORE INTO gov_entity_names VALUES (?,?)",
                             (item.get("id"), item.get("name", "")))

    conn.commit()


# ---------------------------------------------------------------------------
# House LDA filings
# ---------------------------------------------------------------------------

def ingest_house(data_dir: Path, db_path: Path):
    """Parse House XML lobbying disclosures into SQLite."""
    log.info("Ingesting House LDA data → %s", db_path)
    conn = sqlite3.connect(str(db_path))
    conn.execute("PRAGMA journal_mode=WAL")
    conn.execute("PRAGMA synchronous=NORMAL")

    conn.executescript("""
        CREATE TABLE IF NOT EXISTS house_filings (
            file_id         TEXT PRIMARY KEY,
            filing_type     TEXT,
            period          TEXT,
            year            INTEGER,
            organization    TEXT,
            client_name     TEXT,
            senate_id       TEXT,
            house_id        TEXT,
            income          REAL,
            expenses        REAL,
            specific_issues TEXT
        );
        CREATE INDEX IF NOT EXISTS idx_house_org ON house_filings(organization);
        CREATE INDEX IF NOT EXISTS idx_house_client ON house_filings(client_name);
        CREATE INDEX IF NOT EXISTS idx_house_senate_id ON house_filings(senate_id);
        CREATE INDEX IF NOT EXISTS idx_house_year ON house_filings(year);

        CREATE TABLE IF NOT EXISTS house_lobbyists (
            id              INTEGER PRIMARY KEY AUTOINCREMENT,
            file_id         TEXT,
            name            TEXT,
            covered_position TEXT,
            lobbyist_new    TEXT,
            FOREIGN KEY (file_id) REFERENCES house_filings(file_id)
        );
        CREATE INDEX IF NOT EXISTS idx_house_lob_name ON house_lobbyists(name);

        CREATE TABLE IF NOT EXISTS house_ali_codes (
            id              INTEGER PRIMARY KEY AUTOINCREMENT,
            file_id         TEXT,
            ali_code        TEXT,
            FOREIGN KEY (file_id) REFERENCES house_filings(file_id)
        );
        CREATE INDEX IF NOT EXISTS idx_house_ali ON house_ali_codes(ali_code);

        CREATE TABLE IF NOT EXISTS house_foreign_entities (
            id              INTEGER PRIMARY KEY AUTOINCREMENT,
            file_id         TEXT,
            name            TEXT,
            country         TEXT,
            contribution    REAL,
            ownership_pct   REAL
        );

        CREATE TABLE IF NOT EXISTS house_gov_entities (
            id              INTEGER PRIMARY KEY AUTOINCREMENT,
            file_id         TEXT,
            entity_name     TEXT
        );
    """)

    # FTS for specific issues text
    conn.execute("""
        CREATE VIRTUAL TABLE IF NOT EXISTS house_issues_fts USING fts5(
            specific_issues, organization, client_name,
            content=house_filings,
            content_rowid=rowid
        )
    """)

    house_root = data_dir / "house"
    xml_dirs = sorted(d for d in house_root.iterdir() if d.is_dir() and d.name.endswith("_XML"))
    log.info("Found %d XML directories", len(xml_dirs))

    total = 0
    for xml_dir in xml_dirs:
        dir_count = 0
        period_parts = xml_dir.name.replace("_XML", "").split("_")
        # e.g. "2025_1stQuarter" → year=2025, period="1stQuarter"
        year_str = period_parts[0] if period_parts else ""
        period = "_".join(period_parts[1:]) if len(period_parts) > 1 else "Registration"

        filing_type = "LD-1" if "Registration" in xml_dir.name else "LD-2"

        for xml_path in xml_dir.glob("*.xml"):
            try:
                tree = ET.parse(xml_path)
                root = tree.getroot()
            except ET.ParseError:
                log.warning("Bad XML: %s", xml_path)
                continue

            file_id = xml_path.stem
            org = (root.findtext("organizationName") or "").strip()
            client = (root.findtext("clientName") or "").strip()
            senate_id = (root.findtext("senateID") or "").strip()
            house_id_val = (root.findtext("houseID") or "").strip()

            income = _parse_money(root.findtext("income"))
            expenses = _parse_money(root.findtext("expenses"))

            # Specific issues
            issues_parts = []
            for desc in root.findall(".//specific_issues/description"):
                t = (desc.text or "").strip()
                if t:
                    issues_parts.append(t)
            specific_issues = "\n".join(issues_parts)

            try:
                year_int = int(year_str)
            except ValueError:
                year_int = None

            conn.execute("""
                INSERT OR IGNORE INTO house_filings
                    (file_id, filing_type, period, year, organization, client_name,
                     senate_id, house_id, income, expenses, specific_issues)
                VALUES (?,?,?,?,?,?,?,?,?,?,?)
            """, (file_id, filing_type, period, year_int, org, client,
                  senate_id, house_id_val, income, expenses, specific_issues))

            # Lobbyists
            for lob in root.findall(".//lobbyists/lobbyist"):
                lname_parts = []
                for field in ["lobbyistFirstName", "lobbyistLastName", "lobbyistSuffix"]:
                    val = (lob.findtext(field) or "").strip()
                    if val:
                        lname_parts.append(val)
                lname = " ".join(lname_parts)
                cpos = (lob.findtext("coveredPosition") or "").strip()
                lnew = (lob.findtext("lobbyistNew") or "").strip()
                if lname:
                    conn.execute("""
                        INSERT INTO house_lobbyists (file_id, name, covered_position, lobbyist_new)
                        VALUES (?,?,?,?)
                    """, (file_id, lname, cpos, lnew))

            # ALI codes
            for ali in root.findall(".//alis/ali_Code"):
                code = (ali.text or "").strip()
                if code:
                    conn.execute("""
                        INSERT INTO house_ali_codes (file_id, ali_code) VALUES (?,?)
                    """, (file_id, code))

            # Government entities
            for ge in root.findall(".//governmentEntities/governmentEntity"):
                gname = (ge.text or "").strip()
                if gname:
                    conn.execute("""
                        INSERT INTO house_gov_entities (file_id, entity_name) VALUES (?,?)
                    """, (file_id, gname))

            # Foreign entities
            for fe in root.findall(".//foreignEntities/foreignEntity"):
                conn.execute("""
                    INSERT INTO house_foreign_entities (file_id, name, country, contribution, ownership_pct)
                    VALUES (?,?,?,?,?)
                """, (file_id,
                      (fe.findtext("name") or "").strip(),
                      (fe.findtext("country") or "").strip(),
                      _parse_money(fe.findtext("contribution")),
                      _parse_float(fe.findtext("ownershipPercentage"))))

            dir_count += 1

        # Batch FTS insert for this directory
        conn.execute("""
            INSERT INTO house_issues_fts(rowid, specific_issues, organization, client_name)
            SELECT rowid, specific_issues, organization, client_name
            FROM house_filings WHERE rowid > ?
        """, (total,))

        total += dir_count
        conn.commit()
        log.info("  %s: %d files (running total: %d)", xml_dir.name, dir_count, total)

    log.info("House filings done: %d total records", total)
    conn.close()


# ---------------------------------------------------------------------------
# Investigation tracker
# ---------------------------------------------------------------------------

def init_investigation_db(db_path: Path):
    """Create the investigation-state database."""
    log.info("Initializing investigation tracker → %s", db_path)
    conn = sqlite3.connect(str(db_path))
    conn.executescript("""
        CREATE TABLE IF NOT EXISTS leads (
            id          INTEGER PRIMARY KEY AUTOINCREMENT,
            created     TEXT DEFAULT (datetime('now')),
            updated     TEXT DEFAULT (datetime('now')),
            status      TEXT DEFAULT 'open',   -- open, investigating, confirmed, dead
            category    TEXT,                   -- say_vs_pay, revolving_door, foreign_influence, etc.
            title       TEXT,
            description TEXT,
            priority    INTEGER DEFAULT 5       -- 1=highest
        );

        CREATE TABLE IF NOT EXISTS evidence (
            id          INTEGER PRIMARY KEY AUTOINCREMENT,
            lead_id     INTEGER,
            created     TEXT DEFAULT (datetime('now')),
            source_db   TEXT,                   -- press, senate, house, external
            source_id   TEXT,                   -- filing_uuid, release id, URL
            source_text TEXT,                   -- relevant excerpt
            notes       TEXT,
            FOREIGN KEY (lead_id) REFERENCES leads(id)
        );

        CREATE TABLE IF NOT EXISTS findings (
            id          INTEGER PRIMARY KEY AUTOINCREMENT,
            created     TEXT DEFAULT (datetime('now')),
            lead_id     INTEGER,
            headline    TEXT,
            summary     TEXT,
            evidence_ids TEXT,                  -- comma-separated evidence IDs
            confidence  TEXT DEFAULT 'medium',  -- low, medium, high
            status      TEXT DEFAULT 'draft',   -- draft, reviewed, published
            FOREIGN KEY (lead_id) REFERENCES leads(id)
        );

        CREATE TABLE IF NOT EXISTS entities (
            id          INTEGER PRIMARY KEY AUTOINCREMENT,
            canonical_name TEXT UNIQUE,
            entity_type TEXT,                   -- person, org, pac, agency
            aliases     TEXT,                   -- JSON array of alternative names
            notes       TEXT
        );

        CREATE TABLE IF NOT EXISTS entity_mentions (
            id          INTEGER PRIMARY KEY AUTOINCREMENT,
            entity_id   INTEGER,
            source_db   TEXT,
            source_id   TEXT,
            context     TEXT,
            FOREIGN KEY (entity_id) REFERENCES entities(id)
        );

        CREATE TABLE IF NOT EXISTS session_log (
            id          INTEGER PRIMARY KEY AUTOINCREMENT,
            timestamp   TEXT DEFAULT (datetime('now')),
            action      TEXT,
            details     TEXT
        );
    """)
    conn.commit()
    conn.close()


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def _parse_money(val) -> float | None:
    if val is None:
        return None
    if isinstance(val, (int, float)):
        return float(val)
    s = str(val).replace(",", "").replace("$", "").strip()
    if not s:
        return None
    try:
        return float(s)
    except ValueError:
        return None

def _parse_float(val) -> float | None:
    if val is None:
        return None
    try:
        return float(str(val).strip())
    except ValueError:
        return None


# ---------------------------------------------------------------------------
# Main
# ---------------------------------------------------------------------------

def main():
    parser = argparse.ArgumentParser(description="Ingest lobbying/press corpus into SQLite")
    parser.add_argument("--data-dir", type=Path, default=Path("data"), help="Root of the raw data")
    parser.add_argument("--db-dir", type=Path, default=Path("db"), help="Where to write SQLite files")
    parser.add_argument("--only", choices=["press", "senate", "house", "tracker"], help="Ingest only one dataset")
    args = parser.parse_args()

    args.db_dir.mkdir(parents=True, exist_ok=True)

    targets = [args.only] if args.only else ["press", "senate", "house", "tracker"]

    if "press" in targets:
        ingest_press(args.data_dir, args.db_dir / "press.db")
    if "senate" in targets:
        ingest_senate(args.data_dir, args.db_dir / "senate.db")
    if "house" in targets:
        ingest_house(args.data_dir, args.db_dir / "house.db")
    if "tracker" in targets:
        init_investigation_db(args.db_dir / "investigation.db")

    log.info("All done. Databases are in %s/", args.db_dir)


if __name__ == "__main__":
    main()
