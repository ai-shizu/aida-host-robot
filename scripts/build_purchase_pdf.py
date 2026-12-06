#!/usr/bin/env python3
"""Build a concise purchase-list PDF from docs/bom-order-2026-12.md."""

from __future__ import annotations

import argparse
import html
import re
import subprocess
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SOURCE = ROOT / "docs" / "bom-order-2026-12.md"
OUTPUT = ROOT / "docs" / "purchase-list-2026-12.pdf"
DEFAULT_CHROME = Path("/Applications/Google Chrome.app/Contents/MacOS/Google Chrome")

SECTION_TITLES = {
    "A": "A. 12/14 転がり実測の発注品",
    "B": "B. 12/21 頭部保持実測の発注品",
    "C": "C. 統合・頭部・音声の発注品",
}


def markdown_text(cell: str) -> str:
    text = re.sub(r"\[([^\]]+)\]\(([^)]+)\)", r"\1", cell)
    return text.replace("**", "").strip()


def markdown_link(cell: str) -> str | None:
    match = re.search(r"\[[^\]]+\]\(([^)]+)\)", cell)
    return match.group(1) if match else None


def parse_purchase_sections(path: Path) -> dict[str, list[dict[str, object]]]:
    sections: dict[str, list[dict[str, object]]] = {"A": [], "B": [], "C": []}
    current: str | None = None
    for line in path.read_text().splitlines():
        if line.startswith("## A."):
            current = "A"
            continue
        if line.startswith("## B."):
            current = "B"
            continue
        if line.startswith("## C."):
            current = "C"
            continue
        if line.startswith("## ") and not line.startswith(("## A.", "## B.", "## C.")):
            current = None
        if current is None or not line.startswith("|"):
            continue
        cells = [cell.strip() for cell in line.strip().strip("|").split("|")]
        if len(cells) != 8 or cells[0] == "判定" or set(cells[0]) <= {"-", ":"}:
            continue
        sections[current].append({
            "status": markdown_text(cells[0]),
            "part": markdown_text(cells[1]),
            "quantity": markdown_text(cells[2]),
            "subtotal": markdown_text(cells[4]),
            "shop": markdown_text(cells[5]),
            "shop_url": markdown_link(cells[5]),
            "delivery": markdown_text(cells[6]),
            "note": markdown_text(cells[7]),
        })
    return sections


def parse_delivery_risks(path: Path) -> list[dict[str, str]]:
    risks = []
    in_section = False
    for line in path.read_text().splitlines():
        if line.startswith("## 納期リスク"):
            in_section = True
            continue
        if in_section and line.startswith("## "):
            break
        if not in_section or not line.startswith("|"):
            continue
        cells = [cell.strip() for cell in line.strip().strip("|").split("|")]
        if len(cells) != 3 or cells[0] == "リスク" or set(cells[0]) <= {"-", ":"}:
            continue
        risks.append({
            "risk": markdown_text(cells[0]),
            "impact": markdown_text(cells[1]),
            "response": markdown_text(cells[2]),
        })
    return risks


def esc(value: object) -> str:
    return html.escape(str(value), quote=True)


