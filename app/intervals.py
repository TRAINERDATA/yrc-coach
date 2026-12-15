"""수영 인터벌 분석과 다음 세트 처방.

애플워치는 25m 한 바퀴마다 스트로크 수 샘플을 남긴다. 단축어가 그 샘플을 그룹화 없이 보내면
바퀴 시작 시각(과 종료 시각)으로 반복(rep)·휴식을 복원할 수 있다.

laps: [[세션 시작부터의 초, 바퀴 소요 초 또는 None, 스트로크 수], ...]
 - 종료 시각이 함께 오면(##strokes_ends) 바퀴 시간과 휴식이 정확하다.
 - 시작 시각만 오면 '다음 바퀴 시작까지의 간격'에서 휴식을 추정한다 (approx=True).

처방은 널리 쓰이는 방식에서 고른다.
 - USRPT (Ultra-Short Race-Pace Training): 짧은 거리를 목표 페이스로, 짧은 휴식. 목표를 놓치면 세트를 끝낸다.
 - CSS (Critical Swim Speed): 임계 속도로 100m 안팎을 짧은 휴식으로 반복해 지구력을 올린다.
 - 점진 과부하: 같은 페이스를 지킨 채 반복 수를 조금씩 늘린다.
"""
from __future__ import annotations

import statistics
from collections import Counter

REST_MIN_S = 8        # 이보다 길게 멈추면 휴식으로 본다 (종료 시각이 있을 때)
GOOD, BAD = 0.97, 1.05  # 세트 평균 대비: 3% 이상 빠르면 좋음, 5% 이상 느리면 처짐


def pace_str(sec_per_100) -> str:
    if not sec_per_100:
        return "-"
    m, s = divmod(int(round(sec_per_100)), 60)
    return f"{m}'{s:02d}\""


def _quantile(xs: list, q: float) -> float:
    xs = sorted(xs)
    return xs[min(len(xs) - 1, max(0, int(round(q * (len(xs) - 1)))))]


def split_reps(laps: list, lap_m: float = 25) -> tuple:
    """바퀴 목록을 반복(rep)으로 묶는다. (reps, approx) 를 돌려준다."""
    laps = [x for x in laps if x and x[0] is not None]
    n = len(laps)
    if n < 4:
        return [], True
    t = [x[0] for x in laps]
    delta = [t[i + 1] - t[i] for i in range(n - 1)]
    known = [x[1] for x in laps if x[1]]
    exact = len(known) >= 0.8 * n
    dur, rest = [None] * n, [0.0] * n
    if exact:
        fill = statistics.median(known)
        for i in range(n):
            dur[i] = laps[i][1] or fill
            if i < n - 1:
                rest[i] = max(0.0, delta[i] - dur[i])
        cut = [i < n - 1 and rest[i] >= REST_MIN_S for i in range(n)]
    else:
        base = _quantile(delta, 0.25)  # 쉬지 않고 돈 바퀴의 대표 시간
        thr = max(base * 1.3, base + 8)
        cut = [i < n - 1 and delta[i] > thr for i in range(n)]
        start = 0
        for i in range(n):
            if cut[i] or i == n - 1:
                inner = [delta[j] for j in range(start, i)]
                est = statistics.median(inner) if inner else base  # 휴식 직전 바퀴는 같은 반복의 다른 바퀴로 추정
                for j in range(start, i):
                    dur[j] = delta[j]
                dur[i] = min(est, delta[i]) if i < n - 1 else est
                rest[i] = max(0.0, delta[i] - dur[i]) if i < n - 1 else 0.0
                start = i + 1
    reps, cur = [], []
    for i in range(n):
        cur.append(i)
        if cut[i] or i == n - 1:
            secs = sum(dur[j] for j in cur)
            strokes = [laps[j][2] for j in cur if len(laps[j]) > 2 and laps[j][2]]
            m = round(len(cur) * lap_m)
            reps.append({"m": m, "laps": len(cur), "time_s": round(secs, 1), "pace_s": round(secs / (m / 100), 1) if m else None,
                         "spl": round(sum(strokes) / len(strokes), 1) if strokes else None, "rest_s": round(rest[i])})
            cur = []
    return reps, not exact


