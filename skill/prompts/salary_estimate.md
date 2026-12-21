Estimate the market salary for the candidate's target roles in each target country (`roles`, `seniority`, `years_experience`, `countries`). If you can search the internet, use recent salary data (job-board salary guides, government statistics, published salary surveys) and name the sources; otherwise use what you know and say so.

For each country give the yearly base salary, before tax, in that country's own currency, for a person of this seniority in these roles:

Return ONE JSON object:

- "estimates": a list with one object per country: {"country": "<two-letter code>", "currency": "<ISO code: GBP, EUR, CAD, USD, CHF, AUD, ...>", "low": <number>, "typical": <number>, "high": <number>}. "low" is the 25th percentile, "typical" the median, "high" the 75th percentile. Whole numbers, no separators.
- "floor": an object of currency to the lowest yearly salary the candidate could sensibly accept (normally between "low" and "typical"), for every currency above plus "USD" (converted from the typical figures at today's rate when no country uses USD).
- "sources": up to 5 short source names, or ["model knowledge"] when you could not search.
- "note": one sentence on how sure the estimate is.
