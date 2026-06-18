#!/usr/bin/env python3
"""
focused_graphs.py — Generate focused network graphs:
  1. democrat_network.html   — Democratic members ↔ foreign clients
  2. republican_network.html — Republican members ↔ foreign clients
  3. tencent_gov.html        — Tencent → firms → revolving door → gov entities
  4. hanwha_gov.html         — Hanwha → firms → revolving door → gov entities
  5. nippon_gov.html         — Nippon Steel → firms → revolving door → gov entities
  6. korea_zinc_gov.html     — Korea Zinc → firms → revolving door → gov entities

Usage:
    python3 lobby-watch/scripts/focused_graphs.py --db-dir db/ --out-dir graphs/
"""

import argparse, json, sqlite3, re
from collections import Counter, defaultdict
from pathlib import Path

CLIENTS = {
    "NIPPON STEEL": {"label": "Nippon Steel", "color": "#2A9D8F", "search": ["Nippon Steel", "Nippon", "US Steel"], "country": "Japan"},
    "TENCENT": {"label": "Tencent", "color": "#E63946", "search": ["Tencent"], "country": "China"},
    "HANWHA": {"label": "Hanwha", "color": "#457B9D", "search": ["Hanwha"], "country": "S. Korea"},
    "KOREA ZINC": {"label": "Korea Zinc", "color": "#6A4C93", "search": ["Korea Zinc"], "country": "S. Korea"},
}

def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--db-dir", type=Path, default=Path("db"))
    parser.add_argument("--out-dir", type=Path, default=Path("graphs"))
    args = parser.parse_args()
    args.out_dir.mkdir(parents=True, exist_ok=True)

    senate = sqlite3.connect(str(args.db_dir / "senate.db")); senate.row_factory = sqlite3.Row
    press = sqlite3.connect(str(args.db_dir / "press.db")); press.row_factory = sqlite3.Row

    # ── Party graphs ─────────────────────────────────────────────────────
    print("1/6  Building Democrat network...")
    build_party_graph(senate, press, "Democrat", args.out_dir / "democrat_network.html")

    print("2/6  Building Republican network...")
    build_party_graph(senate, press, "Republican", args.out_dir / "republican_network.html")

    # ── Per-client government entity graphs ──────────────────────────────
    for i, (client_key, info) in enumerate(CLIENTS.items(), 3):
        print(f"{i}/6  Building {info['label']} government entity graph...")
        build_client_gov_graph(senate, client_key, info, args.out_dir / f"{client_key.lower().replace(' ','_')}_gov.html")

    senate.close(); press.close()

    # ── Generate index page ──────────────────────────────────────────────
    build_index(args.out_dir)
    print(f"\nAll graphs saved to {args.out_dir}/")
    print(f"Open {args.out_dir}/index.html for the gallery view")


