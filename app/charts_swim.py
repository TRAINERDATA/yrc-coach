"""수영 브리핑 카드. 어두운 풀(pool) 톤의 선수 기록지 레이아웃.

위에서 아래로: 헤더 → 핵심 숫자 3개 → 오늘(또는 내일)의 세트 → 이번 주 출석 → 주간 거리·페이스 추세 → 최근 세션 → 연료.
좌표는 1/100 인치 단위 (가로 900 × 세로 1310), 원점은 왼쪽 위.
"""
from __future__ import annotations

import io
from datetime import date, timedelta

import matplotlib.pyplot as plt
from matplotlib.patches import Circle, FancyBboxPatch, Rectangle

from . import swim
from .cardkit import setup_font

W, H = 900, 1310
MX = 44  # 좌우 여백

BG, PANEL, LINE = "#07111f", "#0e1c31", "#1d2f4b"
TXT, TXT2, MUTED = "#f3f6fb", "#b3bfd1", "#6c7c94"
GOLD, WATER, DEEP = "#e8bd55", "#37aaff", "#1b4f86"
GOOD, WARN, BAD = "#3ddc97", "#ffb020", "#ff6464"

MOTTOS = [
    "기록은 대회 날이 아니라 오늘의 물속에서 만들어진다",
    "남들이 쉬는 날의 한 바퀴가 차이를 만든다",
    "빠르게보다 먼저, 길고 부드럽게",
    "오늘의 세트를 끝낸 사람만 내일의 세트를 받는다",
    "스트로크 하나를 줄이는 것이 1초를 줄이는 것이다",
    "꾸준함은 재능을 이긴다",
    "물은 정직하다. 넣은 만큼 돌려준다",
]


class _Canvas:
    def __init__(self):
        self.fig = plt.figure(figsize=(W / 100, H / 100), dpi=140, facecolor=BG)
        self.ax = self.fig.add_axes([0, 0, 1, 1])
        self.ax.set_xlim(0, W)
        self.ax.set_ylim(H, 0)
        self.ax.axis("off")

    def text(self, x, y, s, size=10, color=TXT, weight="normal", ha="left", va="center", **kw):
        return self.ax.text(x, y, s, fontsize=size, color=color, fontweight=weight, ha=ha, va=va, **kw)

    def box(self, x, y, w, h, color, r=10, edge="none", lw=1, alpha=1.0):
        self.ax.add_patch(FancyBboxPatch((x, y), w, h, boxstyle=f"round,pad=0,rounding_size={r}",
                                         facecolor=color, edgecolor=edge, linewidth=lw, alpha=alpha))

    def rect(self, x, y, w, h, color):
        self.ax.add_patch(Rectangle((x, y), w, h, facecolor=color, edgecolor="none"))

    def hline(self, y, x0=MX, x1=W - MX, color=LINE, lw=1):
        self.ax.plot([x0, x1], [y, y], color=color, linewidth=lw, solid_capstyle="butt")

    def section(self, y, title, sub=None):
        self.rect(MX, y - 9, 4, 18, GOLD)
        self.text(MX + 14, y, title, size=13.5, weight="bold")
        if sub:
            self.text(W - MX, y, sub, size=8.5, color=MUTED, ha="right")

    def inset(self, x, y, w, h):
        a = self.fig.add_axes([x / W, 1 - (y + h) / H, w / W, h / H])
        a.set_facecolor("none")
        for sp in a.spines.values():
            sp.set_visible(False)
        a.tick_params(colors=MUTED, labelsize=8.5, length=0)
        return a


def _lane_rope(c: _Canvas):
    """맨 위 레인 로프: 양 끝 5m 는 골드, 가운데는 파랑/흰색 교대."""
    n = 30
    seg = W / n
    for i in range(n):
        col = GOLD if (i < 3 or i >= n - 3) else (WATER if i % 2 else "#e9eef6")
        c.rect(i * seg, 0, seg - 1.5, 9, col)


def _delta(val, good_when_negative=False, unit="", fmt="{:,}"):
    """(문구, 색). 변화가 없으면 회색."""
    if val is None:
        return "기록 쌓는 중", MUTED
    if val == 0:
        return "변화 없음", MUTED
    better = (val < 0) if good_when_negative else (val > 0)
    return f"{'▲' if val > 0 else '▼'} {fmt.format(abs(val))}{unit}", (GOOD if better else WARN)


