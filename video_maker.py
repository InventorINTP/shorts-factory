"""edge-tts 음성 + Pixabay 클립(가운데 세로 크롭) + ffmpeg 합성 (1080x1920, 30fps)."""
from __future__ import annotations

import asyncio
import hashlib
import json
import math
import random
import subprocess
import time
from pathlib import Path

import requests
from PIL import Image, ImageDraw, ImageFont

from common import env, log

W, H, FPS = 1080, 1920, 30
MIN_SEC, MAX_SEC = 18.0, 25.0
FALLBACK_KEYWORDS = ["city night street", "person using smartphone", "people in cafe", "person walking"]
FONT_CANDIDATES = [
    "/usr/share/fonts/opentype/noto/NotoSansCJK-Black.ttc",
    "/usr/share/fonts/opentype/noto/NotoSansCJK-Bold.ttc",
    "C:/Windows/Fonts/malgunbd.ttf",
    "/System/Library/Fonts/AppleSDGothicNeo.ttc",
]


class DurationError(Exception):
    def __init__(self, seconds: float):
        super().__init__(f"음성 길이 {seconds:.1f}초 (허용 {MIN_SEC}~{MAX_SEC}초)")
        self.seconds = seconds


def run(cmd: list[str]) -> str:
    p = subprocess.run(cmd, capture_output=True, text=True)
    if p.returncode:
        raise RuntimeError(f"{cmd[0]} 실패: {p.stderr[-1500:]}")
    return p.stdout


def probe(path: Path) -> float:
    return float(run(["ffprobe", "-v", "error", "-show_entries", "format=duration",
                      "-of", "default=nw=1:nk=1", str(path)]).strip())


# ---------- 음성 ----------
async def _tts(text: str, out: Path) -> list[tuple[float, float, str]]:
    import edge_tts
    com = edge_tts.Communicate(text, env("TTS_VOICE", "ko-KR-InJoonNeural"),
                               rate=env("TTS_RATE", "+25%"), boundary="WordBoundary")
    words = []
    with out.open("wb") as f:
        async for chunk in com.stream():
            if chunk["type"] == "audio":
                f.write(chunk["data"])
            elif chunk["type"] == "WordBoundary":  # 단위: 100ns
                words.append((chunk["offset"] / 1e7, (chunk["offset"] + chunk["duration"]) / 1e7, chunk["text"]))
    return words


def group_words(words: list[tuple[float, float, str]], limit: int = 12) -> list[tuple[float, float, str]]:
    groups: list[tuple[float, float, str]] = []
    for start, end, w in words:
        if groups and len(groups[-1][2]) + len(w) + 1 <= limit:
            s, _, t = groups[-1]
            groups[-1] = (s, end, f"{t} {w}")
        else:
            groups.append((start, end, w))
    return groups


def synthesize(sentences: list[str], work: Path) -> tuple[Path, list[tuple[float, float, str]], float]:
    captions, wavs, t = [], [], 0.0
    for i, sentence in enumerate(sentences):
        mp3, wav = work / f"s{i}.mp3", work / f"s{i}.wav"
        words = asyncio.run(_tts(sentence, mp3))
        run(["ffmpeg", "-y", "-i", str(mp3), "-ar", "48000", "-ac", "1", str(wav)])
        dur = probe(wav)
        if not words:  # 경계 정보가 없으면 글자 수 비례로 근사
            tokens, total, cur = sentence.split(), sum(map(len, sentence.split())), 0.0
            for tok in tokens:
                step = dur * len(tok) / total
                words.append((cur, cur + step, tok))
                cur += step
        groups = group_words(words)
        for j, (s, _, text) in enumerate(groups):
            end = groups[j + 1][0] if j + 1 < len(groups) else dur
            captions.append((t + (0 if j == 0 else s), t + end, text))
        wavs.append(wav)
        t += dur

    listing = work / "audio.txt"
    listing.write_text("".join(f"file '{w.name}'\n" for w in wavs), encoding="utf-8")
    voice = work / "voice.wav"
    run(["ffmpeg", "-y", "-f", "concat", "-safe", "0", "-i", str(listing), "-c", "copy", str(voice)])
    return fit_duration(voice, captions, work)


