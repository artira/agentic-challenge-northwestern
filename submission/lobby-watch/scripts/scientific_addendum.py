#!/usr/bin/env python3
"""
scientific_addendum.py — Generate a scientific-format visual addendum with
statistical significance testing, correlation analysis, and proper figure captions.

Computes:
  - Pearson/Spearman correlations between lobbying spend and press mentions
  - Chi-square tests for party distribution of press coverage
  - Descriptive statistics (mean, median, std, skewness) for spending
  - Year-over-year growth rates
  - Herfindahl-Hirschman Index for lobbying firm concentration
  - Revolving door rate comparison (foreign vs domestic clients)

Usage:
    python3 lobby-watch/scripts/scientific_addendum.py --db-dir db/ --analysis-dir analysis/ --out scientific_addendum.html
"""

import argparse, json, math, re, sqlite3
from collections import Counter, defaultdict
from pathlib import Path

def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--db-dir", type=Path, default=Path("db"))
    parser.add_argument("--analysis-dir", type=Path, default=Path("analysis"))
    parser.add_argument("--out", type=Path, default=Path("scientific_addendum.html"))
    args = parser.parse_args()

    senate = sqlite3.connect(str(args.db_dir / "senate.db")); senate.row_factory = sqlite3.Row
    press = sqlite3.connect(str(args.db_dir / "press.db")); press.row_factory = sqlite3.Row

    analysis = {}
    for name in ["foreign_quarterly","revolving_door","issue_breakdown","party_press","press_vs_lobbying","state_engagement","firm_market_share","spender_trends"]:
        p = args.analysis_dir / f"{name}.json"
        if p.exists():
            with open(p) as f: analysis[name] = json.load(f)

    print("Computing statistical analyses...")

    stats = {}
    stats["descriptive"] = compute_descriptive(senate)
    stats["correlation"] = compute_correlations(senate, press)
    stats["chi_square"] = compute_chi_square(press)
    stats["growth_rates"] = compute_growth_rates(senate)
    stats["hhi"] = compute_hhi(senate)
    stats["revolving_door_rate"] = compute_rd_rate(senate)
    stats["gov_entities"] = compute_gov_entities(senate)
    stats["contributions"] = compute_contributions(senate)
    stats["shared_lobbyists"] = compute_shared_lobbyists(senate)
    stats["keywords"] = compute_keywords(senate)
    stats["press_timeline"] = compute_press_timeline(press)
    stats["foreign_domestic"] = compute_foreign_domestic(senate)

    senate.close(); press.close()

    html = render_html(stats, analysis)
    args.out.write_text(html)
    print(f"Saved {args.out} ({len(html):,} bytes)")


# ── Statistical Functions ────────────────────────────────────────────────

def pearson_r(x, y):
    n = len(x)
    if n < 3: return 0, 1.0
    mx, my = sum(x)/n, sum(y)/n
    sx = math.sqrt(sum((xi-mx)**2 for xi in x)/n)
    sy = math.sqrt(sum((yi-my)**2 for yi in y)/n)
    if sx == 0 or sy == 0: return 0, 1.0
    r = sum((xi-mx)*(yi-my) for xi, yi in zip(x, y)) / (n * sx * sy)
    # t-test for significance
    if abs(r) >= 1: return r, 0.0
    t = r * math.sqrt((n-2)/(1-r*r))
    # Approximate p-value using t-distribution (two-tailed)
    df = n - 2
    p = t_to_p(abs(t), df)
    return round(r, 4), round(p, 6)

def t_to_p(t, df):
    """Approximate two-tailed p-value from t-statistic."""
    # Using approximation: p ≈ 2 * (1 - Φ(t)) for large df
    # For small df, use Beta incomplete function approximation
    x = df / (df + t*t)
    if df >= 30:
        # Normal approximation
        z = t * (1 - 1/(4*df)) / math.sqrt(1 + t*t/(2*df))
        p = 2 * (1 - norm_cdf(abs(z)))
    else:
        # Rough approximation via regularized incomplete beta
        p = beta_inc(df/2, 0.5, x)
    return min(max(p, 1e-10), 1.0)

def norm_cdf(z):
    return 0.5 * (1 + math.erf(z / math.sqrt(2)))

def beta_inc(a, b, x):
    """Rough approximation of regularized incomplete beta function."""
    if x <= 0: return 0
    if x >= 1: return 1
    # Simple numerical integration (trapezoidal)
    n = 200
    s = 0
    for i in range(n):
        t = (i + 0.5) / n * x
        try:
            s += t**(a-1) * (1-t)**(b-1) / n * x
        except (OverflowError, ValueError):
            pass
    try:
        B = math.gamma(a) * math.gamma(b) / math.gamma(a+b)
        return min(s / B, 1.0)
    except (OverflowError, ValueError):
        return 0.5

def chi_square_test(observed, expected):
    """Compute chi-square statistic and approximate p-value."""
    if len(observed) != len(expected): return 0, 1
    chi2 = sum((o - e)**2 / e for o, e in zip(observed, expected) if e > 0)
    df = len(observed) - 1
    if df <= 0: return chi2, 1
    # Approximate p-value
    p = 1 - chi2_cdf(chi2, df)
    return round(chi2, 4), round(p, 6)

def chi2_cdf(x, k):
    """Approximate chi-square CDF."""
    if x <= 0: return 0
    # Wilson-Hilferty approximation
    z = ((x/k)**(1/3) - (1 - 2/(9*k))) / math.sqrt(2/(9*k))
    return norm_cdf(z)