def _plan_block(c: _Canvas, y: float, tag: str, text: str):
    """세트 한 덩어리: 태그(AM/PM) + 제목 + 단계 목록. 단계는 최대 4줄."""
    title, steps = swim.plan_steps(text)
    c.box(MX + 22, y - 12, 44, 24, BG, r=6, edge=GOLD, lw=1.2)
    c.text(MX + 44, y, tag, size=9.5, color=GOLD, weight="bold", ha="center")
    c.text(MX + 80, y, title, size=14, weight="bold")
    numbered = len(steps) > 1 and title in ("인터벌", "피라미드", "기술", "자유형 집중")
    for i, st in enumerate(steps[:4]):
        yy = y + 29 + i * 24
        if numbered:
            c.text(MX + 44, yy, str(i + 1), size=10, color=WATER, weight="bold", ha="center")
        else:
            c.ax.add_patch(Circle((MX + 44, yy), 2.6, facecolor=WATER, edgecolor="none"))
        c.text(MX + 80, yy, swim.clip(st, 62), size=11, color=TXT2)


def render_card(summary: dict, mode: str = "morning") -> bytes:
    setup_font()
    u, v, t, r = summary["user"], summary["volume"], summary["trend"], summary["recovery"]
    d = date.fromisoformat(summary["date"])
    evening = mode == "evening"
    plan_src = swim.tomorrow_summary(summary) if evening else summary
    sp = swim.session_plan(plan_src)
    diet = swim.diet_plan(plan_src)
    ef = swim.efficiency_plan(summary)
    recent = summary.get("recent_sessions") or []

    c = _Canvas()
    _lane_rope(c)

    # ---- 헤더 ----
    c.text(MX, 50, "Y R C   S W I M   ·   " + ("E V E N I N G   B R I E F" if evening else "D A I L Y   B R I E F"),
           size=9.5, color=GOLD, weight="bold")
    c.text(MX, 92, f"{u['name']}", size=30, weight="bold")
    c.text(MX, 130, f"{d.year}. {d.month:02d}. {d.day:02d}  {summary['weekday']}요일", size=11.5, color=TXT2)
    label, col = {"good": ("READY", GOOD), "caution": ("EASY DAY", WARN), "rest": ("REST", BAD)}[r["readiness"]]
    c.box(W - MX - 130, 72, 130, 34, BG, r=17, edge=col, lw=1.6)
    c.ax.add_patch(Circle((W - MX - 108, 89), 4.5, facecolor=col, edgecolor="none"))
    c.text(W - MX - 58, 89, label, size=11, color=col, weight="bold", ha="center")
    if r["flags"]:
        c.text(W - MX, 122, swim.clip(r["flags"][0], 30), size=9, color=col, ha="right")
    c.hline(154)

    # ---- 핵심 숫자 ----
    dm = v["last7_m"] - v["prev7_m"] if (v["last7_m"] or v["prev7_m"]) else None
    pd = round(t["pace100_last14_s"] - t["pace100_prev14_s"]) if (t.get("pace100_last14_s") and t.get("pace100_prev14_s")) else None
    d1, c1 = _delta(dm, unit="m")
    d2, c2 = _delta(pd, good_when_negative=True, unit="초")
    d3, c3 = _delta(ef.get("delta"), good_when_negative=True, fmt="{}")
    heroes = [
        ("최근 7일 거리", f"{v['last7_m']:,}", "m", f"{v['sessions_last7']}회 · {d1}" + (" vs 지난주" if dm else ""), c1),
        ("100m 페이스 · 2주 평균", t.get("pace100_last14") or "-", "", d2 + (" vs 이전 2주" if pd else ""), c2),
        ("25m당 스트로크", f"{ef['spl']}" if ef.get("spl") else "-", f"→ {ef['target']}" if ef.get("spl") else "",
         d3 + (" vs 이전 2주" if ef.get("delta") else ""), c3),
    ]
    colw = (W - 2 * MX) / 3
    for i, (lab, big, unit, sub, subcol) in enumerate(heroes):
        x = MX + i * colw + (0 if i == 0 else 24)
        if i:
            c.ax.plot([MX + i * colw, MX + i * colw], [172, 272], color=LINE, linewidth=1)
        c.text(x, 180, lab, size=9.5, color=MUTED)
        bt = c.text(x, 222, big, size=33, weight="bold")
        if unit:
            c.fig.canvas.draw()
            bb = bt.get_window_extent().transformed(c.ax.transData.inverted())
            c.text(max(bb.x0, bb.x1) + 8, 230, unit, size=13, color=GOLD if unit.startswith("→") else TXT2, weight="bold")
        c.text(x, 264, sub, size=9.5, color=subcol)

    # ---- 세트 ----
    py, ph = 296, 356
    c.box(MX, py, W - 2 * MX, ph, PANEL, r=14, edge=LINE)
    c.rect(MX, py + 18, 4, ph - 36, GOLD)
    fz = sp["fat_zone"]
    tt = c.text(MX + 22, py + 30, "내일의 세트" if evening else "오늘의 세트", size=15, weight="bold")
    c.fig.canvas.draw()
    tb = tt.get_window_extent().transformed(c.ax.transData.inverted())
    c.text(max(tb.x0, tb.x1) + 12, py + 32, "TOMORROW'S SET" if evening else "TODAY'S SET", size=8.5, color=GOLD, weight="bold")
    c.text(W - MX - 20, py + 30, f"지방 연소 심박 {fz[0]}–{fz[1]} bpm", size=9.5, color=TXT2, ha="right")
    c.hline(py + 52, MX + 22, W - MX - 20)
    _plan_block(c, py + 78, "AM", sp["am"])
    c.hline(py + 196, MX + 22, W - MX - 20)
    _plan_block(c, py + 222, "PM", sp["pm"])
    if sp.get("adjust"):
        c.text(MX + 22, py + ph - 18, "조정  " + swim.clip(" / ".join(sp["adjust"]), 64), size=9.5, color=GOLD, weight="bold")
    elif ef.get("tip"):
        c.text(MX + 22, py + ph - 18, "포커스  " + swim.clip(ef["tip"], 62), size=9.5, color=WATER)

    # ---- 이번 주 ----
    wy = 690
    monday = d - timedelta(days=d.weekday())
    by_day: dict = {}
    for x in recent:
        by_day[x["date"]] = by_day.get(x["date"], 0) + x["m"]
    n_active = sum(1 for i in range(7) if (monday + timedelta(days=i)).isoformat() in by_day)
    streak = summary.get("streak_days") or 0
    c.section(wy, "이번 주", f"{n_active}/7일" + (f" · {streak}일 연속" if streak >= 2 else ""))
    cw = (W - 2 * MX) / 7
    for i in range(7):
        day = monday + timedelta(days=i)
        cx = MX + cw * (i + 0.5)
        m = by_day.get(day.isoformat())
        is_today, future = day == d, day > d
        c.text(cx, wy + 30, swim.WEEKDAYS[i], size=9.5, color=GOLD if is_today else (MUTED if future else TXT2),
               weight="bold" if is_today else "normal", ha="center")
        c.ax.add_patch(Circle((cx, wy + 62), 19, facecolor=WATER if m else BG,
                              edgecolor=GOLD if is_today else (WATER if m else LINE), linewidth=2 if is_today else 1.2,
                              linestyle="--" if (is_today and not m) else "-"))
        c.text(cx, wy + 62, f"{m / 1000:.1f}k" if m else str(day.day), size=9.5 if m else 9,
               color="#04101f" if m else (MUTED if future else TXT2), weight="bold" if m else "normal", ha="center")

    # ---- 추세 차트 ----
    cy = 812
    half = (W - 2 * MX - 28) / 2
    c.rect(MX, cy - 9, 4, 18, GOLD)
    c.text(MX + 14, cy, "주간 거리", size=13.5, weight="bold")
    c.text(MX + half, cy, "최근 8주 · km", size=8.5, color=MUTED, ha="right")
    weeks = summary["charts"]["weeks"]
    ms = [w["m"] for w in weeks]
    a = c.inset(MX, cy + 22, half, 150)
    bars = a.bar(range(len(ms)), ms, color=[DEEP] * (len(ms) - 1) + [GOLD], width=0.62)
    top = max(ms + [1000])
    for b, k in zip(bars, ms):
        if k:
            a.text(b.get_x() + b.get_width() / 2, k + top * 0.04, f"{k / 1000:.1f}", ha="center", color=TXT2, fontsize=8.5)
    a.set_xticks(range(len(ms)))
    a.set_xticklabels([w["label"] for w in weeks])
    a.set_yticks([])
    a.set_ylim(0, top * 1.22)

    x2 = MX + half + 28
    c.rect(x2, cy - 9, 4, 18, GOLD)
    c.text(x2 + 14, cy, "100m 페이스", size=13.5, weight="bold")
    c.text(W - MX, cy, "최근 세션 · 위로 갈수록 빠름", size=8.5, color=MUTED, ha="right")
    pts = [(x["date"], x["pace100_s"]) for x in reversed(recent) if x.get("pace100_s")]
    a = c.inset(x2, cy + 22, half, 150)
    if len(pts) >= 2:
        ys = [p for _, p in pts]
        xs = list(range(len(ys)))
        a.plot(xs, ys, color=WATER, linewidth=2.2, solid_capstyle="round")
        a.scatter(xs[:-1], ys[:-1], s=22, color=BG, edgecolor=WATER, linewidth=1.6, zorder=3)
        a.scatter(xs[-1:], ys[-1:], s=46, color=GOLD, zorder=4)
        best = min(range(len(ys)), key=lambda i: ys[i])
        pad = max(4, (max(ys) - min(ys)) * 0.35)
        a.set_ylim(max(ys) + pad, min(ys) - pad * 1.6)  # 뒤집기: 빠를수록 위
        for i in sorted({best, len(ys) - 1}):
            a.text(xs[i], ys[i] - pad * 0.45, swim.pace100_str(ys[i]), ha="center", va="bottom",
                   color=GOLD if i == len(ys) - 1 else TXT2, fontsize=9, fontweight="bold")
        a.set_xticks(xs)
        a.set_xticklabels([f"{int(dt[5:7])}/{int(dt[8:10])}" for dt, _ in pts])
        a.set_yticks([])
        a.set_xlim(-0.5, len(ys) - 0.5)
    else:
        a.axis("off")
        a.text(0.5, 0.5, "세션이 2회 이상 쌓이면 추세가 나옵니다", color=MUTED, fontsize=10, ha="center", va="center", transform=a.transAxes)

    # ---- 최근 세션 ----
    ty = 1034
    c.section(ty, "최근 세션", "최근 14일")
    cols = [(MX, "left", "날짜"), (MX + 150, "left", "거리"), (MX + 470, "right", "시간"), (MX + 570, "right", "100m"),
            (MX + 650, "right", "심박"), (MX + 735, "right", "스트로크"), (W - MX, "right", "kcal")]
    for x, ha, lab in cols:
        c.text(x, ty + 27, lab, size=8.5, color=MUTED, ha=ha)
    c.hline(ty + 40)
    rows = recent[:4]
    if rows:
        mx = max(x["m"] for x in rows) or 1
        for i, x in enumerate(rows):
            y = ty + 60 + i * 28
            dd = date.fromisoformat(x["date"])
            c.text(MX, y, f"{dd.month}/{dd.day} {swim.WEEKDAYS[dd.weekday()]}  {x['time']}", size=10, color=TXT2)
            bw = 180 * x["m"] / mx
            c.box(MX + 150, y - 5, bw, 10, WATER if i == 0 else DEEP, r=5)
            c.text(MX + 150 + bw + 10, y, f"{x['m']:,}m", size=10.5, weight="bold")
            c.text(MX + 470, y, f"{x['time_min']}분", size=10, color=TXT2, ha="right")
            c.text(MX + 570, y, x["pace100"], size=10.5, weight="bold", ha="right")
            c.text(MX + 650, y, str(x["avg_hr"]) if x.get("avg_hr") else "-", size=10, color=TXT2, ha="right")
            spl_col = TXT2
            if x.get("spl") and ef.get("target"):
                spl_col = GOOD if x["spl"] <= ef["target"] else (WARN if x["spl"] > ef["target"] + 2 else TXT2)
            c.text(MX + 735, y, str(x["spl"]) if x.get("spl") else "-", size=10, color=spl_col, ha="right")
            c.text(W - MX, y, f"{x['kcal']:,}" if x.get("kcal") else "-", size=10, color=MUTED, ha="right")
    else:
        c.text(W / 2, ty + 100, "최근 14일 수영 기록이 없습니다", size=11, color=MUTED, ha="center")

    # ---- 연료 · 목표 ----
    fy = 1204
    c.hline(fy)
    fuel = f"{'내일' if evening else '오늘'} 섭취 {diet['target_kcal']:,} kcal  ·  단백질 {diet['protein_g']}g"
    fuel += f"  ·  아침 {diet['split']['아침']} / 점심 {diet['split']['점심']} / 저녁 {diet['split']['저녁']}"
    c.text(MX, fy + 26, "FUEL", size=8.5, color=GOLD, weight="bold")
    c.text(MX + 44, fy + 26, fuel, size=10, color=TXT2)
    goal = f"최근 7일 소모 {v['kcal_last7']:,} kcal · {v['min_last7']}분"
    if diet.get("to_goal_kg") is not None:
        goal += f"  ·  목표 체중까지 {diet['to_goal_kg']}kg (약 {diet['weeks_to_goal']}주)"
    c.text(MX, fy + 50, "GOAL", size=8.5, color=GOLD, weight="bold")
    c.text(MX + 44, fy + 50, goal, size=10, color=TXT2)
    c.text(W / 2, fy + 84, MOTTOS[d.toordinal() % len(MOTTOS)], size=10.5, color=MUTED, ha="center", style="italic")

    buf = io.BytesIO()
    c.fig.savefig(buf, format="png", facecolor=BG)
    plt.close(c.fig)
    return buf.getvalue()
