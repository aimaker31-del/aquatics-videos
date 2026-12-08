#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
12/26 マスターズ公認記録会「定員状況ポスター」を最新の申込人数で作る（GitHub Actions 用）。

1. 受付GASの公開エンドポイント ?counts=1（種目ごとの人数のみ・個人情報なし）を取得
2. teiin/template.html の ASOF（集計時点）/COUNT（人数）/DLEFT（締切まで日数）を書き換え、
   さらに3配色（green/navy/aqua）のテーマCSSを順に差し込んで Chrome で PNG 化
3. 各配色ごとに SNS用 jpg（1080x1350）と TikTok用 mp4（1080x1920・7秒）を teiin/out/ に保存
4. teiin/latest.json に集計時点・人数・締切残日数・3配色のファイル名を書く
   （threads-auto-post の campaign_scm3.py が便(slot 0/1/2)ごとに配色を選ぶ）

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
KEEP = 6                                 # out/ に残す世代数（配色ごと）
JST = datetime.timezone(datetime.timedelta(hours=9))
W = "月火水木金土日"

HERE = os.path.dirname(os.path.abspath(__file__))
OUT = os.path.join(HERE, "out")

# 便(slot)ごとの配色。index 0=7時(green) / 1=11時(navy) / 2=18時(aqua)
THEMES = [
    ("green", dict(p1="#0f5c31", p2="#1f8a4c", p3="#36ad6c", acc="#fff36b", accT="#0f5c31")),
    ("navy",  dict(p1="#0d2748", p2="#1b4d87", p3="#3b7fc4", acc="#ff8a1f", accT="#2a1600")),
    ("aqua",  dict(p1="#0a5466", p2="#138ea6", p3="#2bb6cf", acc="#c6ff46", accT="#0a3b2a")),
]


def theme_css(c):
    if c["p1"] == "#0f5c31":
        return ""  # green はテンプレ既定色のまま
    return (
        ".hd{{background:linear-gradient(125deg,{p1} 0%,{p2} 55%,{p3} 100%)!important}}"
        ".ft{{background:linear-gradient(120deg,{p1},{p2})!important}}"
        "table{{border-color:{p2}!important}}"
        "thead th{{background:{p2}!important}}"
        "thead th.f{{background:#c2416b!important}}thead th.m{{background:#1f5fa8!important}}"
        "td.tm{{background:{p2}!important;border-bottom-color:{p1}!important}}"
        "td.dist{{background:{p3}!important}}"
        ".now h2{{color:{p1}!important}}.now h2 b{{color:#b0471e!important}}"
        ".legend{{color:{p2}!important}}.rest{{color:{p1}!important}}"
        ".pre{{background:{acc}!important;color:{accT}!important}}"
        ".date span:not(.d){{background:{acc}!important;color:{accT}!important}}"
        ".ft .per{{background:{acc}!important;color:{accT}!important}}"
        ".qr img{{box-shadow:0 6px 0 {p1}!important}}"
        ".note{{border-color:{p3}!important}}"
    ).format(**c)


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
    dleft = (POST_END - now.date()).days
    print(f"集計 {now:%Y-%m-%d %H:%M} 合計{sum(counts.values())}件 締切まで{dleft}日 {counts}")

    asof = {"m": now.month, "d": now.day, "w": W[now.weekday()], "h": now.hour}
    base = open(os.path.join(HERE, "template.html"), encoding="utf-8").read()
    base = re.sub(r"const ASOF=\{.*?\};", "const ASOF={m:%d,d:%d,w:'%s',h:%d};" % (asof["m"], asof["d"], asof["w"], asof["h"]), base, count=1)
    base = re.sub(r"const COUNT=\{.*?\};", "const COUNT=%s;" % json.dumps(counts, separators=(",", ":")), base, count=1)
    base = re.sub(r"const CAPACITY=\d+, WAITLIST=\d+;", f"const CAPACITY={cap}, WAITLIST={wait};", base, count=1)
    base = re.sub(r"const DLEFT=\d+;", f"const DLEFT={max(dleft, 0)};", base, count=1)

    os.makedirs(OUT, exist_ok=True)
    chrome = chrome_bin()
    import imageio_ffmpeg
    ff = imageio_ffmpeg.get_ffmpeg_exe()
    stamp = now.strftime("%Y%m%d_%H%M")

    jpgs, mp4s = [], []
    for name, c in THEMES:
        html = base.replace('<style id="theme"></style>',
                            f'<style id="theme">{theme_css(c)}</style>', 1)
        render = os.path.join(HERE, f"_render_{name}.html")
        open(render, "w", encoding="utf-8").write(html)
        png = os.path.join(HERE, f"_render_{name}.png")
        subprocess.run([chrome, "--headless=new", "--no-sandbox", "--disable-gpu", "--hide-scrollbars",
                        "--window-size=794,1123", "--force-device-scale-factor=2", "--virtual-time-budget=3000",
                        f"--screenshot={png}", pathlib.Path(render).as_uri()], check=True, capture_output=True)
        src = Image.open(png).convert("RGB")
        if src.size[1] < 2000:
            sys.exit(f"[失敗] スクリーンショットの大きさが想定外: {src.size}")

        jpg = os.path.join(OUT, f"teiin_{stamp}_{name}.jpg")
        mp4 = os.path.join(OUT, f"teiin_{stamp}_{name}.mp4")
        fill(src, 1080, 1350, jpg)
        vpng = os.path.join(HERE, f"_render_v_{name}.png")
        fill(src, 1080, 1920, vpng)
        subprocess.run([ff, "-y", "-loglevel", "error", "-loop", "1", "-i", vpng,
                        "-f", "lavfi", "-i", "anullsrc=r=44100:cl=stereo", "-t", "7", "-r", "30",
                        "-c:v", "libx264", "-pix_fmt", "yuv420p", "-c:a", "aac", "-shortest",
                        "-movflags", "+faststart", mp4], check=True)
        for f in (render, png, vpng):
            os.remove(f)
        jpgs.append(f"teiin/out/teiin_{stamp}_{name}.jpg")
        mp4s.append(f"teiin/out/teiin_{stamp}_{name}.mp4")
        print(f"作成[{name}]: {jpgs[-1]}")

    # 古い世代を削除（配色ごとに KEEP 世代残す＝合計 KEEP*3）
    for ext in ("jpg", "mp4"):
        for old in sorted(glob.glob(os.path.join(OUT, f"teiin_*.{ext}")))[:-KEEP * len(THEMES)]:
            os.remove(old)

    latest = {
        "stamp": stamp, "generated_at": now.isoformat(timespec="seconds"), "asof": asof,
        "counts": {str(k): v for k, v in sorted(counts.items())}, "capacity": cap, "waitlist": wait,
        "total": sum(counts.values()), "dleft": max(dleft, 0),
        "jpgs": jpgs, "mp4s": mp4s,            # [green, navy, aqua] = slot 0/1/2
        "jpg": jpgs[0], "mp4": mp4s[0],        # 後方互換（従来フィールド＝green）
    }
    json.dump(latest, open(os.path.join(HERE, "latest.json"), "w", encoding="utf-8"), ensure_ascii=False, indent=1)
    print(f"latest.json 更新（締切まで{dleft}日・3配色）")


if __name__ == "__main__":
    main()
