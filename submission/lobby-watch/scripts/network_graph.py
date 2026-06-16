#!/usr/bin/env python3
"""
network_graph.py — Generate an interactive network graph showing connections
between foreign lobbying clients, firms, revolving-door lobbyists, and members of Congress.

Usage:
    python3 lobby-watch/scripts/network_graph.py --db-dir db/ --out network.html
"""

import argparse, json, sqlite3, re
from collections import Counter, defaultdict
from pathlib import Path

def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--db-dir", type=Path, default=Path("db"))
    parser.add_argument("--out", type=Path, default=Path("network.html"))
    args = parser.parse_args()

    senate = sqlite3.connect(str(args.db_dir / "senate.db")); senate.row_factory = sqlite3.Row
    press = sqlite3.connect(str(args.db_dir / "press.db")); press.row_factory = sqlite3.Row

    print("Building network graph data...")

    nodes = []
    links = []
    node_ids = {}

    def add_node(id, label, group, size=10, **extra):
        if id not in node_ids:
            node_ids[id] = len(nodes)
            nodes.append({"id": id, "label": label, "group": group, "size": size, **extra})
        return id

    def add_link(source, target, weight=1, link_type="default", label=""):
        links.append({"source": source, "target": target, "weight": weight, "type": link_type, "label": label})

    # ── Foreign clients ──────────────────────────────────────────────────
    clients = {
        "NIPPON STEEL": {"label": "Nippon Steel", "country": "Japan", "color": "#2A9D8F"},
        "TENCENT": {"label": "Tencent", "country": "China", "color": "#E63946"},
        "HANWHA": {"label": "Hanwha", "country": "S. Korea", "color": "#457B9D"},
        "KOREA ZINC": {"label": "Korea Zinc", "country": "S. Korea", "color": "#6A4C93"},
    }

    for client_key, info in clients.items():
        # Get total spend
        total = senate.execute(
            "SELECT SUM(COALESCE(income,0)) as s FROM filings WHERE client_name LIKE ? AND income IS NOT NULL",
            (f"%{client_key}%",)
        ).fetchone()["s"] or 0
        add_node(f"client:{client_key}", info["label"], "client",
                size=max(15, min(40, total / 500000)),
                color=info["color"], country=info["country"], spend=total)

    # ── Lobbying firms ───────────────────────────────────────────────────
    print("  Adding lobbying firms...")
    for client_key in clients:
        firms = senate.execute("""
            SELECT registrant_name, SUM(COALESCE(income,0)) as spend, COUNT(*) as filings
            FROM filings WHERE client_name LIKE ? AND income IS NOT NULL
            GROUP BY registrant_name ORDER BY spend DESC
        """, (f"%{client_key}%",)).fetchall()

        for f in firms:
            if not f["registrant_name"] or f["spend"] <= 0:
                continue
            firm_id = f"firm:{f['registrant_name']}"
            add_node(firm_id, f["registrant_name"], "firm",
                    size=max(6, min(20, f["spend"] / 200000)),
                    spend=f["spend"], filings=f["filings"])
            add_link(f"client:{client_key}", firm_id, weight=f["spend"] / 100000,
                    link_type="lobbying", label=f"${f['spend']:,.0f}")

    # ── Revolving door lobbyists (key ones only) ─────────────────────────
    print("  Adding revolving door lobbyists...")
    for client_key in clients:
        rd_rows = senate.execute("""
            SELECT DISTINCT l.covered_position, f.registrant_name, f.client_name
            FROM lobbyists l JOIN filings f ON l.filing_uuid=f.filing_uuid
            WHERE f.client_name LIKE ? AND l.covered_position IS NOT NULL AND l.covered_position != ''
            AND (l.covered_position LIKE '%President%' OR l.covered_position LIKE '%Senator%'
                 OR l.covered_position LIKE '%Member of Congress%' OR l.covered_position LIKE '%Secretary%'
                 OR l.covered_position LIKE '%NSA%' OR l.covered_position LIKE '%Chief of Staff%'
                 OR l.covered_position LIKE '%Deputy%Assistant%' OR l.covered_position LIKE '%Director%')
        """, (f"%{client_key}%",)).fetchall()

        seen_positions = set()
        for r in rd_rows:
            pos = r["covered_position"][:80]
            if pos in seen_positions:
                continue
            seen_positions.add(pos)

            # Shorten for display
            short = pos[:50] + "..." if len(pos) > 50 else pos
            rd_id = f"rd:{pos[:60]}"
            add_node(rd_id, short, "revolving_door", size=8, full_position=pos)

            firm_id = f"firm:{r['registrant_name']}"
            if firm_id in node_ids:
                add_link(firm_id, rd_id, weight=2, link_type="revolving_door", label="former gov")

    # ── Members of Congress (from press mentions) ────────────────────────
    print("  Adding members of Congress...")
    for client_key, info in clients.items():
        search_terms = [info["label"]]
        if client_key == "NIPPON STEEL":
            search_terms.append("US Steel")

        for term in search_terms:
            members = press.execute("""
                SELECT member_name, party, state, bioguide_id, COUNT(*) as mentions
                FROM releases
                WHERE (text LIKE ? OR title LIKE ?) AND member_name IS NOT NULL AND member_name != ''
                GROUP BY bioguide_id
                ORDER BY mentions DESC LIMIT 15
            """, (f"%{term}%", f"%{term}%")).fetchall()

            for m in members:
                member_id = f"member:{m['bioguide_id']}"
                party = m["party"] or "Unknown"
                add_node(member_id,
                        f"{m['member_name']} ({party[0]}-{m['state']})",
                        "member",
                        size=max(6, min(18, m["mentions"] * 2)),
                        party=party, state=m["state"], mentions=m["mentions"])
                add_link(f"client:{client_key}", member_id,
                        weight=m["mentions"],
                        link_type="press_mention",
                        label=f"{m['mentions']} mentions")

    # ── Government entities targeted ─────────────────────────────────────
    print("  Adding government entities targeted...")
    for client_key in clients:
        gov_ents = senate.execute("""
            SELECT ge.entity_name, COUNT(*) as cnt
            FROM gov_entities ge JOIN filings f ON ge.filing_uuid=f.filing_uuid
            WHERE f.client_name LIKE ? AND ge.entity_name IS NOT NULL
            GROUP BY ge.entity_name ORDER BY cnt DESC LIMIT 5
        """, (f"%{client_key}%",)).fetchall()

        for g in gov_ents:
            if not g["entity_name"]:
                continue
            gov_id = f"gov:{g['entity_name']}"
            add_node(gov_id, g["entity_name"], "gov_entity", size=max(5, min(14, g["cnt"])))
            add_link(f"client:{client_key}", gov_id, weight=g["cnt"],
                    link_type="targets", label=f"{g['cnt']}x")

    senate.close()
    press.close()

    graph = {"nodes": nodes, "links": links}
    print(f"  Graph: {len(nodes)} nodes, {len(links)} links")

    html = build_html(graph)
    args.out.write_text(html)
    print(f"Saved to {args.out}")


