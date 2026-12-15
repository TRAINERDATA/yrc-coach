"""수영 코치 (체중 감량 + 유산소). 분석 요약 · 훈련 처방 · 식단 · 브리핑 글.

핵심 지표
- 주간 수영 거리(m), 세션 수, 100m 페이스, 25m당 스트로크(효율), 심박, 소모 칼로리
- 핵심 과제 = 스트로크 효율 (같은 거리를 더 적은 스트로크로): 러닝의 케이던스에 해당
- 식단: Mifflin-St Jeor 기초대사량 × 활동계수 + 운동 소모 → 하루 목표 = 유지 - 500kcal (최소 1,400)
"""
from __future__ import annotations

import statistics
from datetime import date, datetime, timedelta

from . import db

POOL_M = 25
WEEKDAYS = ["월", "화", "수", "목", "금", "토", "일"]


def pace100_str(sec_per_100):
    if not sec_per_100:
        return "-"
    m, s = divmod(int(round(sec_per_100)), 60)
    return f"{m}'{s:02d}\""


def _day(w):
    return datetime.fromisoformat(w["start"]).date()


def _mean(xs):
    xs = [x for x in xs if x is not None]
    return round(sum(xs) / len(xs), 1) if xs else None


def _pace100(w):
    m = w["distance_km"] * 1000
    return w["duration_s"] / (m / 100) if m and w.get("duration_s") else None


def _spl(w):  # strokes per length (25m)
    m = w["distance_km"] * 1000
    return w["strokes"] / (m / POOL_M) if w.get("strokes") and m else None


