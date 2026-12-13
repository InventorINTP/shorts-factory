"""실시간 이슈 수집.

1) Google Trends 급상승 RSS (한국): 키워드 + 관련 기사 제목·매체명
2) (선택) YouTube 검색: 키워드별 최근 48시간 영상의 댓글 수 → '댓글 반응' 지표
3) (선택, 기본 꺼짐) Google News RSS: 약관상 개인·비상업 용도. 수익 채널에는 켜지 말 것

YouTube mostPopular 차트는 2025-07-21 부터 음악·영화·게임 위주라 이슈 수집에 쓰지 않는다.
"""
from __future__ import annotations

import math
import xml.etree.ElementTree as ET
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from email.utils import parsedate_to_datetime

import requests

from common import History, env, is_sensitive, log, similarity

TRENDS_URL = "https://trends.google.com/trending/rss?geo=KR"
NEWS_URL = "https://news.google.com/rss/search"
YT_API = "https://www.googleapis.com/youtube/v3"
HT = {"ht": "https://trends.google.com/trending/rss"}
UA = {"User-Agent": "shorts-factory/2.0 (RSS reader)"}


@dataclass
class Candidate:
    keyword: str
    traffic: int
    news: list[tuple[str, str, str]] = field(default_factory=list)  # (제목, 매체, URL)
    comments: int = 0

    @property
    def source_id(self) -> str:
        day = datetime.now(timezone(timedelta(hours=9))).date()
        return f"trend:{self.keyword}:{day}"

    @property
    def url(self) -> str:
        return self.news[0][2] if self.news else TRENDS_URL

    @property
    def outlets(self) -> set[str]:
        return {s for _, s, _ in self.news if s}

    @property
    def score(self) -> float:
        return math.log10(self.traffic + 10) + math.log10(self.comments + 10)

    def material(self) -> str:
        return f"급상승 검색어: {self.keyword}\n기사 제목:\n" + "\n".join(f"- {t} ({s})" for t, s, _ in self.news[:8])


def parse_trends(xml: bytes) -> list[Candidate]:
    out = []
    limit = datetime.now(timezone.utc) - timedelta(hours=int(env("MAX_AGE_HOURS", "24")))
    for item in ET.fromstring(xml).iter("item"):
        keyword = (item.findtext("title") or "").strip()
        when = item.findtext("pubDate")
        if not keyword or (when and parsedate_to_datetime(when) < limit):
            continue
        digits = "".join(ch for ch in item.findtext("ht:approx_traffic", "", HT) if ch.isdigit())
        news = [(n.findtext("ht:news_item_title", "", HT).strip(), n.findtext("ht:news_item_source", "", HT).strip(),
                 n.findtext("ht:news_item_url", "", HT).strip()) for n in item.findall("ht:news_item", HT)]
        out.append(Candidate(keyword, int(digits or 0), [n for n in news if n[0]]))
    return out


def add_google_news(c: Candidate) -> None:
    try:
        r = requests.get(NEWS_URL, params={"q": f"{c.keyword} when:1d", "hl": "ko", "gl": "KR", "ceid": "KR:ko"},
                         headers=UA, timeout=20)
        r.raise_for_status()
        for item in list(ET.fromstring(r.content).iter("item"))[:6]:
            source = (item.findtext("source") or "").strip()
            title = (item.findtext("title") or "").strip().removesuffix(f" - {source}")
            if title and all(similarity(title, t) < 0.8 for t, _, _ in c.news):
                c.news.append((title, source, item.findtext("link") or ""))
    except (requests.RequestException, ET.ParseError) as e:
        log.warning("Google News 실패(%s): %s", c.keyword, type(e).__name__)


def add_comment_signal(c: Candidate) -> None:
    headers = {"X-Goog-Api-Key": env("YOUTUBE_API_KEY")}
    after = (datetime.now(timezone.utc) - timedelta(hours=48)).strftime("%Y-%m-%dT%H:%M:%SZ")
    try:
        r = requests.get(f"{YT_API}/search", headers=headers, timeout=30, params={
            "part": "id", "q": c.keyword, "type": "video", "order": "viewCount", "publishedAfter": after,
            "regionCode": "KR", "relevanceLanguage": "ko", "maxResults": 10})
        r.raise_for_status()
        ids = [i["id"]["videoId"] for i in r.json().get("items", [])]
        if not ids:
            return
        r = requests.get(f"{YT_API}/videos", headers=headers, timeout=30,
                         params={"part": "statistics", "id": ",".join(ids)})
        r.raise_for_status()
        c.comments = sum(int(v["statistics"].get("commentCount", 0)) for v in r.json().get("items", []))
    except requests.RequestException as e:  # 지표는 없어도 진행
        log.warning("YouTube 지표 실패(%s): %s", c.keyword, type(e).__name__)


def collect(history: History) -> list[Candidate]:
    r = requests.get(TRENDS_URL, headers=UA, timeout=20)
    r.raise_for_status()
    use_news = env("ENABLE_GOOGLE_NEWS").lower() == "true"
    min_sources = int(env("MIN_SOURCES", "2"))
    out: list[Candidate] = []
    for c in parse_trends(r.content):
        if history.has_source(c.source_id) or history.has_keyword(c.keyword):
            continue
        if use_news:
            add_google_news(c)
        # 기사 하나라도 민감하면 이슈 전체를 버린다
        if is_sensitive(c.material()) or len(c.outlets) < min_sources:
            continue
        out.append(c)
    out.sort(key=lambda c: c.score, reverse=True)
    out = out[:10]
    if env("YOUTUBE_API_KEY"):
        for c in out:
            add_comment_signal(c)
        out.sort(key=lambda c: c.score, reverse=True)
    log.info("후보 %d개: %s", len(out), ", ".join(c.keyword for c in out))
    return out