def build_party_graph(senate, press, party, out_path):
    """Build a graph centered on one party's members and their connections to foreign clients."""
    nodes = []
    links = []
    node_ids = {}
    party_color = "#457B9D" if party == "Democrat" else "#E63946"
    other_color = "#E63946" if party == "Democrat" else "#457B9D"

    def add_node(nid, label, group, size=10, **kw):
        if nid not in node_ids:
            node_ids[nid] = len(nodes)
            nodes.append({"id": nid, "label": label, "group": group, "size": size, **kw})

    def add_link(src, tgt, weight=1, link_type="", label=""):
        links.append({"source": src, "target": tgt, "weight": weight, "type": link_type, "label": label})

    # Add foreign clients
    for ck, info in CLIENTS.items():
        total = senate.execute("SELECT SUM(COALESCE(income,0)) FROM filings WHERE client_name LIKE ? AND income IS NOT NULL", (f"%{ck}%",)).fetchone()[0] or 0
        add_node(f"client:{ck}", info["label"], "client", size=max(20, min(45, total/400000)), color=info["color"], country=info["country"], spend=total)

    # Add members from this party who mention foreign companies
    all_members = {}
    for ck, info in CLIENTS.items():
        for term in info["search"]:
            rows = press.execute("""
                SELECT member_name, party, state, bioguide_id, chamber, COUNT(*) as mentions
                FROM releases WHERE (text LIKE ? OR title LIKE ?) AND party = ?
                AND member_name IS NOT NULL AND member_name != ''
                GROUP BY bioguide_id ORDER BY mentions DESC LIMIT 20
            """, (f"%{term}%", f"%{term}%", party)).fetchall()

            for m in rows:
                mid = f"member:{m['bioguide_id']}"
                if mid not in all_members:
                    all_members[mid] = {"name": m["member_name"], "state": m["state"],
                                        "chamber": m["chamber"], "clients": {}, "total": 0}
                all_members[mid]["clients"][ck] = all_members[mid]["clients"].get(ck, 0) + m["mentions"]
                all_members[mid]["total"] += m["mentions"]

    for mid, minfo in sorted(all_members.items(), key=lambda x: x[1]["total"], reverse=True)[:30]:
        add_node(mid, f"{minfo['name']} ({minfo['state']})", "member",
                size=max(8, min(22, minfo["total"] * 2)),
                party=party, state=minfo["state"], chamber=minfo["chamber"],
                mentions=minfo["total"], color=party_color)
        for ck, count in minfo["clients"].items():
            add_link(f"client:{ck}", mid, weight=count, link_type="press", label=f"{count} mentions")

    # Add lobbying firms connected to these clients
    for ck, info in CLIENTS.items():
        firms = senate.execute("""
            SELECT registrant_name, SUM(COALESCE(income,0)) as spend
            FROM filings WHERE client_name LIKE ? AND income IS NOT NULL AND income > 0
            GROUP BY registrant_name ORDER BY spend DESC LIMIT 5
        """, (f"%{ck}%",)).fetchall()
        for f in firms:
            fid = f"firm:{f['registrant_name']}"
            add_node(fid, f["registrant_name"], "firm", size=max(6, min(16, f["spend"]/300000)),
                    spend=f["spend"], color="#E9C46A")
            add_link(f"client:{ck}", fid, weight=f["spend"]/200000, link_type="lobbying",
                    label=f"${f['spend']:,.0f}")

    title = f"{party} Members & Foreign Lobbying Clients"
    subtitle = f"How {party} members of Congress engage with the top 4 foreign lobbying spenders in press releases"
    graph = {"nodes": nodes, "links": links}
    out_path.write_text(render_graph_html(graph, title, subtitle, party_color))


