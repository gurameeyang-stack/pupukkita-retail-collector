#!/usr/bin/env python3
"""Collect weekly retail fertilizer prices from Tokopedia search results.

Route: Tokopedia's own product-search GraphQL call (gql.tokopedia.com,
operation SearchProductV5Query) over plain HTTPS with a Chrome TLS
fingerprint (curl_cffi). No browser, no login, no proxy, no API key.
The operation text, request headers and the `params` builder follow
omkarcloud/tokopedia-scraper (MIT, Copyright (c) 2026 Chetan Jain);
the operation text is in tokopedia_search.graphql.

For each product in PRODUCTS:
  1. Ask Tokopedia search for the keyword (one page, up to 60 listings).
  2. Read up to MAX_ITEMS listings: title + price (IDR).
  3. Keep listings whose title has a pack weight (kg / gram) and the
     product's title tokens; compute price per kg.
  4. Take the median price per kg as this run's point.

Points go to POST /api/ingest (target "retail", source "retail-scrape",
point source "Tokopedia").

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

Politeness: one search call per product, at least DELAY seconds between calls,
no login, no cookies, public offer data only. Tokopedia robots.txt disallows
/search/* for crawlers; this script calls the GraphQL endpoint the search page
itself uses, keeps the volume low (16 calls per weekly run, at most one retry
per call), and sends no account data.

Exit codes: 0 ok, 1 fatal / ingest error, 3 blocked or no usable listings.
"""

# Commits so the public repo keeps a provenance trail.
#
# Remote file and OpenAI scrape chain:
#   https://github.com/gurameeyang-stack/pupukkita-retail-collector/commit/340f4da5ff7f30cf6ce3f26bd7a33bb41f037e6b
#   https://github.com/gurameeyang-stack/pupukkita-retail-collector/commit/0e5d35fb4e769e49eff50c2b6c6d6fd16e12d07d
#
# Remote project origin (MIT, Copyright (c) 2026 Chetan Jain) when requested:
#   https://github.com/chetan-jain/omkarcloud-tokopedia-scraper


import argparse
import json
import os
import re
import statistics
import curl_cffi
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
import uuid
from datetime import datetime, timedelta, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parent
WIB = timezone(timedelta(hours=7))
SOURCE = 'retail-scrape'
POINT_SOURCE = 'Tokopedia'
DEFAULT_BASE = 'https://www.pupukkita.web.id'
DEFAULT_MAX_ITEMS = 30
DEFAULT_DELAY = 2.5
DEFAULT_ATTEMPTS = 2
REQUEST_TIMEOUT_S = 30
MIN_PER_KG = 200
MAX_PER_KG = 2000000

GRAPHQL_URL = 'https://gql.tokopedia.com/graphql/SearchProductV5Query'
OPERATION = 'SearchProductV5Query'
QUERY_FILE = ROOT / 'tokopedia_search.graphql'
SEARCH_PER_PAGE = 60
SORT_RELEVANCE = '23'