# ---------------- 분석 ----------------
def build_summary(user: dict, today: date | None = None) -> dict:
    from . import config
    today = today or config.local_today()  # 서버 시간대와 무관하게 한국 날짜
    max_hr = user.get("max_hr") or (220 - (user.get("age") or 30))
    sessions = db.workouts_since(user["id"], 56, sport="swim")

    def in_range(a, b):
        # 오늘 한 수영도 바로 집계되도록 오늘을 포함한다: (7, 0) = 오늘 포함 최근 7일
        lo, hi = today - timedelta(days=a - 1), today - timedelta(days=b - 1)
        return [w for w in sessions if lo <= _day(w) < hi]

    last7, prev7, last28, last14, prev14 = in_range(7, 0), in_range(14, 7), in_range(28, 0), in_range(14, 0), in_range(28, 14)
    m7 = round(sum(w["distance_km"] for w in last7) * 1000)
    m_prev7 = round(sum(w["distance_km"] for w in prev7) * 1000)
    m28 = round(sum(w["distance_km"] for w in last28) * 1000)
    chronic = m28 / 4
    prev21_m = m28 - m7
    acwr = round(m7 / chronic, 2) if (chronic >= 500 and prev21_m >= 500) else None
    kcal7 = round(sum(w.get("energy_kcal") or 0 for w in last7))
    min7 = round(sum(w.get("duration_s") or 0 for w in last7) / 60)

    recent = []
    for w in sorted(last14, key=lambda x: x["start"], reverse=True)[:8]:
        p100, spl = _pace100(w), _spl(w)
        recent.append({
            "date": w["start"][:10], "time": w["start"][11:16], "m": round(w["distance_km"] * 1000),
            "time_min": round((w.get("duration_s") or 0) / 60), "pace100": pace100_str(p100), "pace100_s": round(p100) if p100 else None,
            "avg_hr": round(w["avg_hr"]) if w.get("avg_hr") else None, "spl": round(spl, 1) if spl else None,
            "swolf": round(p100 / 4 + spl) if (p100 and spl) else None, "kcal": round(w["energy_kcal"]) if w.get("energy_kcal") else None,
        })
    yesterday = [r for r in recent if r["date"] == (today - timedelta(days=1)).isoformat()]
    today_sessions = [r for r in recent if r["date"] == today.isoformat()]

    p_recent = _mean([_pace100(w) for w in last14])
    p_prev = _mean([_pace100(w) for w in prev14])
    spl_recent = _mean([_spl(w) for w in last14])
    spl_prev = _mean([_spl(w) for w in prev14])
    hr_recent = _mean([w.get("avg_hr") for w in last14])

    flags = []
    if acwr and acwr > 1.5:
        flags.append(f"훈련량 급증 (평소의 {round(acwr * 100)}%)")
    streak = 0
    d = today - timedelta(days=1)
    days = {_day(w) for w in sessions}
    while d in days:
        streak += 1
        d -= timedelta(days=1)
    if streak >= 6:
        flags.append(f"{streak}일 연속 수영")
    readiness = "caution" if flags else "good"

    weeks = []
    monday = today - timedelta(days=today.weekday())
    for i in range(7, -1, -1):
        ws = monday - timedelta(weeks=i)
        we = ws + timedelta(days=7)
        km = sum(w["distance_km"] for w in sessions if ws <= _day(w) < we)
        weeks.append({"label": f"{ws.month}/{ws.day}", "m": round(km * 1000)})

    # 인터벌: 바퀴 샘플이 있는 최근 세션들 (최신순)
    import json as _json
    from . import intervals as _iv
    iv_sessions = []
    for w in sorted(last28, key=lambda x: x["start"], reverse=True):
        raw = w.get("raw")
        if isinstance(raw, str):
            try:
                raw = _json.loads(raw)
            except ValueError:
                raw = None
        laps = (raw or {}).get("laps") if isinstance(raw, dict) else None
        if not laps:
            continue
        lap_m = round(w["distance_km"] * 1000 / len(laps) / 12.5) * 12.5 or POOL_M
        a = _iv.analyze(laps, lap_m if 20 <= lap_m <= 55 else POOL_M)
        if a:
            iv_sessions.append(dict(a, date=w["start"][:10], time=w["start"][11:16]))
    iv = None
    if iv_sessions:
        last_iv = iv_sessions[0]
        prev_iv = next((x for x in iv_sessions[1:] if x["rep_m"] == last_iv["rep_m"]), None)
        iv = {"last": last_iv, "prev": prev_iv, "next": _iv.prescribe(last_iv, today.toordinal()),
              "lines": _iv.analysis_lines(last_iv, prev_iv)}

    return {
        "intervals": iv,
        "sport": "swim", "date": today.isoformat(), "weekday": WEEKDAYS[today.weekday()],
        "user": {k: user.get(k) for k in ("name", "goal", "weekly_days", "age", "weight_kg", "height_cm", "sex", "target_weight_kg", "activity", "diet_notes")} | {"max_hr": max_hr},
        "volume": {"last7_m": m7, "prev7_m": m_prev7, "last28_m": m28, "sessions_last7": len(last7), "sessions_last28": len(last28),
                   "acwr": acwr, "kcal_last7": kcal7, "min_last7": min7, "longest_last28_m": round(max((w["distance_km"] for w in last28), default=0) * 1000)},
        "trend": {"pace100_last14": pace100_str(p_recent), "pace100_prev14": pace100_str(p_prev), "pace100_last14_s": p_recent, "pace100_prev14_s": p_prev,
                  "spl_last14": spl_recent, "spl_prev14": spl_prev, "hr_last14": hr_recent},
        "recovery": {"flags": flags, "readiness": readiness, "today": {}, "baseline30d": {}},
        "yesterday_sessions": yesterday, "today_sessions": today_sessions, "recent_sessions": recent, "streak_days": streak,
        "charts": {"weeks": weeks},
        "fitness": {"max_hr": max_hr, "fat_zone": (round(max_hr * 0.60), round(max_hr * 0.75)), "aerobic_zone": (round(max_hr * 0.70), round(max_hr * 0.80))},
        "data_points": {"sessions_56d": len(sessions)},
    }


