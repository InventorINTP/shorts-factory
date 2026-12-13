# shorts-factory (이슈픽)

## 키
| 이름 | 발급처 |
|---|---|
| GEMINI_API_KEY | https://aistudio.google.com/apikey |
| PIXABAY_API_KEY | https://pixabay.com/api/docs/ (로그인 후 표시) |
| YT_CLIENT_ID / SECRET | Google Cloud Console → YouTube Data API v3 → OAuth 클라이언트(데스크톱 앱) |
| YT_REFRESH_TOKEN | `python get_token.py client_secret.json` |
| YOUTUBE_API_KEY (선택) | 같은 프로젝트의 API 키 |

OAuth 동의 화면이 '테스트' 상태면 refresh token 이 7일 뒤 만료됩니다.

## 실행
    pip install -r requirements.txt     # ffmpeg, 한글 폰트 필요
    cp .env.example .env
    python tests/test_offline.py        # 키 없이 로직·합성 확인
    python main.py --dry-run            # output/ 에 MP4 + JSON(기사 출처·대본)

## GitHub Actions
- Secrets: GEMINI_API_KEY, PIXABAY_API_KEY, YT_CLIENT_ID, YT_CLIENT_SECRET, YT_REFRESH_TOKEN, YOUTUBE_API_KEY(선택)
- Variables(선택): UPLOAD_PRIVACY, ENABLE_GOOGLE_NEWS, GEMINI_MODEL, TTS_VOICE
- history.json 커밋이 막히면 Workflow permissions 를 Read and write 로 설정.
- 수동 실행의 dry_run 으로 먼저 확인. UPLOAD_PRIVACY 기본값은 private.

## 한계
- 기사 '제목'만 읽습니다. 제목이 틀리거나 낚시성이면 영상도 틀립니다.
- 키워드 필터와 AI 판정은 빠뜨릴 수 있습니다. 공개 전 JSON 의 기사 링크와 대조하세요.
- Pixabay 영상은 대개 가로형이라 가운데를 세로로 잘라 씁니다.
- edge-tts 는 비공식 라이브러리입니다.
- 템플릿식 대량생산 콘텐츠는 수익 창출이 거절될 수 있습니다.
  https://support.google.com/youtube/answer/1311392
