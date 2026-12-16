"""수영 인터벌 분석.

애플워치는 25m 한 바퀴마다 스트로크 수 샘플을 남긴다 (샘플 시각 = 그 바퀴를 시작한 시각).
단축어가 샘플을 그룹화 없이 보내면 '다음 바퀴 시작까지의 간격'으로 반복(rep)과 휴식을 복원할 수 있다.

laps: [[세션 시작부터의 초, 바퀴 소요 초 또는 None, 스트로크 수], ...]
 - 종료 시각이 함께 오면(##strokes_ends) 바퀴 시간과 휴식이 정확하다.
 - 시작 시각만 오면 간격을 '쉬지 않은 바퀴'와 '바퀴+휴식' 두 무리로 갈라 휴식을 추정한다 (approx=True).
   이때 각 반복의 마지막 바퀴 시간은 같은 반복의 앞 바퀴들로 추정한다.
"""
from __future__ import annotations

import statistics

REST_MIN_S = 8          # 종료 시각이 있을 때: 이보다 길게 멈추면 휴식
GOOD, BAD = 0.97, 1.05  # 세트 중앙값 대비: 3% 이상 빠르면 좋음, 5% 이상 느리면 처짐


def dur_str(sec) -> str:
    """사람이 읽는 시간: 58초, 2분 05초."""
    if sec is None:
        return "-"
    sec = int(round(sec))
    return f"{sec}초" if sec < 60 else (f"{sec // 60}분" if sec % 60 == 0 else f"{sec // 60}분 {sec % 60:02d}초")


def pace_str(sec_per_100) -> str:
    if not sec_per_100:
        return "-"
    m, s = divmod(int(round(sec_per_100)), 60)
    return f"{m}'{s:02d}\""


def _rest_threshold(delta: list):
    """간격을 두 무리로 가르는 값 (오츠 방법). 두 무리가 뚜렷이 갈리지 않으면 None = 쉬지 않고 돈 세션."""
    xs = sorted(delta)
    n = len(xs)
    best, cut = 0.0, None
    for i in range(1, n):
        if xs[i] == xs[i - 1]:
            continue
        lo, hi = xs[:i], xs[i:]
        ml, mh = sum(lo) / len(lo), sum(hi) / len(hi)
        var = len(lo) * len(hi) * (mh - ml) ** 2
        if var > best:
            best, cut = var, (xs[i - 1] + xs[i]) / 2
    if cut is None:
        return None
    lo, hi = [x for x in xs if x < cut], [x for x in xs if x >= cut]
    if len(hi) < 2 or len(lo) < 2 or sum(hi) / len(hi) - sum(lo) / len(lo) < 15 or min(hi) - max(lo) < 4:
        return None
    return cut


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
        thr = _rest_threshold(delta)
        cut = [thr is not None and i < n - 1 and delta[i] >= thr for i in range(n)]
        plain = [delta[i] for i in range(n - 1) if not cut[i]] or delta
        typical = statistics.median(plain)
        start = 0
        for i in range(n):
            if cut[i] or i == n - 1:
                # 워치가 턴을 잘못 잡아 지나치게 짧게 찍힌 바퀴는 대표값으로 바꾼다
                inner = [delta[j] if delta[j] >= typical * 0.6 else typical for j in range(start, i)]
                for k, j in enumerate(range(start, i)):
                    dur[j] = inner[k]
                # 휴식 직전 바퀴: 같은 반복의 앞 바퀴 평균 (뒤 바퀴가 조금 느려지는 것을 5% 반영)
                est = (sum(inner) / len(inner) * 1.05) if inner else typical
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
            reps.append({"m": m, "laps": len(cur), "time_s": round(secs), "pace_s": round(secs / (m / 100), 1) if m else None,
                         "spl": round(sum(strokes) / len(strokes), 1) if strokes else None, "rest_s": round(rest[i])})
            cur = []
    return reps, not exact


