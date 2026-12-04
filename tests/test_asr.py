from __future__ import annotations

from aida_server.asr import DEFAULT_KEYWORD_ALIASES, KeywordSpotter


def test_positive_interest_survives_later_negative_clause():
    spotter = KeywordSpotter(aliases=DEFAULT_KEYWORD_ALIASES)

    assert "コーヒー" in spotter.extract("コーヒーが好きです。紅茶は苦手です")
    assert "紅茶" not in spotter.extract("コーヒーが好きです。紅茶は苦手です")


def test_negative_alias_does_not_turn_neutral_canonical_mention_into_interest():
    spotter = KeywordSpotter(aliases=DEFAULT_KEYWORD_ALIASES)

    assert "コーヒー" not in spotter.extract("カフェラテは苦手です。コーヒーはどうですか？")
    assert "コーヒー" in spotter.extract("カフェラテは苦手です。コーヒーは好きです")