def build_client_gov_graph(senate, client_key, client_info, out_path):
    """Build a graph showing one client → firms → revolving door → government entities."""
    nodes = []
    links = []
    node_ids = {}

    def add_node(nid, label, group, size=10, **kw):
        if nid not in node_ids:
            node_ids[nid] = len(nodes)
            nodes.append({"id": nid, "label": label, "group": group, "size": size, **kw})

    def add_link(src, tgt, weight=1, link_type="", label=""):
        links.append({"source": src, "target": tgt, "weight": weight, "type": link_type, "label": label})

    # Client node (center)
    total = senate.execute("SELECT SUM(COALESCE(income,0)) FROM filings WHERE client_name LIKE ? AND income IS NOT NULL",
                           (f"%{client_key}%",)).fetchone()[0] or 0
    add_node("client", client_info["label"], "client", size=40, color=client_info["color"],
            country=client_info["country"], spend=total)

    # Lobbying firms
    firms = senate.execute("""
        SELECT registrant_name, SUM(COALESCE(income,0)) as spend, COUNT(*) as filings
        FROM filings WHERE client_name LIKE ? AND income IS NOT NULL
        GROUP BY registrant_name ORDER BY spend DESC
    """, (f"%{client_key}%",)).fetchall()

    for f in firms:
        if not f["registrant_name"] or f["spend"] <= 0:
            continue
        fid = f"firm:{f['registrant_name']}"
        add_node(fid, f["registrant_name"], "firm",
                size=max(8, min(25, f["spend"]/150000)),
                spend=f["spend"], filings=f["filings"], color="#E9C46A")
        add_link("client", fid, weight=f["spend"]/100000, link_type="lobbying",
                label=f"${f['spend']:,.0f}")

    # Government entities targeted
    gov_ents = senate.execute("""
        SELECT ge.entity_name, COUNT(*) as cnt
        FROM gov_entities ge JOIN filings f ON ge.filing_uuid=f.filing_uuid
        WHERE f.client_name LIKE ? AND ge.entity_name IS NOT NULL AND ge.entity_name != ''
        GROUP BY ge.entity_name ORDER BY cnt DESC LIMIT 15
    """, (f"%{client_key}%",)).fetchall()

    for g in gov_ents:
        gid = f"gov:{g['entity_name']}"
        is_congress = "SENATE" in g["entity_name"].upper() or "HOUSE" in g["entity_name"].upper()
        add_node(gid, g["entity_name"], "gov_entity",
                size=max(7, min(20, g["cnt"] * 2)),
                count=g["cnt"],
                color="#457B9D" if is_congress else "#888")
        add_link("client", gid, weight=g["cnt"], link_type="targets", label=f"{g['cnt']}x targeted")

    # Revolving door lobbyists
    rd_rows = senate.execute("""
        SELECT DISTINCT l.covered_position, f.registrant_name
        FROM lobbyists l JOIN filings f ON l.filing_uuid=f.filing_uuid
        WHERE f.client_name LIKE ? AND l.covered_position IS NOT NULL AND l.covered_position != ''
        AND length(l.covered_position) > 10
    """, (f"%{client_key}%",)).fetchall()

    seen = set()
    for r in rd_rows:
        pos = r["covered_position"]
        short = pos[:60]
        if short in seen:
            continue
        seen.add(short)

        # Categorize seniority
        pl = pos.lower()
        if any(k in pl for k in ["president", "white house", "executive office", "nsa"]):
            seniority = "executive"
            color = "#ff6b6b"
            size = 14
        elif any(k in pl for k in ["member of congress", "senator", "u.s. sen"]):
            seniority = "elected"
            color = "#ff9f43"
            size = 12
        elif any(k in pl for k in ["chief of staff", "staff director", "general counsel"]):
            seniority = "senior_staff"
            color = "#F4A261"
            size = 10
        elif any(k in pl for k in ["committee", "subcommittee"]):
            seniority = "committee"
            color = "#feca57"
            size = 8
        elif any(k in pl for k in ["department", "agency", "administration", "epa", "doe", "dod"]):
            seniority = "agency"
            color = "#54a0ff"
            size = 8
        else:
            seniority = "staff"
            color = "#c8d6e5"
            size = 6

        display = short + "..." if len(pos) > 60 else pos
        rid = f"rd:{short}"
        add_node(rid, display, "revolving_door", size=size, color=color,
                full_position=pos, seniority=seniority)

        # Connect to the firm
        fid = f"firm:{r['registrant_name']}"
        if fid in node_ids:
            add_link(fid, rid, weight=2, link_type="revolving_door", label="former gov official")

        # Try to connect to government entities they might have served
        for g in gov_ents:
            gname = g["entity_name"].lower()
            if any(k in pl for k in gname.split()[:2] if len(k) > 3):
                add_link(rid, f"gov:{g['entity_name']}", weight=1, link_type="former_served",
                        label="formerly served")

    title = f"{client_info['label']} — Influence Infrastructure"
    subtitle = f"How {client_info['label']} ({client_info['country']}) connects to U.S. government through lobbying firms and former officials · Total spend: ${total:,.0f}"
    graph = {"nodes": nodes, "links": links}
    out_path.write_text(render_graph_html(graph, title, subtitle, client_info["color"]))


