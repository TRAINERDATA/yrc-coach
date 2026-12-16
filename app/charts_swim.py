"""수영 카드 두 장. 폰에서 텔레그램 사진으로 볼 때 읽히도록 글씨를 크게 잡는다.

 - render_card: 오늘(다음) 할 훈련을 순서대로. 번호 · 무엇을 · 어떻게.
 - render_analysis_card: 인터벌 세트별 막대 (한 개 한 개 몇 초였는지, 좋음/처짐).

가로 900 단위(=9인치)가 폰 화면 폭에 맞춰지므로 본문은 19pt 이상으로 쓴다 (폰에서 약 11pt).
좌표는 1/100 인치, 원점은 왼쪽 위. 세로는 내용 길이에 맞춰 잘라 낸다.
"""
from __future__ import annotations

import io
from datetime import date

import matplotlib.pyplot as plt
import numpy as np
from matplotlib.patches import Circle, FancyBboxPatch
from matplotlib.transforms import Bbox

from . import workout
from .cardkit import setup_font
from .intervals import dur_str

W, H = 900, 2600   # H 는 작업 영역
MX = 50

BG_TOP, BG_BOT = (9, 11, 15), (15, 19, 26)
CARD, TRACK = "#161b24", "#232a36"
TXT, TXT2, MUTED = "#f3efe6", "#aab2bf", "#6d7685"
ICE, TEAL, AMBER, CORAL, SLATE = "#9fd8ff", "#6fe0cf", "#f2b867", "#ff8076", "#5b7c9c"


def wrap(s: str, width: int) -> list:
    """화면 폭 기준 줄바꿈 (한글 2칸, 그 외 1칸). 되도록 띄어쓰기에서 끊는다."""
    lines, cur, n = [], "", 0
    for word in s.split(" "):
        wlen = sum(2 if ord(ch) > 0x2E7F else 1 for ch in word)
        if cur and n + 1 + wlen > width:
            lines.append(cur)
            cur, n = word, wlen
        else:
            cur, n = (cur + " " + word if cur else word), n + wlen + (1 if cur else 0)
    if cur:
        lines.append(cur)
    return lines


class _Canvas:
    def __init__(self):
        self.fig = plt.figure(figsize=(W / 100, H / 100), dpi=140)
        self.ax = self.fig.add_axes([0, 0, 1, 1])
        self.ax.set_xlim(0, W)
        self.ax.set_ylim(H, 0)
        self.ax.axis("off")
        ny, nx = 260, 90
        yy, xx = np.mgrid[0:ny, 0:nx]
        t = np.clip(yy / (ny * 0.6), 0, 1)[..., None]
        img = np.array(BG_TOP) * (1 - t) + np.array(BG_BOT) * t
        glow = np.exp(-(((xx - nx * 0.5) / (nx * 0.75)) ** 2 + ((yy - ny * 0.045) / (ny * 0.07)) ** 2) * 2.0)[..., None]
        img = img + glow * np.array((20, 52, 76))
        self.ax.imshow(np.clip(img, 0, 255).astype(np.uint8), extent=(0, W, H, 0), aspect="auto", interpolation="bicubic", zorder=-10)

    def text(self, x, y, s, size=19, color=TXT, weight="normal", ha="left", va="center", **kw):
        return self.ax.text(x, y, s, fontsize=size, color=color, fontweight=weight, ha=ha, va=va, **kw)

    def box(self, x, y, w, h, color, r=24):
        self.ax.add_patch(FancyBboxPatch((x, y), w, h, boxstyle=f"round,pad=0,rounding_size={r}", facecolor=color, edgecolor="none"))

    def save(self, used: float) -> bytes:
        buf = io.BytesIO()
        self.fig.savefig(buf, format="png", bbox_inches=Bbox([[0, (H - used) / 100], [W / 100, H / 100]]))
        plt.close(self.fig)
        return buf.getvalue()


def _header(c: _Canvas, d: date, weekday: str, right: str):
    c.text(MX, 64, f"{d.month}월 {d.day}일 {weekday}요일", size=19, color=TXT2)
    c.text(W - MX, 64, right, size=17, color=MUTED, ha="right", weight="semibold")