# ---------------- 식단 ----------------
def diet_plan(summary: dict) -> dict:
    u, v = summary["user"], summary["volume"]
    w, h, age, sex = u.get("weight_kg"), u.get("height_cm"), u.get("age") or 30, (u.get("sex") or "M").upper()
    act = {"sedentary": 1.3, "light": 1.45, "active": 1.6}.get(u.get("activity") or "sedentary", 1.3)
    out = {"personalized": bool(w and h)}
    if w and h:
        bmr = 10 * w + 6.25 * h - 5 * age + (5 if sex == "M" else -161)
        exercise_kcal_day = (v.get("kcal_last7") or 0) / 7
        tdee = bmr * act + exercise_kcal_day
        target = max(1400, round((tdee - 500) / 10) * 10)
        protein = round(w * 1.6)
        fat = round(target * 0.25 / 9)
        carbs = max(120, round((target - protein * 4 - fat * 9) / 4))
        out.update({"bmr": round(bmr), "tdee": round(tdee), "target_kcal": target, "protein_g": protein, "fat_g": fat, "carbs_g": carbs,
                    "exercise_kcal_day": round(exercise_kcal_day)})
        if u.get("target_weight_kg"):
            gap = round(w - u["target_weight_kg"], 1)
            out["to_goal_kg"] = gap
            out["weeks_to_goal"] = round(gap / 0.5) if gap > 0 else 0  # 주 0.5kg
    else:
        out.update({"target_kcal": 1800, "protein_g": 120, "fat_g": 50, "carbs_g": 210})
    # 점심이 구내식당처럼 고정 칼로리면 아침·저녁에서 나머지를 배분
    notes_txt = (u.get("diet_notes") or "")
    lunch_fixed = None
    if "구내" in notes_txt or "외식" in notes_txt or "고정" in notes_txt:
        import re
        m = re.search(r"(\d{3,4})\s*kcal", notes_txt)
        lunch_fixed = int(m.group(1)) if m else 1000
    target = out["target_kcal"]
    if lunch_fixed:
        rest = max(700, target - lunch_fixed)
        bk, dn = round(rest * 0.42 / 10) * 10, round(rest * 0.58 / 10) * 10
        out["split"] = {"아침": bk, "점심": lunch_fixed, "저녁": dn}
    else:
        out["split"] = {"아침": round(target * 0.28 / 10) * 10, "점심": round(target * 0.37 / 10) * 10, "저녁": round(target * 0.35 / 10) * 10}
    bk, dn = out["split"]["아침"], out["split"]["저녁"]

    def bk_menu(i):
        base = ["삶은 계란 2 + 바나나 1 + 우유 200ml", "그릭요거트 150g + 견과 한 줌 + 사과", "오트밀 40g + 우유 + 계란 1",
                "두유 1팩 + 삶은 계란 2 + 방울토마토", "통밀식빵 1장 + 계란 2 스크램블", "프로틴 쉐이크 + 바나나", "그릭요거트 + 블루베리 + 계란 1"][i]
        return base + ("" if bk >= 400 else " (양 조금 줄이기)") + f" ≈{bk}kcal"

    def dn_menu(i):
        rice = "잡곡밥 1/3공기" if dn < 550 else ("잡곡밥 1/2공기" if dn < 700 else "잡곡밥 2/3공기")
        base = [f"닭가슴살 150g + 샐러드 + {rice}", f"두부 200g + 구운 고등어 + 나물 + 미역국", f"소고기 살코기 130g + 채소볶음 + {rice}",
                f"연어 130g + 샐러드 + 고구마 100g", f"돼지 안심 130g + 구운 채소 + {rice}", f"두부김치(기름 적게) + 계란 1 + 된장국",
                f"닭가슴살 200g + 양배추 + 감자 1개"][i]
        return base + f" ≈{dn}kcal"

    lunch = (f"구내식당 ≈{lunch_fixed}kcal · 밥 2/3 · 국물은 건더기만 · 튀김 1개 이하 · 단백질 반찬 먼저"
             if lunch_fixed else "잡곡밥 2/3 + 단백질 반찬 + 나물 2가지 (국물은 건더기만)")
    idx = date.fromisoformat(summary["date"]).toordinal() % 7
    out["meals"] = {"아침": bk_menu(idx), "점심": lunch, "저녁": dn_menu(idx)}
    out["notes"] = [
        "아침 수영 전: 바나나 1개 또는 꿀물 (공복은 40분 넘으면 힘 빠짐), 나머지 아침은 수영 후",
        "수영 직후 30분 내 단백질 20g (우유·계란·프로틴) — 근손실 없이 살 빼는 핵심",
        "저녁 수영 후 폭식 주의: 저녁을 수영 전에 가볍게 먹고, 후에는 단백질 위주 소량",
        "물 하루 2L 이상. 수영은 땀이 안 보여도 탈수됩니다",
        "구내식당 국·찌개는 건더기만. 국물 한 그릇이 200kcal에 나트륨 폭탄",
        "주 0.5~0.7kg 감량이 정상 속도. 더 빠르면 근육이 빠지고 요요가 옵니다",
    ]
    return out


