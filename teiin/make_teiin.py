#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
12/26 マスターズ公認記録会「定員状況ポスター」を最新の申込人数で作る（GitHub Actions 用）。

1. 受付GASの公開エンドポイント ?counts=1（種目ごとの人数のみ・個人情報なし）を取得
2. teiin/template.html の ASOF（集計時点）と COUNT（人数）を書き換えて Chrome で PNG 化
3. SNS用 jpg（1080x1350・ぼかし背景）と TikTok用 mp4（1080x1920・7秒・無音音声付き）を teiin/out/ に保存
4. teiin/latest.json に集計時点・人数・ファイル名を書く（threads-auto-post の campaign_scm3.py が読む）

ローカル確認: CHROME=<chromeのパス> python teiin/make_teiin.py
"""
import datetime
import glob
import json
import os
import pathlib
import re
import shutil
import subprocess
import sys
import urllib.request

from PIL import Image, ImageFilter

GAS_COUNTS = ("https://script.google.com/macros/s/AKfycbxRARCoK3mKEAL9R3gEzBjNvcdaDTPXooayJJZiGEfzvBc-Dip4XaOX0HDdv7O2uR557A"
              "/exec?counts=1")
POST_END = datetime.date(2026, 12, 10)   # 申込締切日（翌日以降は作らない）
KEEP = 6                                 # out/ に残す世代数
JST = datetime.timezone(datetime.timedelta(hours=9))
W = "月火水木金土日"

HERE = os.path.dirname(os.path.abspath(__file__))
OUT = os.path.join(HERE, "out")


def chrome_bin():
    for c in (os.environ.get("CHROME"), "google-chrome", "google-chrome-stable", "chromium", "chromium-browser"):
        if c and (os.path.exists(c) or shutil.which(c)):
            return c
    sys.exit("[失敗] Chrome が見つかりません")


def fill(src, w, h, out):
    bg = src.resize((w, h)).filter(ImageFilter.GaussianBlur(40))
    k = min(w / src.width, h / src.height)
    fg = src.resize((int(src.width * k), int(src.height * k)), Image.LANCZOS)
    bg.paste(fg, ((w - fg.width) // 2, (h - fg.height) // 2))
    bg.save(out, quality=92)


def main():
    now = datetime.datetime.now(JST)
    if now.date() > POST_END and os.environ.get("FORCE") != "1":
        print("申込期間終了後のため作成しません")
        return

    with urllib.request.urlopen(GAS_COUNTS, timeout=60) as r:
        d = json.load(r)
    if not d.get("ok"):
        sys.exit(f"[失敗] GAS: {d}")
    counts = {int(k): int(v) for k, v in d["counts"].items()}
    cap, wait = int(d.get("capacity", 5)), int(d.get("waitlist", 5))
    print(f"集計 {now:%Y-%m-%d %H:%M} 合計{sum(counts.values())}件 {counts}")

    asof = {"m": now.month, "d": now.day, "w": W[now.weekday()], "h": now.hour}
    html = open(os.path.join(HERE, "template.html"), encoding="utf-8").read()
    html = re.sub(r"const ASOF=\{.*?\};", "const ASOF={m:%d,d:%d,w:'%s',h:%d};" % (asof["m"], asof["d"], asof["w"], asof["h"]), html, count=1)
    html = re.sub(r"const COUNT=\{.*?\};", "const COUNT=%s;" % json.dumps(counts, separators=(",", ":")), html, count=1)
    html = re.sub(r"const CAPACITY=\d+, WAITLIST=\d+;", f"const CAPACITY={cap}, WAITLIST={wait};", html, count=1)
    render = os.path.join(HERE, "_render.html")
    open(render, "w", encoding="utf-8").write(html)

    os.makedirs(OUT, exist_ok=True)
    png = os.path.join(HERE, "_render.png")
    subprocess.run([chrome_bin(), "--headless=new", "--no-sandbox", "--disable-gpu", "--hide-scrollbars",
                    "--window-size=794,1123", "--force-device-scale-factor=2", "--virtual-time-budget=3000",
                    f"--screenshot={png}", pathlib.Path(render).as_uri()], check=True, capture_output=True)
    src = Image.open(png).convert("RGB")
    if src.size[1] < 2000:
        sys.exit(f"[失敗] スクリーンショットの大きさが想定外: {src.size}")

    stamp = now.strftime("%Y%m%d_%H%M")
    jpg = os.path.join(OUT, f"teiin_{stamp}.jpg")
    mp4 = os.path.join(OUT, f"teiin_{stamp}.mp4")
    fill(src, 1080, 1350, jpg)
    vpng = os.path.join(HERE, "_render_v.png")
    fill(src, 1080, 1920, vpng)

    import imageio_ffmpeg
    ff = imageio_ffmpeg.get_ffmpeg_exe()
    subprocess.run([ff, "-y", "-loglevel", "error", "-loop", "1", "-i", vpng,
                    "-f", "lavfi", "-i", "anullsrc=r=44100:cl=stereo", "-t", "7", "-r", "30",
                    "-c:v", "libx264", "-pix_fmt", "yuv420p", "-c:a", "aac", "-shortest",
                    "-movflags", "+faststart", mp4], check=True)
    for f in (render, png, vpng):
        os.remove(f)

    # 古い世代を削除
    for ext in ("jpg", "mp4"):
        for old in sorted(glob.glob(os.path.join(OUT, f"teiin_*.{ext}")))[:-KEEP]:
            os.remove(old)

    latest = {
        "stamp": stamp, "generated_at": now.isoformat(timespec="seconds"), "asof": asof,
        "counts": {str(k): v for k, v in sorted(counts.items())}, "capacity": cap, "waitlist": wait,
        "total": sum(counts.values()),
        "jpg": f"teiin/out/teiin_{stamp}.jpg", "mp4": f"teiin/out/teiin_{stamp}.mp4",
    }
    json.dump(latest, open(os.path.join(HERE, "latest.json"), "w", encoding="utf-8"), ensure_ascii=False, indent=1)
    print(f"作成: {latest['jpg']} / {latest['mp4']}")


if __name__ == "__main__":
    main()