def fit_duration(voice: Path, captions: list, work: Path):
    """18~25초를 살짝 벗어난 경우만 속도 보정(±15% 이내), 크게 벗어나면 대본 재작성."""
    dur = probe(voice)
    tempo = dur / (MIN_SEC + 0.3) if dur < MIN_SEC else dur / (MAX_SEC - 0.3) if dur > MAX_SEC else 1.0
    if not 0.87 <= tempo <= 1.15:
        raise DurationError(dur)
    if tempo != 1.0:
        out = work / "voice_fit.wav"
        run(["ffmpeg", "-y", "-i", str(voice), "-filter:a", f"atempo={tempo:.4f}", str(out)])
        captions = [(s / tempo, e / tempo, x) for s, e, x in captions]
        voice, dur = out, probe(out)
    return voice, captions, dur


# ---------- 영상 소스 (Pixabay) ----------
def cache_dir() -> Path:
    d = Path(env("CACHE_DIR", ".cache/pixabay"))
    d.mkdir(parents=True, exist_ok=True)
    return d


def prune_cache(days: int = 7) -> None:
    for f in cache_dir().iterdir():
        if f.is_file() and time.time() - f.stat().st_mtime > days * 86400:
            f.unlink()


def search_pixabay(query: str) -> list[dict]:
    """API 문서 요구사항: 응답을 24시간 캐시."""
    path = cache_dir() / f"q_{hashlib.sha256(query.lower().encode()).hexdigest()[:16]}.json"
    if path.exists():
        data = json.loads(path.read_text(encoding="utf-8"))
        if time.time() - data["at"] < 86400:
            return data["hits"]
    # 키가 URL 에 들어가므로 예외 메시지에 URL 이 섞이지 않게 처리
    try:
        r = requests.get("https://pixabay.com/api/videos/", timeout=30, params={
            "key": env("PIXABAY_API_KEY"), "q": query[:100], "video_type": "film",
            "safesearch": "true", "per_page": 20})
    except requests.RequestException as e:
        raise RuntimeError(f"Pixabay 연결 실패: {type(e).__name__}") from None
    if r.status_code != 200:
        raise RuntimeError(f"Pixabay HTTP {r.status_code}")
    hits = r.json().get("hits", [])
    path.write_text(json.dumps({"at": time.time(), "hits": hits}), encoding="utf-8")
    return hits


def pick_variant(hit: dict) -> tuple[str, str] | None:
    """(variant 이름, url). 세로 크롭 화질을 위해 높이 1920 이상 중 가장 작은 것, 없으면 가장 큰 것."""
    ok = [(v["height"], name, v["url"]) for name, v in hit.get("videos", {}).items()
          if v.get("url") and v.get("height", 0) >= 720 and v.get("size", 0) <= 80_000_000]
    if not ok:
        return None
    tall = [x for x in ok if x[0] >= H]
    _, name, url = min(tall) if tall else max(ok)
    return name, url


def fetch_clip(url: str, path: Path) -> None:
    if path.exists():
        return
    tmp = path.with_suffix(".tmp")
    try:
        with requests.get(url, stream=True, timeout=120) as r:
            if r.status_code != 200:
                raise RuntimeError(f"클립 다운로드 HTTP {r.status_code}")
            with tmp.open("wb") as f:
                for block in r.iter_content(1 << 20):
                    f.write(block)
    except requests.RequestException as e:
        raise RuntimeError(f"클립 다운로드 실패: {type(e).__name__}") from None
    tmp.replace(path)


def download_clips(keywords: list[str]) -> tuple[list[Path], list[str]]:
    """키워드당 1개. 결과가 없는 키워드만 대체 검색어로 채운다."""
    prune_cache()
    clips, credits, used = [], [], set()
    for kw in [*keywords, *FALLBACK_KEYWORDS]:
        if len(clips) >= 4:
            break
        hits = [h for h in search_pixabay(kw) if h["id"] not in used and pick_variant(h)]
        if not hits:
            log.info("Pixabay 결과 없음: %s", kw)
            continue
        hit = random.choice(hits[:5])
        name, url = pick_variant(hit)
        path = cache_dir() / f"v_{hit['id']}_{name}.mp4"
        fetch_clip(url, path)
        used.add(hit["id"])
        clips.append(path)
        credits.append(f"{hit.get('user', 'Pixabay')} - {hit.get('pageURL', 'https://pixabay.com')}")
    if len(clips) < 4:
        raise RuntimeError(f"클립 부족: {len(clips)}개")
    return clips, credits