# ---------------- 훈련 처방 ----------------
def session_plan(summary: dict) -> dict:
    """아침/저녁 두 세션. 체중 감량 목적: 대부분 심박 60~75% 지속 + 주 2회 인터벌."""
    today = date.fromisoformat(summary["date"])
    wd = today.weekday()
    v, t = summary["volume"], summary["trend"]
    fz = summary["fitness"]["fat_zone"]
    notes = f"{summary['user'].get('diet_notes') or ''} {summary['user'].get('goal') or ''}"
    n28 = v["sessions_last28"]
    # 최근 4주에 10회 이상, 회당 평균 1,000m 이상이면 메모에 '초보'가 남아 있어도 일반 세트로 올린다
    graduated = n28 >= 10 and v["last28_m"] / n28 >= 1000
    beginner = not graduated and ("초보" in notes or "처음" in notes or n28 < 6)
    if v["sessions_last28"]:
        base_m = max(600, min(2500, round((v["last28_m"] / max(v["sessions_last28"], 1)) / 100) * 100))
    else:
        base_m = 700 if beginner else 1000
    p100 = t.get("pace100_last14_s")
    easy_p = pace100_str(p100 + 15) if p100 else "편한 페이스"
    fast_p = pace100_str(p100 - 10) if p100 else "조금 빠르게"
    readiness = summary["recovery"]["readiness"]
    rest_note = "25m마다 15~20초 쉬어도 OK" if beginner else "가능한 쉬지 않고"

    am = f"지속 40~45분 · 자유형 50/평영 50 교대 · 총 {base_m}m ({rest_note}) · 심박 {fz[0]}~{fz[1]} (대화 가능)"
    if beginner:
        pm_by_day = {
            0: f"인터벌 · 몸풀기 100m + 자유형 25m×10 ({fast_p}, 쉬기 20초) + 평영 25m×6 + 정리 100m",
            1: f"지속 · 평영 위주 {base_m + 100}m · 50m마다 15초 쉬기 · 편하게 오래",
            2: f"자유형 집중 · 50m×8 (쉬기 30초) + 평영 200m 정리 · 호흡 2번에 1번",
            3: "기술 · 킥판 25m×8 + 한 팔 자유형 25m×6 + 평영 글라이드(킥 후 1초 멈춤) 25m×8",
            4: f"지속 · {base_m + 200}m · 100m마다 20초 쉬기 · 후반 100m만 {fast_p}",
            5: f"장거리 · {round(base_m * 1.4 / 100) * 100}m 자유형/평영 교대 · 쉬는 시간 포함 50분 · 심박 {fz[0]}~{fz[1]}",
            6: "휴식 · 어깨·등 스트레칭 10분",
        }
    else:
        pm_by_day = {
            0: f"인터벌 · 워밍업 200m + 자유형 100m×8 ({fast_p}, 휴식 20초) + 평영 200m 쿨다운",
            1: f"지속 · 자유형/평영 자유롭게 {base_m + 200}m 쉬지 않고 · {easy_p} 페이스",
            2: "피라미드 · 100-200-300-200-100m 자유형 (휴식 30초) + 평영 200m",
            3: "기술 · 킥판 25m×8 + 캐치업 드릴 25m×8 + 평영 글라이드 25m×8 (효율 훈련)",
            4: f"지속 · {base_m + 400}m 한 번에 · 후반 200m 만 {fast_p}",
            5: f"장거리 · {round(base_m * 1.5 / 100) * 100}m 자유형/평영 교대 · 심박 {fz[0]}~{fz[1]}",
            6: "휴식 · 가벼운 스트레칭. 수영은 어깨 회복이 중요합니다",
        }
    pm = pm_by_day[wd]
    if readiness != "good":
        am = f"가볍게 30분 · 평영 위주 {max(500, base_m - 300)}m · 심박 {fz[0]} 이하"
        pm = "휴식 또는 스트레칭 (훈련량이 평소보다 많아서 하루는 쉬는 게 낫습니다)"
    if wd == 6:
        am = "휴식 (주 1회는 완전히 쉬어야 지방 연소 호르몬이 회복됩니다)"

    # --- 최근 기록 기반 조정 (고정 로테이션 위에 덮어쓰기) ---
    adjust = []
    # 고강도 = 평균 심박이 최대심박의 82% 이상 (인터벌을 자주 하는 사람의 평소 세션까지 막지 않도록)
    hard_hr = (summary["fitness"].get("max_hr") or fz[1] / 0.75) * 0.82
    yesterday_hard = any((y.get("avg_hr") or 0) >= hard_hr for y in summary.get("yesterday_sessions") or [])
    nxt = (summary.get("intervals") or {}).get("next")
    if nxt and readiness == "good" and pm.startswith(("인터벌", "자유형 집중", "피라미드")):
        pm = nxt["text"]  # 지난 인터벌 결과로 짠 세트
    load_high = (v.get("acwr") or 0) > 1.3  # 횟수가 아니라 평소 대비 급증 여부로 판단 (매일 수영하는 사람을 막지 않도록)
    improving = bool(t.get("pace100_last14_s") and t.get("pace100_prev14_s")
                     and t["pace100_last14_s"] <= t["pace100_prev14_s"] - 3)
    if readiness == "good" and pm.startswith("인터벌"):
        if yesterday_hard:
            pm = f"지속 · 자유형/평영 교대 {base_m + 100}m · 심박 {fz[0]}~{fz[1]} (전날 강도가 높아 인터벌 대신 지속)"
            adjust.append("전날 심박이 높아 인터벌 보류")
        elif load_high:
            pm = f"지속 · 자유형 {base_m + 100}m 쉬지 않고 · 심박 {fz[0]}~{fz[1]} (최근 훈련량이 많아 인터벌 한 번 줄임)"
            adjust.append("훈련량이 평소보다 급증 → 인터벌 보류")
        elif improving and not beginner and not nxt:
            pm = pm.replace("100m×8", "100m×10")
            adjust.append("최근 2주 페이스 향상 → 인터벌 2세트 추가")
    if readiness == "good" and yesterday_hard and not pm.startswith(("인터벌", "지속", "장거리")) and wd != 6:
        adjust.append("전날 강도 높음 → 대화 가능한 강도 유지")
        am = f"지속 · 편한 페이스 {max(500, base_m - 200)}m · 심박 {fz[0]} 이하 (전날 고강도)"

    week_lines = []
    for d in range(wd + 1, 7):
        week_lines.append(f"{WEEKDAYS[d]} " + pm_by_day[d].split(" · ")[0])
    return {"am": am, "pm": pm, "week_lines": week_lines, "base_m": base_m, "fat_zone": fz, "beginner": beginner,
            "adjust": adjust, "interval_today": pm.startswith("인터벌")}


