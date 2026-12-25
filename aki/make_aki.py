# -*- coding: utf-8 -*-
"""
12/26記録会「追加エントリー 空き状況」ポスター（4:5）＋縦動画（9:16）を最新申込で作成する。
- 追加エントリー受付GASの公開エンドポイント ?counts=1（種目ごとの件数のみ・個人情報なし）から取得
- 全SLOTSを常に表示（満員はグレー）。空き枠＝SLOTS−申込（400m個人メドレーは男女合算）
- aki/out/aki_<stamp>.jpg / .mp4 を作り、aki/latest.json に集計時点・件数・空き枠・ファイル名を書く
ローカル確認: CHROME=<chromeのパス> python aki/make_aki.py
"""
import os, re, sys, json, glob, shutil, pathlib, datetime, subprocess, urllib.request
from PIL import Image, ImageFilter

HERE = os.path.dirname(os.path.abspath(__file__))
OUT = os.path.join(HERE, "out")
JST = datetime.timezone(datetime.timedelta(hours=9))

# 追加エントリー用GAS（…/exec）。?counts=1 で {ok, counts:{progNo:件数}, slots:{...}} を返す
GAS_COUNTS = ("https://script.google.com/macros/s/"
              "AKfycbx8Fr3Vz87AFUjIla5t4YDXDhoJFD5xxt7Z-9dzLAmGIKrcyUkZrtJweiAtSoPxhae05w/exec?counts=1")

# 掲載期間（この範囲外は作らない。FORCE=1 で無視）
START = datetime.date(2026, 12, 16)
WEB_END = datetime.date(2026, 12, 23)   # ウェブ受付の最終日。これ以降は「当日受付のみ」モード
EVENT = datetime.date(2026, 12, 26)     # 大会当日
END = datetime.date(2026, 12, 26)       # 大会当日まで生成
KEEP = 8  # 残す世代数

# プログラムNo → [種目名, 女子progNo基準, 距離]
EVENTS = [['200m 個人メドレー', 1, 200], ['50m 自由形', 3, 50], ['50m 背泳ぎ', 5, 50], ['50m 平泳ぎ', 7, 50], ['50m バタフライ', 9, 50],
          ['400m 個人メドレー', 11, 400], ['400m 自由形', 13, 400], ['200m 自由形', 15, 200], ['200m 背泳ぎ', 17, 200], ['200m 平泳ぎ', 19, 200],
          ['200m バタフライ', 21, 200], ['100m 個人メドレー', 23, 100], ['100m 自由形', 25, 100], ['100m 背泳ぎ', 27, 100], ['100m 平泳ぎ', 29, 100], ['100m バタフライ', 31, 100]]
GROUP = {11: [11, 12], 12: [11, 12]}  # 400m個人メドレーは男女同時レース（枠を合算）
START_T = {1: '14:15', 11: '15:00', 12: '15:00', 13: '15:07', 14: '15:14', 16: '15:20',
           21: '15:40', 24: '15:44', 25: '15:46', 26: '15:48', 27: '16:15', 28: '16:17', 30: '16:19'}
ADD_URL = "aimaker31-del.github.io/aqjp-1226-entry/add/"


def pad2(n):
    return f"{n:02d}"


def ev_of(no):
    return next(e for e in EVENTS if e[1] == no or e[1] + 1 == no)


def chrome_bin():
    for c in (os.environ.get("CHROME"), "google-chrome", "google-chrome-stable", "chromium", "chromium-browser"):
        if c and (os.path.exists(c) or shutil.which(c)):
            return c
    sys.exit("[失敗] Chrome が見つかりません")


def autocrop_bottom(im):
    """下端の白/薄緑の余白を削る（行構成は固定だが安全のため）。"""
    W, H = im.size
    px = im.load()
    bottom = H
    for y in range(H - 1, 0, -1):
        cnt = 0
        for x in range(20, W - 40, 7):
            r, g, b = px[x, y]
            if not (r > 235 and g > 240 and b > 235):
                cnt += 1
        if cnt > 3:
            bottom = min(H, y + 28)
            break
    return im.crop((0, 0, W, bottom))