def build_html(graph):
    return """<!DOCTYPE html>
<html><head><meta charset="UTF-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>LobbyWatch — Influence Network</title>
<script src="https://cdnjs.cloudflare.com/ajax/libs/d3/7.8.5/d3.min.js"></script>
<style>
@import url('https://fonts.googleapis.com/css2?family=DM+Serif+Display&family=IBM+Plex+Sans:wght@400;500;600;700&family=IBM+Plex+Mono:wght@400;500&display=swap');
*{box-sizing:border-box;margin:0;padding:0}
body{font-family:'IBM Plex Sans',sans-serif;background:#0A0A0B;color:#E8E6E3;overflow:hidden}
#graph{width:100vw;height:100vh}
.tooltip{position:absolute;background:#1A1A1E;border:1px solid #333;border-radius:6px;padding:10px 14px;font-size:12px;color:#E8E6E3;pointer-events:none;max-width:350px;line-height:1.5;z-index:100;display:none}
.tooltip .tt-label{font-weight:700;font-size:13px;margin-bottom:4px}
.tooltip .tt-type{font-size:10px;text-transform:uppercase;letter-spacing:.8px;margin-bottom:6px}
.tooltip .tt-detail{font-size:11px;color:#AAA}
header{position:fixed;top:0;left:0;right:0;padding:14px 20px;background:rgba(10,10,11,.9);z-index:50;display:flex;justify-content:space-between;align-items:center}
.logo{font-family:'DM Serif Display',serif;font-size:18px;letter-spacing:2px}
.logo span{color:#E63946}
.legend{display:flex;gap:14px;flex-wrap:wrap}
.leg-item{display:flex;align-items:center;gap:5px;font-size:11px;color:#888}
.leg-dot{width:10px;height:10px;border-radius:50%}
.controls{position:fixed;bottom:20px;left:20px;background:rgba(17,17,19,.95);border:1px solid #222;border-radius:8px;padding:12px 16px;z-index:50;font-size:11px}
.controls label{display:block;margin:4px 0;cursor:pointer;color:#AAA}
.controls input[type=checkbox]{margin-right:6px}
.controls button{background:#E63946;color:#fff;border:none;border-radius:4px;padding:4px 12px;margin-top:6px;cursor:pointer;font-size:11px;font-family:inherit}
</style></head><body>

<header>
<div>
<div class="logo">LOBBY<span>WATCH</span> <span style="font-family:'IBM Plex Sans';font-size:12px;color:#666;letter-spacing:0">Influence Network</span></div>
</div>
<div class="legend">
<div class="leg-item"><div class="leg-dot" style="background:#E63946"></div> Foreign Client</div>
<div class="leg-item"><div class="leg-dot" style="background:#E9C46A"></div> Lobbying Firm</div>
<div class="leg-item"><div class="leg-dot" style="background:#457B9D"></div> Democrat</div>
<div class="leg-item"><div class="leg-dot" style="background:#ff4444"></div> Republican</div>
<div class="leg-item"><div class="leg-dot" style="background:#F4A261"></div> Revolving Door</div>
<div class="leg-item"><div class="leg-dot" style="background:#888"></div> Gov Entity</div>
</div>
</header>

<div class="controls">
<strong style="color:#E8E6E3">Filter Layers</strong>
<label><input type="checkbox" checked onchange="toggleLayer('lobbying')"> Lobbying Firms</label>
<label><input type="checkbox" checked onchange="toggleLayer('press_mention')"> Members (Press)</label>
<label><input type="checkbox" checked onchange="toggleLayer('revolving_door')"> Revolving Door</label>
<label><input type="checkbox" checked onchange="toggleLayer('targets')"> Gov Entities</label>
<button onclick="resetZoom()">Reset View</button>
</div>

<div class="tooltip" id="tooltip"></div>
<svg id="graph"></svg>

<script>
const data = """ + json.dumps(graph) + """;

const width = window.innerWidth;
const height = window.innerHeight;
const hiddenLayers = new Set();

const colorMap = {
    client: d => d.color || '#E63946',
    firm: () => '#E9C46A',
    member: d => d.party === 'Republican' ? '#ff4444' : d.party === 'Democrat' ? '#457B9D' : '#888',
    revolving_door: () => '#F4A261',
    gov_entity: () => '#666'
};

const svg = d3.select('#graph')
    .attr('width', width)
    .attr('height', height);

const g = svg.append('g');

const zoom = d3.zoom()
    .scaleExtent([0.2, 5])
    .on('zoom', e => g.attr('transform', e.transform));
svg.call(zoom);

const simulation = d3.forceSimulation(data.nodes)
    .force('link', d3.forceLink(data.links).id(d => d.id).distance(d => {
        if (d.type === 'lobbying') return 80;
        if (d.type === 'press_mention') return 140;
        if (d.type === 'revolving_door') return 60;
        return 120;
    }).strength(d => Math.min(d.weight / 10, 0.5)))
    .force('charge', d3.forceManyBody().strength(d => d.group === 'client' ? -400 : -100))
    .force('center', d3.forceCenter(width / 2, height / 2))
    .force('collision', d3.forceCollide().radius(d => d.size + 5))
    .force('x', d3.forceX(width / 2).strength(0.03))
    .force('y', d3.forceY(height / 2).strength(0.03));

const linkG = g.append('g');
const nodeG = g.append('g');
const labelG = g.append('g');

let link = linkG.selectAll('line')
    .data(data.links).enter().append('line')
    .attr('stroke', d => {
        if (d.type === 'lobbying') return '#E9C46A44';
        if (d.type === 'press_mention') return '#457B9D44';
        if (d.type === 'revolving_door') return '#F4A26166';
        if (d.type === 'targets') return '#44444444';
        return '#33333344';
    })
    .attr('stroke-width', d => Math.max(1, Math.min(4, d.weight / 2)));

let node = nodeG.selectAll('circle')
    .data(data.nodes).enter().append('circle')
    .attr('r', d => d.size)
    .attr('fill', d => (colorMap[d.group] || (() => '#888'))(d))
    .attr('stroke', d => d.group === 'client' ? '#fff' : 'none')
    .attr('stroke-width', d => d.group === 'client' ? 2 : 0)
    .attr('opacity', 0.9)
    .call(d3.drag()
        .on('start', dragStart)
        .on('drag', dragging)
        .on('end', dragEnd))
    .on('mouseover', showTooltip)
    .on('mousemove', moveTooltip)
    .on('mouseout', hideTooltip)
    .on('click', highlightConnections);

let label = labelG.selectAll('text')
    .data(data.nodes.filter(d => d.group === 'client' || d.size > 12))
    .enter().append('text')
    .text(d => d.label)
    .attr('font-size', d => d.group === 'client' ? 13 : 10)
    .attr('font-family', "'IBM Plex Sans', sans-serif")
    .attr('font-weight', d => d.group === 'client' ? 700 : 400)
    .attr('fill', d => d.group === 'client' ? '#fff' : '#AAA')
    .attr('text-anchor', 'middle')
    .attr('dy', d => -d.size - 5)
    .attr('pointer-events', 'none');

simulation.on('tick', () => {
    link.attr('x1', d => d.source.x).attr('y1', d => d.source.y)
        .attr('x2', d => d.target.x).attr('y2', d => d.target.y);
    node.attr('cx', d => d.x).attr('cy', d => d.y);
    label.attr('x', d => d.x).attr('y', d => d.y);
});

// Tooltip
const tooltip = document.getElementById('tooltip');
const fmt = n => n >= 1e6 ? '$'+(n/1e6).toFixed(1)+'M' : n >= 1e3 ? '$'+(n/1e3).toFixed(0)+'K' : '$'+n;

function showTooltip(event, d) {
    let html = `<div class="tt-label">${d.label}</div>`;
    html += `<div class="tt-type" style="color:${(colorMap[d.group]||(() =>'#888'))(d)}">${d.group.replace('_',' ')}</div>`;
    if (d.spend) html += `<div class="tt-detail">Spend: ${fmt(d.spend)}</div>`;
    if (d.country) html += `<div class="tt-detail">Country: ${d.country}</div>`;
    if (d.party) html += `<div class="tt-detail">Party: ${d.party}</div>`;
    if (d.state) html += `<div class="tt-detail">State: ${d.state}</div>`;
    if (d.mentions) html += `<div class="tt-detail">Press mentions: ${d.mentions}</div>`;
    if (d.filings) html += `<div class="tt-detail">Filings: ${d.filings}</div>`;
    if (d.full_position) html += `<div class="tt-detail" style="margin-top:4px;color:#E9C46A">${d.full_position}</div>`;
    tooltip.innerHTML = html;
    tooltip.style.display = 'block';
}
function moveTooltip(event) {
    tooltip.style.left = (event.pageX + 15) + 'px';
    tooltip.style.top = (event.pageY - 10) + 'px';
}
function hideTooltip() { tooltip.style.display = 'none'; }

// Highlight connections on click
function highlightConnections(event, d) {
    const connected = new Set([d.id]);
    data.links.forEach(l => {
        const sid = typeof l.source === 'object' ? l.source.id : l.source;
        const tid = typeof l.target === 'object' ? l.target.id : l.target;
        if (sid === d.id) connected.add(tid);
        if (tid === d.id) connected.add(sid);
    });
    node.attr('opacity', n => connected.has(n.id) ? 1 : 0.1);
    link.attr('opacity', l => {
        const sid = typeof l.source === 'object' ? l.source.id : l.source;
        const tid = typeof l.target === 'object' ? l.target.id : l.target;
        return connected.has(sid) && connected.has(tid) ? 1 : 0.05;
    });
    label.attr('opacity', n => connected.has(n.id) ? 1 : 0.1);

    // Double-click to reset
    svg.on('dblclick', () => {
        node.attr('opacity', 0.9);
        link.attr('opacity', 1);
        label.attr('opacity', 1);
        svg.on('dblclick', null);
    });
}

// Layer toggling
function toggleLayer(layerType) {
    if (hiddenLayers.has(layerType)) hiddenLayers.delete(layerType);
    else hiddenLayers.add(layerType);

    const visibleLinks = new Set();
    data.links.forEach((l, i) => {
        if (!hiddenLayers.has(l.type)) {
            visibleLinks.add(typeof l.source === 'object' ? l.source.id : l.source);
            visibleLinks.add(typeof l.target === 'object' ? l.target.id : l.target);
        }
    });
    // Always show clients
    data.nodes.forEach(n => { if (n.group === 'client') visibleLinks.add(n.id); });

    link.attr('display', d => hiddenLayers.has(d.type) ? 'none' : 'inline');
    node.attr('display', d => d.group === 'client' || visibleLinks.has(d.id) ? 'inline' : 'none');
    label.attr('display', d => d.group === 'client' || visibleLinks.has(d.id) ? 'inline' : 'none');
}

function resetZoom() { svg.transition().duration(500).call(zoom.transform, d3.zoomIdentity); }

// Drag
function dragStart(event, d) { if (!event.active) simulation.alphaTarget(0.3).restart(); d.fx = d.x; d.fy = d.y; }
function dragging(event, d) { d.fx = event.x; d.fy = event.y; }
function dragEnd(event, d) { if (!event.active) simulation.alphaTarget(0); d.fx = null; d.fy = null; }
</script>
</body></html>"""


if __name__ == "__main__":
    main()