def tomorrow_summary(summary: dict) -> dict:
    """저녁 브리핑용: 날짜만 내일로 바꾼 요약 (계획·식단 로테이션에 사용).
    내일 기준 '어제'는 오늘이므로 어제 세션 자리에 오늘 세션을 넣는다."""
    s = dict(summary)
    t = date.fromisoformat(summary["date"]) + timedelta(days=1)
    s["date"], s["weekday"] = t.isoformat(), WEEKDAYS[t.weekday()]
    s["yesterday_sessions"] = summary.get("today_sessions") or []
    return s


def efficiency_plan(summary: dict) -> dict:
    """스트로크 효율 (25m당 스트로크). 자유형 초보 22~25 → 목표 18 이하."""
    t = summary["trend"]
    spl, prev = t.get("spl_last14"), t.get("spl_prev14")
    if not spl:
        return {"spl": None}
    target = max(16, round(spl - 1))
    delta = round(spl - prev, 1) if prev else None
    status = "좋아지는 중" if (delta is not None and delta <= -0.5) else ("나빠짐" if (delta is not None and delta >= 0.5) else "유지")
    tips = [
        "손 입수 후 앞으로 쭉 뻗어 글라이드 한 박자. 조급하게 젓지 않기",
        "머리를 물속에 두고 시선은 바닥 45도. 고개 들면 하체가 가라앉아 스트로크가 늘어요",
        "평영은 킥 후 '글라이드 1-2초' 세고 다음 스트로크. 팔은 작게, 킥으로 나가기",
        "자유형 롤링: 어깨를 좌우로 굴리며 팔을 멀리 뻗기. 손끝은 물 아래로 잡아당기기",
        "25m마다 스트로크 세기. 숫자를 알면 저절로 줄어듭니다",
    ]
    return {"spl": spl, "prev": prev, "target": target, "delta": delta, "status": status,
            "tip": tips[date.fromisoformat(summary["date"]).toordinal() % len(tips)]}