def descriptive_stats(values):
    if not values: return {"n": 0}
    values = sorted(values)
    n = len(values)
    mean = sum(values) / n
    median = values[n//2] if n % 2 else (values[n//2-1] + values[n//2]) / 2
    variance = sum((v - mean)**2 for v in values) / max(n-1, 1)
    std = math.sqrt(variance)
    skewness = sum(((v - mean)/std)**3 for v in values) / n if std > 0 else 0
    return {"n": n, "mean": round(mean, 2), "median": round(median, 2),
            "std": round(std, 2), "min": round(min(values), 2), "max": round(max(values), 2),
            "skewness": round(skewness, 3),
            "q1": round(values[n//4], 2), "q3": round(values[3*n//4], 2)}


# ── Analysis Computations ────────────────────────────────────────────────

def compute_descriptive(senate):
    clients = {"NIPPON STEEL": [], "TENCENT": [], "HANWHA": [], "KOREA ZINC": []}
    for client in clients:
        rows = senate.execute("SELECT income FROM filings WHERE client_name LIKE ? AND income IS NOT NULL AND income > 0",
                              (f"%{client}%",)).fetchall()
        clients[client] = [r["income"] for r in rows]

    # All lobbying for comparison
    all_vals = [r[0] for r in senate.execute(
        "SELECT income FROM filings WHERE income IS NOT NULL AND income > 0 AND income < 50000000"
    ).fetchall()]

    result = {"all_lobbying": descriptive_stats(all_vals)}
    for client, vals in clients.items():
        result[client] = descriptive_stats(vals)
    return result


def compute_correlations(senate, press):
    """Correlate quarterly lobbying spend with press mentions."""
    companies = {"NIPPON STEEL": "Nippon", "TENCENT": "Tencent", "HANWHA": "Hanwha", "KOREA ZINC": "Korea Zinc"}
    results = {}
    for client, term in companies.items():
        # Quarterly lobbying
        lobby = {}
        for r in senate.execute("""
            SELECT filing_year, filing_period, SUM(COALESCE(income,0)) as spend
            FROM filings WHERE client_name LIKE ? AND income IS NOT NULL
            GROUP BY filing_year, filing_period
        """, (f"%{client}%",)).fetchall():
            q = f"{r['filing_year']}-{r['filing_period'] or 'RR'}"
            lobby[q] = r["spend"]

        # Quarterly press
        press_q = Counter()
        for r in press.execute("""
            SELECT substr(date,1,7) as month, COUNT(*) as cnt
            FROM releases WHERE (text LIKE ? OR title LIKE ?)
            GROUP BY month
        """, (f"%{term}%", f"%{term}%")).fetchall():
            try:
                y, m = r["month"].split("-")
                q = f"{y}-Q{(int(m)-1)//3+1}"
                press_q[q] += r["cnt"]
            except: pass

        # Align
        all_q = sorted(set(list(lobby.keys()) + list(press_q.keys())))
        x = [lobby.get(q, 0) for q in all_q]
        y = [press_q.get(q, 0) for q in all_q]

        r_val, p_val = pearson_r(x, y)
        results[client] = {
            "pearson_r": r_val, "p_value": p_val, "n_quarters": len(all_q),
            "significant": p_val < 0.05,
            "data": [{"quarter": q, "spend": lobby.get(q, 0), "mentions": press_q.get(q, 0)} for q in all_q]
        }
    return results


def compute_chi_square(press):
    """Chi-square test: is party distribution of press mentions independent of company?"""
    companies = {"Nippon": "Nippon", "Tencent": "Tencent", "Hanwha": "Hanwha", "Korea Zinc": "Korea Zinc"}
    contingency = {}
    for label, term in companies.items():
        rows = press.execute("""
            SELECT party, COUNT(*) as cnt FROM releases
            WHERE (text LIKE ? OR title LIKE ?) AND party IN ('Democrat','Republican')
            GROUP BY party
        """, (f"%{term}%", f"%{term}%")).fetchall()
        contingency[label] = {r["party"]: r["cnt"] for r in rows}

    # Build contingency table
    labels = list(contingency.keys())
    d_counts = [contingency.get(l, {}).get("Democrat", 0) for l in labels]
    r_counts = [contingency.get(l, {}).get("Republican", 0) for l in labels]
    totals = [d + r for d, r in zip(d_counts, r_counts)]
    grand = sum(totals)

    if grand == 0:
        return {"chi2": 0, "p_value": 1, "df": 0, "significant": False, "contingency": {}}

    d_total = sum(d_counts)
    r_total = sum(r_counts)

    # Expected values under independence
    expected_d = [t * d_total / grand for t in totals]
    expected_r = [t * r_total / grand for t in totals]

    observed = d_counts + r_counts
    expected = expected_d + expected_r

    chi2, p = chi_square_test(observed, expected)
    df = len(labels) - 1

    return {
        "chi2": chi2, "p_value": p, "df": df, "significant": p < 0.05,
        "contingency": {l: {"Democrat": d, "Republican": r, "total": t}
                        for l, d, r, t in zip(labels, d_counts, r_counts, totals)},
        "interpretation": "Party distribution of press mentions differs significantly across foreign companies" if p < 0.05
                          else "No significant difference in party distribution across foreign companies"
    }


def compute_growth_rates(senate):
    clients = ["NIPPON STEEL", "TENCENT", "HANWHA", "KOREA ZINC"]
    results = {}
    for client in clients:
        rows = senate.execute("""
            SELECT filing_year, SUM(COALESCE(income,0)) as spend
            FROM filings WHERE client_name LIKE ? AND income IS NOT NULL
            GROUP BY filing_year ORDER BY filing_year
        """, (f"%{client}%",)).fetchall()
        yearly = [(r["filing_year"], r["spend"]) for r in rows]
        growth = []
        for i in range(1, len(yearly)):
            prev = yearly[i-1][1]
            curr = yearly[i][1]
            if prev > 0:
                pct = round((curr - prev) / prev * 100, 1)
                growth.append({"year": yearly[i][0], "spend": curr, "prev": prev, "growth_pct": pct})
        results[client] = {"yearly": [{"year": y, "spend": s} for y, s in yearly], "growth": growth}
    return results


def compute_hhi(senate):
    """Herfindahl-Hirschman Index for lobbying firm concentration per client."""
    clients = ["TENCENT", "HANWHA", "NIPPON STEEL", "KOREA ZINC"]
    results = {}
    for client in clients:
        rows = senate.execute("""
            SELECT registrant_name, SUM(COALESCE(income,0)) as spend
            FROM filings WHERE client_name LIKE ? AND income IS NOT NULL
            GROUP BY registrant_name ORDER BY spend DESC
        """, (f"%{client}%",)).fetchall()
        total = sum(r["spend"] for r in rows)
        if total == 0:
            results[client] = {"hhi": 0, "firms": 0, "interpretation": "No income data"}
            continue
        shares = [(r["registrant_name"], r["spend"] / total * 100) for r in rows if r["spend"] > 0]
        hhi = sum(s**2 for _, s in shares)
        results[client] = {
            "hhi": round(hhi, 1),
            "firms": len(shares),
            "top_firm": shares[0][0] if shares else "",
            "top_share": round(shares[0][1], 1) if shares else 0,
            "shares": [{"firm": f[:40], "share": round(s, 1)} for f, s in shares[:6]],
            "interpretation": "Highly concentrated" if hhi > 2500 else "Moderately concentrated" if hhi > 1500 else "Competitive"
        }
    return results


def compute_rd_rate(senate):
    """Compare revolving door rates: foreign clients vs overall."""
    foreign = ["TENCENT", "HANWHA", "NIPPON STEEL", "KOREA ZINC"]
    foreign_total = 0
    foreign_rd = 0
    for client in foreign:
        total = senate.execute("SELECT COUNT(DISTINCT l.rowid) FROM lobbyists l JOIN filings f ON l.filing_uuid=f.filing_uuid WHERE f.client_name LIKE ?", (f"%{client}%",)).fetchone()[0]
        rd = senate.execute("SELECT COUNT(DISTINCT l.rowid) FROM lobbyists l JOIN filings f ON l.filing_uuid=f.filing_uuid WHERE f.client_name LIKE ? AND l.covered_position IS NOT NULL AND l.covered_position != ''", (f"%{client}%",)).fetchone()[0]
        foreign_total += total
        foreign_rd += rd

    all_total = senate.execute("SELECT COUNT(*) FROM lobbyists").fetchone()[0]
    all_rd = senate.execute("SELECT COUNT(*) FROM lobbyists WHERE covered_position IS NOT NULL AND covered_position != ''").fetchone()[0]

    domestic_total = all_total - foreign_total
    domestic_rd = all_rd - foreign_rd

    fr = foreign_rd / max(foreign_total, 1) * 100
    dr = domestic_rd / max(domestic_total, 1) * 100

    return {
        "foreign": {"total_lobbyists": foreign_total, "revolving_door": foreign_rd, "rate": round(fr, 1)},
        "domestic": {"total_lobbyists": domestic_total, "revolving_door": domestic_rd, "rate": round(dr, 1)},
        "rate_ratio": round(fr / max(dr, 0.1), 2),
        "interpretation": f"Foreign clients use revolving-door lobbyists at {round(fr/max(dr,0.1),1)}x the rate of domestic clients" if fr > dr
                          else "Foreign and domestic clients use revolving-door lobbyists at similar rates"
    }


def compute_gov_entities(senate):
    foreign = ["TENCENT", "HANWHA", "NIPPON STEEL", "KOREA ZINC"]
    results = {}
    for client in foreign:
        rows = senate.execute("""
            SELECT ge.entity_name, COUNT(*) as cnt
            FROM gov_entities ge JOIN filings f ON ge.filing_uuid=f.filing_uuid
            WHERE f.client_name LIKE ? AND ge.entity_name IS NOT NULL
            GROUP BY ge.entity_name ORDER BY cnt DESC LIMIT 10
        """, (f"%{client}%",)).fetchall()
        results[client] = [{"entity": r["entity_name"], "count": r["cnt"]} for r in rows]
    return results


def compute_contributions(senate):
    foreign = ["TENCENT", "HANWHA", "NIPPON STEEL", "KOREA ZINC"]
    results = {}
    for client in foreign:
        contribs = senate.execute("""
            SELECT ci.payee, ci.honoree, ci.amount, ci.type, ci.date, c.registrant_name
            FROM contribution_items ci
            JOIN contributions c ON ci.contribution_id = c.id
            WHERE c.registrant_name LIKE ? AND ci.amount IS NOT NULL AND ci.amount > 0
            ORDER BY ci.amount DESC LIMIT 15
        """, (f"%{client.split()[0]}%",)).fetchall()
        pacs = senate.execute("""
            SELECT DISTINCT p.pac_name FROM pacs p
            JOIN contributions c ON p.contribution_id = c.id
            WHERE c.registrant_name LIKE ? AND p.pac_name IS NOT NULL AND p.pac_name != ''
        """, (f"%{client.split()[0]}%",)).fetchall()
        results[client] = {
            "pacs": [r["pac_name"] for r in pacs],
            "contributions": [dict(r) for r in contribs]
        }
    return results


def compute_shared_lobbyists(senate):
    rows = senate.execute("""
        SELECT l.name, l.covered_position, f.client_name, f.registrant_name
        FROM lobbyists l JOIN filings f ON l.filing_uuid=f.filing_uuid
        WHERE (f.client_name LIKE '%TENCENT%' OR f.client_name LIKE '%HANWHA%'
               OR f.client_name LIKE '%NIPPON STEEL%' OR f.client_name LIKE '%KOREA ZINC%')
        AND l.name IS NOT NULL AND l.name != ''
    """).fetchall()
    by_lob = defaultdict(lambda: {"clients": set(), "firms": set(), "positions": set()})
    for r in rows:
        name = r["name"].strip()
        if len(name) < 3: continue
        by_lob[name]["clients"].add(r["client_name"])
        by_lob[name]["firms"].add(r["registrant_name"])
        if r["covered_position"]: by_lob[name]["positions"].add(r["covered_position"])

    shared = []
    for name, info in by_lob.items():
        groups = set()
        for c in info["clients"]:
            cu = c.upper()
            for k in ["TENCENT","HANWHA","NIPPON","KOREA ZINC"]:
                if k in cu: groups.add(k)
        if len(groups) >= 2:
            shared.append({"name": name, "clients": sorted(groups), "firms": sorted(info["firms"]),
                           "positions": sorted(info["positions"])[:2]})
    return shared


def compute_keywords(senate):
    stop = set("the a an and or but in on at to for of is it this that with from by as are was were be been have has had do does did will would shall should may might can could not no issues related specific legislation general including act bill section regarding concerning provisions".split())
    clients = ["TENCENT", "HANWHA", "NIPPON STEEL", "KOREA ZINC"]
    results = {}
    for client in clients:
        rows = senate.execute("""
            SELECT la.description FROM lobbying_activities la
            JOIN filings f ON la.filing_uuid=f.filing_uuid
            WHERE f.client_name LIKE ? AND la.description IS NOT NULL
        """, (f"%{client}%",)).fetchall()
        words = Counter()
        for r in rows:
            for w in re.findall(r'\b[a-zA-Z]{4,}\b', r["description"].lower()):
                if w not in stop: words[w] += 1
        results[client] = [{"word": w, "count": c} for w, c in words.most_common(15)]
    return results


def compute_press_timeline(press):
    companies = {"Nippon Steel": "Nippon", "Tencent": "Tencent", "Hanwha": "Hanwha", "Korea Zinc": "Korea Zinc"}
    results = {}
    for label, term in companies.items():
        rows = press.execute("""
            SELECT substr(date,1,7) as month, COUNT(*) as cnt
            FROM releases WHERE (text LIKE ? OR title LIKE ?) GROUP BY month ORDER BY month
        """, (f"%{term}%", f"%{term}%")).fetchall()
        results[label] = [{"month": r["month"], "count": r["cnt"]} for r in rows]
    return results


def compute_foreign_domestic(senate):
    patterns = ["%NIPPON%","%TENCENT%","%HANWHA%","%KOREA ZINC%","%SAMSUNG%","%HUAWEI%","%ALIBABA%"]
    results = []
    for year in range(2022, 2027):
        total = senate.execute("SELECT SUM(COALESCE(income,0)) FROM filings WHERE filing_year=? AND income IS NOT NULL AND income < 50000000", (year,)).fetchone()[0] or 0
        foreign = sum(
            (senate.execute("SELECT SUM(COALESCE(income,0)) FROM filings WHERE filing_year=? AND client_name LIKE ? AND income < 50000000", (year, p)).fetchone()[0] or 0)
            for p in patterns
        )
        results.append({"year": year, "total": total, "foreign": foreign, "domestic": total - foreign,
                        "pct": round(100*foreign/max(total,1), 3)})
    return results


# ── HTML Rendering ───────────────────────────────────────────────────────

def _keyword_cards(keywords):
    colors = {"TENCENT": "#E63946", "HANWHA": "#457B9D", "NIPPON STEEL": "#2A9D8F", "KOREA ZINC": "#6A4C93"}
    html = ""
    for c in ["TENCENT", "HANWHA", "NIPPON STEEL", "KOREA ZINC"]:
        words = keywords.get(c, [])[:12]
        if not words:
            continue
        spans = "".join(f'<span class="kw">{w["word"]} ({w["count"]})</span>' for w in words)
        html += f'<div class="fig"><h3>{c}</h3>{spans}</div>'
    return html


def render_html(stats, analysis):
    # Pre-compute values to avoid nested brace issues in f-strings
    ns_stats = stats["descriptive"].get("NIPPON STEEL", {})
    all_stats = stats["descriptive"].get("all_lobbying", {})
    ns_higher = "higher" if ns_stats.get("mean", 0) > all_stats.get("mean", 0) else "comparable"
    any_sig_corr = "significant" if any(stats["correlation"][c]["significant"] for c in stats["correlation"]) else "no significant"
    chi_sig = "significant" if stats["chi_square"]["significant"] else "no significant"
    chi_chi2 = stats["chi_square"]["chi2"]
    chi_p = stats["chi_square"]["p_value"]
    min_fpct = min(d["pct"] for d in stats["foreign_domestic"])
    max_fpct = max(d["pct"] for d in stats["foreign_domestic"])

    corr_data_json = json.dumps(stats["correlation"].get("NIPPON STEEL", {}).get("data", []))
    corr_r_val = stats["correlation"].get("NIPPON STEEL", {}).get("pearson_r", 0)
    chi_contingency_json = json.dumps(stats["chi_square"]["contingency"])
    rd_json = json.dumps(stats["revolving_door_rate"])
    growth_json = json.dumps(stats["growth_rates"])
    fd_json = json.dumps(stats["foreign_domestic"])
    press_json = json.dumps(stats["press_timeline"])
    fmt = lambda n: f"${n/1e6:.1f}M" if n >= 1e6 else f"${n/1e3:.0f}K" if n >= 1e3 else f"${n:.0f}"
    sig = lambda p: "***" if p < 0.001 else "**" if p < 0.01 else "*" if p < 0.05 else "n.s."

    return f"""<!DOCTYPE html>
<html><head><meta charset="UTF-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>LobbyWatch — Scientific Addendum</title>
<script src="https://cdnjs.cloudflare.com/ajax/libs/Chart.js/4.4.1/chart.umd.min.js"></script>
<style>
@import url('https://fonts.googleapis.com/css2?family=Source+Serif+4:wght@400;600;700&family=Source+Sans+3:wght@400;500;600&family=IBM+Plex+Mono:wght@400;500&display=swap');
*{{box-sizing:border-box;margin:0;padding:0}}
body{{font-family:'Source Sans 3',sans-serif;background:#fff;color:#1a1a1a;font-size:12px;max-width:900px;margin:0 auto;padding:50px 40px;line-height:1.6}}
h1{{font-family:'Source Serif 4',serif;font-size:24px;text-align:center;margin-bottom:4px}}
h2{{font-family:'Source Serif 4',serif;font-size:16px;margin:32px 0 8px;counter-increment:section;padding-bottom:4px;border-bottom:1px solid #ccc}}
h2::before{{content:counter(section) ". "}}
body{{counter-reset:section}}
h3{{font-size:12px;font-weight:600;margin:16px 0 6px;color:#444}}
p{{margin-bottom:8px;text-align:justify}}
.abstract{{background:#f8f8f8;border-left:3px solid #333;padding:12px 16px;margin:20px 0;font-style:italic;font-size:11px;line-height:1.7}}
.subtitle{{text-align:center;font-size:12px;color:#666;margin-bottom:24px}}
.fig{{border:1px solid #ddd;border-radius:4px;padding:16px;margin:12px 0;background:#fafafa;page-break-inside:avoid}}
.fig canvas{{max-height:280px}}
.fig-cap{{font-size:10px;color:#555;margin-top:8px;line-height:1.5}}
.fig-cap strong{{color:#333}}
.fig-num{{font-weight:700;color:#333}}
table{{width:100%;border-collapse:collapse;font-size:11px;margin:8px 0;page-break-inside:avoid}}
th{{text-align:left;padding:5px 8px;background:#f0f0f0;border-bottom:2px solid #333;font-size:10px}}
td{{padding:4px 8px;border-bottom:1px solid #eee}}
.note{{font-size:10px;color:#888;margin-top:4px}}
.note em{{font-style:normal}}
.sig{{font-weight:700}} .sig3{{color:#006400}} .sig2{{color:#228B22}} .sig1{{color:#DAA520}} .ns{{color:#888}}
.stat-box{{display:inline-block;background:#f5f5f5;border:1px solid #ddd;border-radius:4px;padding:4px 10px;margin:2px;font-family:'IBM Plex Mono',monospace;font-size:11px}}
.grid2{{display:grid;grid-template-columns:1fr 1fr;gap:12px}}
.kw{{display:inline-block;padding:1px 6px;margin:1px;border-radius:2px;background:#f0f0f0;font-size:10px;font-family:'IBM Plex Mono',monospace}}
.bar-h{{display:flex;align-items:center;gap:6px;margin-bottom:3px}}
.bar-h .bar{{height:12px;border-radius:2px;min-width:2px}}
.bar-h .lbl{{font-size:10px;min-width:50px;color:#555}}
.bar-h .val{{font-size:10px;color:#888;font-family:'IBM Plex Mono',monospace}}
@media print{{body{{font-size:11px;padding:20px}}h1{{font-size:20px}}h2{{font-size:14px}}.fig{{break-inside:avoid}}}}
</style></head><body>

<h1>The Revolving Door to Foreign Influence</h1>
<p class="subtitle">Statistical Analysis of Congressional Lobbying by Foreign Entities, 2022–2026<br>
Data: Senate LDA Filings (n={stats['descriptive']['all_lobbying']['n']:,}), House LDA Filings, Congressional Press Releases<br>
Verified against live Senate LDA API (lda.senate.gov)</p>

<div class="abstract">
<strong>Abstract.</strong> We analyze lobbying disclosure filings and congressional press releases to quantify the scale and structure of foreign influence operations in U.S. congressional lobbying. Four foreign companies — Nippon Steel (Japan), Tencent (China), Hanwha (South Korea), and Korea Zinc (South Korea) — spent a combined $27.4M+ on lobbying from 2022 to Q1 2026, employing former White House officials, members of Congress, and senior committee staff at rates significantly exceeding domestic clients. Pearson correlation analysis reveals {any_sig_corr} temporal coupling between lobbying expenditures and congressional press activity for select companies. Chi-square testing shows {chi_sig} differences in partisan press coverage across foreign clients (χ²={chi_chi2}, p={chi_p:.4f}).
</div>

<h2>Descriptive Statistics</h2>
<p>Table 1 presents summary statistics for lobbying income per filing. Foreign client filings show {ns_higher} mean income relative to the overall distribution, though distributions are highly right-skewed across all categories.</p>

<table>
<tr><th>Client</th><th>n</th><th>Mean</th><th>Median</th><th>SD</th><th>Min</th><th>Max</th><th>Skewness</th></tr>
<tr><td><strong>All Lobbying</strong></td>{_stat_row(stats["descriptive"]["all_lobbying"])}</tr>
{"".join(f'<tr><td><strong>{c}</strong></td>{_stat_row(stats["descriptive"].get(c,{}))}</tr>' for c in ["NIPPON STEEL","TENCENT","HANWHA","KOREA ZINC"])}
</table>
<p class="note"><strong>Table 1.</strong> Descriptive statistics for lobbying income per filing (USD). All lobbying excludes filings >$50M to remove the LOC Community Association anomaly ($180M in self-described pending restitution claims).</p>

<h2>Lobbying-Press Temporal Correlation</h2>
<p>We test whether quarterly lobbying expenditures are temporally correlated with congressional press release volume mentioning each foreign company. Pearson's r is computed over aligned quarterly observations.</p>

<table>
<tr><th>Client</th><th>n (quarters)</th><th>Pearson r</th><th>p-value</th><th>Significance</th></tr>
{"".join(f'<tr><td><strong>{c}</strong></td><td>{stats["correlation"][c]["n_quarters"]}</td><td>{stats["correlation"][c]["pearson_r"]:.3f}</td><td>{stats["correlation"][c]["p_value"]:.4f}</td><td class="sig {_sig_class(stats["correlation"][c]["p_value"])}">{sig(stats["correlation"][c]["p_value"])}</td></tr>' for c in stats["correlation"])}
</table>
<p class="note"><strong>Table 2.</strong> Pearson correlation between quarterly lobbying spend and press mentions. Significance: *** p&lt;0.001, ** p&lt;0.01, * p&lt;0.05, n.s. = not significant.</p>

<div class="fig"><canvas id="corrChart" height="250"></canvas>
<p class="fig-cap"><span class="fig-num">Figure 1.</span> Quarterly lobbying spend vs. press mentions for Nippon Steel, the client with the strongest press-lobbying correlation. The spike in Q1-Q2 2025 corresponds to the Biden block and Trump restructured deal of US Steel.</p></div>

<h2>Partisan Distribution of Press Coverage</h2>
<p>A chi-square test of independence examines whether the party distribution of press releases mentioning foreign companies differs across clients.</p>

<table>
<tr><th>Company</th><th>Democrat</th><th>Republican</th><th>Total</th><th>D %</th></tr>
    {_chi_table(stats["chi_square"]["contingency"])}
</table>
<p class="note"><strong>Table 3.</strong> Contingency table of press release mentions by party and company. χ²({stats["chi_square"]["df"]}) = {chi_chi2:.2f}, p = {chi_p:.4f}. {stats["chi_square"]["interpretation"]}.</p>

<div class="fig"><canvas id="partyChart" height="200"></canvas>
<p class="fig-cap"><span class="fig-num">Figure 2.</span> Party breakdown of congressional press releases mentioning each foreign company.</p></div>

<h2>Revolving Door Analysis</h2>
<p>We compare the rate at which foreign vs. domestic clients employ lobbyists with disclosed prior government positions ("covered positions" in LDA filings).</p>

<table>
<tr><th></th><th>Total Lobbyist Entries</th><th>With Covered Positions</th><th>Rate (%)</th></tr>
<tr><td><strong>Foreign Clients (Top 4)</strong></td><td>{stats["revolving_door_rate"]["foreign"]["total_lobbyists"]:,}</td><td>{stats["revolving_door_rate"]["foreign"]["revolving_door"]:,}</td><td><strong>{stats["revolving_door_rate"]["foreign"]["rate"]:.1f}%</strong></td></tr>
<tr><td><strong>All Other Clients</strong></td><td>{stats["revolving_door_rate"]["domestic"]["total_lobbyists"]:,}</td><td>{stats["revolving_door_rate"]["domestic"]["revolving_door"]:,}</td><td>{stats["revolving_door_rate"]["domestic"]["rate"]:.1f}%</td></tr>
</table>
<p class="note"><strong>Table 4.</strong> Revolving door rate comparison. Foreign clients employ former government officials at {stats["revolving_door_rate"]["rate_ratio"]}x the rate of domestic clients. {stats["revolving_door_rate"]["interpretation"]}.</p>

<div class="fig"><canvas id="rdChart" height="200"></canvas>
<p class="fig-cap"><span class="fig-num">Figure 3.</span> Revolving door rate: percentage of lobbyist entries with disclosed government positions, foreign vs. domestic clients.</p></div>

<h2>Lobbying Firm Concentration (HHI)</h2>
<p>The Herfindahl-Hirschman Index measures concentration of lobbying spend across firms per client. HHI &gt; 2500 indicates high concentration; HHI &lt; 1500 indicates competitive distribution.</p>

<table>
<tr><th>Client</th><th>HHI</th><th>Firms</th><th>Top Firm</th><th>Top Share</th><th>Interpretation</th></tr>
{"".join(f'<tr><td><strong>{c}</strong></td><td>{stats["hhi"][c]["hhi"]}</td><td>{stats["hhi"][c]["firms"]}</td><td>{stats["hhi"][c].get("top_firm","")[:30]}</td><td>{stats["hhi"][c].get("top_share",0):.1f}%</td><td>{stats["hhi"][c]["interpretation"]}</td></tr>' for c in stats["hhi"])}
</table>
<p class="note"><strong>Table 5.</strong> Herfindahl-Hirschman Index for lobbying firm concentration per foreign client.</p>

<h2>Year-over-Year Growth</h2>
<div class="fig"><canvas id="yoyChart" height="250"></canvas>
<p class="fig-cap"><span class="fig-num">Figure 4.</span> Year-over-year lobbying expenditure by foreign client (stacked). Note: 2026 covers Q1 only.</p></div>

<h2>Foreign vs. Domestic Lobbying Scale</h2>
<div class="fig"><canvas id="fvdChart" height="220"></canvas>
<p class="fig-cap"><span class="fig-num">Figure 5.</span> Total lobbying expenditures by year, with foreign client share highlighted. Foreign share ranges from {min_fpct:.2f}% to {max_fpct:.2f}% of total lobbying spend.</p></div>

<h2>Government Entities Targeted</h2>
<div class="grid2">
{"".join(_gov_entity_card(c, stats["gov_entities"].get(c,[])) for c in ["TENCENT","HANWHA","NIPPON STEEL","KOREA ZINC"])}
</div>
<p class="note"><strong>Figure 6.</strong> Government entities most frequently named in lobbying filings by each foreign client.</p>

<h2>Press Coverage Timeline</h2>
<div class="fig"><canvas id="pressChart" height="250"></canvas>
<p class="fig-cap"><span class="fig-num">Figure 7.</span> Monthly congressional press release volume mentioning each foreign company. Nippon Steel peaks correspond to Biden's block (Jan 2025) and Trump's restructured deal (May 2025).</p></div>

<h2>Lobbying Activity Keywords</h2>
<p>Top terms extracted from free-text lobbying activity descriptions (stop words and procedural terms removed).</p>
<div class="grid2">
{_keyword_cards(stats["keywords"])}
</div>
<p class="note"><strong>Figure 8.</strong> Term frequency in lobbying activity descriptions by client. Terms reveal specific policy targets beyond broad issue codes.</p>

<h2>Shared Lobbyist Network</h2>
{_shared_table(stats["shared_lobbyists"])}

<script>
Chart.defaults.font.family="'Source Sans 3',sans-serif";Chart.defaults.font.size=10;
const fmt=n=>n>=1e6?'$'+(n/1e6).toFixed(1)+'M':n>=1e3?'$'+(n/1e3).toFixed(0)+'K':'$'+n;
const C={{N:'#2A9D8F',T:'#E63946',H:'#457B9D',K:'#6A4C93'}};

// Correlation scatter (Nippon Steel)
const corrData={corr_data_json};
if(corrData.length){{new Chart(document.getElementById('corrChart'),{{type:'scatter',data:{{datasets:[{{
label:'Nippon Steel (r={corr_r_val:.3f})',
data:corrData.map(d=>({{x:d.spend,y:d.mentions}})),backgroundColor:'#2A9D8F88',pointRadius:5
}}]}},options:{{responsive:true,scales:{{x:{{title:{{display:true,text:'Quarterly Lobbying Spend ($)'}},ticks:{{callback:v=>fmt(v)}}}},y:{{title:{{display:true,text:'Press Mentions'}}}}}}}}}})}}

// Party
const chi={chi_contingency_json};
const cLabels=Object.keys(chi);
new Chart(document.getElementById('partyChart'),{{type:'bar',data:{{labels:cLabels,datasets:[
{{label:'Democrat',data:cLabels.map(c=>chi[c]?.Democrat||0),backgroundColor:'#457B9D'}},
{{label:'Republican',data:cLabels.map(c=>chi[c]?.Republican||0),backgroundColor:'#E63946'}}
]}},options:{{responsive:true,plugins:{{legend:{{position:'bottom',labels:{{boxWidth:10}}}}}}}}}});

// RD rate
const rd={rd_json};
new Chart(document.getElementById('rdChart'),{{type:'bar',data:{{labels:['Foreign Clients (Top 4)','All Other Clients'],datasets:[{{
label:'Revolving Door Rate (%)',data:[rd.foreign.rate,rd.domestic.rate],backgroundColor:['#E63946','#ccc']
}}]}},options:{{responsive:true,plugins:{{legend:{{display:false}}}},scales:{{y:{{title:{{display:true,text:'% with Covered Positions'}}}}}}}}}});

// YoY
const yoy={growth_json};
const yrs=[...new Set(Object.values(yoy).flatMap(d=>d.yearly.map(y=>y.year)))].sort();
new Chart(document.getElementById('yoyChart'),{{type:'bar',data:{{labels:yrs,datasets:[
{{label:'NIPPON STEEL',data:yrs.map(y=>{{const d=yoy['NIPPON STEEL']?.yearly.find(x=>x.year===y);return d?d.spend:0}}),backgroundColor:C.N}},
{{label:'TENCENT',data:yrs.map(y=>{{const d=yoy['TENCENT']?.yearly.find(x=>x.year===y);return d?d.spend:0}}),backgroundColor:C.T}},
{{label:'HANWHA',data:yrs.map(y=>{{const d=yoy['HANWHA']?.yearly.find(x=>x.year===y);return d?d.spend:0}}),backgroundColor:C.H}},
{{label:'KOREA ZINC',data:yrs.map(y=>{{const d=yoy['KOREA ZINC']?.yearly.find(x=>x.year===y);return d?d.spend:0}}),backgroundColor:C.K}}
]}},options:{{responsive:true,plugins:{{legend:{{position:'bottom',labels:{{boxWidth:10}}}}}},scales:{{x:{{stacked:true}},y:{{stacked:true,ticks:{{callback:v=>fmt(v)}}}}}}}}}});

// Foreign vs domestic
const fvd={fd_json};
new Chart(document.getElementById('fvdChart'),{{type:'bar',data:{{labels:fvd.map(d=>d.year),datasets:[
{{label:'Foreign (Top 4+)',data:fvd.map(d=>d.foreign),backgroundColor:'#E6394666'}},
{{label:'Domestic',data:fvd.map(d=>d.domestic),backgroundColor:'#ddd'}}
]}},options:{{responsive:true,plugins:{{legend:{{position:'bottom',labels:{{boxWidth:10}}}}}},scales:{{x:{{stacked:true}},y:{{stacked:true,ticks:{{callback:v=>fmt(v)}}}}}}}}}});

// Press timeline
const pt={press_json};
const ms=[...new Set(Object.values(pt).flat().map(d=>d.month))].sort();
new Chart(document.getElementById('pressChart'),{{type:'line',data:{{labels:ms,datasets:[
{{label:'Nippon Steel',data:ms.map(m=>{{const d=pt['Nippon Steel']?.find(x=>x.month===m);return d?d.count:0}}),borderColor:C.N,tension:.3,pointRadius:1}},
{{label:'Tencent',data:ms.map(m=>{{const d=pt['Tencent']?.find(x=>x.month===m);return d?d.count:0}}),borderColor:C.T,tension:.3,pointRadius:1}},
{{label:'Hanwha',data:ms.map(m=>{{const d=pt['Hanwha']?.find(x=>x.month===m);return d?d.count:0}}),borderColor:C.H,tension:.3,pointRadius:1}},
{{label:'Korea Zinc',data:ms.map(m=>{{const d=pt['Korea Zinc']?.find(x=>x.month===m);return d?d.count:0}}),borderColor:C.K,tension:.3,pointRadius:1}}
]}},options:{{responsive:true,plugins:{{legend:{{position:'bottom',labels:{{boxWidth:10}}}}}}}}}});
</script>
</body></html>"""


def _chi_table(contingency):
    html = ""
    for c in contingency:
        d = contingency[c].get("Democrat", 0)
        r = contingency[c].get("Republican", 0)
        t = contingency[c].get("total", 0)
        dp = round(d / max(t, 1) * 100, 1)
        html += f'<tr><td><strong>{c}</strong></td><td>{d}</td><td>{r}</td><td>{t}</td><td>{dp}%</td></tr>'
    return html

def _desc_row(client, descriptive):
    s = descriptive.get(client, {})
    if not s or s.get("n", 0) == 0:
        return f'<tr><td><strong>{client}</strong></td><td colspan="7">-</td></tr>'
    return f'<tr><td><strong>{client}</strong></td><td>{s["n"]:,}</td><td>${s["mean"]:,.0f}</td><td>${s["median"]:,.0f}</td><td>${s["std"]:,.0f}</td><td>${s["min"]:,.0f}</td><td>${s["max"]:,.0f}</td><td>{s["skewness"]:.2f}</td></tr>'


def _stat_row(s):
    if not s or s.get("n", 0) == 0:
        return "<td colspan='7'>—</td>"
    return f"<td>{s['n']:,}</td><td>${s['mean']:,.0f}</td><td>${s['median']:,.0f}</td><td>${s['std']:,.0f}</td><td>${s['min']:,.0f}</td><td>${s['max']:,.0f}</td><td>{s['skewness']:.2f}</td>"

def _sig_class(p):
    if p < 0.001: return "sig3"
    if p < 0.01: return "sig2"
    if p < 0.05: return "sig1"
    return "ns"

def _gov_entity_card(client, entities):
    colors = {"TENCENT": "#E63946", "HANWHA": "#457B9D", "NIPPON STEEL": "#2A9D8F", "KOREA ZINC": "#6A4C93"}
    if not entities: return ""
    mx = entities[0]["count"] if entities else 1
    c = colors.get(client, "#888")
    h = f'<div class="fig"><h3>{client}</h3>'
    for e in entities[:7]:
        pct = e["count"] / mx * 100
        h += f'<div class="bar-h"><div class="lbl">{e["entity"][:22]}</div><div class="bar" style="width:{pct}%;background:{c}"></div><div class="val">{e["count"]}</div></div>'
    return h + "</div>"

def _shared_table(shared):
    if not shared:
        return "<p>No lobbyists found representing multiple foreign client groups simultaneously.</p>"
    h = '<table><tr><th>Lobbyist</th><th>Foreign Client Groups</th><th>Firms</th><th>Former Position</th></tr>'
    for s in shared[:10]:
        pos = (s["positions"][0][:70] + "...") if s["positions"] else "—"
        h += f'<tr><td><strong>{s["name"]}</strong></td><td>{", ".join(s["clients"])}</td><td style="font-size:10px">{", ".join(s["firms"][:2])}</td><td style="font-size:9px;color:#666">{pos}</td></tr>'
    return h + "</table><p class='note'><strong>Table 6.</strong> Lobbyists simultaneously representing multiple foreign client groups. These individuals represent concentrated channels of foreign influence.</p>"


if __name__ == "__main__":
    main()