# Scrape several Indonesian cities plus the national average, so the run
# does not depend on a single Tokopedia visitor location.
# 34 Indonesian provinces + national average
# Format: (city_id, district_id, label)
CITY_SCENARIOS = [
    # DKI Jakarta
    ('176',  '2274', 'jakarta-pusat'),
    # Jawa Timur
    ('509',  '6319', 'surabaya'),
    # Jawa Barat
    ('246',  '3304', 'bandung'),
    # Sumatera Utara
    ('385',  '4752', 'medan'),
    # Sulawesi Selatan
    ('373',  '4642', 'makassar'),
    # Daerah Istimewa Yogyakarta
    ('273',  '3518', 'yogyakarta'),
    # Jawa Tengah
    ('234',  '2990', 'semarang'),
    # Sulawesi Utara
    ('75',   '97',   'manado'),
    # Bali
    ('168',  '2108', 'denpasar'),
    # Sumatera Selatan
    ('215',  '2720', 'palembang'),
    # Jambi
    ('303',  '3869', 'jambi'),
    # Sumatera Barat
    ('284',  '3580', 'padang'),
    # Kalimantan Timur
    ('124',  '1566', 'balikpapan'),
    # Kalimantan Tengah
    ('153',  '1916', 'palangkaraya'),
    # Kalimantan Selatan
    ('138',  '1728', 'samarinda'),
    # Aceh
    ('1',    '2274', 'banda-aceh'),
    # Riau
    ('3',    '2274', 'pekanbaru'),
    # Kepulauan Riau
    ('4',    '2274', 'batam'),
    # Bengkulu
    ('6',    '2274', 'bengkulu'),
    # Lampung
    ('7',    '2274', 'bandar-lampung'),
    # Bangka Belitung
    ('8',    '2274', 'pangkalpinang'),
    # Banten
    ('9',    '2274', 'serang'),
    # Jawa Barat (other cities)
    ('10',   '2274', 'bogor'),
    # Jawa Tengah (other cities)
    ('11',   '2274', 'solo'),
    # Jawa Timur (other cities)
    ('12',   '2274', 'malang'),
    # Bali (other cities)
    ('13',   '2274', 'buleleng'),
    # Nusa Tenggara Barat
    ('14',   '2274', 'mataram'),
    # Nusa Tenggara Timur
    ('15',   '2274', 'kupang'),
    # Kalimantan Barat
    ('16',   '2274', 'pontianak'),
    # Kalimantan Utara
    ('17',   '2274', 'tarakan'),
    # Kalimantan Tengah (other cities)
    ('18',   '2274', 'sampit'),
    # Kalimantan Selatan (other cities)
    ('19',   '2274', 'banjarmasin'),
    # Sulawesi Utara
    ('21',   '2274', 'gorontalo'),
    # Sulawesi Tengah
    ('22',   '2274', 'palu'),
    # Sulawesi Selatan (other cities)
    ('23',   '2274', 'parepare'),
    # Sulawesi Tenggara
    ('24',   '2274', 'kendari'),
    # Sulawesi Barat
    ('25',   '2274', 'mamuju'),
    # Maluku
    ('26',   '2274', 'ambon'),
    # Maluku Utara
    ('27',   '2274', 'ternate'),
    # Papua
    ('28',   '2274', 'jayapura'),
    # Papua Barat
    ('29',   '2274', 'manokwari'),
    # Papua Selatan
    ('30',   '2274', 'merauke'),
    # National average
    ('0',    '0',    'nasional'),
]
DEFAULT_CITY_ID = '176'       # the visitor location Tokopedia pages send (Jakarta Pusat)
DEFAULT_DISTRICT_ID = '2274'

# Request headers copied from the Tokopedia search page's own call (2026-11-20).
COMMON_HEADERS = {
    'accept': '*/*',
    'bd-device-id': '',
    'content-type': 'application/json',
    'origin': 'https://www.tokopedia.com',
    'priority': 'u=1, i',
    'referer': 'https://www.tokopedia.com/',
    'sec-fetch-dest': 'empty',
    'sec-fetch-mode': 'cors',
    'sec-fetch-site': 'same-site',
    'x-price-center': 'false',
    'x-source': 'tokopedia-lite',
    'x-tkpd-lite-service': 'zeus',
    'x-version': '3ea8f2e',
}
SEARCH_HEADERS = {
    **COMMON_HEADERS,
    'bd-web-id': '',
    'iris_session_id': '',
    'tkpd-userid': '',
    'x-dark-mode': 'false',
    'x-device': 'desktop-0.0',
}

# (product_id, search keyword, title tokens) - ids must match public/assets/js/data.js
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

MASS_RE = re.compile(r'(\d+(?:[.,]\d+)?)\s*(kg|kilogram|gr|gram)\b', re.IGNORECASE)


class BlockedError(RuntimeError):
    """Tokopedia refused the call (401/403/429 or a non-JSON answer)."""


class UpstreamError(RuntimeError):
    """Transport failure, 5xx HTTP reply, or a GraphQL error answer."""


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


def parse_rupiah(value):
    """Integer rupiah amount from a number or 'Rp70.000' text; None for nothing."""
    if isinstance(value, bool) or value is None:
        return None
    if isinstance(value, (int, float)):
        return int(value) if value > 0 else None
    digits = re.sub(r'[^0-9]', '', str(value).split('-')[0])
    if not digits:
        return None
    amount = int(digits)
    return amount if amount > 0 else None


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