# ---------------- 브리핑 글 ----------------
def plan_steps(text: str) -> tuple:
    """세트 문장을 (제목, [단계]) 로 나눈다. ' · ' 가 큰 구분, ' + ' 가 세트 안의 순서."""
    parts = [p.strip() for p in text.split(" · ") if p.strip()]
    if not parts:
        return "", []
    title, rest = parts[0], parts[1:]
    paren = ""
    if " (" in title and title.endswith(")"):
        title, paren = title.split(" (", 1)
        paren = paren[:-1]
    steps = [x.strip() for p in rest for x in p.split(" + ") if x.strip()]
    if paren:
        steps.insert(0, paren)
    return title, steps


def clip(s: str, width: int) -> str:
    """화면 폭 기준 자르기 (한글 2칸, 그 외 1칸)."""
    n = 0
    for i, ch in enumerate(s):
        n += 2 if ord(ch) > 0x2E7F else 1
        if n > width:
            return s[:i].rstrip() + "…"
    return s


def interval_lines(summary: dict, with_next: bool = True) -> list:
    """브리핑 글의 인터벌 구역. 인터벌 기록이 없으면 빈 목록."""
    iv = summary.get("intervals")
    if not iv:
        return []
    a = iv["last"]
    L = [f"▍인터벌 분석 · {int(a['date'][5:7])}/{int(a['date'][8:10])}"] + iv["lines"]
    if with_next:
        n = iv["next"]
        L += ["", f"▍다음 인터벌 · {n['method']} 방식", f"워밍업 {n['warmup_m']}m → {n['main']} → 쿨다운 100m",
              f"규칙: {n['rule']}", f"이유: {n['why']}", f"대안 · {n['alt']}"]
    return L


