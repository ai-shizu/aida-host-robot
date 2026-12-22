#!/usr/bin/env python3
"""Fetch supplier pages and save auditable text snapshots for AIDA purchase review."""
from __future__ import annotations

import concurrent.futures
import hashlib
import html
import json
import re
import time
from datetime import datetime, timezone
from pathlib import Path

import requests
from bs4 import BeautifulSoup

ROOT = Path('<local-devin-root>/aida-host-robot/.audit/purchase-workbook-20261222')
ROWS = json.loads((ROOT / 'baseline_rows.json').read_text(encoding='utf-8'))
OUT = ROOT / 'supplier-pages'
OUT.mkdir(parents=True, exist_ok=True)

EXTRA_URLS = {
    'seeed_xiao_official': 'https://jp.seeedstudio.com/XIAO-ESP32S3-Sense-p-5639.html',
    'robotshop_round_lcd': 'https://jp.robotshop.com/products/waveshare-esp32-s3-development-board-w-128-round-touch-lcd-compact-size-accelerometer-gyroscope',
    'switch_d30v30f5': 'https://www.switch-science.com/products/9538',
    'switch_d30v30mal': 'https://www.switch-science.com/products/9756',
    'robotshop_d30v30f5': 'https://jp.robotshop.com/products/pololu-5v-step-down-voltage-regulator-d30v30f5-34a-continuous-output',
    'marutsu_xt30u_f': 'https://www.marutsu.co.jp/pc/i/1359455/',
    'marintec_ilf18_direct': 'https://marintec.jp/products/fuses-and-fuse-holders-003',
    'magtec_mnt0876': 'https://www.magtec.co.jp/shop/products/detail/13048',
    'magfine_nd0037_search': 'https://www.magfine.jp/shop/products/detail.php?product_id=4671',
    'akizuki_mg12_pdf': 'https://akizukidenshi.com/goodsaffix/MG12A06E-060310-50_2504.pdf',
    'monotaro_fuse_ilf18': 'https://www.monotaro.com/p/6239/1808/',
    'monotaro_lead_sheet': 'https://www.monotaro.com/p/6953/3529/',
    'marutsu_max98357a': 'https://www.marutsu.co.jp/pc/i/3622062/',
    'marutsu_head_lipo': 'https://www.marutsu.co.jp/pc/i/1559500/',
    'marutsu_jst_ph': 'https://www.marutsu.co.jp/pc/i/25641686/',
}

KEYWORDS = re.compile(
    r'(在庫|残り|残少|欠品|入荷|発送|出荷|配送|到着|納期|締切|締め切り|年末|年始|休業|営業|価格|税込|税別|円|￥|¥|個|点|当日|即日|即納|取寄|取り寄せ|お届け|cart|stock|ship|delivery|price|out_of_stock|OUT_OF_STOCK)',
    re.I,
)

def slug(url: str) -> str:
    host = re.sub(r'^https?://', '', url).split('/')[0].replace('.', '-')
    digest = hashlib.sha256(url.encode()).hexdigest()[:10]
    return f'{host}-{digest}'

def visible_lines(soup: BeautifulSoup) -> list[str]:
    for tag in soup(['script', 'style', 'noscript', 'svg']):
        tag.decompose()
    text = soup.get_text('\n')
    lines = []
    seen = set()
    for raw in text.splitlines():
        line = re.sub(r'\s+', ' ', html.unescape(raw)).strip()
        if not line or len(line) > 500:
            continue
        if line not in seen:
            seen.add(line)
            lines.append(line)
    return lines

def fetch(item):
    key, url = item
    headers = {
        'User-Agent': 'Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36',
        'Accept': 'text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8',
        'Accept-Language': 'ja-JP,ja;q=0.9,en-US;q=0.7,en;q=0.6',
        'Cache-Control': 'no-cache',
    }
    started = time.time()
    rec = {'key': key, 'url': url, 'fetched_at': datetime.now(timezone.utc).isoformat(), 'ok': False}
    try:
        resp = requests.get(url, headers=headers, timeout=25, allow_redirects=True)
        rec.update({
            'status': resp.status_code,
            'final_url': resp.url,
            'elapsed_s': round(time.time() - started, 3),
            'content_type': resp.headers.get('content-type', ''),
            'bytes': len(resp.content),
        })
        stem = slug(url)
        raw_path = OUT / f'{stem}.html'
        raw_path.write_bytes(resp.content)
        rec['raw_snapshot'] = str(raw_path)
        if resp.content:
            soup = BeautifulSoup(resp.content, 'html.parser')
            title = soup.title.get_text(' ', strip=True) if soup.title else ''
            lines = visible_lines(soup)
            matched = [line for line in lines if KEYWORDS.search(line)]
            text_path = OUT / f'{stem}.txt'
            text_path.write_text('\n'.join(lines), encoding='utf-8')
            rec.update({
                'ok': 200 <= resp.status_code < 300,
                'title': title,
                'text_snapshot': str(text_path),
                'line_count': len(lines),
                'matched_lines': matched[:160],
                'matched_line_count': len(matched),
                'first_lines': lines[:30],
            })
    except Exception as exc:
        rec.update({'error': type(exc).__name__, 'error_detail': str(exc), 'elapsed_s': round(time.time() - started, 3)})
    return rec

def main():
    items = []
    seen = set()
    for row in ROWS:
        url = row.get('primary_url')
        if url and url not in seen:
            seen.add(url)
            items.append((f"row_{row['source_sheet']}_{row['source_row']}", url))
        for link in row.get('links') or []:
            url = link.get('url')
            if url and url not in seen:
                seen.add(url)
                items.append((f"row_{row['source_sheet']}_{row['source_row']}_link{link['column']}", url))
    for key, url in EXTRA_URLS.items():
        if url not in seen:
            seen.add(url)
            items.append((key, url))
    print('fetching', len(items), 'urls')
    with concurrent.futures.ThreadPoolExecutor(max_workers=6) as pool:
        records = list(pool.map(fetch, items))
    (OUT / 'index.json').write_text(json.dumps(records, ensure_ascii=False, indent=2), encoding='utf-8')
    for rec in records:
        status = rec.get('status', rec.get('error'))
        title = (rec.get('title') or '')[:90]
        print(f"{rec['key']}\t{status}\t{rec.get('bytes',0)}\t{title}\t{rec['url']}")

if __name__ == '__main__':
    main()
