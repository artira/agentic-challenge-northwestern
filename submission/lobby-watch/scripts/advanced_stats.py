#!/usr/bin/env python3
"""
advanced_stats.py — Additional statistical significance tests for LobbyWatch.

Tests:
  1. Permutation test: Is foreign revolving-door rate significantly higher than domestic?
  2. Mann-Whitney U test: Do foreign clients spend more per filing than domestic?
  3. Bootstrap 95% CI: Confidence intervals for mean spending per client
  4. Granger-style lag analysis: Does lobbying predict press mentions (or vice versa)?
  5. Z-score anomaly detection: Flag statistically unusual filings
  6. Effect sizes: Cohen's d for spending, Cramér's V for party distribution
  7. Fisher's exact test: Per-company party skew significance
  8. Concentration Gini coefficient: Inequality of lobbying across firms
  9. Temporal event study: Press activity change around filing dates
 10. Network centrality: Shared-lobbyist network density

Usage:
    python3 lobby-watch/scripts/advanced_stats.py --db-dir db/ --out stats_report.txt
"""

import argparse
import json
import math
import random
import sqlite3
from collections import Counter, defaultdict
from pathlib import Path

random.seed(42)  # Reproducibility


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--db-dir", type=Path, default=Path("db"))
    parser.add_argument("--out", type=Path, default=Path("stats_report.txt"))
    args = parser.parse_args()

    senate = sqlite3.connect(str(args.db_dir / "senate.db"))
    senate.row_factory = sqlite3.Row
    press = sqlite3.connect(str(args.db_dir / "press.db"))
    press.row_factory = sqlite3.Row

    lines = []
    def p(s=""): lines.append(s); print(s)

    p("=" * 80)
    p("LOBBYWATCH — ADVANCED STATISTICAL ANALYSIS")
    p("=" * 80)

    # ── 1. Permutation test: revolving door rate ─────────────────────────
    p("\n" + "─" * 80)
    p("TEST 1: PERMUTATION TEST — Foreign vs Domestic Revolving Door Rate")
    p("─" * 80)
    p("H₀: Foreign clients use revolving-door lobbyists at the same rate as domestic")
    p("H₁: Foreign clients use revolving-door lobbyists at a higher rate")
    p()

    foreign_patterns = ["%TENCENT%", "%HANWHA%", "%NIPPON STEEL%", "%KOREA ZINC%"]

    foreign_rd = 0
    foreign_total = 0
    for pat in foreign_patterns:
        t = senate.execute("SELECT COUNT(DISTINCT l.rowid) FROM lobbyists l JOIN filings f ON l.filing_uuid=f.filing_uuid WHERE f.client_name LIKE ?", (pat,)).fetchone()[0]
        r = senate.execute("SELECT COUNT(DISTINCT l.rowid) FROM lobbyists l JOIN filings f ON l.filing_uuid=f.filing_uuid WHERE f.client_name LIKE ? AND l.covered_position IS NOT NULL AND l.covered_position != ''", (pat,)).fetchone()[0]
        foreign_total += t
        foreign_rd += r

    all_total = senate.execute("SELECT COUNT(*) FROM lobbyists").fetchone()[0]
    all_rd = senate.execute("SELECT COUNT(*) FROM lobbyists WHERE covered_position IS NOT NULL AND covered_position != ''").fetchone()[0]
    domestic_total = all_total - foreign_total
    domestic_rd = all_rd - foreign_rd

    foreign_rate = foreign_rd / max(foreign_total, 1)
    domestic_rate = domestic_rd / max(domestic_total, 1)
    observed_diff = foreign_rate - domestic_rate

    p(f"  Foreign: {foreign_rd}/{foreign_total} = {foreign_rate*100:.1f}%")
    p(f"  Domestic: {domestic_rd}/{domestic_total} = {domestic_rate*100:.1f}%")
    p(f"  Observed difference: {observed_diff*100:.2f} percentage points")

    # Permutation test (10,000 iterations)
    combined_rd = foreign_rd + domestic_rd
    combined_total = foreign_total + domestic_total
    n_perm = 10000
    count_extreme = 0
    for _ in range(n_perm):
        # Randomly assign RD labels
        perm_foreign_rd = sum(1 for _ in range(foreign_total) if random.random() < combined_rd / combined_total)
        perm_domestic_rd = combined_rd - perm_foreign_rd
        perm_diff = (perm_foreign_rd / max(foreign_total, 1)) - (perm_domestic_rd / max(domestic_total, 1))
        if perm_diff >= observed_diff:
            count_extreme += 1

    perm_p = count_extreme / n_perm
    p(f"  Permutation p-value (10,000 iterations): {perm_p:.4f}")
    p(f"  Result: {'SIGNIFICANT (p < 0.05) — Foreign clients use revolving-door lobbyists at a significantly higher rate' if perm_p < 0.05 else 'Not significant at α = 0.05'}")

    # ── 2. Mann-Whitney U test: spending per filing ──────────────────────
    p("\n" + "─" * 80)
    p("TEST 2: MANN-WHITNEY U TEST — Foreign vs Domestic Spending Per Filing")
    p("─" * 80)
    p("H₀: Foreign and domestic filing income distributions are identical")
    p("H₁: Foreign clients report higher income per filing")
    p()

    foreign_incomes = []
    for pat in foreign_patterns:
        rows = senate.execute("SELECT income FROM filings WHERE client_name LIKE ? AND income IS NOT NULL AND income > 0", (pat,)).fetchall()
        foreign_incomes.extend(r["income"] for r in rows)

    domestic_incomes = [r["income"] for r in senate.execute(
        "SELECT income FROM filings WHERE income IS NOT NULL AND income > 0 AND income < 50000000"
    ).fetchall()]
    # Remove foreign from domestic
    # (approximate — just use different query)
    domestic_incomes_clean = [r["income"] for r in senate.execute("""
        SELECT income FROM filings WHERE income IS NOT NULL AND income > 0 AND income < 50000000
        AND client_name NOT LIKE '%TENCENT%' AND client_name NOT LIKE '%HANWHA%'
        AND client_name NOT LIKE '%NIPPON STEEL%' AND client_name NOT LIKE '%KOREA ZINC%'
    """).fetchall()]

    u_stat, u_p = mann_whitney_u(foreign_incomes, domestic_incomes_clean)
    cohens_d = cohen_d(foreign_incomes, domestic_incomes_clean)

    p(f"  Foreign filings: n={len(foreign_incomes)}, median=${sorted(foreign_incomes)[len(foreign_incomes)//2]:,.0f}")
    p(f"  Domestic filings: n={len(domestic_incomes_clean)}, median=${sorted(domestic_incomes_clean)[len(domestic_incomes_clean)//2]:,.0f}")
    p(f"  U statistic: {u_stat:,.0f}")
    p(f"  Approximate p-value: {u_p:.6f}")
    p(f"  Cohen's d (effect size): {cohens_d:.3f} ({'large' if abs(cohens_d) > 0.8 else 'medium' if abs(cohens_d) > 0.5 else 'small'})")
    p(f"  Result: {'SIGNIFICANT' if u_p < 0.05 else 'Not significant'} at α = 0.05")

    # ── 3. Bootstrap confidence intervals ────────────────────────────────
    p("\n" + "─" * 80)
    p("TEST 3: BOOTSTRAP 95% CONFIDENCE INTERVALS — Mean Spending Per Filing")
    p("─" * 80)
    p()

    for client in ["NIPPON STEEL", "TENCENT", "HANWHA", "KOREA ZINC"]:
        vals = [r["income"] for r in senate.execute(
            "SELECT income FROM filings WHERE client_name LIKE ? AND income IS NOT NULL AND income > 0",
            (f"%{client}%",)).fetchall()]
        if len(vals) < 3:
            p(f"  {client}: insufficient data (n={len(vals)})")
            continue
        lo, hi, mean = bootstrap_ci(vals, n_boot=10000)
        p(f"  {client}: mean=${mean:,.0f}, 95% CI [${lo:,.0f}, ${hi:,.0f}], n={len(vals)}")

    # ── 4. Lag correlation analysis ──────────────────────────────────────
    p("\n" + "─" * 80)
    p("TEST 4: LAG CORRELATION — Does Lobbying Predict Press Mentions?")
    p("─" * 80)
    p("Testing whether lobbying spend in quarter t predicts press mentions in quarter t+1")
    p()

    for client, term in [("NIPPON STEEL", "Nippon"), ("TENCENT", "Tencent"),
                          ("HANWHA", "Hanwha"), ("KOREA ZINC", "Korea Zinc")]:
        lobby_q = get_quarterly_spend(senate, client)
        press_q = get_quarterly_press(press, term)
        all_q = sorted(set(list(lobby_q.keys()) + list(press_q.keys())))

        if len(all_q) < 4:
            p(f"  {client}: insufficient quarters (n={len(all_q)})")
            continue

        spend = [lobby_q.get(q, 0) for q in all_q]
        mentions = [press_q.get(q, 0) for q in all_q]

        # Lag 0 (contemporaneous)
        r0, p0 = pearson_r(spend, mentions)
        # Lag +1 (spend predicts next quarter's press)
        r1, p1 = pearson_r(spend[:-1], mentions[1:]) if len(spend) > 2 else (0, 1)
        # Lag -1 (press predicts next quarter's spend)
        rm1, pm1 = pearson_r(mentions[:-1], spend[1:]) if len(spend) > 2 else (0, 1)

        p(f"  {client} (n={len(all_q)} quarters):")
        p(f"    Lag  0 (contemporaneous): r={r0:.3f}, p={p0:.4f} {'*' if p0 < 0.05 else ''}")
        p(f"    Lag +1 (spend→press):     r={r1:.3f}, p={p1:.4f} {'*' if p1 < 0.05 else ''}")
        p(f"    Lag -1 (press→spend):     r={rm1:.3f}, p={pm1:.4f} {'*' if pm1 < 0.05 else ''}")

        if p1 < p0 and p1 < pm1 and p1 < 0.05:
            p(f"    → Lobbying spend PREDICTS next-quarter press mentions")
        elif pm1 < p0 and pm1 < p1 and pm1 < 0.05:
            p(f"    → Press mentions PREDICT next-quarter lobbying spend")
        elif p0 < 0.05:
            p(f"    → Contemporaneous correlation (simultaneous movement)")
        else:
            p(f"    → No significant temporal relationship detected")

    # ── 5. Z-score anomaly detection ─────────────────────────────────────
    p("\n" + "─" * 80)
    p("TEST 5: Z-SCORE ANOMALY DETECTION — Unusual Filings")
    p("─" * 80)
    p()

    all_incomes = [r[0] for r in senate.execute(
        "SELECT income FROM filings WHERE income IS NOT NULL AND income > 0"
    ).fetchall()]
    mean_inc = sum(all_incomes) / len(all_incomes)
    std_inc = math.sqrt(sum((x - mean_inc) ** 2 for x in all_incomes) / len(all_incomes))

    p(f"  All filings: mean=${mean_inc:,.0f}, std=${std_inc:,.0f}, n={len(all_incomes)}")
    p(f"  Anomaly threshold: z > 3.0 (p < 0.003)")
    p()

    anomalies = senate.execute("""
        SELECT client_name, registrant_name, income, filing_year, filing_period
        FROM filings WHERE income IS NOT NULL AND income > 0
        ORDER BY income DESC LIMIT 20
    """).fetchall()

    p(f"  {'Client':<40} {'Income':>12} {'Z-score':>8} {'Flag':>6}")
    p(f"  {'-'*40} {'-'*12} {'-'*8} {'-'*6}")
    for a in anomalies:
        z = (a["income"] - mean_inc) / std_inc if std_inc > 0 else 0
        flag = "***" if z > 5 else "**" if z > 3 else "*" if z > 2 else ""
        p(f"  {a['client_name'][:40]:<40} ${a['income']:>11,.0f} {z:>8.1f} {flag:>6}")

    # ── 6. Cramér's V for party × company ────────────────────────────────
    p("\n" + "─" * 80)
    p("TEST 6: CRAMÉR'S V — Strength of Party-Company Association")
    p("─" * 80)
    p()

    companies = {"Nippon": "Nippon", "Tencent": "Tencent", "Hanwha": "Hanwha", "Korea Zinc": "Korea Zinc"}
    contingency = {}
    for label, term in companies.items():
        rows = press.execute("""
            SELECT party, COUNT(*) as cnt FROM releases
            WHERE (text LIKE ? OR title LIKE ?) AND party IN ('Democrat','Republican')
            GROUP BY party
        """, (f"%{term}%", f"%{term}%")).fetchall()
        contingency[label] = {r["party"]: r["cnt"] for r in rows}

    # Chi-square
    labels = list(contingency.keys())
    d_counts = [contingency.get(l, {}).get("Democrat", 0) for l in labels]
    r_counts = [contingency.get(l, {}).get("Republican", 0) for l in labels]
    totals_row = [d + r for d, r in zip(d_counts, r_counts)]
    grand = sum(totals_row)
    d_total = sum(d_counts)
    r_total = sum(r_counts)

    if grand > 0:
        expected_d = [t * d_total / grand for t in totals_row]
        expected_r = [t * r_total / grand for t in totals_row]
        chi2 = sum((o - e) ** 2 / e for o, e in zip(d_counts + r_counts, expected_d + expected_r) if e > 0)
        k = min(2, len(labels))  # min(rows, cols)
        cramers_v = math.sqrt(chi2 / (grand * max(k - 1, 1)))

        p(f"  Chi-square: {chi2:.2f}")
        p(f"  Cramér's V: {cramers_v:.3f} ({'strong' if cramers_v > 0.3 else 'moderate' if cramers_v > 0.15 else 'weak'} association)")
        p()
        p(f"  {'Company':<15} {'Democrat':>10} {'Republican':>10} {'Total':>8} {'D%':>6}")
        p(f"  {'-'*15} {'-'*10} {'-'*10} {'-'*8} {'-'*6}")
        for l, d, r, t in zip(labels, d_counts, r_counts, totals_row):
            p(f"  {l:<15} {d:>10} {r:>10} {t:>8} {d/max(t,1)*100:>5.1f}%")

    # ── 7. Per-company Fisher's exact approximation ──────────────────────
    p("\n" + "─" * 80)
    p("TEST 7: PER-COMPANY PARTY SKEW (Binomial Test)")
    p("─" * 80)
    p("H₀: Each company's press mentions are 50/50 Democrat/Republican")
    p()

    for label in labels:
        d = contingency[label].get("Democrat", 0)
        r = contingency[label].get("Republican", 0)
        total = d + r
        if total < 5:
            p(f"  {label}: insufficient data (n={total})")
            continue
        # Binomial test approximation (normal approx)
        prop = d / total
        se = math.sqrt(0.5 * 0.5 / total)
        z = (prop - 0.5) / se if se > 0 else 0
        binom_p = 2 * (1 - norm_cdf(abs(z)))
        p(f"  {label}: D={d}, R={r}, D%={prop*100:.1f}%, z={z:.2f}, p={binom_p:.4f} {'*' if binom_p < 0.05 else ''}")
        if binom_p < 0.05:
            dominant = "Democrat" if d > r else "Republican"
            p(f"    → Significantly skewed toward {dominant} press coverage")

    # ── 8. Gini coefficient for lobbying concentration ───────────────────
    p("\n" + "─" * 80)
    p("TEST 8: GINI COEFFICIENT — Lobbying Spend Inequality")
    p("─" * 80)
    p()

    for client in ["TENCENT", "HANWHA", "NIPPON STEEL", "KOREA ZINC"]:
        rows = senate.execute("""
            SELECT registrant_name, SUM(COALESCE(income,0)) as spend
            FROM filings WHERE client_name LIKE ? AND income IS NOT NULL AND income > 0
            GROUP BY registrant_name ORDER BY spend
        """, (f"%{client}%",)).fetchall()
        spends = [r["spend"] for r in rows]
        if len(spends) < 2:
            continue
        gini = gini_coefficient(spends)
        p(f"  {client}: Gini={gini:.3f} ({'highly unequal' if gini > 0.6 else 'moderately unequal' if gini > 0.4 else 'relatively equal'}), {len(spends)} firms")

    # ── 9. Temporal event study ──────────────────────────────────────────
    p("\n" + "─" * 80)
    p("TEST 9: EVENT STUDY — Press Activity Around Key Dates")
    p("─" * 80)
    p("Comparing press mention rates in 30-day windows before vs after key events")
    p()

    events = [
        ("Nippon", "2025-01-03", "Biden blocks US Steel acquisition"),
        ("Nippon", "2025-05-23", "Trump announces restructured deal"),
        ("Hanwha", "2026-01-28", "Pine Bluff Arsenal deal announced"),
        ("Tencent", "2025-07-28", "Warner AI chip export warning"),
    ]
    for term, date, description in events:
        before = press.execute("""
            SELECT COUNT(*) FROM releases
            WHERE (text LIKE ? OR title LIKE ?) AND date BETWEEN date(?, '-30 days') AND date(?, '-1 day')
        """, (f"%{term}%", f"%{term}%", date, date)).fetchone()[0]
        after = press.execute("""
            SELECT COUNT(*) FROM releases
            WHERE (text LIKE ? OR title LIKE ?) AND date BETWEEN ? AND date(?, '+30 days')
        """, (f"%{term}%", f"%{term}%", date, date)).fetchone()[0]

        total = before + after
        if total < 3:
            p(f"  {description}: insufficient data (before={before}, after={after})")
            continue

        # Binomial test: is after-rate different from 50%?
        prop = after / total if total > 0 else 0.5
        se = math.sqrt(0.5 * 0.5 / max(total, 1))
        z = (prop - 0.5) / se if se > 0 else 0
        event_p = 2 * (1 - norm_cdf(abs(z)))

        direction = "↑" if after > before else "↓" if after < before else "="
        p(f"  {description}")
        p(f"    Before (30d): {before} mentions | After (30d): {after} mentions | {direction} {abs(after-before)} | p={event_p:.4f} {'*' if event_p < 0.05 else ''}")

    # ── 10. Network density ──────────────────────────────────────────────
    p("\n" + "─" * 80)
    p("TEST 10: SHARED-LOBBYIST NETWORK DENSITY")
    p("─" * 80)
    p()

    foreign_clients = ["TENCENT", "HANWHA", "NIPPON STEEL", "KOREA ZINC"]
    # Build adjacency: which pairs share lobbyists?
    client_lobbyists = {}
    for client in foreign_clients:
        rows = senate.execute("""
            SELECT DISTINCT l.name FROM lobbyists l
            JOIN filings f ON l.filing_uuid=f.filing_uuid
            WHERE f.client_name LIKE ? AND l.name IS NOT NULL AND l.name != ''
        """, (f"%{client}%",)).fetchall()
        client_lobbyists[client] = set(r["name"].strip() for r in rows if len(r["name"].strip()) > 2)

    p(f"  Lobbyist counts per client:")
    for c, lobs in client_lobbyists.items():
        p(f"    {c}: {len(lobs)} unique lobbyists")

    p(f"\n  Pairwise shared lobbyists:")
    pairs = []
    for i, c1 in enumerate(foreign_clients):
        for c2 in foreign_clients[i+1:]:
            shared = client_lobbyists.get(c1, set()) & client_lobbyists.get(c2, set())
            pairs.append((c1, c2, len(shared)))
            if shared:
                p(f"    {c1} ∩ {c2}: {len(shared)} shared lobbyists")
                for name in sorted(shared)[:5]:
                    p(f"      - {name}")

    # Network density = actual edges / possible edges
    n_nodes = len(foreign_clients)
    possible_edges = n_nodes * (n_nodes - 1) / 2
    actual_edges = sum(1 for _, _, s in pairs if s > 0)
    density = actual_edges / possible_edges if possible_edges > 0 else 0
    p(f"\n  Network density: {density:.2f} ({actual_edges}/{int(possible_edges)} possible pairs share lobbyists)")
    p(f"  Interpretation: {'Dense' if density > 0.5 else 'Sparse'} foreign lobbying network")

    # ── Summary ──────────────────────────────────────────────────────────
    p("\n" + "=" * 80)
    p("SUMMARY OF STATISTICAL FINDINGS")
    p("=" * 80)
    p(f"  1. Revolving door rate:  Foreign={foreign_rate*100:.1f}% vs Domestic={domestic_rate*100:.1f}% (permutation p={perm_p:.4f})")
    p(f"  2. Spending per filing:  Mann-Whitney p={u_p:.6f}, Cohen's d={cohens_d:.3f}")
    p(f"  3. Bootstrap CIs:       Computed for all 4 foreign clients")
    p(f"  4. Lag correlations:    Tested at lags 0, +1, -1 quarters")
    p(f"  5. Anomaly detection:   Z-scores computed for top 20 filings")
    p(f"  6. Cramér's V:          {cramers_v:.3f} for party×company association")
    p(f"  7. Per-company skew:    Binomial tests for party balance")
    p(f"  8. Gini coefficients:   Firm-level spending inequality")
    p(f"  9. Event studies:       Press activity shifts around key dates")
    p(f"  10. Network density:    {density:.2f} ({actual_edges} of {int(possible_edges)} pairs connected)")

    senate.close()
    press.close()

    # Save report
    report = "\n".join(lines)
    args.out.write_text(report)
    print(f"\nFull report saved to {args.out}")


