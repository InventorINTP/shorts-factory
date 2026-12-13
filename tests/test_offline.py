"""API 키·네트워크 없이 도는 검증: python -m pytest -q  또는  python tests/test_offline.py"""
import json
import subprocess
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import collector
import common
import scriptwriter
import video_maker

GOOD = {
    "usable": True, "title_line1": "AI 안경 컨닝", "title_line2": "시험장 비상",
    "narration": ["안경 하나로 시험 답을 본다면 어떨까?", "요즘 AI 안경을 쓴 부정행위가 도마에 올랐어.",
                  "겉으로는 평범한 안경이라 구분이 어렵대.", "그래서 시험장 반입 규정 얘기가 나오고 있어.",
                  "감독 방식도 바꿔야 한다는 목소리가 있고."],
    "question": "AI 안경, 시험장에서 전부 금지해야 할까?",
    "pixabay_keywords": ["smart glasses", "exam hall", "student writing", "classroom"], "topic": "AI 안경 부정행위",
}

TRENDS = b"""<rss xmlns:ht="https://trends.google.com/trending/rss" version="2.0"><channel><item>
<title>AI glasses</title><ht:approx_traffic>2,000+</ht:approx_traffic>
<ht:news_item><ht:news_item_title>t1</ht:news_item_title><ht:news_item_source>A</ht:news_item_source>
<ht:news_item_url>https://a.example</ht:news_item_url></ht:news_item></item></channel></rss>"""


def test_history_and_filters():
    with tempfile.TemporaryDirectory() as d:
        h = common.History(Path(d) / "h.json")
        h.add("trend:x", "u", "AI 안경 | AI 안경 부정행위", "uploaded")
        h2 = common.History(Path(d) / "h.json")
        assert h2.has_source("trend:x") and h2.has_keyword("AI안경") and not h2.has_keyword("붕어빵")
        assert h2.has_topic("AI 안경 부정행위 논란")
    assert common.is_sensitive("배우 열애설") and not common.is_sensitive("AI 안경 시험 부정행위 논란")
    [c] = collector.parse_trends(TRENDS)
    assert (c.keyword, c.traffic, c.outlets) == ("AI glasses", 2000, {"A"})


def test_script_validation():
    assert scriptwriter.validate(GOOD, "전혀 다른 원문") == []
    assert any("숫자" in e for e in scriptwriter.validate({**GOOD, "title_line2": "37명 적발"}, "원문"))
    assert any("그대로" in e for e in scriptwriter.validate(GOOD, GOOD["narration"][1]))
    assert scriptwriter.validate({**GOOD, "question": "금지하자."}, "x")


def test_pixabay_variant():
    v = lambda h: {"url": f"u{h}", "height": h, "size": 1}
    hit = {"videos": {"large": v(2160), "medium": v(1920), "small": v(720)}}
    assert video_maker.pick_variant(hit) == ("medium", "u1920")


def test_render():
    with tempfile.TemporaryDirectory() as d:
        work = Path(d)
        clips = []
        for i, color in enumerate(["testsrc2", "smptebars", "testsrc", "rgbtestsrc"]):
            p = work / f"c{i}.mp4"
            subprocess.run(["ffmpeg", "-v", "error", "-y", "-f", "lavfi", "-i", f"{color}=s=720x1280:d=4:r=25",
                            "-pix_fmt", "yuv420p", str(p)], check=True)
            clips.append(p)
        voice = work / "v.wav"
        subprocess.run(["ffmpeg", "-v", "error", "-y", "-f", "lavfi", "-i", "sine=f=300:d=20", str(voice)], check=True)
        caps = [(i * 2.0, i * 2.0 + 2, f"자막 테스트 {i + 1}번") for i in range(10)]
        out = work / "out.mp4"
        video_maker.render(GOOD, clips, voice, caps, 20.0, work, out)
        info = json.loads(subprocess.check_output(
            ["ffprobe", "-v", "error", "-show_entries", "stream=width,height,r_frame_rate:format=duration",
             "-of", "json", str(out)]))
        v = info["streams"][0]
        assert (v["width"], v["height"], v["r_frame_rate"]) == (1080, 1920, "30/1")
        assert 19.9 < float(info["format"]["duration"]) < 20.2
        if len(sys.argv) > 1:
            subprocess.run(["ffmpeg", "-v", "error", "-y", "-ss", "3", "-i", str(out), "-frames:v", "1", sys.argv[1]], check=True)


if __name__ == "__main__":
    test_history_and_filters()
    test_script_validation()
    test_pixabay_variant()
    test_render()
    print("OK")
