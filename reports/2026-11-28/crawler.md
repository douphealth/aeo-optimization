# crawler — 2026-11-28

## plantastichaven.com

*AEO crawler check — Saturday, Nov 28* · 326 regressions on 161 pages · 0 fixed
*Do next*
1. Eng: restore HTTP 200 on 161 pages, e.g. https://plantastichaven.com/, https://plantastichaven.com/african-house-plants/ — status 200 → 403 — repro: curl -A "Mozilla/5.0 AppleWebKit/537.36 (KHTML, like Gecko); compatible; GPTBot/1.2; +https://openai.com/gptbot" https://plantastichaven.com/
*Why*
• https://plantastichaven.com/ (ClaudeBot): status 200 → 403
• https://plantastichaven.com/ (PerplexityBot): status 200 → 403
• https://plantastichaven.com/ (Bingbot): status 200 → 403
Details → https://github.com/douphealth/aeo-optimization/blob/main/master/plantastichaven.com.md#crawler-change-history