def _set_stats(m: int, reps: list) -> dict:
    times = [r["time_s"] for r in reps]
    med = statistics.median(times)
    out = []
    for k, r in enumerate(reps):
        grade = "good" if r["time_s"] <= med * GOOD else ("bad" if r["time_s"] >= med * BAD else "ok")
        out.append(dict(r, no=k + 1, grade=grade))
    k = max(1, min(len(times) // 2, max(2, len(times) // 3)))  # 앞·뒤 묶음 (짧은 세트는 절반씩)
    head, tail = sum(times[:k]) / k, sum(times[-k:]) / k
    rests = [r["rest_s"] for r in reps[:-1] if r["rest_s"]]
    avg = sum(times) / len(times)
    return {"rep_m": m, "n": len(reps), "reps": out, "median_s": round(med), "avg_s": round(avg),
            "best_s": min(times), "worst_s": max(times), "best_no": times.index(min(times)) + 1, "worst_no": times.index(max(times)) + 1,
            "fade_pct": round((tail - head) / head * 100, 1) if head else 0.0, "fade_s": round(tail - head),
            "cv_pct": round(statistics.pstdev(times) / avg * 100, 1) if avg else 0.0,
            "rest_s": round(statistics.median(rests)) if rests else None,
            "held": (tail - head) / head < 0.06 and statistics.pstdev(times) / avg < 0.10 if head and avg else False}


def analyze(laps: list, lap_m: float = 25) -> dict | None:
    """한 세션의 구조: 워밍업 + 세트들(같은 거리를 연달아 반복한 묶음). 3개 이상 반복한 세트가 없으면 None."""
    reps, approx = split_reps(laps, lap_m)
    if len(reps) < 3:
        return None
    warm_m = 0
    if reps[0]["m"] >= 150 and reps[0]["m"] > reps[1]["m"]:
        warm_m, reps = reps[0]["m"], reps[1:]
    groups = []
    for r in reps:
        if groups and groups[-1][0] == r["m"]:
            groups[-1][1].append(r)
        else:
            groups.append([r["m"], [r]])
    sets = [_set_stats(m, rs) for m, rs in groups if len(rs) >= 3]
    if not sets:
        return None
    other_m = sum(m * len(rs) for m, rs in groups if len(rs) < 3)
    by_dist: dict = {}
    for s in sets:  # 같은 거리 세트가 여러 번이면 합쳐서 본다
        d = by_dist.setdefault(s["rep_m"], {"times": [], "rests": [], "held": True})
        d["times"] += [r["time_s"] for r in s["reps"]]
        d["rests"] += [r["rest_s"] for r in s["reps"] if r["rest_s"]]
        d["held"] = d["held"] and s["held"]
    for m, d in by_dist.items():
        by_dist[m] = {"n": len(d["times"]), "median_s": round(statistics.median(d["times"])), "best_s": min(d["times"]),
                      "worst_s": max(d["times"]), "rest_s": round(statistics.median(d["rests"])) if d["rests"] else None, "held": d["held"]}
    return {"warmup_m": warm_m, "sets": sets, "other_m": other_m, "by_dist": by_dist, "approx": approx,
            "structure": " → ".join(([f"워밍업 {warm_m}m"] if warm_m else []) + [f"{s['rep_m']}m×{s['n']}" for s in sets])}


def analysis_lines(a: dict) -> list:
    """분석을 사람이 읽는 몇 줄로: 무엇을 했고, 세트마다 어땠는지."""
    L = [f"한 것: {a['structure']}"]
    for s in a["sets"]:
        line = f"· {s['rep_m']}m×{s['n']}: 보통 {dur_str(s['median_s'])} (가장 빠름 {s['best_no']}번째 {dur_str(s['best_s'])}, 가장 느림 {s['worst_no']}번째 {dur_str(s['worst_s'])})"
        L.append(line)
        if s["fade_pct"] >= 6:
            L.append(f"  → 뒤로 갈수록 {abs(s['fade_s'])}초 느려짐. 처음을 조금 천천히 시작하세요")
        elif s["fade_pct"] <= -4:
            L.append(f"  → 뒤로 갈수록 {abs(s['fade_s'])}초 빨라짐. 여유가 있었습니다")
        elif s["held"]:
            L.append("  → 끝까지 비슷하게 유지. 잘했습니다")
        else:
            L.append("  → 빠른 것과 느린 것 차이가 큼. 매번 같은 시간에 들어오는 연습이 필요")
    rests = [s["rest_s"] for s in a["sets"] if s["rest_s"]]
    if rests:
        L.append(f"· 쉬는 시간: 보통 {dur_str(statistics.median(rests))}" + (" (추정)" if a["approx"] else ""))
    return L