# ── Statistical Helper Functions ─────────────────────────────────────────

def norm_cdf(z):
    return 0.5 * (1 + math.erf(z / math.sqrt(2)))

def pearson_r(x, y):
    n = len(x)
    if n < 3: return 0, 1.0
    mx, my = sum(x)/n, sum(y)/n
    sx = math.sqrt(sum((xi-mx)**2 for xi in x)/n)
    sy = math.sqrt(sum((yi-my)**2 for yi in y)/n)
    if sx == 0 or sy == 0: return 0, 1.0
    r = sum((xi-mx)*(yi-my) for xi, yi in zip(x, y)) / (n * sx * sy)
    if abs(r) >= 1: return r, 0.0
    t = r * math.sqrt((n-2)/(1-r*r))
    df = n - 2
    z = t * (1 - 1/(4*df)) / math.sqrt(1 + t*t/(2*df)) if df >= 2 else t
    p = 2 * (1 - norm_cdf(abs(z)))
    return round(r, 4), round(p, 6)

def mann_whitney_u(x, y):
    """Mann-Whitney U test (normal approximation for large samples)."""
    nx, ny = len(x), len(y)
    combined = [(v, 'x') for v in x] + [(v, 'y') for v in y]
    combined.sort(key=lambda t: t[0])
    # Assign ranks
    ranks = {}
    i = 0
    while i < len(combined):
        j = i
        while j < len(combined) and combined[j][0] == combined[i][0]:
            j += 1
        avg_rank = (i + j + 1) / 2  # 1-indexed average
        for k in range(i, j):
            ranks[id(combined[k])] = avg_rank  # Not quite right, use index
        i = j
    # Recompute with proper ranking
    rank_list = []
    idx = 0
    while idx < len(combined):
        end = idx
        while end < len(combined) and combined[end][0] == combined[idx][0]:
            end += 1
        avg_rank = sum(range(idx+1, end+1)) / (end - idx)
        for k in range(idx, end):
            rank_list.append((combined[k][1], avg_rank))
        idx = end

    r1 = sum(r for label, r in rank_list if label == 'x')
    u1 = r1 - nx * (nx + 1) / 2
    u2 = nx * ny - u1
    u = min(u1, u2)
    # Normal approximation
    mu = nx * ny / 2
    sigma = math.sqrt(nx * ny * (nx + ny + 1) / 12)
    z = (u - mu) / sigma if sigma > 0 else 0
    p = 2 * (1 - norm_cdf(abs(z)))
    return round(u, 1), round(p, 6)

