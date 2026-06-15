#!/usr/bin/env python3
"""
server_patch.py — Run this to add analysis endpoints to your server.
Just append this to the end of server.py, or run this file separately on port 5003.
"""
# Add to server.py or run standalone:
# Usage: python3 server_patch.py --db-dir db/ --analysis-dir analysis/

from flask import Flask, jsonify, send_from_directory
from flask_cors import CORS
from pathlib import Path
import json, argparse

app = Flask(__name__)
CORS(app)

ANALYSIS_DIR = Path("analysis")

@app.route("/api/analysis/<filename>")
def serve_analysis(filename):
    """Serve pre-computed analysis JSON files."""
    filepath = ANALYSIS_DIR / filename
    if not filepath.exists() or not filename.endswith(".json"):
        return jsonify({"error": f"{filename} not found. Run: python3 lobby-watch/scripts/analyze.py --db-dir db/ --out-dir analysis/"}), 404
    with open(filepath) as f:
        return jsonify(json.load(f))

@app.route("/api/context")
def external_context():
    """Return externally-verified facts to enrich the dashboard."""
    return jsonify({
        "mcentee": {
            "confirmed": True,
            "full_name": "John McEntee",
            "title": "Director of Presidential Personnel / Trump's 'body man'",
            "hired_date": "July 2025",
            "purpose": "Fight Pentagon 1260H blacklist designation of Tencent",
            "earnings": "$400,000 (Q3-Q4 2025)",
            "first_time_lobbyist": True,
            "source": "LegiStorm, Washington Examiner, Yahoo Finance (Sep-Oct 2025)",
            "other_tencent_lobbyists": [
                {"name": "David Vitter", "role": "Former U.S. Senator (R-LA, 2005-2017)", "firm": "Mercury Public Affairs"},
                {"name": "Bryan Lanza", "role": "Former Trump adviser", "firm": "Mercury Public Affairs"},
                {"name": "Aaron Cutler", "role": "Republican lobbyist", "firm": "Hogan Lovells"},
                {"name": "Marty Obst", "role": "Veteran Republican strategist", "firm": "Unknown"},
                {"name": "Daniel Marti", "role": "Obama White House IP czar (2015-2017)", "firm": "Unknown"}
            ],
            "pentagon_blacklist": {
                "date": "January 2025",
                "action": "Pentagon placed Tencent on 1260H list of companies linked to Chinese military",
                "context": "One of Biden administration's last actions before leaving office"
            }
        },
        "hanwha_pine_bluff": {
            "confirmed": True,
            "deal_value": "$1.3 billion",
            "type": "Enhanced Use Lease at Pine Bluff Arsenal, Arkansas",
            "date": "January 28, 2026",
            "jobs": "~200 skilled jobs",
            "product": "Energetic materials for explosives, propellants, 155mm artillery shells",
            "army_quote": "This partnership with Hanwha is a model the Army will use to further strengthen the industrial base",
            "cotton_quote": "I'm pleased to have worked with Secretary Hegseth, Governor Sanders, and our congressional delegation to secure this partnership",
            "source": "U.S. Army official release, Arkansas Advocate (Jan 28-29, 2026)"
        },
        "gephardt": {
            "confirmed": True,
            "full_name": "Richard 'Dick' Gephardt",
            "service": "U.S. House of Representatives, 1977-2005",
            "leadership": "House Majority Leader, 1989-1995",
            "presidential": "Democratic presidential candidate, 1988 and 2004",
            "current_firm": "Gephardt Group Government Affairs"
        }
    })

if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--analysis-dir", type=Path, default=Path("analysis"))
    parser.add_argument("--port", type=int, default=5003)
    args = parser.parse_args()
    ANALYSIS_DIR = args.analysis_dir
    print(f"Serving analysis from {ANALYSIS_DIR}/ on port {args.port}")
    app.run(port=args.port)
