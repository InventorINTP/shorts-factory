"""YouTube Data API v3 videos.insert 업로드."""
from __future__ import annotations

import time
from pathlib import Path

from google.oauth2.credentials import Credentials
from googleapiclient.discovery import build
from googleapiclient.errors import HttpError
from googleapiclient.http import MediaFileUpload

from common import env, log


def build_metadata(script: dict, credits: list[str], news: list[tuple[str, str, str]]) -> dict:
    title = f"{script['title_line1']} {script['title_line2']}"
    description = "\n".join([
        script["question"], "",
        "공개된 기사 제목을 바탕으로 AI 가 요약했습니다. 정확한 내용은 원문을 확인하세요.", "AI 음성 사용.", "",
        "참고 기사:", *[f"{source} {url}" for _, source, url in news[:4]], "",
        "영상 출처 (Pixabay):", *credits, "", "#Shorts #이슈픽",
    ]).replace("<", "").replace(">", "")
    return {
        "snippet": {"title": f"{title.replace('<', '').replace('>', '')} #Shorts"[:100], "description": description.encode()[:4900].decode(errors="ignore"),
                    "tags": ["Shorts", "이슈픽", "이슈"], "categoryId": "24",
                    "defaultLanguage": "ko", "defaultAudioLanguage": "ko"},
        "status": {"privacyStatus": env("UPLOAD_PRIVACY", "private"), "selfDeclaredMadeForKids": False,
                   "containsSyntheticMedia": env("CONTAINS_SYNTHETIC_MEDIA", "true").lower() == "true"},
    }


def upload(video: Path, script: dict, credits: list[str], news: list) -> str:
    creds = Credentials(
        token=None, refresh_token=env("YT_REFRESH_TOKEN"), client_id=env("YT_CLIENT_ID"),
        client_secret=env("YT_CLIENT_SECRET"), token_uri="https://oauth2.googleapis.com/token",
        scopes=["https://www.googleapis.com/auth/youtube.upload"])
    youtube = build("youtube", "v3", credentials=creds, cache_discovery=False)
    request = youtube.videos().insert(
        part="snippet,status", body=build_metadata(script, credits, news),
        media_body=MediaFileUpload(str(video), mimetype="video/mp4", chunksize=8 * 1024 * 1024, resumable=True))
    response, failures = None, 0
    while response is None:
        try:
            _, response = request.next_chunk()
        except HttpError as e:
            if e.resp.status not in (500, 502, 503, 504) or failures >= 5:
                raise
            failures += 1
            time.sleep(2 ** failures)
    log.info("업로드 완료: https://youtube.com/shorts/%s", response["id"])
    return response["id"]