def build_index(out_dir):
    """Create an index page linking all graphs."""
    html = """<!DOCTYPE html><html><head><meta charset="UTF-8">
<title>LobbyWatch — Network Graphs</title>
<style>
@import url('https://fonts.googleapis.com/css2?family=DM+Serif+Display&family=IBM+Plex+Sans:wght@400;500;600;700&display=swap');
*{box-sizing:border-box;margin:0;padding:0}
body{font-family:'IBM Plex Sans',sans-serif;background:#0A0A0B;color:#E8E6E3;padding:40px;max-width:900px;margin:0 auto}
h1{font-family:'DM Serif Display',serif;font-size:24px;margin-bottom:8px}
.sub{color:#888;font-size:13px;margin-bottom:32px}
.grid{display:grid;grid-template-columns:repeat(auto-fill,minmax(280px,1fr));gap:14px}
.card{background:#111113;border:1px solid #1A1A1E;border-radius:10px;padding:20px;cursor:pointer;transition:all .2s;text-decoration:none;color:#E8E6E3;display:block}
.card:hover{border-color:#444;transform:translateY(-2px)}
.card h3{font-size:15px;margin-bottom:6px}
.card p{font-size:12px;color:#888;line-height:1.5}
.tag{display:inline-block;padding:2px 8px;border-radius:3px;font-size:9px;font-weight:700;letter-spacing:1px;color:#fff;font-family:'IBM Plex Mono',monospace;text-transform:uppercase;margin-bottom:10px}
h2{font-family:'DM Serif Display',serif;font-size:18px;margin:32px 0 14px}
</style></head><body>
<h1>LOBBY<span style="color:#E63946">WATCH</span> — Network Graphs</h1>
<p class="sub">Interactive influence networks showing connections between foreign lobbying clients, members of Congress, lobbying firms, and government entities</p>

<h2>By Party</h2>
<div class="grid">
<a class="card" href="democrat_network.html"><span class="tag" style="background:#457B9D">DEMOCRAT</span><h3>Democratic Members & Foreign Clients</h3><p>How Democratic members of Congress engage with top foreign lobbying spenders in press releases. Shows which Democrats talk about which foreign companies and through which lobbying firms.</p></a>
<a class="card" href="republican_network.html"><span class="tag" style="background:#E63946">REPUBLICAN</span><h3>Republican Members & Foreign Clients</h3><p>How Republican members engage with foreign lobbying spenders. Reveals different engagement patterns — e.g., Republicans on defense committees connecting to Hanwha.</p></a>
</div>

<h2>By Foreign Client — Government Entity Maps</h2>
<div class="grid">
<a class="card" href="tencent_gov.html"><span class="tag" style="background:#E63946">CHINA</span><h3>Tencent — Influence Infrastructure</h3><p>Tencent's full lobbying network: firms retained, former officials employed (including McEntee, Vitter), and which government entities they target.</p></a>
<a class="card" href="hanwha_gov.html"><span class="tag" style="background:#457B9D">S. KOREA</span><h3>Hanwha — Influence Infrastructure</h3><p>Hanwha's 15-firm lobbying operation across defense, energy, and trade. Shows former Deputy NSA, Biden CoS, and connections to Armed Services.</p></a>
<a class="card" href="nippon_steel_gov.html"><span class="tag" style="background:#2A9D8F">JAPAN</span><h3>Nippon Steel — Influence Infrastructure</h3><p>Nippon Steel's concentrated lobbying through Akin Gump, with Gephardt and McConnell/Schumer chiefs of staff targeting trade and commerce entities.</p></a>
<a class="card" href="korea_zinc_gov.html"><span class="tag" style="background:#6A4C93">S. KOREA</span><h3>Korea Zinc — Influence Infrastructure</h3><p>Korea Zinc's lobbying on critical minerals through Ballard Partners and Mercury, targeting natural resources and energy agencies.</p></a>
</div>

<h2>Full Network</h2>
<div class="grid">
<a class="card" href="../network.html"><span class="tag" style="background:#E9C46A;color:#333">ALL</span><h3>Combined Influence Network</h3><p>All four foreign clients, all lobbying firms, all connected members of Congress, and all government entities in one interactive graph.</p></a>
</div>
</body></html>"""
    (out_dir / "index.html").write_text(html)