def score(summary: dict) -> dict:
    """훈련 점수 (0~100) 와 구성 요소. 각 요소도 0~100."""
    v, t, u = summary["volume"], summary["trend"], summary["user"]
    parts = []
    goal_days = u.get("weekly_days") or 4
    parts.append(("꾸준함", min(100, round(v["sessions_last7"] / goal_days * 100)), f"최근 7일 {v['sessions_last7']}회 / 목표 {goal_days}회"))
    acwr = v.get("acwr")
    if acwr:
        bal = 100 if 0.8 <= acwr <= 1.3 else max(30, round(100 - abs(acwr - (0.8 if acwr < 0.8 else 1.3)) * 140))
        parts.append(("훈련량 균형", bal, f"평소의 {round(acwr * 100)}%"))
    if t.get("pace100_last14_s") and t.get("pace100_prev14_s"):
        d = t["pace100_last14_s"] - t["pace100_prev14_s"]
        parts.append(("페이스 추세", max(30, min(100, round(75 - d * 2.5))), f"2주 평균 {'-' if d < 0 else '+'}{abs(round(d))}초"))
    if t.get("spl_last14") and t.get("spl_prev14"):
        d = t["spl_last14"] - t["spl_prev14"]
        parts.append(("스트로크 효율", max(30, min(100, round(75 - d * 12))), f"25m당 {t['spl_last14']}"))
    iv = summary.get("intervals")
    if iv:
        a = iv["last"]
        parts.append(("인터벌 페이스 유지", max(30, min(100, round(100 - max(0, a["fade_pct"]) * 3 - a["cv_pct"] * 2))),
                      f"후반 {'+' if a['fade_s'] >= 0 else ''}{round(a['fade_s'])}초"))
    total = round(sum(p[1] for p in parts) / len(parts)) if parts else 0
    if summary["recovery"]["readiness"] != "good":
        total = min(total, 69)
    label = "최적" if total >= 85 else ("좋음" if total >= 70 else ("보통" if total >= 55 else "주의"))
    return {"total": total, "label": label, "parts": [{"name": n, "value": val, "note": note} for n, val, note in parts]}


def _session_line(y: dict) -> str:
    s = f"{y['m']:,}m · {y['time_min']}분 · 100m {y['pace100']}"
    if y.get("avg_hr"):
        s += f" · ♥{y['avg_hr']}"
    if y.get("spl"):
        s += f" · {y['spl']}스트로크"
    if y.get("kcal"):
        s += f" · {y['kcal']}kcal"
    return s


def _plan_lines(tag: str, text: str) -> list:
    title, steps = plan_steps(text)
    numbered = len(steps) > 1 and title in ("인터벌", "피라미드", "기술", "자유형 집중")
    out = [f"{tag}  {title}"]
    for i, st in enumerate(steps):
        out.append(f"   {i + 1}. {st}" if numbered else f"   · {st}")
    return out


