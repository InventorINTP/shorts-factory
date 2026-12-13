"""공용 유틸: 중복 방지 기록, 원문 유사도 검사, 민감 소재 필터."""
from __future__ import annotations

import difflib
import hashlib
import json
import logging
import os
import re
from datetime import datetime, timedelta, timezone
from pathlib import Path

log = logging.getLogger("shorts")
KST = timezone(timedelta(hours=9))

# 실시간 뉴스는 명예훼손·오보 위험이 커서 아래 소재는 통째로 제외한다
BLOCK_WORDS = [
    # 인물 사생활·의혹
    "열애", "이혼", "결혼설", "불륜", "학폭", "갑질", "폭로", "의혹", "혐의", "피소", "고소", "구속", "기소", "체포",
    "검찰", "경찰", "재판", "징역", "음주운전", "마약", "도박",
    # 사고·강력범죄
    "자살", "자해", "극단적 선택", "살인", "살해", "사망", "숨진", "참사", "시신", "학대", "성폭", "성추행", "강간",
    "몰카", "불법촬영", "19금",
    # 정치·외교·안보
    "대통령", "국회", "시의원", "장관", "선거", "정당", "민주당", "국민의힘", "탄핵", "북한", "전쟁",
    # 투자·의료 (틀리면 피해가 큼)
    "주가", "급등주", "코인", "백신", "치료제", "특효",
    "초등학생", "중학생", "고등학생", "미성년",
]
PII_RE = re.compile(r"(01[016789][- .]?\d{3,4}[- .]?\d{4})|([\w.+-]+@[\w-]+\.[\w.]+)|(\d{6}-\d{7})")


def env(name: str, default: str = "") -> str:
    # Actions 에서 정의되지 않은 vars 는 빈 문자열로 들어오므로 `or` 처리
    return os.getenv(name, "").strip() or default


def is_sensitive(text: str) -> bool:
    return any(w in text for w in BLOCK_WORDS) or bool(PII_RE.search(text))


def normalize(text: str) -> str:
    return re.sub(r"[^0-9a-z가-힣]", "", text.lower())


def longest_overlap(a: str, b: str) -> int:
    """공백·문장부호를 뺀 상태에서 가장 긴 '그대로 베낀' 구간 길이."""
    a, b = normalize(a), normalize(b)
    if not a or not b:
        return 0
    return difflib.SequenceMatcher(None, a, b, autojunk=False).find_longest_match(0, len(a), 0, len(b)).size


def similarity(a: str, b: str) -> float:
    ga = {normalize(a)[i:i + 2] for i in range(len(normalize(a)) - 1)}
    gb = {normalize(b)[i:i + 2] for i in range(len(normalize(b)) - 1)}
    return len(ga & gb) / len(ga | gb) if ga and gb else 0.0


class History:
    def __init__(self, path: str | Path = "history.json"):
        self.path = Path(path)
        self.items: list[dict] = []
        if self.path.exists():
            # 깨진 파일을 조용히 무시하면 중복 업로드가 나므로 예외를 그대로 올린다
            self.items = json.loads(self.path.read_text(encoding="utf-8"))["items"]

    @staticmethod
    def key(source_id: str) -> str:
        return hashlib.sha256(source_id.encode()).hexdigest()[:16]

    def has_source(self, source_id: str) -> bool:
        k = self.key(source_id)
        return any(i["source_key"] == k for i in self.items)

    def has_topic(self, topic: str, threshold: float = 0.45) -> bool:
        return any(similarity(topic, i.get("topic", "").split("|")[-1]) >= threshold for i in self.items)

    def has_keyword(self, keyword: str, days: int = 14) -> bool:
        k = normalize(keyword)
        since = datetime.now(KST) - timedelta(days=days)
        return len(k) >= 2 and any(
            k in normalize(i.get("topic", "")) and datetime.fromisoformat(i["at"]) >= since for i in self.items)

    def add(self, source_id: str, source_url: str, topic: str, status: str) -> dict:
        item = {
            "source_key": self.key(source_id), "source_url": source_url, "topic": topic,
            "status": status, "video_id": None, "at": datetime.now(KST).isoformat(timespec="seconds"),
        }
        self.items.append(item)
        self.save()
        return item

    def save(self) -> None:
        tmp = self.path.with_suffix(".tmp")
        tmp.write_text(json.dumps({"items": self.items}, ensure_ascii=False, indent=2), encoding="utf-8")
        tmp.replace(self.path)
