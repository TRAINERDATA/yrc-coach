"""수영 브리핑 카드. 어두운 바탕에 점수 링 하나를 중심으로 둔 미니멀 레이아웃.

위에서 아래로: 날짜 → 훈련 점수 링과 한 줄 해석 → 숫자 3개 → 오늘(내일)의 세트 → 인터벌 구간(없으면 페이스 추세)
→ 점수 구성 요소와 이번 주 → 식단 한 줄.
좌표는 1/100 인치 단위 (가로 900), 원점은 왼쪽 위.
"""
from __future__ import annotations

import io
import math
from datetime import date, timedelta

import matplotlib.pyplot as plt
import numpy as np
from matplotlib.patches import Circle, FancyBboxPatch

from . import swim
from .cardkit import setup_font
from .intervals import pace_str

W, H = 900, 1700  # H 는 작업 영역. 저장할 때 내용 높이까지만 잘라 낸다
MX = 48

BG_TOP, BG_BOT = (9, 11, 15), (15, 19, 26)
CARD, TRACK = "#161b24", "#232a36"
TXT, TXT2, MUTED = "#f3efe6", "#a3abb8", "#626b7a"
ICE, TEAL, AMBER, CORAL = "#9fd8ff", "#6fe0cf", "#f2b867", "#ff8076"


def _spaced(s: str) -> str:
    return " ".join(s)


class _Canvas:
    def __init__(self, glow_xy):
        self.fig = plt.figure(figsize=(W / 100, H / 100), dpi=140)
        self.ax = self.fig.add_axes([0, 0, 1, 1])
        self.ax.set_xlim(0, W)
        self.ax.set_ylim(H, 0)
        self.ax.axis("off")
        # 배경: 위→아래 그라데이션 + 링 뒤의 은은한 빛
        ny, nx = 340, 180
        yy, xx = np.mgrid[0:ny, 0:nx]
        tcol = (yy / (ny - 1))[..., None]
        img = np.array(BG_TOP) * (1 - tcol) + np.array(BG_BOT) * tcol
        gx, gy = glow_xy[0] / W * nx, glow_xy[1] / H * ny
        r2 = ((xx - gx) / (nx * 0.42)) ** 2 + ((yy - gy) / (ny * 0.16)) ** 2
        glow = np.exp(-r2 * 2.2)[..., None]
        img = img + glow * np.array((22, 58, 84))
        self.ax.imshow(np.clip(img, 0, 255).astype(np.uint8), extent=(0, W, H, 0), aspect="auto", interpolation="bicubic", zorder=-10)

    def text(self, x, y, s, size=10, color=TXT, weight="normal", ha="left", va="center", **kw):
        return self.ax.text(x, y, s, fontsize=size, color=color, fontweight=weight, ha=ha, va=va, **kw)

    def label(self, x, y, s, ha="left", color=MUTED, size=8):
        return self.text(x, y, _spaced(s), size=size, color=color, weight="semibold", ha=ha)

    def card(self, y, h):
        self.ax.add_patch(FancyBboxPatch((MX, y), W - 2 * MX, h, boxstyle="round,pad=0,rounding_size=22",
                                         facecolor=CARD, edgecolor="none"))

    def pill(self, x, y, w, h, color):
        if w <= 0:
            return
        w = max(w, h)
        self.ax.add_patch(FancyBboxPatch((x, y), w, h, boxstyle=f"round,pad=0,rounding_size={h / 2}", facecolor=color, edgecolor="none"))

    def arc(self, cx, cy, r, a0, a1, color, lw):
        ts = np.linspace(math.radians(a0), math.radians(a1), 160)
        self.ax.plot(cx + r * np.cos(ts), cy + r * np.sin(ts), color=color, linewidth=lw, solid_capstyle="round")

    def inset(self, x, y, w, h):
        a = self.fig.add_axes([x / W, 1 - (y + h) / H, w / W, h / H])
        a.set_facecolor("none")
        for sp in a.spines.values():
            sp.set_visible(False)
        a.tick_params(colors=MUTED, labelsize=8, length=0)
        return a

    def right_of(self, t, pad=8):
        self.fig.canvas.draw()
        bb = t.get_window_extent().transformed(self.ax.transData.inverted())
        return max(bb.x0, bb.x1) + pad


def _tone(value: int) -> str:
    return TEAL if value >= 85 else (ICE if value >= 70 else (AMBER if value >= 55 else CORAL))


