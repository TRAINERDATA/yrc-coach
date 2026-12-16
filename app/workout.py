"""다음 수영 때 할 훈련을 처음부터 끝까지 순서대로 짠다.

목표 시간은 본인의 최근 인터벌 기록(50m·100m 반복의 보통 시간)에서 가져온다.
훈련 종류는 수영을 한 번 할 때마다 다음 것으로 넘어간다 (요일과 무관: 며칠 쉬어도 순서가 밀리지 않는다).

 1. 50m 반복   - USRPT 방식: 짧은 거리를 정한 시간에 맞춰 반복. 시간을 못 지키면 거기서 끝낸다
 2. 100m 반복  - CSS 방식: 조금 긴 거리를 같은 시간으로, 짧게 쉬며 반복해 지구력을 올린다
 3. 기술 + 편하게 - 회복하면서 자세(글라이드, 캐치)를 다듬는다
 4. 피라미드   - 50-100-150-100-50 으로 거리를 올렸다 내린다
 5. 디센딩     - 3개를 한 묶음으로 점점 빠르게. 속도 조절 감각을 만든다
 6. 길게 한 번  - 쉬지 않고 오래. 지방 연소와 기초 지구력
"""
from __future__ import annotations

from .intervals import dur_str

CYCLE = ["speed50", "css100", "tech", "pyramid", "descend", "long"]


def _r5(x: float) -> int:
    return int(round(x / 5.0) * 5)


def abilities(summary: dict) -> dict:
    """최근 기록에서 뽑은 기준 시간. 인터벌 기록이 없으면 세션 평균 페이스로 어림한다."""
    iv = summary.get("intervals") or {}
    t50 = t100 = rest = None
    held50 = held100 = None
    n50 = n100 = None
    for a in iv.get("sessions") or []:  # 최신순
        d50, d100 = a["by_dist"].get(50), a["by_dist"].get(100)
        if d50 and t50 is None:
            t50, held50, n50 = d50["median_s"], d50["held"], d50["n"]
            rest = rest or d50["rest_s"]
        if d100 and t100 is None:
            t100, held100, n100 = d100["median_s"], d100["held"], d100["n"]
            rest = rest or d100["rest_s"]
    measured = t50 is not None or t100 is not None
    pace = (summary.get("trend") or {}).get("pace100_last14_s")
    if t50 is None:
        # 100m 기록만 있으면 그 절반보다 조금 빠르게, 아무것도 없으면 세션 평균(휴식 포함)의 약 85%
        t50 = round(t100 / 2 * 0.95) if t100 else (round(pace * 0.85 / 2) if pace else 65)
    if t100 is None:
        t100 = round(t50 * 2 * 1.08)
    return {"t50": t50, "t100": t100, "easy100": round(t100 * 1.10), "rest": min(45, max(20, _r5(rest or 30))),
            "held50": held50, "held100": held100, "n50": n50, "n100": n100, "measured": measured}


def _step(tag, title, detail, m, sec):
    return {"tag": tag, "title": title, "detail": detail, "m": m, "sec": sec}


