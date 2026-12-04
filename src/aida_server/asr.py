"""ASRキーワード検知。

音声認識エンジンそのものではなく、ASR部分結果・確定結果から
判断に必要な語だけを拾う軽量層。完全一致ではなく正規化後の包含で見る。
"""

from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass, field


def normalize_text(text: str) -> str:
    normalized = unicodedata.normalize("NFKC", text).lower()
    normalized = re.sub(r"[\s、。,.!?！？・ー\-]+", "", normalized)
    return normalized


def normalize_term(term: str) -> str:
    return normalize_text(term.strip())


_NEGATIVE_MARKERS = (
    "苦手",
    "嫌い",
    "好きじゃない",
    "好きではない",
    "興味ない",
    "興味がない",
    "飲めない",
    "食べられない",
)


def term_has_negative_context(normalized_text: str, normalized_term: str) -> bool:
    """語の直後に否定表現がある簡易判定。誤って好み扱いしないための保守的な除去。"""
    start = 0
    while True:
        index = normalized_text.find(normalized_term, start)
        if index < 0:
            return False
        context = normalized_text[index + len(normalized_term) : index + len(normalized_term) + 18]
        if any(marker in context for marker in _NEGATIVE_MARKERS):
            return True
        start = index + len(normalized_term)


_POSITIVE_MARKERS = ("好きです", "好きだ", "大好き", "お気に入り", "よく飲", "よく食", "趣味")


def term_has_positive_context(normalized_text: str, normalized_term: str) -> bool:
    start = 0
    while True:
        index = normalized_text.find(normalized_term, start)
        if index < 0:
            return False
        context = normalized_text[index + len(normalized_term) : index + len(normalized_term) + 18]
        for marker in _POSITIVE_MARKERS:
            marker_index = context.find(marker)
            if marker_index < 0:
                continue
            tail = context[marker_index + len(marker) :]
            if tail.startswith(("じゃない", "ではない")):
                continue
            if "より" in context[:marker_index]:
                continue
            return True
        start = index + len(normalized_term)


def term_is_comparative_baseline(normalized_text: str, normalized_term: str) -> bool:
    index = normalized_text.find(normalized_term)
    if index < 0:
        return False
    return normalized_text[index + len(normalized_term) :].startswith("より")


@dataclass
class KeywordSpotter:
    aliases: dict[str, list[str]] = field(default_factory=dict)

    def __init__(self, terms: list[str] | None = None, aliases: dict[str, list[str]] | None = None) -> None:
        self.aliases = dict(aliases or {})
        for term in terms or []:
            self.add_term(term)

    def add_term(self, term: str, aliases: list[str] | None = None) -> None:
        canonical = term.strip()
        if not canonical:
            return
        values = self.aliases.setdefault(canonical, [])
        for alias in aliases or []:
            if alias.strip() and alias not in values:
                values.append(alias.strip())

    def add_terms(self, terms: list[str]) -> None:
        for term in terms:
            self.add_term(term)

    def extract(self, text: str) -> list[str]:
        clauses = [normalize_text(part) for part in re.split(r"[。!?！？\n]+", text)]
        clauses = [clause for clause in clauses if clause]
        if not clauses:
            return []
        found: list[str] = []
        for canonical, variants in self.aliases.items():
            needles = [normalize_term(needle) for needle in [canonical, *variants]]
            negative = False
            positive = False
            neutral = False
            for clause in clauses:
                matched = next((needle for needle in needles if needle and needle in clause), None)
                if not matched or term_is_comparative_baseline(clause, matched):
                    continue
                is_negative = term_has_negative_context(clause, matched)
                is_positive = term_has_positive_context(clause, matched)
                negative = negative or is_negative
                positive = positive or is_positive
                neutral = neutral or (not is_negative and not is_positive)
            if positive or (neutral and not negative):
                found.append(canonical)
        return found

    def terms(self) -> list[str]:
        return list(self.aliases)


DEFAULT_KEYWORD_ALIASES: dict[str, list[str]] = {
    "コーヒー": ["珈琲", "coffee", "カフェオレ", "カフェラテ"],
    "紅茶": ["tea", "ティー"],
    "日本酒": ["酒", "お酒", "sake"],
    "ビール": ["beer"],
    "旅行": ["旅", "travel"],
    "温泉": ["hotspring", "hot spring"],
    "映画": ["movie", "映画館"],
    "音楽": ["music", "ライブ", "フェス"],
    "料理": ["ごはん", "食べ物", "cooking"],
    "カフェ": ["喫茶店"],
    "山": ["登山", "ハイキング", "トレッキング"],
    "海": ["ビーチ", "海水浴"],
    "猫": ["ねこ", "ネコ", "cat"],
    "猫派": ["猫好き"],
    "犬": ["いぬ", "イヌ", "dog"],
    "写真": ["カメラ", "photo", "photography"],
    "読書": ["本", "小説", "漫画"],
    "出身": ["故郷", "地元"],
    "仕事": ["働く", "職場"],
    "休日": ["週末", "休み"],
}