def insight(summary: dict) -> str:
    """링 아래 한 줄: 지금 가장 중요한 한 가지."""
    r, t = summary["recovery"], summary["trend"]
    iv = summary.get("intervals")
    if r["flags"]:
        return f"{r['flags'][0]}. 오늘은 강도를 낮추세요"
    if iv:
        a = iv["last"]
        if a["fade_pct"] >= 6:
            return f"인터벌 후반에 {round(a['fade_s'])}초 처졌습니다. 다음 과제는 끝까지 같은 페이스"
        if a["fade_pct"] <= -3:
            return "인터벌 후반이 더 빨랐습니다. 목표 페이스를 올려도 됩니다"
        return "인터벌 페이스가 고르게 유지됐습니다. 양을 늘릴 차례입니다"
    if t.get("pace100_last14_s") and t.get("pace100_prev14_s"):
        d = round(t["pace100_last14_s"] - t["pace100_prev14_s"])
        if d <= -3:
            return f"2주 전보다 100m당 {abs(d)}초 빨라졌습니다"
        if d >= 3:
            return f"2주 전보다 100m당 {d}초 느려졌습니다. 피로를 점검하세요"
    if summary["data_points"]["sessions_56d"] == 0:
        return "수영 기록이 들어오면 점수가 계산됩니다"
    return "리듬이 안정적입니다. 오늘 세트를 그대로 가져가세요"


def _plan_block(c: _Canvas, y: float, tag: str, text: str):
    title, steps = swim.plan_steps(text)
    c.label(MX + 30, y, tag, color=ICE)
    c.text(MX + 78, y, title, size=14, weight="semibold")
    for i, st in enumerate(steps[:4]):
        yy = y + 30 + i * 25
        c.ax.add_patch(Circle((MX + 40, yy), 2.2, facecolor=MUTED, edgecolor="none"))
        c.text(MX + 78, yy, swim.clip(st, 64), size=11, color=TXT2)


