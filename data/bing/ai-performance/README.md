# Bing AI Performance exports (drop-in)

Bing Webmaster Tools shows how often Copilot and Bing's AI answers cite each site (Search Performance > AI
Performance): citations per day, the cited pages and the grounding queries. Bing's Webmaster API has no endpoint for
this report, so the engine cannot pull it. To feed it in:

1. In Bing Webmaster Tools, open the site, then AI Performance, and export each table as CSV.
2. Put the files in `data/bing/ai-performance/<domain>/` (for example `data/bing/ai-performance/gearuptofit.com/`).
   Any file name ending in `.csv` works.
3. The next `python -m aeo geo` run reads them (`aeo/bing_ai.py`) into `ai_visibility.bing_ai` in
   `data/geo/<domain>.json`, and joins the grounding queries to the query fan-out.

The parser recognises date, query, page and citations columns by name. A column it does not recognise is listed as
unknown, never guessed at. Exports of the same kind are never added together: the newest one is read. With no folder
for a site, Bing AI data is reported as missing, not as zero.
