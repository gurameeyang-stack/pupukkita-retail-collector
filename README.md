# pupukkita retail price collector

Weekly Tokopedia retail prices for 16 Indonesian fertilizer products, sent to
the pupukkita price tracker (https://www.pupukkita.web.id).

The collected price data is open for all Indonesian farmers.

Free and open source: plain HTTPS calls to Tokopedia's own product-search
GraphQL endpoint (`gql.tokopedia.com`, operation `SearchProductV5Query`).
No browser, no login, no proxy, no API key, no paid service.

## What it does

For each product (urea, KCL, DAP, NPK 16-16-16, and more):

1. Ask Tokopedia search for one keyword (one page, up to 60 listings).
2. Read up to 30 listings: title and price in IDR.
3. Keep listings with a pack weight in the title (for example `50 kg` or
   `1 kg`) and the product's name tokens.
4. Compute the price per kg and take the median of the kept listings.
5. Send one weekly point per product to `POST /api/ingest` on pupukkita, with
   `source: "Tokopedia"` and label `Median Tokopedia (N listing)`.

Product ids match the website: `urea, amcl, as, tsp, rockp, dap, map, kcl,
kieserite, dolomite, npk161616, npk13627, borate, zinc, copper, sulfur`.

## How it runs

GitHub Actions, file `.github/workflows/retail-scrape.yml`, runner `ubuntu-slim`
(Linux, 1 CPU, 5 GB RAM, x64, 15 minute job limit):

- **Weekly:** Sunday 23:10 UTC = Monday 06:10 WIB.
- **Admin button:** every 10 minutes the workflow asks
  `GET /api/scrape/trigger`. If the site admin clicked the scrape button, the
  flag is set and the scrape starts. GitHub cron is best effort, so the button
  can take 10 to 20 minutes.
- **Manual:** Actions tab -> "Retail prices (Tokopedia)" -> Run workflow.
  Inputs: `products` (for example `urea,kcl`) and `dry_run` (print only, do
  not post).

When no scrape is needed, the job stops after the trigger check in seconds.

## Setup

In this repository:

- Add the secret `PUPUKKITA_ADMIN_KEY` (ingest key of the pupukkita site).
- Optional: add the variable `PUPUKKITA_BASE` (default
  `https://www.pupukkita.web.id`).

The workflow needs no other secrets. The key is masked in the logs.

## Run locally

```bash
python3 -m venv .venv && . .venv/bin/activate
pip install -r requirements.txt

export PUPUKKITA_ADMIN_KEY=...
python3 retail_scrape.py --dry-run --products urea --max-items 30
python3 retail_scrape.py            # posts to /api/ingest
```

Options:

| Option | Default | Meaning |
|--------|---------|---------|
| `--dry-run` | off | Print points as JSON, do not post |
| `--products` | all | Comma-separated product ids |
| `--max-items` | 30 | Max kept listings per product (up to 60) |
| `--delay` | 2.5 | Seconds between products (min 1) |
| `--time-budget` | 0 | Stop starting new products after N seconds (workflow uses 480) |

Exit codes: `0` ok, `1` fatal or ingest error, `3` blocked or no usable listings.

In CI, each search call has a 30 second timeout and up to 2 attempts with a
5 second pause. `--time-budget 480` keeps the run inside the 15 minute job
limit. Valid points found before the budget ends are still posted.

## Rules and limits

- Tokopedia robots.txt disallows `/search/*` for crawlers. This tool does not
  open the `/search` page; it calls the GraphQL endpoint the search page itself
  uses. Volume stays very low: 16 calls per weekly run, at most one retry per
  call, 2.5 seconds or more between products.
- No login, no cookies, no personal data, no seller identity. Public offers
  only.
- Tokopedia can change this private API at any time. The run then exits with
  code 3 and posts no points; the next run tries again.
- The operation text, request headers and `params` builder follow
  [omkarcloud/tokopedia-scraper](https://github.com/omkarcloud/tokopedia-scraper)
  (MIT, Copyright (c) 2026 Chetan Jain). See `tokopedia_search.graphql`.

## Data

Read the published series at https://www.pupukkita.web.id (API: `/api/data`)
or from the pupukkita website repository.

## License

MIT. See `LICENSE`.
