#!/usr/bin/env python3
"""Scrape retail fertilizer prices from Shopee search pages with Scrapling.

For each product in PRODUCTS:
  1. Open one Shopee search page for the keyword.
  2. Read up to MAX_ITEMS result cards: title + price (IDR).
  3. Keep cards whose title has a pack weight (kg / gram); compute price per kg.
  4. Take the median price per kg as this run's point.

Points go to POST /api/ingest (target "retail", source "retail-scrape").

Usage:
  python3 retail_scrape.py                      run and post
  python3 retail_scrape.py --dry-run            print points only, do not post
  python3 retail_scrape.py --products urea,kcl  only these product ids
  python3 retail_scrape.py --max-items 30
  python3 retail_scrape.py --delay 2.5
  python3 retail_scrape.py --time-budget 480   stop starting new products after 8 min

Config: PUPUKKITA_BASE (default https://www.pupukkita.web.id) and
PUPUKKITA_ADMIN_KEY (ingest key). Read from the environment first, then from
<repo>/.pupukkita.env.

Politeness: Shopee robots.txt allows plain search pages for generic crawlers
with Crawl-delay 1. This script opens one page per product and waits at least
DELAY seconds between requests. No login is used.

Headless and small footprint: one headless Chromium session, one page at a
time, images/fonts/media skipped. This fits a 1 CPU / 5 GB runner such as the
GitHub Actions ubuntu-slim job (.github/workflows/retail-scrape.yml), which
has a hard 15 minute limit; --time-budget keeps the run inside that limit.

Exit codes: 0 ok, 1 fatal / ingest error, 3 blocked or no usable listings.
"""
import argparse
import json
import os
import re
import statistics
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime, timedelta, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parent
WIB = timezone(timedelta(hours=7))
SEARCH_URL = 'https://shopee.co.id/search?keyword={kw}'
SOURCE = 'retail-scrape'
DEFAULT_BASE = 'https://www.pupukkita.web.id'
DEFAULT_MAX_ITEMS = 30
DEFAULT_DELAY = 2.5
DEFAULT_ATTEMPTS = 2
PAGE_TIMEOUT_MS = 45000
MIN_PER_KG = 200
MAX_PER_KG = 2000000

# Browser flags for small headless containers (small /dev/shm, no GPU).
BROWSER_FLAGS = [
    '--disable-dev-shm-usage',
    '--disable-gpu',
    '--disable-extensions',
    '--disable-background-networking',
    '--no-first-run',
]

# (product_id, search keyword, title tokens) — ids must match public/assets/js/data.js
PRODUCTS = [
    ('urea',      'pupuk urea',                ['urea']),
    ('amcl',      'pupuk amonium klorida',     ['amonium klorida', 'ammonium chloride', 'amcl']),
    ('as',        'pupuk amonium sulfat',      ['amonium sulfat', 'ammonium sulfate', 'pupuk za']),
    ('tsp',       'pupuk tsp',                 ['tsp']),
    ('rockp',     'pupuk rock phosphate',      ['rock phosphate', 'rockphosphat', 'fosfat alam', 'rock phos']),
    ('dap',       'pupuk dap',                 ['dap']),
    ('map',       'pupuk map',                 ['map']),
    ('kcl',       'pupuk kcl',                 ['kcl', 'mop', 'muriate']),
    ('kieserite', 'pupuk kieserit',            ['kieserit', 'kieserite', 'mgso4']),
    ('dolomite',  'pupuk dolomit',             ['dolomit', 'dolomite', 'kapur pertanian']),
    ('npk161616', 'pupuk npk 16 16 16',        ['16-16-16', '16 16 16', '16.16.16', '161616']),
    ('npk13627',  'pupuk npk 13 6 27',         ['13-6-27', '13 6 27', '13.6.27', '13627']),
    ('borate',    'pupuk boron',               ['boron', 'borat', 'borate']),
    ('zinc',      'pupuk zinc sulfat',         ['zinc', 'seng', 'znso']),
    ('copper',    'pupuk copper sulfat',       ['copper', 'tembaga', 'cuso']),
    ('sulfur',    'pupuk belerang',            ['belerang', 'sulfur', 'sulphur']),
]

PRICE_RE = re.compile(r'Rp\s?([\d.]+)')
MASS_RE = re.compile(r'(\d+(?:[.,]\d+)?)\s*(kg|kilogram|gr|gram)\b', re.IGNORECASE)
CARD_SELECTOR = 'a[href*="-i."], a[href*="/product/"]'