def render_card(summary: dict, mode: str = "morning") -> bytes:
    """훈련 카드: 순서대로 따라 하는 세트."""
    setup_font()
    d = date.fromisoformat(summary["date"])
    w = workout.build(summary, recovery_after_hard=mode != "evening")
    c = _Canvas()
    _header(c, d, summary["weekday"], "다음 수영" if mode == "evening" else "오늘의 수영")

    c.text(MX, 152, w["name"], size=46, weight="bold")
    sub = w["method"] + (f"  ·  총 {w['total_m']:,}m  ·  약 {w['minutes']}분" if w["total_m"] else "")
    c.text(MX, 224, sub, size=21, color=ICE, weight="semibold")
    y = 282
    for ln in wrap(w["goal"], 56)[:3]:
        c.text(MX, y, ln, size=19, color=TXT2)
        y += 38
    if w.get("note"):
        for ln in wrap(w["note"], 56)[:2]:
            c.text(MX, y, ln, size=18, color=AMBER)
            y += 36
    y += 14

    for i, s in enumerate(w["steps"]):
        lines = wrap(s["detail"], 46)[:3]
        h = 128 + 38 * len(lines)
        c.box(MX, y, W - 2 * MX, h, CARD)
        main = s["tag"] == "메인"
        c.ax.add_patch(Circle((MX + 58, y + 62), 32, facecolor=ICE if main else TRACK, edgecolor="none"))
        c.text(MX + 58, y + 63, str(i + 1), size=25, color="#0b0d11" if main else TXT, weight="bold", ha="center")
        c.text(MX + 118, y + 38, s["tag"], size=17, color=ICE if main else MUTED, weight="semibold")
        c.text(MX + 118, y + 86, s["title"], size=32 if len(s["title"]) <= 14 else 25, weight="bold")
        for k, ln in enumerate(lines):
            c.text(MX + 118, y + 138 + k * 38, ln, size=19, color=TXT2)
        y += h + 16

    y += 26
    c.text(MX, y, "이렇게 하세요", size=22, weight="bold")
    y += 52
    for rule in w["rules"]:
        c.ax.add_patch(Circle((MX + 10, y), 5, facecolor=TEAL, edgecolor="none"))
        for ln in wrap(rule, 54)[:3]:
            c.text(MX + 34, y, ln, size=19, color=TXT2)
            y += 38
        y += 14
    if w.get("then"):
        y += 10
        c.text(MX, y, "그다음 수영", size=17, color=ICE, weight="semibold")
        y += 40
        for ln in wrap(w["then"], 56)[:3]:
            c.text(MX, y, ln, size=18, color=TXT2)
            y += 36
    return c.save(y + 30)


def render_analysis_card(summary: dict, day: str | None = None) -> bytes | None:
    """인터벌 분석 카드. 해당 날짜(없으면 가장 최근)의 인터벌 기록이 없으면 None."""
    iv = summary.get("intervals")
    if not iv:
        return None
    a = next((x for x in iv["sessions"] if x["date"] == day), None) if day else iv["last"]
    if not a:
        return None
    setup_font()
    d = date.fromisoformat(a["date"])
    c = _Canvas()
    from .swim import WEEKDAYS
    _header(c, d, WEEKDAYS[d.weekday()], "인터벌 분석")
    c.text(MX, 150, "구간별 기록", size=44, weight="bold")
    y = 214
    for ln in wrap(a["structure"], 58)[:2]:
        c.text(MX, y, ln, size=20, color=ICE, weight="semibold")
        y += 40
    y += 16

    col = {"good": TEAL, "ok": SLATE, "bad": CORAL}
    for s in a["sets"]:
        reps = s["reps"][:14]
        n = len(reps)
        h = 440
        c.box(MX, y, W - 2 * MX, h, CARD)
        c.text(MX + 34, y + 50, f"{s['rep_m']}m × {s['n']}", size=30, weight="bold")
        c.text(W - MX - 34, y + 50, f"보통 {dur_str(s['median_s'])}", size=21, color=TXT2, ha="right")
        # 막대: 빠를수록 높게
        x0, x1, base, top = MX + 40, W - MX - 40, y + 320, y + 132
        slot = (x1 - x0) / n
        bw = min(74, slot * 0.66)
        lo, hi = s["best_s"], s["worst_s"]
        span = max(hi - lo, 6)
        for k, r in enumerate(reps):
            frac = 0.35 + 0.65 * (hi - r["time_s"]) / span
            bh = (base - top) * frac
            cx = x0 + slot * (k + 0.5)
            c.box(cx - bw / 2, base - bh, bw, bh, col[r["grade"]], r=min(12, bw / 2, bh / 2))
            lab = str(r["time_s"]) if r["time_s"] < 100 else f"{r['time_s'] // 60}:{r['time_s'] % 60:02d}"
            c.text(cx, base - bh - 20, lab, size=17 if n <= 8 else 14, color=TXT, weight="semibold", ha="center")
            c.text(cx, base + 24, str(r["no"]), size=15, color=MUTED, ha="center")
        if s["fade_pct"] >= 6:
            verdict, vcol = f"뒤로 갈수록 {abs(s['fade_s'])}초 느려짐 → 처음을 천천히", AMBER
        elif s["fade_pct"] <= -4:
            verdict, vcol = f"뒤로 갈수록 {abs(s['fade_s'])}초 빨라짐 → 여유 있었음", TEAL
        elif s["held"]:
            verdict, vcol = "끝까지 비슷하게 유지 → 잘했습니다", TEAL
        else:
            verdict, vcol = "빠른 것과 느린 것 차이가 큼 → 같은 시간 맞추기", AMBER
        c.text(MX + 34, y + h - 44, verdict, size=19, color=vcol)
        y += h + 18

    y += 10
    lx = MX
    for key, lab in (("good", "빠름"), ("ok", "보통"), ("bad", "느림")):
        c.ax.add_patch(Circle((lx + 9, y + 14), 9, facecolor=col[key], edgecolor="none"))
        c.text(lx + 28, y + 14, lab, size=17, color=TXT2)
        lx += 130
    c.text(W - MX, y + 14, "막대 위 숫자 = 걸린 시간(초)", size=16, color=MUTED, ha="right")
    y += 54
    if a["approx"]:
        c.text(MX, y, "쉬는 시간은 워치 기록으로 추정한 값이라 몇 초 차이가 날 수 있습니다", size=15, color=MUTED)
        y += 34
    return c.save(y + 24)
