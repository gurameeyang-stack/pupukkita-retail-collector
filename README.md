# pupukkita retail price collector

Weekly Shopee retail prices for 16 Indonesian fertilizer products, sent to the
pupukkita price tracker (https://www.pupukkita.web.id).

The collected price data is open for all Indonesian farmers.

## What it does

For each product (urea, KCL, DAP, NPK 16-16-16, and more):

1. Open one Shopee search page.
2. Read up to 30 result cards: title and price in IDR.
3. Keep cards with a pack weight in the title (for example `50 kg` or `1 kg`).
4. Compute the price per kg and take the median of the kept cards.
5. Send one weekly point per product to `POST /api/ingest` on pupukkita.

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
- **Manual:** Actions tab -> "Retail prices (Shopee)" -> Run workflow. Inputs:
  `products` (for example `urea,kcl`) and `dry_run` (print only, do not post).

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
python -m patchright install chromium
# Linux only, when system libs are missing:
# sudo env "PATH=$PATH" python -m patchright install-deps chromium

export PUPUKKITA_ADMIN_KEY=...
python3 retail_scrape.py --dry-run --products urea --max-items 30
python3 retail_scrape.py            # posts to /api/ingest
```

Options:

| Option | Default | Meaning |
|--------|---------|---------|
| `--dry-run` | off | Print points as JSON, do not post |
| `--products` | all | Comma-separated product ids |
| `--max-items` | 30 | Max result cards per product |
| `--delay` | 2.5 | Seconds between products (min 1) |
| `--time-budget` | 0 | Stop starting new products after N seconds (workflow uses 480) |

Exit codes: `0` ok, `1` fatal or ingest error, `3` blocked or no usable listings.

In CI, the workflow uses one headless Chromium session, skips images/fonts/CSS
and media, retries a page at most twice with a 45 second timeout, and keeps the
run under the 15 minute job limit with `--time-budget 480`. Valid points found
before the budget ends are still posted.

## Rules and limits

- Shopee robots.txt allows plain search pages for generic crawlers. This tool
  opens one search page per product and waits 2.5 seconds or more between
  requests.
- No login, no personal data, no seller identity. Public offers only.
- Tokopedia is not used: its robots.txt forbids `/search/*` for all crawlers.
- GitHub runner IPs are datacenter IPs outside Indonesia. Shopee may show a
  captcha or return no listings. The run then exits with code 3 and posts no
  points; the next run tries again.

## Data

Read the published series at https://www.pupukkita.web.id (API: `/api/data`)
or from the pupukkita website repository.

## License

MIT. See `LICENSE`.