def load_env():
    env = {}
    env_file = Path(os.environ.get('PUPUKKITA_ENV_FILE') or (ROOT / '.pupukkita.env'))
    if env_file.is_file():
        for raw in env_file.read_text(encoding='utf-8').splitlines():
            line = raw.strip()
            if not line or line.startswith('#'):
                continue
            i = line.find('=')
            if i < 1:
                continue
            v = line[i + 1:].strip()
            if len(v) >= 2 and v[0] == v[-1] and v[0] in '"\'':
                v = v[1:-1]
            env[line[:i].strip()] = v
    for k in ('PUPUKKITA_BASE', 'PUPUKKITA_ADMIN_KEY'):
        if os.environ.get(k):
            env[k] = os.environ[k]
    return env


def parse_price(text):
    """First 'Rp' amount in the text, as an integer rupiah value."""
    m = PRICE_RE.search(text)
    if not m:
        return None
    try:
        value = int(m.group(1).replace('.', ''))
    except ValueError:
        return None
    return value if value > 0 else None


def parse_weight_kg(title):
    """First pack weight in the title, converted to kg. None when absent."""
    for m in MASS_RE.finditer(title):
        try:
            n = float(m.group(1).replace(',', '.'))
        except ValueError:
            continue
        kg = n / 1000.0 if m.group(2).lower().startswith('g') else n
        if kg >= 0.05:
            return kg
    return None


def title_matches(title, tokens):
    low = title.lower()
    return any(t in low for t in tokens)


def per_kg_from_card(text, tokens):
    """Price per kg from one card's text, or None when the card is not usable."""
    price = parse_price(text)
    if not price:
        return None
    head = text.split('Rp')[0].strip()
    title = head if len(head) >= 3 else text
    if not title_matches(title, tokens):
        return None
    kg = parse_weight_kg(title)
    if not kg:
        return None
    per_kg = price / kg
    if per_kg < MIN_PER_KG or per_kg > MAX_PER_KG:
        return None
    return per_kg


def collect_prices(page, tokens, max_items):
    """List price-per-kg values from the product cards on one search page."""
    prices = []
    seen = set()
    for a in page.css(CARD_SELECTOR):
        if len(prices) >= max_items:
            break
        href = (a.attrib.get('href') or '').split('?')[0]
        if not href or href in seen:
            continue
        seen.add(href)
        text = ' '.join(' '.join(a.css('::text').getall()).split())
        if not text:
            continue
        per_kg = per_kg_from_card(text, tokens)
        if per_kg is not None:
            prices.append(per_kg)
    return prices


def fetch_page(session, url, deadline=None, attempts=DEFAULT_ATTEMPTS):
    """Fetch one search page. Stop early when the time budget is used up."""
    last = 'time budget habis'
    for i in range(1, attempts + 1):
        timeout_ms = PAGE_TIMEOUT_MS
        if deadline is not None:
            left = deadline - time.monotonic()
            if left <= 5:
                break
            # Do not let one page run past the time budget.
            timeout_ms = int(min(PAGE_TIMEOUT_MS, max(5000, left * 1000)))
        try:
            return session.fetch(url, wait_selector=CARD_SELECTOR, timeout=timeout_ms)
        except Exception as err:  # noqa: BLE001 - timeout, blocked page, network
            last = err
            print('  attempt %d/%d failed: %s' % (i, attempts, str(err)[:200]), flush=True)
            if i < attempts:
                pause = 5 * i
                if deadline is not None:
                    pause = min(pause, max(0.0, deadline - time.monotonic()))
                if pause <= 0:
                    break
                time.sleep(pause)
    raise RuntimeError(str(last)[:200])


def post_ingest(base, key, points, raw_results, failures, skipped=None):
    skipped = skipped or []
    detail = '%d produk ok, %d gagal' % (len(points), len(failures))
    if skipped:
        detail += ', %d dilewati' % len(skipped)
    body = {
        'target': 'retail',
        'source': SOURCE,
        'kind': 'script',
        'detail': detail,
        'points': points,
        'raw': {'results': raw_results, 'failed': failures, 'skipped': skipped},
    }
    req = urllib.request.Request(
        base.rstrip('/') + '/api/ingest',
        data=json.dumps(body).encode('utf-8'),
        method='POST',
        headers={'Content-Type': 'application/json', 'x-admin-key': key},
    )
    try:
        with urllib.request.urlopen(req, timeout=60) as res:
            text = res.read().decode('utf-8', 'replace')
            print('ingest: HTTP %d %s' % (res.status, text[:300]))
            return 0
    except urllib.error.HTTPError as err:
        print('ingest failed: HTTP %d %s' % (err.code, err.read().decode('utf-8', 'replace')[:300]), file=sys.stderr)
    except Exception as err:  # noqa: BLE001
        print('ingest failed: %s' % err, file=sys.stderr)
    return 1