def render_html(sections: dict[str, list[dict[str, object]]], risks: list[dict[str, str]]) -> str:
    section_html = []
    for key in ("A", "B", "C"):
        rows = []
        for row in sections[key]:
            shop = esc(row["shop"])
            if row["shop_url"]:
                shop = f'<a href="{esc(row["shop_url"])}">{shop}</a>'
            rows.append(
                "<tr>"
                f'<td class="status">{esc(row["status"])}</td>'
                f"<td>{esc(row['part'])}</td>"
                f'<td class="qty">{esc(row["quantity"])}</td>'
                f'<td class="price">{esc(row["subtotal"])}</td>'
                f"<td>{shop}</td>"
                f"<td>{esc(row['delivery'])}</td>"
                f"<td>{esc(row['note'])}</td>"
                "</tr>"
            )
        section_html.append(f"""
<section>
  <h2>{esc(SECTION_TITLES[key])}</h2>
  <table>
    <thead>
      <tr><th>判定</th><th>部品</th><th>数量</th><th>小計</th><th>店舗</th><th>納期</th><th>用途・注意</th></tr>
    </thead>
    <tbody>{''.join(rows)}</tbody>
  </table>
</section>""")
    risk_html = "".join(
        f"<li><strong>{esc(risk['risk'])}</strong> {esc(risk['impact'])} {esc(risk['response'])}</li>"
        for risk in risks
    )
    return f"""<!doctype html>
<html lang="ja">
<head>
<meta charset="utf-8">
<title>AIDA 購入品一覧</title>
<style>
  @page {{ size: A4 landscape; margin: 9mm 9mm 10mm; }}
  * {{ box-sizing: border-box; }}
  body {{ margin: 0; color: #1f2933; font-family: "Hiragino Sans", "Noto Sans CJK JP", sans-serif; font-size: 8pt; line-height: 1.28; }}
  header {{ display: flex; align-items: baseline; justify-content: space-between; border-bottom: 1.5px solid #334e68; padding-bottom: 2mm; margin-bottom: 3mm; }}
  h1 {{ margin: 0; font-size: 16pt; }}
  h2 {{ margin: 4mm 0 1.5mm; font-size: 11pt; color: #243b53; break-after: avoid; }}
  .source {{ font-size: 7pt; color: #52606d; }}
  .summary {{ display: grid; grid-template-columns: 1fr 1fr 1fr; gap: 2mm; margin-bottom: 2mm; }}
  .summary div {{ background: #eef2f7; border-radius: 2mm; padding: 2mm 3mm; }}
  table {{ width: 100%; border-collapse: collapse; table-layout: fixed; break-inside: auto; }}
  thead {{ display: table-header-group; }}
  tr {{ break-inside: avoid; }}
  th, td {{ border: 0.4pt solid #9aa5b1; padding: 0.9mm 1.2mm; vertical-align: top; overflow-wrap: anywhere; }}
  th {{ background: #d9e2ec; text-align: left; font-weight: 700; }}
  tbody tr:nth-child(even) {{ background: #f7f8fa; }}
  th:nth-child(1), td:nth-child(1) {{ width: 13mm; }}
  th:nth-child(2), td:nth-child(2) {{ width: 59mm; }}
  th:nth-child(3), td:nth-child(3) {{ width: 10mm; }}
  th:nth-child(4), td:nth-child(4) {{ width: 19mm; }}
  th:nth-child(5), td:nth-child(5) {{ width: 29mm; }}
  th:nth-child(6), td:nth-child(6) {{ width: 32mm; }}
  .status {{ font-weight: 700; }}
  .qty, .price {{ text-align: right; }}
  a {{ color: #0b5cad; text-decoration: none; }}
  .risks {{ margin-top: 4mm; break-inside: avoid; }}
  .risks ul {{ margin: 1mm 0 0 5mm; padding: 0; }}
</style>
</head>
<body>
<header>
  <h1>AIDA 購入品一覧</h1>
  <div class="source">正本: docs/bom-order-2026-12.md ・ 価格・在庫表示は2026-12-04午後時点</div>
</header>
<div class="summary">
  <div><strong>方針</strong><br>納期と性能を優先する。期限クリティカル品には即納バックアップも買う。</div>
  <div><strong>Aの概算</strong><br>商品小計 約¥53,200+送料。バックアップなしは約¥45,000。</div>
  <div><strong>注文前確認</strong><br>秋月モーター、アクリル半球、18650、丸液晶の配送日を再確認する。</div>
</div>
{''.join(section_html)}
<section class="risks">
  <h2>納期リスクと注文時確認</h2>
  <ul>{risk_html}</ul>
</section>
</body>
</html>"""


def build_pdf(source: Path, output: Path, chrome: Path) -> None:
    sections = parse_purchase_sections(source)
    risks = parse_delivery_risks(source)
    missing = [key for key, rows in sections.items() if not rows]
    if missing:
        raise ValueError(f"purchase sections are empty: {', '.join(missing)}")
    if not risks:
        raise ValueError("delivery risks are empty")
    if not chrome.exists():
        raise FileNotFoundError(f"Chrome not found: {chrome}")
    output.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory() as directory:
        html_path = Path(directory) / "purchase-list.html"
        html_path.write_text(render_html(sections, risks))
        command = [
            str(chrome),
            "--headless=new",
            "--disable-gpu",
            "--no-pdf-header-footer",
            f"--print-to-pdf={output.resolve()}",
            html_path.as_uri(),
        ]
        subprocess.run(command, check=True, capture_output=True, text=True)


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--source", type=Path, default=SOURCE)
    parser.add_argument("--output", type=Path, default=OUTPUT)
    parser.add_argument("--chrome", type=Path, default=DEFAULT_CHROME)
    args = parser.parse_args()
    build_pdf(args.source, args.output, args.chrome)
    print(args.output)


if __name__ == "__main__":
    main()
