#!/usr/bin/env python3
"""shorts-factory(이슈픽): 수집 → 선정 → 각색 → 영상 제작 → 업로드."""
from __future__ import annotations

import argparse
import json
import logging
import shutil
import sys
import tempfile
from datetime import datetime
from pathlib import Path

from dotenv import load_dotenv

from collector import collect
from common import KST, History, env, log
from scriptwriter import Unusable, rank, write_script
from video_maker import DurationError, make_video

MAX_CANDIDATES = 4


def check_env(dry_run: bool) -> None:
    required = ["GEMINI_API_KEY", "PIXABAY_API_KEY"]
    if not dry_run:
        required += ["YT_CLIENT_ID", "YT_CLIENT_SECRET", "YT_REFRESH_TOKEN"]
    missing = [k for k in required if not env(k)]
    if missing:
        sys.exit("환경변수 누락: " + ", ".join(missing))
    if not (shutil.which("ffmpeg") and shutil.which("ffprobe")):
        sys.exit("ffmpeg/ffprobe 가 PATH 에 없습니다.")


def produce(candidate, history: History, out: Path):
    """성공 시 (script, credits). 소재가 부적합하면 Unusable."""
    feedback = ""
    for _ in range(2):
        script = write_script(candidate, feedback)
        if history.has_topic(script["topic"]):
            raise Unusable("이미 다룬 주제와 유사")
        with tempfile.TemporaryDirectory() as tmp:
            try:
                return script, make_video(script, Path(tmp), out)
            except DurationError as e:
                hint = "늘려라" if e.seconds < 18 else "줄여라"
                feedback = f"음성이 {e.seconds:.1f}초였다. narration 분량을 {hint}(목표 21초)"
                log.info(feedback)
    raise Unusable("길이 조정 실패")


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--dry-run", action="store_true", help="업로드·기록 없이 MP4만 생성")
    ap.add_argument("--output", default="output")
    ap.add_argument("--history", default="history.json")
    args = ap.parse_args()

    load_dotenv()
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    check_env(args.dry_run)
    history = History(args.history)

    for candidate in rank(collect(history))[:MAX_CANDIDATES]:
        out = Path(args.output) / f"short_{datetime.now(KST):%Y%m%d_%H%M%S}.mp4"
        try:
            script, credits = produce(candidate, history, out)
        except Unusable as e:
            log.info("소재 제외 %s: %s", candidate.keyword, e)
            continue
        out.with_suffix(".json").write_text(
            json.dumps({"keyword": candidate.keyword, "news": candidate.news, "script": script, "credits": credits},
                       ensure_ascii=False, indent=2), encoding="utf-8")
        log.info("영상 생성: %s", out)
        if args.dry_run:
            return 0

        from uploader import upload
        # 업로드 도중 죽어도 같은 소재를 다시 올리지 않도록 먼저 기록
        item = history.add(candidate.source_id, candidate.url, f"{candidate.keyword} | {script['topic']}", "pending")
        item["video_id"] = upload(out, script, credits, candidate.news)
        item["status"] = "uploaded"
        history.save()
        return 0

    log.warning("이번 실행에서는 쓸 만한 소재가 없어 업로드하지 않음")
    return 0


if __name__ == "__main__":
    sys.exit(main())