def analyze(laps: list, lap_m: float = 25) -> dict | None:
    """한 세션의 인터벌 구조. 같은 거리 반복이 3개 미만이면 인터벌이 아닌 것으로 보고 None."""
    reps, approx = split_reps(laps, lap_m)
    if not reps:
        return None
    count = Counter(r["m"] for r in reps)
    cands = [(c * m, m) for m, c in count.items() if c >= 3]
    if not cands:
        return None
    main_m = max(cands)[1]
    first = next(i for i, r in enumerate(reps) if r["m"] == main_m)
    warm_m = sum(r["m"] for r in reps[:first])
    main = [dict(r, no=k + 1) for k, r in enumerate(r for r in reps[first:] if r["m"] == main_m)]
    other_m = sum(r["m"] for r in reps[first:] if r["m"] != main_m)
    paces = [r["pace_s"] for r in main]
    avg = sum(paces) / len(paces)
    for r in main:
        r["grade"] = "good" if r["pace_s"] <= avg * GOOD else ("bad" if r["pace_s"] >= avg * BAD else "ok")
    k = max(1, len(main) // 3)
    head, tail = sum(paces[:k]) / k, sum(paces[-k:]) / k
    rests = [r["rest_s"] for r in main[:-1] if r["rest_s"]]
    best, worst = min(main, key=lambda r: r["pace_s"]), max(main, key=lambda r: r["pace_s"])
    spl_good = [r["spl"] for r in main if r["grade"] != "bad" and r["spl"]]
    spl_bad = [r["spl"] for r in main if r["grade"] == "bad" and r["spl"]]
    return {
        "rep_m": main_m, "n": len(main), "reps": main, "warmup_m": warm_m, "other_m": other_m, "approx": approx,
        "avg_pace_s": round(avg, 1), "median_pace_s": round(statistics.median(paces), 1),
        "best": {"no": best["no"], "pace_s": best["pace_s"]}, "worst": {"no": worst["no"], "pace_s": worst["pace_s"]},
        "head_pace_s": round(head, 1), "tail_pace_s": round(tail, 1), "fade_s": round(tail - head, 1),
        "fade_pct": round((tail - head) / head * 100, 1) if head else 0.0,
        "cv_pct": round(statistics.pstdev(paces) / avg * 100, 1) if avg else 0.0,
        "avg_rest_s": round(sum(rests) / len(rests)) if rests else None,
        "good": sum(r["grade"] == "good" for r in main), "ok": sum(r["grade"] == "ok" for r in main), "bad": sum(r["grade"] == "bad" for r in main),
        "spl_gap": round(sum(spl_bad) / len(spl_bad) - sum(spl_good) / len(spl_good), 1) if (spl_good and spl_bad) else None,
    }


def analysis_lines(a: dict, prev: dict | None = None) -> list:
    """분석 결과를 사람이 읽는 몇 줄로."""
    head = f"{a['rep_m']}m×{a['n']} · 평균 {pace_str(a['avg_pace_s'])}/100m"
    if a.get("avg_rest_s"):
        head += f" · 휴식 {a['avg_rest_s']}초" + (" (추정)" if a["approx"] else "")
    if a["warmup_m"]:
        head += f" · 워밍업 {a['warmup_m']}m"
    L = [head, f"좋았던 구간 {a['best']['no']}번 {pace_str(a['best']['pace_s'])} · 처진 구간 {a['worst']['no']}번 {pace_str(a['worst']['pace_s'])}"]
    L.append(f"좋음 {a['good']} · 보통 {a['ok']} · 처짐 {a['bad']}")
    fade = a["fade_s"]
    if a["fade_pct"] >= 6:
        L.append(f"앞 {pace_str(a['head_pace_s'])} → 뒤 {pace_str(a['tail_pace_s'])}: 후반 {round(fade)}초 처짐. 초반을 조금 누르고 끝까지 같은 페이스가 과제")
    elif a["fade_pct"] <= -3:
        L.append(f"앞 {pace_str(a['head_pace_s'])} → 뒤 {pace_str(a['tail_pace_s'])}: 뒤로 갈수록 빨라짐. 여유가 남았습니다")
    else:
        L.append(f"앞 {pace_str(a['head_pace_s'])} → 뒤 {pace_str(a['tail_pace_s'])}: 페이스 유지 좋음")
    if a.get("spl_gap") is not None and a["spl_gap"] >= 1:
        L.append(f"처진 구간에서 25m당 스트로크 +{a['spl_gap']}: 지치면 팔이 짧아집니다. 글라이드 유지")
    if prev and prev.get("rep_m") == a["rep_m"]:
        d = round(a["avg_pace_s"] - prev["avg_pace_s"])
        if d:
            L.append(f"지난 {prev['rep_m']}m 인터벌 대비 평균 {abs(d)}초 {'빠름' if d < 0 else '느림'}")
    return L


def _round5(x: float) -> int:
    return int(round(x / 5.0) * 5)


ALTERNATES = [
    ("디센딩", "{m}m×3을 한 묶음으로 1→3번 점점 빠르게 ×{sets}묶음 (묶음 사이 40초)"),
    ("피라미드", "50-100-150-100-50m, 구간마다 휴식 20초. 올라갈 때 편하게, 내려올 때 빠르게"),
    ("네거티브 스플릿", "100m×{n100}, 뒤 50m를 앞 50m보다 빠르게 (휴식 20초)"),
    ("골프(SWOLF)", "50m×6, 매번 '시간(초)+스트로크 수' 합계를 1씩 줄이기 (휴식 30초)"),
]


def prescribe(a: dict, day_ordinal: int = 0) -> dict:
    """마지막 인터벌 결과로 다음 세트를 정한다."""
    m, n = a["rep_m"], a["n"]
    target = a["median_pace_s"]
    rest = min(40, max(15, _round5(a["avg_rest_s"] or 20)))
    per_rep = lambda pace, dist: pace_str(pace * dist / 100)  # noqa: E731  반복 1개 목표 시간
    unstable = a["fade_pct"] >= 6 or a["cv_pct"] >= 8
    steady = a["fade_pct"] < 3 and a["cv_pct"] < 5
    if unstable:
        method = "USRPT"
        reps = max(6, min(n, 1200 // m))
        main = f"{m}m×{reps} (목표 {per_rep(target, m)}/{m}m, 휴식 {rest}초)"
        rule = "목표보다 느린 구간이 2번 연속 나오면 거기서 세트 종료. 개수보다 페이스"
        why = "구간별 페이스 차이가 커서, 개수를 늘리기보다 같은 페이스를 지키는 연습"
    elif steady and n >= 8 and m < 100:
        method = "CSS"
        nm = 50 if m < 50 else 100
        t2 = target * (1.04 if nm == 2 * m else 1.07)  # 거리가 길어지면 조금 느리게
        reps = max(4, min(10, round(n * m * 0.9 / nm)))
        main = f"{nm}m×{reps} (목표 {per_rep(t2, nm)}/{nm}m, 휴식 {rest}초)"
        rule = "모든 구간을 같은 시간에. 마지막 2개가 가장 힘들어야 맞는 강도"
        why = f"{m}m 페이스가 고르게 유지돼서, 거리를 {nm}m로 늘려 지구력으로 연결"
        m = nm
    else:
        method = "점진 과부하"
        reps = min(n + 2, max(n, 1200 // m))
        main = f"{m}m×{reps} (목표 {per_rep(target, m)}/{m}m, 휴식 {rest}초)"
        rule = "지난번 평균 페이스 그대로, 개수만 늘리기"
        why = "페이스가 대체로 유지돼서 같은 강도로 양을 조금 늘림"
    warm = max(200, min(400, a["warmup_m"] or 300))
    name, tpl = ALTERNATES[day_ordinal % len(ALTERNATES)]
    alt = tpl.format(m=a["rep_m"], sets=max(2, min(4, n // 3)), n100=max(4, min(8, n * a["rep_m"] // 100)))
    return {"method": method, "main": main, "rule": rule, "why": why, "warmup_m": warm,
            "text": f"인터벌 · 워밍업 {warm}m 편하게 + {main} + 쿨다운 100m 천천히",
            "alt": f"{name}: {alt}"}
