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


def test_negative_form_is_not_split_by_reading_comma():
    spotter = KeywordSpotter(aliases=DEFAULT_KEYWORD_ALIASES)

    assert "コーヒー" not in spotter.extract("コーヒーは、苦手です")
    assert "コーヒー" not in spotter.extract("コーヒーは大好きじゃないです")


def test_comparative_baseline_is_not_preference():
    spotter = KeywordSpotter(aliases=DEFAULT_KEYWORD_ALIASES)
    keywords = spotter.extract("コーヒーは苦手です。コーヒーより紅茶が好きです")

    assert "コーヒー" not in keywords
    assert "紅茶" in keywords


def test_registered_interest_with_dot_is_detected():
    spotter = KeywordSpotter(["Mr.Children"])

    assert "Mr.Children" in spotter.extract("Mr.Childrenが好きです")