# ---------- 텍스트 레이어 ----------
def font(size: int) -> ImageFont.FreeTypeFont:
    for p in [env("FONT_PATH"), *FONT_CANDIDATES]:
        if p and Path(p).exists():
            # NotoSansCJK ttc 의 index 1 이 한국어 글꼴
            return ImageFont.truetype(p, size, index=1 if "NotoSansCJK" in p else 0)
    raise RuntimeError("한글 폰트를 찾을 수 없음. FONT_PATH 를 지정하세요.")


def draw_text(draw: ImageDraw.ImageDraw, text: str, y: int, size: int, fill, stroke_fill, stroke: int):
    f = font(size)
    while size > 40 and draw.textlength(text, font=f) + 2 * stroke > W - 90:
        size -= 4
        f = font(size)
    draw.text((W / 2, y), text, font=f, fill=fill, anchor="mm", stroke_width=stroke, stroke_fill=stroke_fill)


def text_png(path: Path, lines: list[tuple]) -> Path:
    img = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    d = ImageDraw.Draw(img)
    for args in lines:
        draw_text(d, *args)
    img.save(path)
    return path


# ---------- 합성 ----------
def render(script: dict, clips: list[Path], voice: Path, captions: list, duration: float,
           work: Path, out: Path) -> Path:
    total = math.ceil(duration * FPS)
    n = max(1, math.ceil(duration / 2.6))  # 컷당 약 2~2.6초
    bounds = [round(total * i / n) for i in range(n + 1)]
    lengths = [probe(c) for c in clips]
    segments = []
    for i in range(n):
        k, frames = i % len(clips), bounds[i + 1] - bounds[i]
        offset = min((i // len(clips)) * 3.0, max(0.0, lengths[k] - frames / FPS))
        seg = work / f"seg{i}.mp4"
        run(["ffmpeg", "-y", "-stream_loop", "-1", "-ss", f"{offset:.2f}", "-i", str(clips[k]), "-an",
             "-vf", f"scale={W}:{H}:force_original_aspect_ratio=increase,crop={W}:{H},fps={FPS},setsar=1",
             "-frames:v", str(frames), "-c:v", "libx264", "-preset", "veryfast", "-crf", "20",
             "-pix_fmt", "yuv420p", str(seg)])
        segments.append(seg)
    listing = work / "video.txt"
    listing.write_text("".join(f"file '{s.name}'\n" for s in segments), encoding="utf-8")
    base = work / "base.mp4"
    run(["ffmpeg", "-y", "-f", "concat", "-safe", "0", "-i", str(listing), "-c", "copy", str(base)])

    title = text_png(work / "title.png", [
        (script["title_line1"], 270, 150, (255, 221, 0), (0, 0, 0), 10),
        (script["title_line2"], 440, 140, (255, 45, 45), (255, 255, 255), 9),
    ])
    inputs = ["-i", str(base), "-i", str(voice), "-i", str(title)]
    chain = ["[0:v]drawbox=x=0:y=0:w=iw:h=ih:color=black@0.35:t=fill[bg]", "[bg][2:v]overlay=0:0[v0]"]
    for i, (s, e, text) in enumerate(captions):
        png = text_png(work / f"cap{i}.png", [(text, 1080, 96, (255, 255, 255), (0, 0, 0), 9)])
        inputs += ["-i", str(png)]
        chain.append(f"[v{i}][{i + 3}:v]overlay=0:0:enable='gte(t,{s:.3f})*lt(t,{e:.3f})'[v{i + 1}]")
    out.parent.mkdir(parents=True, exist_ok=True)
    run(["ffmpeg", "-y", *inputs, "-filter_complex", ";".join(chain),
         "-map", f"[v{len(captions)}]", "-map", "1:a", "-t", f"{total / FPS:.3f}", "-r", str(FPS),
         "-c:v", "libx264", "-preset", "veryfast", "-crf", "21", "-pix_fmt", "yuv420p",
         "-c:a", "aac", "-b:a", "160k", "-movflags", "+faststart", str(out)])
    return out


def make_video(script: dict, work: Path, out: Path) -> list[str]:
    voice, captions, duration = synthesize([*script["narration"], script["question"]], work)
    clips, credits = download_clips(script["pixabay_keywords"])
    render(script, clips, voice, captions, duration, work, out)
    return credits