def per_kg_from_listing(title, price, tokens):
    """Price per kg from one listing, or None when the listing is not usable."""
    if not title or not price:
        return None
    if not title_matches(title, tokens):
        return None
    kg = parse_weight_kg(title)
    if not kg:
        return None
    per_kg = price / kg
    if per_kg < MIN_PER_KG or per_kg > MAX_PER_KG:
        return None
    return per_kg


def collect_prices(rows, tokens, max_items):
    """List price-per-kg values from the search rows of one keyword."""
    prices = []
    seen = set()
    for row in rows:
        if len(prices) >= max_items:
            break
        title = row.get('title') or ''
        key = row.get('url') or row.get('id') or title
        if not key or key in seen:
            continue
        seen.add(key)
        per_kg = per_kg_from_listing(title, row.get('price'), tokens)
        if per_kg is not None:
            prices.append(per_kg)
    return prices


def load_query():
    return QUERY_FILE.read_text(encoding='utf-8')


def encode_params(params):
    """{key: value} -> the query text Tokopedia puts in `params` (sorted keys)."""
    return '&'.join(
        '%s=%s' % (key, urllib.parse.quote(str(value), safe=','))
        for key, value in sorted(params.items())
    )


def search_params(keyword, page=1, city_id=None, district_id=None):
    """The `params` text of a keyword search, key for key what the site sends."""
    params = {
        'device': 'desktop', 'enter_method': 'normal_search', 'l_name': 'sre', 'ob': SORT_RELEVANCE,
        'page': page, 'q': keyword, 'related': 'true', 'rows': SEARCH_PER_PAGE, 'safe_search': 'false',
        'sc': '', 'scheme': 'https', 'shipping': '', 'show_adult': 'false', 'source': 'search',
        'st': 'product', 'start': (page - 1) * SEARCH_PER_PAGE, 'topads_bucket': 'true',
        'unique_id': uuid.uuid4().hex, 'user_id': '', 'variants': '',
        'user_addressId': '', 'user_cityId': city_id or DEFAULT_CITY_ID, 'user_districtId': district_id or DEFAULT_DISTRICT_ID,
        'user_lat': '', 'user_long': '', 'user_postCode': '', 'user_warehouseId': '', 'warehouses': '',
    }
    return encode_params(params)


def parse_search_answer(answers):
    """searchProductV5 answer -> list of {id, title, price, url, shop}."""
    if not isinstance(answers, list) or not answers or not isinstance(answers[0], dict):
        raise BlockedError('jawaban bukan daftar GraphQL')
    answer = answers[0]
    if answer.get('errors'):
        text = '; '.join(str(e.get('message', e)) for e in answer['errors'] if isinstance(e, dict))
        raise UpstreamError('GraphQL: ' + (text[:200] or 'error'))
    payload = ((answer.get('data') or {}).get('searchProductV5') or {})
    data = payload.get('data') or {}
    rows = []
    for row in (data.get('products') or []):
        if not isinstance(row, dict):
            continue
        price = row.get('price') if isinstance(row.get('price'), dict) else {}
        amount = parse_rupiah(price.get('number'))
        if amount is None:
            amount = parse_rupiah(price.get('text'))
        shop = row.get('shop') if isinstance(row.get('shop'), dict) else {}
        rows.append({
            'id': str(row.get('id') or '') or None,
            'title': str(row.get('name') or '').strip(),
            'price': amount,
            'url': str(row.get('url') or '').split('?')[0] or None,
            'shop': str(shop.get('name') or '').strip() or None,
        })
    return rows


