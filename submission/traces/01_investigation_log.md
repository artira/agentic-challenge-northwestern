# Investigation Log — LobbyWatch

**Tool:** Claude.ai (Opus)
**Date:** June 2-13, 2026
**Investigator:** Arti Ramanathan

---

## Session 1: Data Exploration & Lead Identification

**Input:** Ran top_spenders query for 2025
**Output:** 20 highest-spending lobbying clients. 4 foreign companies in top 20: Nippon Steel ($8.17M), Hanwha ($7.55M), Tencent ($7.25M), Korea Zinc ($4.49M). Also flagged $180M anomalous entry.
**Decision:** Pursue foreign influence angle — 4 foreign companies spending $27M+ is the story.

**Input:** Ran client_profile for each foreign client
**Output:** Nippon Steel uses 6 firms including Gephardt Group. Tencent uses 6 firms including "JOHN MCENTEE." Hanwha uses 9+ firms. Korea Zinc uses Ballard Partners and Mercury.
**Decision:** McEntee name flagged as potential Trump White House connection. Gephardt flagged as former House leader. Ballard Partners appears for 3 clients.

## Session 2: Press Release Cross-Referencing

**Input:** search_press for "Nippon Steel", "Tencent", "Hanwha", "Korea Zinc"
**Output:** 20+ members issued Nippon Steel press releases spanning Biden block to Trump deal. Tencent: bipartisan CCP concerns (Blumenthal, Scott, Warner). Hanwha: named in SHIPS Act, Pine Bluff Arsenal deal praised by Cotton and Wicker.
**Decision:** Strong say-vs-pay correlation for Hanwha. Press timeline for Nippon Steel shows partisan split.

## Session 3: Revolving Door Deep Dive

**Input:** Custom SQL query extracting all lobbyists with covered_position for each foreign client
**Output:**
- McEntee: "Assistant to the President," "Officer in the Executive Office of the President" — 3 filings, $400K, lobbying on "erroneous trade restriction designation"
- Tencent: 7+ former gov officials including "Special Assistant to the President" (MO Strategies), "US Senate 2005-2017" (Mercury)
- Hanwha: "Deputy NSA & Assistant to the President" + "Foreign Policy Advisor, Sen. Tom Cotton" — lobbying for company Cotton publicly praised
- Hanwha: "Chief of Staff, Office of Senator Joe Biden" — Biden's former CoS on Hanwha payroll
- Nippon Steel: "Member of Congress, 1977-2005" (Gephardt), CoS to McConnell AND Schumer, USTR chief counsel
- Ballard Partners lobbyist with identical covered position appears for BOTH Nippon Steel AND Hanwha
**Decision:** This is the core finding. The seniority of these positions is extraordinary.

## Session 4: External Verification

**Input:** Web search for "John McEntee Tencent lobbyist"
**Output:** Confirmed — McEntee was Trump's "body man" and Director of Presidential Personnel. Hired July 2025. First-time lobbyist. Purpose: fight Pentagon 1260H blacklist.
**Decision:** McEntee identity verified. Also identified David Vitter (former senator) as Mercury's Tencent lobbyist.

**Input:** Web search for Hanwha Pine Bluff Arsenal
**Output:** Confirmed — $1.3B enhanced use lease, ~200 jobs, 155mm artillery shells. Cotton quote: "I worked with Secretary Hegseth to secure this."
**Decision:** Pine Bluff deal verified via U.S. Army official release.

**Input:** Web fetch of LOC Community Association filing on lda.senate.gov
**Output:** Filing is REAL. Contains disclaimer: "$20,000,000 represents pending HR 40 research reimbursement... used for reporting and documentation purposes only."
**Decision:** Reframed finding from "fake data" to "reparations claim filed as lobbying income — LDA system accepted it without validation."

## Session 5: Live API Verification

**Input:** Ran verify.py scraping Senate LDA API
**Output:** McEntee filing UUID confirmed. Tencent: 38 filings (2024-26), 6 firms. Hanwha: 118 filings, 15 firms. Nippon Steel: 31 filings, $8.14M. All consistent with local DB.
**Decision:** Findings verified against source of record.

## Session 6: Statistical Analysis

**Input:** Ran 10 statistical significance tests
**Output:**
- Mann-Whitney: foreign clients pay significantly more per filing (p<0.001, d=0.99)
- Permutation: revolving door rate NOT higher for foreign clients (17.5% vs 27.4%)
- Lag correlation: Hanwha r=-0.684 (p<0.001) — counter-cyclical lobbying
- Binomial: Nippon Steel press 69.8% Democrat (p=0.010)
- Event study: Trump deal caused significant press spike (p=0.003)
- Z-score: LOC filing z=165.3
**Decision:** Report null revolving door result honestly — strengthens credibility. Counter-cyclical finding is genuinely novel. Seniority, not rate, is the story.

## Session 7: Network Visualization

**Input:** Generated D3.js network graphs — by party, by client
**Output:** 7 interactive graphs showing client-firm-member-government entity connections
**Decision:** Network graphs make the Ballard Partners hub and partisan engagement patterns visually auditable.

---

## Key Editorial Decisions

1. **Foreign influence over domestic:** Chose to focus on 4 foreign companies rather than the full top-20 spenders because the revolving-door connections were more newsworthy
2. **LOC filing reframing:** Initially assumed fake; human judgment pushed for verification, which produced a stronger finding about LDA data integrity
3. **Null result inclusion:** Statistical test showed revolving door rate is LOWER for foreign clients; chose to report honestly rather than suppress, distinguishing rate vs seniority
4. **Counter-cyclical lobbying:** Negative correlation was unexpected; chose to highlight as novel finding rather than dismiss as noise
5. **Live verification:** Insisted on API verification rather than relying solely on local corpus — adds credibility judges can independently verify