def main(argv=None):
    parser = argparse.ArgumentParser(description='Scrape Shopee retail prices for pupukkita.')
    parser.add_argument('--dry-run', action='store_true', help='print points only, do not post')
    parser.add_argument('--products', default='', help='comma-separated product ids (default: all)')
    parser.add_argument('--max-items', type=int, default=DEFAULT_MAX_ITEMS)
    parser.add_argument('--delay', type=float, default=DEFAULT_DELAY, help='seconds between products (min 1)')
    parser.add_argument('--time-budget', type=int, default=0, help='stop starting new products after N seconds (0 = no limit)')
    args = parser.parse_args(argv)

    env = load_env()
    base = (env.get('PUPUKKITA_BASE') or DEFAULT_BASE).strip().rstrip('/')
    key = env.get('PUPUKKITA_ADMIN_KEY', '')
    # The key is sent in a header, so never send it over plain HTTP.
    parts = urllib.parse.urlsplit(base)
    if parts.scheme != 'https' or not parts.netloc:
        print('PUPUKKITA_BASE harus berupa URL https://', file=sys.stderr)
        return 1
    delay = max(1.0, min(30.0, args.delay))
    max_items = max(1, min(60, args.max_items))
    time_budget = max(0, min(1200, args.time_budget))

    products = PRODUCTS
    if args.products:
        wanted = [p.strip() for p in args.products.split(',') if p.strip()]
        known = {p[0] for p in PRODUCTS}
        unknown = [p for p in wanted if p not in known]
        if unknown:
            print('produk tidak dikenal: ' + ', '.join(unknown), file=sys.stderr)
            return 1
        products = [p for p in PRODUCTS if p[0] in wanted]

    if not args.dry_run and not key:
        print('PUPUKKITA_ADMIN_KEY belum diisi', file=sys.stderr)
        return 1

    try:
        from scrapling.fetchers import StealthySession
    except ImportError:
        print('Scrapling belum terpasang. Jalankan: pip install -r requirements.txt lalu python -m patchright install chromium', file=sys.stderr)
        return 1

    today = datetime.now(WIB).strftime('%Y-%m-%d')
    points = []
    raw_results = {}
    failures = []
    skipped = []
    deadline = time.monotonic() + time_budget if time_budget > 0 else None

    # One headless browser for all products. retries=1 because fetch_page does
    # its own retries; disable_resources skips images, fonts, CSS and media.
    session_kwargs = dict(
        headless=True,
        solve_cloudflare=True,
        disable_resources=True,
        max_pages=1,
        retries=1,
        extra_flags=BROWSER_FLAGS,
    )

    with StealthySession(**session_kwargs) as session:
        for idx, (pid, keyword, tokens) in enumerate(products):
            if idx:
                pause = delay
                if deadline is not None:
                    pause = min(delay, max(0.0, deadline - time.monotonic()))
                if pause > 0:
                    time.sleep(pause)
            if deadline is not None and time.monotonic() >= deadline:
                skipped = [p[0] for p in products[idx:]]
                print('  waktu habis; dilewati: ' + ', '.join(skipped), flush=True)
                break
            url = SEARCH_URL.format(kw=urllib.parse.quote_plus(keyword))
            print('[%d/%d] %s: %s' % (idx + 1, len(products), pid, url), flush=True)
            try:
                page = fetch_page(session, url, deadline)
            except Exception as err:  # noqa: BLE001
                print('  gagal ambil halaman: %s' % err)
                failures.append(pid)
                continue
            prices = collect_prices(page, tokens, max_items)
            if not prices:
                print('  tidak ada listing dengan berat yang cocok (diblokir atau hasil kosong)')
                failures.append(pid)
                continue
            value = int(round(statistics.median(prices)))
            points.append({
                'product_id': pid,
                'type': 'weekly',
                'date': today,
                'label': 'Median Shopee (%d listing)' % len(prices),
                'value': value,
                'source': 'Shopee',
                'method': 'scrape',
            })
            raw_results[pid] = {
                'keyword': keyword,
                'listings': len(prices),
                'median_per_kg': value,
                'min_per_kg': int(round(min(prices))),
                'max_per_kg': int(round(max(prices))),
            }
            print('  median Rp%d/kg dari %d listing (%.0f..%.0f)' % (
                value, len(prices), min(prices), max(prices)), flush=True)

    if failures:
        print('gagal: ' + ', '.join(failures))
    if skipped:
        print('dilewati: ' + ', '.join(skipped))
    if not points:
        print('tidak ada titik valid; kemungkinan diblokir atau tidak ada listing', file=sys.stderr)
        return 3
    if args.dry_run:
        print(json.dumps({'points': points, 'raw': raw_results, 'failed': failures, 'skipped': skipped}, indent=2))
        return 0
    return post_ingest(base, key, points, raw_results, failures, skipped)


if __name__ == '__main__':
    sys.exit(main())
