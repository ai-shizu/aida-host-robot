from scripts.build_purchase_pdf import SOURCE, parse_purchase_sections, render_html


def test_purchase_sections_match_bom_tables():
    sections = parse_purchase_sections(SOURCE)

    assert {key: len(rows) for key, rows in sections.items()} == {"production": 12, "fallback": 2}
    wheel = sections["production"][1]
    assert "Pololu Wheel 32×7mm Pair - Black" in wheel["part"]
    assert wheel["subtotal"] == "¥874"
    assert wheel["shop_url"] == "https://jp.robotshop.com/products/pololu-wheel-32-x-7mm-black-pair"


def test_purchase_html_contains_links_and_current_sections():
    html = render_html(parse_purchase_sections(SOURCE))

    assert "本番2輪差速カートの発注品" in html
    assert "車型4輪フォールバックの追加発注品" in html
    assert "https://www.marutsu.co.jp/pc/i/2330054/" in html
    assert "¥27,675+送料" in html