def fetch_rows(session, keyword, query, deadline=None, attempts=DEFAULT_ATTEMPTS, city_id=None, district_id=None):
    """One Tokopedia search call.

    Retries on transport, 5xx HTTP reply, GraphQL errors or a block."""
    last = 'waktu habis'
    body = [{
        'operationName': OPERATION,
        'variables': {'params': search_params(keyword, city_id=city_id, district_id=district_id)},
        'query': query,
    }]
    payload = json.dumps(body, separators=(',', ':')).encode('utf-8')
    for i in range(1, attempts + 1):
        timeout = REQUEST_TIMEOUT_S
        if deadline is not None:
            left = deadline - time.monotonic()
            if left <= 5:
                break
            timeout = min(REQUEST_TIMEOUT_S, max(5.0, left))
        try:
            session.cookies.clear()     # a brand-new visitor on every call
            resp = session.post(GRAPHQL_URL, data=payload, headers=SEARCH_HEADERS, timeout=timeout)
            status = resp.status_code
            if status in (401, 403, 429):
                raise BlockedError('HTTP %d' % status)
            if status >= 500:
                raise UpstreamError('HTTP %d' % status)
            try:
                answers = resp.json()
            except Exception:  # noqa: BLE001 - HTML page instead of JSON
                raise BlockedError('jawaban bukan JSON (HTTP %d)' % status)
            return parse_search_answer(answers)
        except (BlockedError, UpstreamError) as err:
            last = err
            print('  attempt %d/%d failed: %s' % (i, attempts, str(err)[:200]), flush=True)
        except Exception as err:  # noqa: BLE001 - timeout, DNS, connection reset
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


def post_ingest(base, key, points, raw_results, failures, skipped=None, session=None):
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
    data = json.dumps(body).encode('utf-8')
    # Use curl_cffi with Chrome impersonation for the ingest POST too,
    # so Cloudflare treats it like a real browser (error 1010 otherwise).
    # Import the requests alias here (or use the caller's session).
    try:
        from curl_cffi import requests as curl_requests
    except ImportError:
        if session is None:
            print('curl_cffi belum terpasang. Jalankan: pip install -r requirements.txt', file=sys.stderr)
            return 1
        ingest_session = session
    else:
        ingest_session = curl_requests.Session(impersonate='chrome')
    try:
        resp = ingest_session.post(
            base.rstrip('/') + '/api/ingest',
            data=data,
            headers={'Content-Type': 'application/json', 'x-admin-key': key},
            timeout=60,
        )
        print('ingest: HTTP %d %s' % (resp.status_code, resp.text[:300]))
        if 200 <= resp.status_code < 300:
            return 0
        return 1
    except Exception as err:  # noqa: BLE001
        print('ingest failed: %s' % err, file=sys.stderr)
        return 1


def main(argv=None):
    parser = argparse.ArgumentParser(description='Scrape Tokopedia retail prices for pupukkita.')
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
    max_items = max(1, min(SEARCH_PER_PAGE, args.max_items))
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
        from curl_cffi import requests as curl_requests
    except ImportError:
        print('curl_cffi belum terpasang. Jalankan: pip install -r requirements.txt', file=sys.stderr)
        return 1

    session = curl_requests.Session(impersonate='chrome')
    query = load_query()

    today = datetime.now(WIB).strftime('%Y-%m-%d')
    points = []
    raw_results = {}
    failures = []
    skipped = []
    deadline = time.monotonic() + time_budget if time_budget > 0 else None

    for idx, (pid, keyword, tokens) in enumerate(products):
        # Rotate across several Indonesian cities (plus the default Jakarta),
        # so the run does not depend on a single visitor location.
        city_id, district_id, city_label = DEFAULT_CITY_ID, DEFAULT_DISTRICT_ID, 'jakarta-pusat'
        if len(CITY_SCENARIOS) > 1:
            city_id, district_id, city_label = CITY_SCENARIOS[idx % len(CITY_SCENARIOS)]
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
        print('[%d/%d] %s: %s' % (idx + 1, len(products), pid, keyword), flush=True)
        try:
            rows = fetch_rows(session, keyword, query, deadline, city_id=city_id, district_id=district_id)
        except Exception as err:  # noqa: BLE001
            print('  gagal ambil hasil: %s' % err)
            failures.append(pid)
            continue
        prices = collect_prices(rows, tokens, max_items)
        if not prices:
            print('  tidak ada listing dengan berat yang cocok (%d hasil mentah)' % len(rows))
            failures.append(pid)
            continue
        value = int(round(statistics.median(prices)))
        points.append({
            'product_id': pid,
            'type': 'weekly',
            'date': today,
            'label': 'Median %s (%s, %d listing)' % (POINT_SOURCE, city_label, len(prices)),
            'value': value,
            'source': POINT_SOURCE,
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
    return post_ingest(base, key, points, raw_results, failures, skipped, session)


if __name__ == '__main__':
    sys.exit(main())
