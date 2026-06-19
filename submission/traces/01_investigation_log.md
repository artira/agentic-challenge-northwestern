# Investigation Log — LobbyWatch

**Tool:** Claude.ai (Opus)
**Date:** June 2-13, 2026

## Session Summary

1. Ran top_spenders - found 4 foreign companies in top 20 ($27M+ combined)
2. Profiled each: Nippon Steel, Tencent, Hanwha, Korea Zinc
3. Cross-referenced press releases for each company
4. Extracted revolving-door lobbyists via covered_position SQL queries
5. Found McEntee (Asst to President), Deputy NSA, Gephardt, Vitter
6. Discovered shared Ballard Partners lobbyist across Nippon and Hanwha
7. Verified findings against live Senate LDA API
8. Web-verified McEntee identity, Pine Bluff deal, LOC filing text
9. Ran 10 statistical significance tests
10. Generated network graphs and interactive dashboard

## Key Decisions

- Chose foreign influence angle after top spenders query
- Questioned $180M filing - scraped lda.senate.gov, found reparations disclaimer
- Reported revolving door null result honestly (rate lower, seniority higher)
- Highlighted counter-cyclical lobbying as novel finding