def render_graph_html(graph, title, subtitle, accent_color):
    """Render a D3.js force graph with the given data."""
    return f"""<!DOCTYPE html>
<html><head><meta charset="UTF-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>LobbyWatch — {title}</title>
<script src="https://cdnjs.cloudflare.com/ajax/libs/d3/7.8.5/d3.min.js"></script>
<style>
@import url('https://fonts.googleapis.com/css2?family=DM+Serif+Display&family=IBM+Plex+Sans:wght@400;500;600;700&family=IBM+Plex+Mono:wght@400;500&display=swap');
*{{box-sizing:border-box;margin:0;padding:0}}
body{{font-family:'IBM Plex Sans',sans-serif;background:#0A0A0B;color:#E8E6E3;overflow:hidden}}
header{{position:fixed;top:0;left:0;right:0;padding:14px 20px;background:rgba(10,10,11,.92);z-index:50}}
.logo{{font-family:'DM Serif Display',serif;font-size:18px;letter-spacing:2px}}.logo span{{color:#E63946}}
.title{{font-size:14px;font-weight:600;margin-top:2px}}
.subtitle{{font-size:11px;color:#888;margin-top:2px}}
.legend{{display:flex;gap:12px;flex-wrap:wrap;margin-top:8px}}
.leg{{display:flex;align-items:center;gap:4px;font-size:10px;color:#888}}
.leg-dot{{width:8px;height:8px;border-radius:50%}}
.tooltip{{position:absolute;background:#1A1A1E;border:1px solid #333;border-radius:6px;padding:10px 14px;font-size:11px;color:#E8E6E3;pointer-events:none;max-width:400px;line-height:1.5;z-index:100;display:none}}
.tooltip strong{{color:#fff}}
.tooltip .pos{{color:#E9C46A;font-size:10px;margin-top:4px}}
.controls{{position:fixed;bottom:20px;left:20px;background:rgba(17,17,19,.95);border:1px solid #222;border-radius:8px;padding:12px;z-index:50;font-size:11px}}
.controls label{{display:block;margin:3px 0;cursor:pointer;color:#AAA}}
.controls input{{margin-right:5px}}
.back{{position:fixed;top:14px;right:20px;background:#222;color:#AAA;border:1px solid #333;border-radius:5px;padding:5px 12px;font-size:11px;cursor:pointer;z-index:60;text-decoration:none;font-family:inherit}}
.back:hover{{background:#333;color:#fff}}
</style></head><body>

<header>
<div class="logo">LOBBY<span>WATCH</span></div>
<div class="title" style="color:{accent_color}">{title}</div>
<div class="subtitle">{subtitle}</div>
<div class="legend">
<div class="leg"><div class="leg-dot" style="background:{accent_color}"></div>Foreign Client</div>
<div class="leg"><div class="leg-dot" style="background:#E9C46A"></div>Lobbying Firm</div>
<div class="leg"><div class="leg-dot" style="background:#457B9D"></div>Democrat</div>
<div class="leg"><div class="leg-dot" style="background:#E63946"></div>Republican</div>
<div class="leg"><div class="leg-dot" style="background:#F4A261"></div>Revolving Door</div>
<div class="leg"><div class="leg-dot" style="background:#888"></div>Gov Entity</div>
</div>
</header>
<a class="back" href="graphs/index.html">← All Graphs</a>

<div class="tooltip" id="tooltip"></div>
<svg id="graph" width="100%" height="100%"></svg>

<div class="controls">
<strong style="color:#E8E6E3">Layers</strong>
<label><input type="checkbox" checked onchange="toggle('lobbying')">Firms</label>
<label><input type="checkbox" checked onchange="toggle('press')">Members</label>
<label><input type="checkbox" checked onchange="toggle('revolving_door')">Revolving Door</label>
<label><input type="checkbox" checked onchange="toggle('targets')">Gov Entities</label>
<label><input type="checkbox" checked onchange="toggle('former_served')">Former Served</label>
</div>

<script>
const data={json.dumps(graph)};
const W=window.innerWidth,H=window.innerHeight;
const hidden=new Set();
const colorMap={{client:d=>d.color||'{accent_color}',firm:()=>'#E9C46A',member:d=>d.party==='Republican'?'#E63946':d.party==='Democrat'?'#457B9D':'#888',revolving_door:d=>d.color||'#F4A261',gov_entity:d=>d.color||'#888'}};
const svg=d3.select('#graph').attr('width',W).attr('height',H);
const g=svg.append('g');
svg.call(d3.zoom().scaleExtent([0.15,5]).on('zoom',e=>g.attr('transform',e.transform)));

const sim=d3.forceSimulation(data.nodes)
.force('link',d3.forceLink(data.links).id(d=>d.id).distance(d=>d.type==='revolving_door'?50:d.type==='lobbying'?70:d.type==='former_served'?40:120).strength(d=>Math.min(d.weight/8,0.6)))
.force('charge',d3.forceManyBody().strength(d=>d.group==='client'?-500:-80))
.force('center',d3.forceCenter(W/2,H/2))
.force('collision',d3.forceCollide().radius(d=>d.size+4))
.force('x',d3.forceX(W/2).strength(0.04))
.force('y',d3.forceY(H/2).strength(0.04));

const lnk=g.append('g').selectAll('line').data(data.links).enter().append('line')
.attr('stroke',d=>d.type==='lobbying'?'#E9C46A33':d.type==='press'?'#457B9D44':d.type==='revolving_door'?'#F4A26155':d.type==='former_served'?'#ff6b6b33':'#33333333')
.attr('stroke-width',d=>Math.max(1,Math.min(4,d.weight/2)))
.attr('stroke-dasharray',d=>d.type==='former_served'?'4,3':'none');

const nd=g.append('g').selectAll('circle').data(data.nodes).enter().append('circle')
.attr('r',d=>d.size).attr('fill',d=>(colorMap[d.group]||(_=>'#888'))(d))
.attr('stroke',d=>d.group==='client'?'#fff':'none').attr('stroke-width',d=>d.group==='client'?2:0)
.attr('opacity',0.9)
.call(d3.drag().on('start',(e,d)=>{{if(!e.active)sim.alphaTarget(0.3).restart();d.fx=d.x;d.fy=d.y}}).on('drag',(e,d)=>{{d.fx=e.x;d.fy=e.y}}).on('end',(e,d)=>{{if(!e.active)sim.alphaTarget(0);d.fx=null;d.fy=null}}))
.on('mouseover',(e,d)=>{{const t=document.getElementById('tooltip');let h='<strong>'+d.label+'</strong><br><span style="font-size:10px;text-transform:uppercase;color:'+(colorMap[d.group]||(_=>'#888'))(d)+'">'+d.group.replace('_',' ')+'</span>';if(d.spend)h+='<br>Spend: $'+(d.spend>=1e6?(d.spend/1e6).toFixed(1)+'M':(d.spend/1e3).toFixed(0)+'K');if(d.country)h+='<br>Country: '+d.country;if(d.party)h+='<br>Party: '+d.party;if(d.state)h+='<br>State: '+d.state;if(d.mentions)h+='<br>Mentions: '+d.mentions;if(d.count)h+='<br>Times targeted: '+d.count;if(d.full_position)h+='<div class="pos">'+d.full_position+'</div>';t.innerHTML=h;t.style.display='block'}})
.on('mousemove',e=>{{const t=document.getElementById('tooltip');t.style.left=(e.pageX+15)+'px';t.style.top=(e.pageY-10)+'px'}})
.on('mouseout',()=>document.getElementById('tooltip').style.display='none')
.on('click',(e,d)=>{{const conn=new Set([d.id]);data.links.forEach(l=>{{const s=typeof l.source==='object'?l.source.id:l.source;const t=typeof l.target==='object'?l.target.id:l.target;if(s===d.id)conn.add(t);if(t===d.id)conn.add(s)}});nd.attr('opacity',n=>conn.has(n.id)?1:0.08);lnk.attr('opacity',l=>{{const s=typeof l.source==='object'?l.source.id:l.source;const t=typeof l.target==='object'?l.target.id:l.target;return conn.has(s)&&conn.has(t)?1:0.03}});lb.attr('opacity',n=>conn.has(n.id)?1:0.08);svg.on('dblclick',()=>{{nd.attr('opacity',0.9);lnk.attr('opacity',1);lb.attr('opacity',1);svg.on('dblclick',null)}})}});

const lb=g.append('g').selectAll('text').data(data.nodes.filter(d=>d.group==='client'||d.size>11))
.enter().append('text').text(d=>d.label.length>30?d.label.slice(0,28)+'…':d.label)
.attr('font-size',d=>d.group==='client'?13:10).attr('font-family',"'IBM Plex Sans',sans-serif")
.attr('font-weight',d=>d.group==='client'?700:400).attr('fill',d=>d.group==='client'?'#fff':'#AAA')
.attr('text-anchor','middle').attr('dy',d=>-d.size-5).attr('pointer-events','none');

sim.on('tick',()=>{{lnk.attr('x1',d=>d.source.x).attr('y1',d=>d.source.y).attr('x2',d=>d.target.x).attr('y2',d=>d.target.y);nd.attr('cx',d=>d.x).attr('cy',d=>d.y);lb.attr('x',d=>d.x).attr('y',d=>d.y)}});

function toggle(type){{if(hidden.has(type))hidden.delete(type);else hidden.add(type);const vis=new Set();data.links.forEach(l=>{{if(!hidden.has(l.type)){{vis.add(typeof l.source==='object'?l.source.id:l.source);vis.add(typeof l.target==='object'?l.target.id:l.target)}}}});data.nodes.forEach(n=>{{if(n.group==='client')vis.add(n.id)}});lnk.attr('display',d=>hidden.has(d.type)?'none':'inline');nd.attr('display',d=>d.group==='client'||vis.has(d.id)?'inline':'none');lb.attr('display',d=>d.group==='client'||vis.has(d.id)?'inline':'none')}}
</script>
</body></html>"""


if __name__ == "__main__":
    main()
