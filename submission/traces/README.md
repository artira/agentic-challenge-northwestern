# Interaction Traces

## Primary Trace

The investigation was conducted through a Claude.ai conversation session containing data exploration, SQL queries, live web verification, statistical analysis, and editorial decisions.

## Trace Files

| File | Source | Supports |
|------|--------|----------|
| 03_advanced_stats.txt | advanced_stats.py | 10 statistical significance tests |
| 04_live_verification.txt | verify.py | Senate LDA API cross-reference |
| 05_analysis_run.txt | analyze.py | Chart data generation |

## Key Human Judgment Decisions

1. Chose foreign influence angle after top spenders revealed 4 foreign companies in top 20
2. Questioned the 180M filing rather than assuming fake - led to scraping actual filing text
3. Requested statistical significance testing - revealed counter-cyclical lobbying and revolving-door null result
4. Pushed for live API verification rather than relying solely on local corpus

## Note on API Cross-Reference

The DB vs API count mismatches are expected: the local DB covers 2022-2026 while the API verification script queried 2024-2026 only. The differences correspond to 2022-2023 filings not in the API query window.

## Reproducibility

All outputs reproducible via scripts in lobby-watch/scripts/ - see SKILL.md for full pipeline.