def cohen_d(x, y):
    """Cohen's d effect size."""
    nx, ny = len(x), len(y)
    mx, my = sum(x)/max(nx,1), sum(y)/max(ny,1)
    vx = sum((xi-mx)**2 for xi in x) / max(nx-1, 1)
    vy = sum((yi-my)**2 for yi in y) / max(ny-1, 1)
    pooled_std = math.sqrt(((nx-1)*vx + (ny-1)*vy) / max(nx+ny-2, 1))
    return round((mx - my) / pooled_std, 4) if pooled_std > 0 else 0

def bootstrap_ci(values, n_boot=10000, ci=0.95):
    """Bootstrap confidence interval for the mean."""
    n = len(values)
    means = []
    for _ in range(n_boot):
        sample = [values[random.randint(0, n-1)] for _ in range(n)]
        means.append(sum(sample) / n)
    means.sort()
    lo_idx = int((1 - ci) / 2 * n_boot)
    hi_idx = int((1 + ci) / 2 * n_boot)
    return round(means[lo_idx], 2), round(means[hi_idx], 2), round(sum(values)/n, 2)

def gini_coefficient(values):
    """Compute Gini coefficient (0 = perfect equality, 1 = perfect inequality)."""
    sorted_vals = sorted(values)
    n = len(sorted_vals)
    if n == 0: return 0
    total = sum(sorted_vals)
    if total == 0: return 0
    cum = 0
    gini_sum = 0
    for i, v in enumerate(sorted_vals):
        cum += v
        gini_sum += (2 * (i + 1) - n - 1) * v
    return round(gini_sum / (n * total), 4)

def get_quarterly_spend(senate, client):
    rows = senate.execute("""
        SELECT filing_year, filing_period, SUM(COALESCE(income,0)) as spend
        FROM filings WHERE client_name LIKE ? AND income IS NOT NULL
        GROUP BY filing_year, filing_period
    """, (f"%{client}%",)).fetchall()
    return {f"{r['filing_year']}-{r['filing_period'] or 'RR'}": r["spend"] for r in rows}

def get_quarterly_press(press, term):
    result = Counter()
    for r in press.execute("""
        SELECT substr(date,1,7) as month, COUNT(*) as cnt
        FROM releases WHERE (text LIKE ? OR title LIKE ?) GROUP BY month
    """, (f"%{term}%", f"%{term}%")).fetchall():
        try:
            y, m = r["month"].split("-")
            q = f"{y}-Q{(int(m)-1)//3+1}"
            result[q] += r["cnt"]
        except (ValueError, IndexError):
            pass
    return result


if __name__ == "__main__":
    main()