def fill(src, w, h, out, blur, pad):
    from PIL import ImageOps
    sb = max(w / src.width, h / src.height)
    bg = src.resize((int(src.width * sb) + 1, int(src.height * sb) + 1), Image.LANCZOS)
    bx, by = (bg.width - w) // 2, (bg.height - h) // 2
    bg = bg.crop((bx, by, bx + w, by + h)).filter(ImageFilter.GaussianBlur(blur))
    k = min((w - pad * 2) / src.width, (h - pad * 2) / src.height)
    fg = src.resize((int(src.width * k), int(src.height * k)), Image.LANCZOS)
    fg = ImageOps.expand(fg, 6, (255, 255, 255))
    bg.paste(fg, ((w - fg.width) // 2, (h - fg.height) // 2))
    bg.save(out, quality=92)


def build_html(counts, asof, prev_counts=None, day_mode=False):
    prev = {int(k): int(v) for k, v in (prev_counts or {}).items()}
    slots = {int(k): int(v) for k, v in counts["_slots"].items()}
    c = counts  # {progNo:件数}
    rows = ""
    total_slots = total_left = 0
    new_events, delta_total = [], 0
    for no in sorted(slots):
        if no in GROUP and GROUP[no][0] != no:
            continue
        ev = ev_of(no)
        grp = GROUP.get(no, [no])
        L = slots[no] - sum(c.get(k, 0) for k in grp)
        new_n = sum(c.get(k, 0) for k in grp)
        prev_n = sum(prev.get(k, 0) for k in grp)
        d = new_n - prev_n
        nm = (f"No.{'・'.join(pad2(x) for x in GROUP[no])} 女子・男子 {ev[0]}（男女同時）" if no in GROUP
              else f"No.{pad2(no)} {'女子' if no % 2 else '男子'} {ev[0]}")
        short = (f"{ev[0]}（男女同時）" if no in GROUP else f"{'女子' if no % 2 else '男子'} {ev[0]}")
        st = START_T.get(no, '')
        base = "off" if L <= 0 else ("few" if L <= 1 else "")
        upd = " upd" if (prev and d > 0) else ""
        tag = f'<span class="newtag">🆕+{d}</span>' if (prev and d > 0) else ""
        if prev and d > 0:
            new_events.append(short)
            delta_total += d
        rightcell = "満員" if L <= 0 else f'空き <b>{L}</b>'
        fire = " 🔥" if 0 < L <= 1 else ""
        rows += f'<tr class="{base}{upd}"><td class="t">{st}</td><td class="nm">{nm}{tag}</td><td class="n">{rightcell}{fire}</td></tr>\n'
        total_slots += slots[no]
        total_left += max(L, 0)
    taken = total_slots - total_left
    asof_s = f"{asof['m']}/{asof['d']} {asof['h']:02d}:{asof['mi']:02d}現在"
    if new_events:
        banner = f'<div class=changed>🆕 前回の更新から <b>{"／".join(new_events)}</b> に申込（+{delta_total}名）</div>'
    else:
        banner = ""
    # ウェブ受付終了後は「当日受付のみ」モード
    if day_mode:
        import datetime as _dt
        _today = _dt.datetime.now(JST).date()
        _days = (EVENT - _today).days
        ev_phrase = ("🔥 いよいよ明日 12/26 開催！" if _days == 1
                     else "🔥 本日開催！" if _days == 0
                     else "🔥 12/26(金) 開催！")
        sub_txt = f"{ev_phrase}｜<b>当日受付OK・まだ間に合う！</b>"
        day_banner = (f'<div class=dayb>🏊‍♂️ <b>まだ間に合う！</b> 泳ぎたい種目に<b>当日エントリー</b>できます'
                      f'<div class=db2>当日受付 12/26(金) <b>11:30〜12:30</b>／会場2階 <b>201会議室</b>'
                      f'（現金・1種目＋500円）・<b>のこり{total_left}枠</b></div></div>')
        ft_html = ('<div class=r>🏊 <b>当日受付のみ</b>：12/26(金) 11:30〜12:30（受付は会場2階 201会議室）</div>'
                   '<div class=r>💰 現金のみ・追加1種目＝通常料金＋500円／📍 安城市スポーツセンター（短水路）</div>'
                   '<div class=r>🙌 1種目だけでもOK！お気軽にお越しください</div>')
    else:
        sub_txt = "一部の種目は「当日受付」も可能！"
        day_banner = ""
        ft_html = (f'<div class=r>📝 ウェブ申込 ▶ <b>{ADD_URL}</b></div>'
                   '<div class=r>🗓 ウェブ受付 12/16(水)18:00〜12/23(火) ／ 当日受付 12/26 11:30〜12:30</div>')
    html = f"""<!doctype html><html lang=ja><head><meta charset=utf-8>
<style>
*{{margin:0;box-sizing:border-box;font-family:'BIZ UDPGothic','Yu Gothic UI',sans-serif}}
body{{width:794px}}
.card{{width:794px;background:#f4fbf6;padding:0 0 26px}}
.hd{{background:linear-gradient(135deg,#0f5c31,#1f8a4c 60%,#36ad6c);color:#fff;padding:26px 34px 22px;position:relative}}
.hd .k{{font-size:19px;opacity:.95;letter-spacing:1px}}
.hd .t{{font-size:34px;font-weight:900;margin-top:6px;line-height:1.2}}
.hd .s{{display:inline-block;margin-top:12px;background:#fff36b;color:#0f5c31;font-weight:900;font-size:21px;padding:6px 16px;border-radius:6px}}
.asof{{position:absolute;top:24px;right:28px;background:rgba(0,0,0,.18);color:#fff;font-size:17px;font-weight:700;padding:5px 12px;border-radius:20px}}
.sum{{display:flex;gap:10px;padding:16px 34px 4px}}
.sum .b{{flex:1;background:#fff;border:2px solid #cfe9d8;border-radius:12px;padding:10px 14px;text-align:center}}
.sum .b .v{{font-size:30px;font-weight:900;color:#0f5c31}}
.sum .b .l{{font-size:15px;color:#4a7a5e}}
table{{width:calc(100% - 68px);margin:14px 34px 0;border-collapse:collapse;font-size:20px}}
thead td{{background:#0f5c31;color:#fff;font-weight:800;padding:8px 12px;font-size:17px}}
tbody td{{border-bottom:1px solid #d7eade;padding:9px 12px}}
td.t{{width:92px;color:#2f6a46;font-weight:700;white-space:nowrap}}
td.nm{{font-weight:700;color:#173}}
td.n{{width:120px;text-align:right;white-space:nowrap;color:#0f5c31;font-weight:800}}
td.n b{{font-size:26px;color:#d81e2c}}
tr.off{{opacity:.42}} tr.off td.n{{color:#888}} tr.off td.n b{{color:#888}}
tr.few td.nm::after{{content:' 残りわずか';color:#d81e2c;font-size:14px;font-weight:800}}
tr.upd td{{background:#fff7d6}} tr.upd td.nm{{color:#0f5c31}}
.newtag{{display:inline-block;margin-left:8px;background:#d81e2c;color:#fff;font-size:13px;font-weight:900;padding:2px 8px;border-radius:10px;vertical-align:middle}}
.changed{{margin:12px 34px 0;background:#fff7d6;border:2px solid #f2c200;color:#7a5a00;font-weight:800;font-size:17px;border-radius:10px;padding:10px 14px;line-height:1.5}}
.changed b{{color:#d81e2c}}
.dayb{{margin:12px 34px 0;background:linear-gradient(135deg,#e01020,#ff5a2c);color:#fff;font-weight:900;font-size:22px;border-radius:12px;padding:16px 18px;line-height:1.45;box-shadow:0 4px 0 #a10c18}}
.dayb b{{color:#fff36b}}
.dayb .db2{{margin-top:7px;font-size:17px;font-weight:800;line-height:1.5}}
.hd .s{{animation:none}}
.ft{{margin:18px 34px 0;background:#0f5c31;color:#fff;border-radius:12px;padding:16px 20px}}
.ft .r{{font-size:18px;margin:3px 0}} .ft b{{color:#fff36b}}
.note{{margin:10px 34px 0;font-size:15px;color:#4a7a5e;line-height:1.6}}
</style></head><body>
<div class=card>
 <div class=hd>
   <div class=asof>{asof_s}</div>
   <div class=k>2026.12.26（土） マスターズ水泳公認記録会 in Aichi</div>
   <div class=t>追加エントリー 空き状況</div>
   <div class=s>{sub_txt}</div>
 </div>
 <div class=sum>
   <div class=b><div class=v>{total_left}</div><div class=l>のこり枠</div></div>
   <div class=b><div class=v>{taken}</div><div class=l>申込済</div></div>
   <div class=b><div class=v>{total_slots}</div><div class=l>募集枠</div></div>
 </div>
 {day_banner}
 {banner}
 <table><thead><tr><td>開始予定</td><td>種目</td><td>空き</td></tr></thead>
 <tbody>
 {rows}
 </tbody></table>
 <div class=ft>
   {ft_html}
 </div>
 <div class=note>※ 会場：安城市スポーツセンター（短水路）／ 主催：アクアティクスジャパン。空き枠は申込状況により変動します。満員の種目は当日受付不可の場合があります。</div>
</div></body></html>"""
    return html, total_left, taken, total_slots, new_events, delta_total


def main():
    now = datetime.datetime.now(JST)
    if not (START <= now.date() <= END) and os.environ.get("FORCE") != "1":
        print(f"掲載期間外（{START}〜{END}）のため作成しません: {now.date()}")
        return

    with urllib.request.urlopen(GAS_COUNTS, timeout=60) as r:
        d = json.load(r)
    if not d.get("ok"):
        sys.exit(f"[失敗] GAS: {d}")
    counts = {int(k): int(v) for k, v in d["counts"].items()}
    counts_for_html = dict(counts)
    counts_for_html["_slots"] = d["slots"]
    print(f"集計 {now:%Y-%m-%d %H:%M} 合計{sum(counts.values())}件 {counts}")

    # 前回生成時の件数（latest.json）と比べ、どの種目に申込が入ったかを🆕表示する
    prev_counts = {}
    try:
        prev_counts = json.load(open(os.path.join(HERE, "latest.json"), encoding="utf-8")).get("counts", {})
    except Exception:
        prev_counts = {}

    day_mode = now.date() > WEB_END  # ウェブ受付終了後は「当日受付のみ」モード
    asof = {"m": now.month, "d": now.day, "h": now.hour, "mi": now.minute}
    html, left, taken, slots_total, new_events, delta_total = build_html(counts_for_html, asof, prev_counts, day_mode)
    print(f"モード: {'当日受付のみ' if day_mode else 'ウェブ受付中'}")
    if new_events:
        print(f"前回から申込が入った種目: {new_events}（+{delta_total}名）")

    os.makedirs(OUT, exist_ok=True)
    chrome = chrome_bin()
    import imageio_ffmpeg
    ff = imageio_ffmpeg.get_ffmpeg_exe()
    stamp = now.strftime("%Y%m%d_%H%M")

    render = os.path.join(HERE, "_render.html")
    open(render, "w", encoding="utf-8").write(html)
    png = os.path.join(HERE, "_render.png")
    subprocess.run([chrome, "--headless=new", "--no-sandbox", "--disable-gpu", "--hide-scrollbars",
                    "--window-size=794,1680", "--force-device-scale-factor=2", "--virtual-time-budget=3000",
                    f"--screenshot={png}", pathlib.Path(render).as_uri()], check=True, capture_output=True)
    src = autocrop_bottom(Image.open(png).convert("RGB"))
    if src.size[1] < 2000:
        sys.exit(f"[失敗] スクリーンショットの大きさが想定外: {src.size}")

    jpg = os.path.join(OUT, f"aki_{stamp}.jpg")
    mp4 = os.path.join(OUT, f"aki_{stamp}.mp4")
    fill(src, 1080, 1350, jpg, 30, 24)
    vpng = os.path.join(HERE, "_render_v.png")
    fill(src, 1080, 1920, vpng, 34, 16)
    subprocess.run([ff, "-y", "-loglevel", "error", "-loop", "1", "-i", vpng,
                    "-f", "lavfi", "-i", "anullsrc=r=44100:cl=stereo", "-t", "7", "-r", "30",
                    "-c:v", "libx264", "-pix_fmt", "yuv420p", "-c:a", "aac", "-shortest",
                    "-movflags", "+faststart", mp4], check=True)
    for f in (render, png, vpng):
        os.remove(f)

    # 古い世代を削除
    for ext in ("jpg", "mp4"):
        for old in sorted(glob.glob(os.path.join(OUT, f"aki_*.{ext}")))[:-KEEP]:
            os.remove(old)

    latest = {
        "stamp": stamp, "generated_at": now.isoformat(timespec="seconds"),
        "asof": asof, "counts": {str(k): v for k, v in sorted(counts.items())},
        "left": left, "taken": taken, "slots_total": slots_total,
        "new_events": new_events, "delta": delta_total, "mode": "day" if day_mode else "web",
        "jpg": f"aki/out/aki_{stamp}.jpg", "mp4": f"aki/out/aki_{stamp}.mp4",
    }
    json.dump(latest, open(os.path.join(HERE, "latest.json"), "w", encoding="utf-8"), ensure_ascii=False, indent=1)
    print(f"latest.json 更新（のこり{left}・申込{taken}・募集{slots_total}）")


if __name__ == "__main__":
    main()