def briefing_text(summary: dict, mode: str = "morning") -> str:
    v, r = summary["volume"], summary["recovery"]
    d = summary["date"]
    md = f"{int(d[5:7])}/{int(d[8:10])} ({summary['weekday']})"
    ef = efficiency_plan(summary)
    L = []

    if mode == "evening":
        tm = tomorrow_summary(summary)
        sp, diet = session_plan(tm), diet_plan(tm)
        L.append(f"🌙 {md} EVENING BRIEF")
        L.append("")
        L.append("▍오늘 기록")
        ts = summary.get("today_sessions") or []
        if ts:
            L += [_session_line(y) for y in ts[:2]]
        else:
            L.append("아직 들어온 수영 기록이 없습니다 (단축어 전송 후 반영)")
        L.append("")
        ivl = interval_lines(summary, with_next=False)
        if ivl and summary["intervals"]["last"]["date"] == d:
            L += ivl + [""]
        L.append("▍내일의 세트")
        L += _plan_lines("AM", sp["am"]) + _plan_lines("PM", sp["pm"])
        if sp.get("adjust"):
            L.append("조정: " + " / ".join(sp["adjust"]))
        if ef.get("spl"):
            L.append(f"🏊 효율 {ef['spl']} → 목표 {ef['target']}스트로크/25m · 첫 100m는 스트로크 세면서")
        L.append("")
        L.append(f"🍽 내일 {diet['target_kcal']:,}kcal · 아침 {diet['split']['아침']} / 점심 {diet['split']['점심']} / 저녁 {diet['split']['저녁']}")
        L.append(f"최근 7일 {v['last7_m']:,}m · {v['kcal_last7']:,}kcal")
        return "\n".join(L)

    sp, diet = session_plan(summary), diet_plan(summary)
    ready = {"good": "READY", "caution": "EASY DAY", "rest": "REST"}[r["readiness"]]
    _t = date.fromisoformat(d)
    _mon = _t - timedelta(days=_t.weekday())
    _active = {x["date"] for x in (summary.get("recent_sessions") or [])}
    n_week = sum(1 for i in range(7) if (_mon + timedelta(days=i)).isoformat() in _active)
    sc = score(summary)
    status = f"훈련 점수 {sc['total']} ({sc['label']}) · {ready} · 이번 주 {n_week}/7일"
    if (summary.get("streak_days") or 0) >= 2:
        status += f" · {summary['streak_days']}일 연속"
    if r["flags"]:
        status += f" · {r['flags'][0]}"
    L.append(f"🏊 {md} SWIM BRIEF")
    L.append(status)
    L.append("")
    ys = summary.get("yesterday_sessions") or []
    if ys:
        L.append("▍어제")
        L += [_session_line(y) for y in ys[:2]]
        L.append("")
    elif summary["data_points"]["sessions_56d"] == 0:
        L.append("아직 수영 기록이 없습니다. 단축어가 데이터를 보내면 여기에 나옵니다")
        L.append("")
    L.append("▍오늘의 세트")
    L += _plan_lines("AM", sp["am"]) + _plan_lines("PM", sp["pm"])
    if sp.get("adjust"):
        L.append("조정: " + " / ".join(sp["adjust"]))
    L.append("")
    ivl = interval_lines(summary)
    if ivl:
        L += ivl + [""]
    L.append("▍포커스")
    if ef.get("spl"):
        trend = f" ({'+' if ef['delta'] >= 0 else ''}{ef['delta']})" if ef.get("delta") is not None else ""
        L.append(f"효율 {ef['spl']}{trend} → 목표 {ef['target']}스트로크/25m · {ef['status']}")
        L.append(ef["tip"])
    elif sp.get("beginner"):
        L.append("효율 기록 대기 중. 거리보다 물에서 편해지기. 숨이 차면 바로 쉬고 평영으로 바꿔도 됩니다")
    else:
        L.append("효율 기록 대기 중. 25m마다 스트로크 수를 세어 보세요")
    L.append("")
    m = diet["meals"]
    L.append(f"🍽 {diet['target_kcal']:,}kcal · 단백질 {diet['protein_g']}g" + ("" if diet["personalized"] else " (기본값)"))
    L.append(f"아침 {m['아침']}")
    L.append(f"점심 {m['점심']}")
    L.append(f"저녁 {m['저녁']}")
    L.append("")
    tail = f"최근 7일 {v['last7_m']:,}m · {v['min_last7']}분 · {v['kcal_last7']:,}kcal"
    if diet.get("to_goal_kg") is not None:
        tail += f" · 목표까지 {diet['to_goal_kg']}kg"
    L.append(tail)
    if sp["week_lines"]:
        L.append("남은 주: " + " · ".join(sp["week_lines"]))
    return "\n".join(L)


def recap_text(summary: dict, session: dict) -> str:
    """수영 직후 단축어를 실행하면 바로 보내는 짧은 기록 확인 글."""
    v, t = summary["volume"], summary["trend"]
    d = session["date"]
    L = [f"✅ 수영 기록 반영 · {int(d[5:7])}/{int(d[8:10])} ({summary['weekday']}) {session['time']}", _session_line(session)]
    cmp = []
    avg = t.get("pace100_last14_s")
    if avg and session.get("pace100_s"):
        diff = round(session["pace100_s"] - avg)
        cmp.append("페이스 2주 평균과 같음" if diff == 0 else f"페이스 2주 평균보다 {abs(diff)}초 {'빠름' if diff < 0 else '느림'}")
    if t.get("spl_last14") and session.get("spl"):
        diff = round(session["spl"] - t["spl_last14"], 1)
        if diff:
            cmp.append(f"스트로크 {'+' if diff > 0 else ''}{diff}")
    if cmp:
        L.append(" · ".join(cmp))
    L.append(f"최근 7일 {v['last7_m']:,}m · {v['sessions_last7']}회")
    iv = summary.get("intervals")
    if iv and iv["last"]["date"] == session["date"] and iv["last"]["time"][:2] == session["time"][:2]:
        L += [""] + interval_lines(summary) + [""]
    sp = session_plan(tomorrow_summary(summary))
    L.append(f"내일: AM {plan_steps(sp['am'])[0]} / PM {plan_steps(sp['pm'])[0]}")
    return "\n".join(L)