def pick_kind(summary: dict, ab: dict, recovery_after_hard: bool = True) -> tuple:
    """오늘 종류와 그 이유. 약점부터 고치고(시간이 흔들린 거리), 그 사이사이에 다른 방식을 섞는다."""
    from datetime import date, timedelta
    iv = (summary.get("intervals") or {}).get("sessions") or []
    if (summary.get("streak_days") or 0) >= 6:
        return "rest", f"{summary['streak_days']}일 연속 수영했습니다. 하루는 쉬어야 다음 훈련이 먹힙니다"
    if summary["recovery"]["readiness"] != "good":
        return "tech", (summary["recovery"]["flags"] or ["피로 신호"])[0] + " → 강한 세트 대신 기술 위주로"
    yesterday = (date.fromisoformat(summary["date"]) - timedelta(days=1)).isoformat()
    if recovery_after_hard and iv and iv[0]["date"] == yesterday:
        return "tech", "어제 인터벌을 했으니 오늘은 회복하는 날입니다"
    k = len(iv)
    if k == 0:
        return "speed50", None
    if k % 2 == 0:  # 약점 보완 차례
        if ab["held50"] is not True:
            return "speed50", None
        return ("css100" if ab["held100"] is not True else "descend"), None
    return ["css100", "pyramid", "descend", "long"][(k // 2) % 4], None


def build(summary: dict, recovery_after_hard: bool = True) -> dict:
    """recovery_after_hard=False: 날짜와 무관하게 '다음 본 훈련'을 짠다 (저녁 브리핑·직후 알림용)."""
    ab = abilities(summary)
    v = summary["volume"]
    t50, t100, easy, rest = ab["t50"], ab["t100"], ab["easy100"], ab["rest"]
    recent = [x["m"] for x in (summary.get("recent_sessions") or [])[:5] if x["m"] >= 300]
    base = min(2000, max(800, round((sum(recent) / len(recent) if recent else 900) * 1.05 / 100) * 100))
    kind, note = pick_kind(summary, ab, recovery_after_hard)
    warm = lambda m: _step("워밍업", f"{m}m", f"편하게 자유형, 쉬지 않고 (100m당 {dur_str(easy)} 정도)", m, m / 100 * easy)  # noqa: E731
    cool = _step("마무리", "100m", "아주 천천히. 평영이나 배영으로 풀어 주기", 100, easy * 1.15)
    drill = _step("자세 연습", "25m × 4", "캐치업: 한 손이 앞에서 기다렸다가 다른 손이 닿으면 젓기 · 쉬기 15초", 100, 4 * (t50 / 2 * 1.3 + 15))

    if kind == "rest":
        steps = [_step("휴식", "오늘은 쉬는 날", "어깨·등 스트레칭 10분. 그래도 물에 들어간다면 편하게 400m만", 0, 0)]
        name, method, goal = "휴식", "회복", "몸을 회복시키기"
        rules = ["잠을 충분히 자기", "물 2L 이상 마시기"]
    elif kind == "speed50":
        n = min(20, max(6, (base - 500) // 50))
        r = rest
        if ab["held50"] is False and ab["n50"]:
            n = min(n, max(6, ab["n50"]))  # 지난번에 시간이 흔들렸으면 개수를 늘리지 않는다
            how = "지난번엔 빠른 것과 느린 것 차이가 컸습니다. 개수는 그대로 두고 매번 같은 시간에 맞추는 게 목표"
        elif ab["held50"]:
            r = max(20, rest - 5)
            how = "지난번에 시간을 잘 지켰습니다. 쉬는 시간을 5초 줄입니다"
        else:
            how = "첫 기준을 만드는 날입니다. 무리하지 말고 같은 시간에 맞춰 보세요"
        steps = [warm(300), drill,
                 _step("메인", f"50m × {n}", f"한 개를 {dur_str(t50)} 안에 · 사이사이 {r}초 쉬기", 50 * n, n * (t50 + r)), cool]
        name, method, goal = "50m 반복", "USRPT 방식", how
        rules = [f"첫 2개는 일부러 2~3초 천천히 ({dur_str(t50 + 3)}). 처음에 달리면 뒤가 무너집니다",
                 f"{dur_str(t50 + 5)}보다 늦은 게 2번 연속 나오면 메인은 거기서 끝. 남은 건 편하게 수영",
                 "벽 차고 나갈 때 3초 글라이드, 숨은 3번 젓고 1번"]
    elif kind == "css100":
        n = min(10, max(4, (base - 500) // 100))
        r = rest
        if ab["held100"] is False and ab["n100"]:
            n = min(n, max(4, ab["n100"]))
            how = "지난번 100m는 뒤로 갈수록 느려졌습니다. 개수는 그대로, 처음을 천천히 시작해 끝까지 같은 시간으로"
        elif ab["held100"]:
            n = min(10, n + 1)
            how = "지난번 100m를 고르게 탔습니다. 1개 더 늘립니다"
        else:
            how = "100m를 같은 시간으로 여러 번 도는 연습입니다"
        steps = [warm(300),
                 _step("메인", f"100m × {n}", f"한 개를 {dur_str(t100)} 안에 · 사이사이 {r}초 쉬기", 100 * n, n * (t100 + r)),
                 _step("보조", "50m × 2", f"편하게 {dur_str(t50 + 8)} · 쉬기 30초", 100, 2 * (t50 + 38)), cool]
        name, method, goal = "100m 반복", "CSS 방식", how
        rules = [f"앞 50m를 {dur_str(t100 / 2 + 2)}로 누르고 시작하기. 뒤 50m가 앞보다 느려지지 않게",
                 "마지막 2개가 가장 힘들면 강도가 맞는 것. 첫 개부터 힘들면 너무 빠른 것",
                 f"{dur_str(t100 + 10)}보다 늦은 게 2번 연속이면 쉬는 시간을 15초 늘리기"]
    elif kind == "tech":
        steps = [warm(200),
                 _step("자세 연습 1", "25m × 4", "캐치업: 한 손이 앞에서 기다렸다가 다른 손이 닿으면 젓기 · 쉬기 20초", 100, 4 * (t50 / 2 * 1.3 + 20)),
                 _step("자세 연습 2", "25m × 4", "25m를 몇 번 저어서 가는지 세기. 매번 1번씩 줄여 보기 · 쉬기 20초", 100, 4 * (t50 / 2 * 1.2 + 20)),
                 _step("메인", "200m × 2", f"편하게 쉬지 않고 (100m당 {dur_str(easy)}) · 사이 1분 쉬기", 400, 2 * (2 * easy + 60)), cool]
        name, method, goal = "기술 + 편하게", "회복 수영", "숨이 차지 않는 강도로 자세만 신경 쓰는 날"
        rules = ["힘으로 젓지 말고 길게 뻗기. 옆 사람과 대화할 수 있는 숨", "머리는 물속, 시선은 바닥. 고개를 들면 다리가 가라앉습니다",
                 "빨리 가려고 하지 않기. 오늘은 기록을 보지 않습니다"]
    elif kind == "pyramid":
        t150 = round(t100 * 1.5 * 1.04)
        steps = [warm(300),
                 _step("메인", "50 - 100 - 150 - 100 - 50m", f"{dur_str(t50)} / {dur_str(t100)} / {dur_str(t150)} / {dur_str(t100)} / {dur_str(t50)} · 사이사이 {rest}초 쉬기",
                       450, 2 * t50 + 2 * t100 + t150 + 5 * rest),
                 _step("보조", "50m × 4", f"편하게 {dur_str(t50 + 8)} · 쉬기 30초", 200, 4 * (t50 + 38)), cool]
        name, method, goal = "피라미드", "피라미드 세트", "거리를 올렸다 내리면서 페이스 감각 만들기"
        rules = ["올라갈 때(50→150)는 참고, 내려올 때(150→50)는 조금씩 빠르게", "150m는 처음 50m를 일부러 천천히", "마지막 50m는 오늘 가장 빠르게"]
    elif kind == "descend":
        steps = [warm(300),
                 _step("메인", "50m × 3 을 3묶음", f"1번 {dur_str(t50 + 8)} → 2번 {dur_str(t50 + 2)} → 3번 {dur_str(max(30, t50 - 4))} · 쉬기 {rest}초, 묶음 사이 1분",
                       450, 9 * (t50 + rest) + 120),
                 _step("보조", "100m × 2", f"편하게 {dur_str(easy)} · 쉬기 40초", 200, 2 * (easy + 40)), cool]
        name, method, goal = "디센딩", "디센딩 세트", "같은 50m를 느리게·보통·빠르게 골라서 타는 연습"
        rules = ["1번은 정말 편하게. 여기서 빠르면 3번을 못 올립니다", "3번만 세게. 벽 차고 글라이드 길게", "묶음 사이 1분은 꼭 쉬기"]
    else:  # long
        m = max(300, min(600, round((base - 600) / 2 / 100) * 100))
        steps = [warm(200),
                 _step("메인", f"{m}m × 2", f"쉬지 않고 한 번에 (100m당 {dur_str(easy)}) · 사이 1분 30초 쉬기", 2 * m, 2 * (m / 100 * easy) + 90),
                 _step("보조", "50m × 4", f"조금 빠르게 {dur_str(t50)} · 쉬기 {rest}초", 200, 4 * (t50 + rest)), cool]
        name, method, goal = "길게 한 번", "지속 수영", "멈추지 않고 오래 가는 힘 (지방 연소 구간)"
        rules = ["숨이 찰 정도면 너무 빠른 것. 끝까지 같은 속도로", "힘들면 멈추지 말고 평영으로 바꿔서 계속", "25m마다 젓는 횟수가 늘지 않게 길게 뻗기"]

    total_m = sum(s["m"] for s in steps)
    minutes = round(sum(s["sec"] for s in steps) / 60 + (len(steps) - 1) * 0.5) if total_m else 0
    out = {"kind": kind, "name": name, "method": method, "goal": goal, "steps": steps, "total_m": total_m, "minutes": minutes,
           "rules": rules, "note": note, "measured": ab["measured"], "abilities": ab, "then": None}
    if recovery_after_hard and kind in ("tech", "rest"):
        nxt = build(summary, recovery_after_hard=False)  # 회복 다음에 할 본 훈련 미리 보기
        if nxt["kind"] not in ("tech", "rest"):
            main = next(x for x in nxt["steps"] if x["tag"] == "메인")
            out["then"] = f"{nxt['name']}: {main['title']} · {main['detail']}"
    return out


MARKS = "①②③④⑤⑥⑦"


def text_lines(w: dict) -> list:
    """텔레그램 글: 순서대로 따라 할 수 있게."""
    head = f"{w['name']} ({w['method']})"
    if w["total_m"]:
        head += f" · 총 {w['total_m']:,}m · 약 {w['minutes']}분"
    L = [head, f"목표: {w['goal']}"]
    if w.get("note"):
        L.append(f"※ {w['note']}")
    L.append("")
    for i, s in enumerate(w["steps"]):
        L.append(f"{MARKS[i]} {s['tag']}  {s['title']}")
        L.append(f"    {s['detail']}")
    L.append("")
    L.append("이렇게 하세요")
    L += [f"· {r}" for r in w["rules"]]
    if w.get("then"):
        L += ["", f"그다음 수영: {w['then']}"]
    if not w["measured"] and w["total_m"]:
        L.append("· 목표 시간은 어림값입니다. 인터벌 기록이 한 번 들어오면 본인 기록으로 바뀝니다")
    return L
