from scripts.build_purchase_pdf import SOURCE, parse_delivery_risks, parse_purchase_sections, render_html


def test_purchase_sections_match_bom_tables():
    sections = parse_purchase_sections(SOURCE)

    assert {key: len(rows) for key, rows in sections.items()} == {"A": 15, "B": 4, "C": 7}
    first = sections["A"][0]
    assert first["part"] == "NUOLUX 透明球 15cm（開閉式）"
    assert first["subtotal"] == "¥2,056"
    assert first["shop_url"] == "https://www.amazon.co.jp/-/en/dp/B0D45XRTTS"


def test_purchase_html_contains_links_and_risks():
    html = render_html(parse_purchase_sections(SOURCE), parse_delivery_risks(SOURCE))

    assert "A. 12/14 転がり実測の発注品" in html
    assert "B. 12/21 頭部保持実測の発注品" in html
    assert "C. 統合・頭部・音声の発注品" in html
    assert "https://www.marutsu.co.jp/pc/i/1556416/" in html
    assert "秋月便が最長7営業日" in html
    assert "マルツモーターで先行" in html