def render_card(summary: dict, mode: str = "morning") -> bytes:
    setup_font()
    u, v, t, r = summary["user"], summary["volume"], summary["trend"], summary["recovery"]
    d = date.fromisoformat(summary["date"])
    evening = mode == "evening"
    plan_src = swim.tomorrow_summary(summary) if evening else summary
    sp = swim.session_plan(plan_src)
    diet = swim.diet_plan(plan_src)
    ef = swim.efficiency_plan(summary)
    sc = swim.score(summary)
    iv = summary.get("intervals")
    recent = summary.get("recent_sessions") or []

    cx, cy, R = W / 2, 232, 118
    c = _Canvas((cx, cy))

    # ---- 머리 ----
    c.label(MX, 52, "SWIM", color=TXT2, size=9)
    c.text(W - MX, 52, f"{d.month}월 {d.day}일 {summary['weekday']}요일" + (" · 저녁" if evening else ""), size=10.5, color=TXT2, ha="right")

    # ---- 점수 링 ----
    tone = _tone(sc["total"]) if sc["parts"] else MUTED
    c.arc(cx, cy, R, 135, 405, TRACK, 7)
    if sc["parts"] and sc["total"] > 0:
        c.arc(cx, cy, R, 135, 135 + 270 * sc["total"] / 100, tone, 7)
    c.label(cx, cy - 58, "훈련점수", ha="center", size=8.5)
    c.text(cx, cy + 2, str(sc["total"]) if sc["parts"] else "–", size=64, ha="center")
    c.text(cx, cy + 62, sc["label"] if sc["parts"] else "기록 대기", size=12.5, color=tone, weight="semibold", ha="center")
    c.text(cx, cy + R + 44, swim.clip(insight(summary), 74), size=11.5, color=TXT2, ha="center")
    c.text(cx, cy + R + 70, u["name"], size=9.5, color=MUTED, ha="center")

    # ---- 숫자 3개 ----
    my = 470
    dm = v["last7_m"] - v["prev7_m"]
    pd = round(t["pace100_last14_s"] - t["pace100_prev14_s"]) if (t.get("pace100_last14_s") and t.get("pace100_prev14_s")) else None

    def chg(val, unit, good_when_negative=False):
        if val is None:
            return "기록 쌓는 중", MUTED
        if not val:
            return "변화 없음", MUTED
        better = (val < 0) if good_when_negative else (val > 0)
        return f"{'+' if val > 0 else '−'}{abs(val):,}{unit}", (TEAL if better else AMBER)

    metrics = [("7일거리", f"{v['last7_m']:,}", "m", chg(dm if (v['last7_m'] or v['prev7_m']) else None, "m")),
               ("100M페이스", t.get("pace100_last14") or "–", "", chg(pd, "초", True)),
               ("25M스트로크", str(ef["spl"]) if ef.get("spl") else "–", "", chg(ef.get("delta"), "", True))]
    colw = (W - 2 * MX) / 3
    for i, (lab, big, unit, (sub, subcol)) in enumerate(metrics):
        x = MX + colw * (i + 0.5)
        c.label(x, my, lab, ha="center")
        bt = c.text(x, my + 40, big, size=27, ha="center")
        if unit:
            c.text(c.right_of(bt, 5), my + 46, unit, size=11, color=TXT2)
        c.text(x, my + 78, sub, size=9.5, color=subcol, ha="center")

    # ---- 세트 ----
    sy, sh = 584, 318
    c.card(sy, sh)
    c.label(MX + 30, sy + 34, "내일의세트" if evening else "오늘의세트", color=TXT2, size=8.5)
    fz = sp["fat_zone"]
    c.text(W - MX - 30, sy + 34, f"지방 연소 심박 {fz[0]}–{fz[1]}", size=9.5, color=MUTED, ha="right")
    _plan_block(c, sy + 76, "AM", sp["am"])
    _plan_block(c, sy + 188, "PM", sp["pm"])
    note, ncol = None, ICE
    if sp.get("adjust"):
        note, ncol = " / ".join(sp["adjust"]), AMBER
    elif iv and sp.get("interval_today"):
        note = f"{iv['next']['method']} · {iv['next']['rule']}"
    elif iv:
        note = f"다음 인터벌 · {iv['next']['main']} · {iv['next']['method']}"
    elif ef.get("tip"):
        note = ef["tip"]
    if note:
        c.text(MX + 30, sy + sh - 24, swim.clip(note, 76), size=9.5, color=ncol)

    # ---- 인터벌 구간 / 페이스 추세 ----
    iy, ih = sy + sh + 18, 236
    c.card(iy, ih)
    if iv:
        a = iv["last"]
        dd = date.fromisoformat(a["date"])
        c.label(MX + 30, iy + 34, "인터벌구간", color=TXT2, size=8.5)
        c.text(W - MX - 30, iy + 34, f"{dd.month}/{dd.day} · {a['rep_m']}m×{a['n']} · 평균 {pace_str(a['avg_pace_s'])}/100m", size=9.5, color=MUTED, ha="right")
        reps = a["reps"]
        paces = [x["pace_s"] for x in reps]
        lo, hi = min(paces), max(paces)
        pad = max(6.0, (hi - lo) * 0.25)
        heights = [hi + pad - p for p in paces]  # 빠를수록 높게
        ax = c.inset(MX + 30, iy + 64, W - 2 * MX - 60, 122)
        cols = [{"good": TEAL, "ok": "#4f6f8c", "bad": CORAL}[x["grade"]] for x in reps]
        width = 0.62
        for i, (hgt, col) in enumerate(zip(heights, cols)):
            ax.add_patch(FancyBboxPatch((i - width / 2, 0), width, hgt, boxstyle=f"round,pad=0,rounding_size={min(width / 2, hgt / 2)}",
                                        facecolor=col, edgecolor="none", mutation_aspect=(hi + pad - lo + pad) / max(len(reps), 1) / 4))
        avg_h = hi + pad - a["avg_pace_s"]
        ax.plot([-0.6, len(reps) - 0.4], [avg_h, avg_h], color=MUTED, linewidth=0.8, linestyle=(0, (3, 3)))
        for key in ("best", "worst"):
            i = a[key]["no"] - 1
            ax.text(i, heights[i] + pad * 0.18, pace_str(paces[i]), ha="center", va="bottom", fontsize=8.5,
                    color=TEAL if key == "best" else CORAL, fontweight="semibold")
        ax.set_xlim(-0.7, len(reps) - 0.3)
        ax.set_ylim(0, (hi + pad - lo) * 1.28)
        step = 1 if len(reps) <= 16 else 2
        ax.set_xticks(range(0, len(reps), step))
        ax.set_xticklabels([str(i + 1) for i in range(0, len(reps), step)])
        ax.set_yticks([])
        lx = MX + 30
        for col, lab in ((TEAL, f"좋음 {a['good']}"), ("#4f6f8c", f"보통 {a['ok']}"), (CORAL, f"처짐 {a['bad']}")):
            c.ax.add_patch(Circle((lx + 4, iy + ih - 22), 4, facecolor=col, edgecolor="none"))
            lx = c.right_of(c.text(lx + 14, iy + ih - 22, lab, size=9, color=TXT2), 18)
        tail = f"앞 {pace_str(a['head_pace_s'])} → 뒤 {pace_str(a['tail_pace_s'])}"
        c.text(W - MX - 30, iy + ih - 22, tail, size=9.5, color=AMBER if a["fade_pct"] >= 6 else TXT2, ha="right")
    else:
        c.label(MX + 30, iy + 34, "100M페이스", color=TXT2, size=8.5)
        c.text(W - MX - 30, iy + 34, "최근 세션 · 위로 갈수록 빠름", size=9.5, color=MUTED, ha="right")
        pts = [(x["date"], x["pace100_s"]) for x in reversed(recent) if x.get("pace100_s")]
        if len(pts) >= 2:
            ax = c.inset(MX + 40, iy + 64, W - 2 * MX - 80, 140)
            ys = [p for _, p in pts]
            xs = list(range(len(ys)))
            ax.plot(xs, ys, color=ICE, linewidth=2, solid_capstyle="round")
            ax.scatter(xs[-1:], ys[-1:], s=42, color=TXT, zorder=4)
            pad = max(4, (max(ys) - min(ys)) * 0.35)
            ax.set_ylim(max(ys) + pad, min(ys) - pad * 1.6)
            ax.text(xs[-1], ys[-1] - pad * 0.45, pace_str(ys[-1]), ha="center", va="bottom", color=TXT, fontsize=9)
            ax.set_xticks(xs)
            ax.set_xticklabels([f"{int(dt[5:7])}/{int(dt[8:10])}" for dt, _ in pts])
            ax.set_yticks([])
            ax.set_xlim(-0.5, len(ys) - 0.5)
        else:
            c.text(W / 2, iy + ih / 2 + 10, "세션이 2회 이상 쌓이면 추세가 나옵니다", size=10.5, color=MUTED, ha="center")

    # ---- 점수 구성 + 이번 주 ----
    ky = iy + ih + 18
    parts = sc["parts"]
    kh = 70 + 34 * max(len(parts), 1) + 96
    c.card(ky, kh)
    c.label(MX + 30, ky + 34, "점수구성", color=TXT2, size=8.5)
    bx, bw = MX + 470, W - MX - 30 - (MX + 470)
    for i, p in enumerate(parts):
        y = ky + 72 + i * 34
        c.text(MX + 30, y, p["name"], size=11)
        c.text(MX + 200, y, p["note"], size=9.5, color=MUTED)
        c.pill(bx, y - 3, bw, 6, TRACK)
        c.pill(bx, y - 3, bw * p["value"] / 100, 6, _tone(p["value"]))
    if not parts:
        c.text(MX + 30, ky + 72, "기록이 쌓이면 표시됩니다", size=10.5, color=MUTED)
    wy = ky + 70 + 34 * max(len(parts), 1) + 14
    c.ax.plot([MX + 30, W - MX - 30], [wy - 14, wy - 14], color=TRACK, linewidth=1)
    monday = d - timedelta(days=d.weekday())
    by_day: dict = {}
    for x in recent:
        by_day[x["date"]] = by_day.get(x["date"], 0) + x["m"]
    cw = (W - 2 * MX - 60) / 7
    for i in range(7):
        day = monday + timedelta(days=i)
        x = MX + 30 + cw * (i + 0.5)
        m = by_day.get(day.isoformat())
        is_today, future = day == d, day > d
        c.text(x, wy + 12, swim.WEEKDAYS[i], size=9, color=TXT if is_today else MUTED, ha="center")
        c.ax.add_patch(Circle((x, wy + 44), 15, facecolor=ICE if m else "none", edgecolor=ICE if (m or is_today) else TRACK,
                              linewidth=1.4, alpha=1 if (m or is_today) else 0.9))
        c.text(x, wy + 44, f"{m / 1000:.1f}" if m else "", size=8.5, color="#0b0d11", weight="semibold", ha="center")
        if not m and not future and not is_today:
            c.ax.add_patch(Circle((x, wy + 44), 2, facecolor=TRACK, edgecolor="none"))

    # ---- 발 ----
    fy = ky + kh + 34
    foot = f"{'내일' if evening else '오늘'} 섭취 {diet['target_kcal']:,}kcal · 단백질 {diet['protein_g']}g · 7일 소모 {v['kcal_last7']:,}kcal"
    if diet.get("to_goal_kg") is not None:
        foot += f" · 목표까지 {diet['to_goal_kg']}kg"
    c.text(W / 2, fy, foot, size=9.5, color=MUTED, ha="center")

    # 내용 높이에 맞춰 아래를 잘라 낸다
    used = fy + 36
    buf = io.BytesIO()
    from matplotlib.transforms import Bbox
    c.fig.savefig(buf, format="png", bbox_inches=Bbox([[0, (H - used) / 100], [W / 100, H / 100]]))
    plt.close(c.fig)
    return buf.getvalue()
