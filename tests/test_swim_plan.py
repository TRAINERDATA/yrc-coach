import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
os.environ.setdefault("DB_PATH", str(ROOT / "data" / "test_swim_plan.db"))

from app import intervals, swim, workout  # noqa: E402

# 실제 세션(2026-12-15, 1,300m)의 바퀴 시작 간격(초): 워밍업 300m → 50m×4 → 100m×5 → 50m×6
REAL_DELTAS = [38, 28, 28, 33, 37, 38, 36, 44, 49, 48, 32, 61, 29, 64, 27, 64, 34, 88, 44, 72, 26, 33, 33, 82, 32, 40, 36, 83,
               36, 50, 49, 68, 32, 32, 40, 73, 38, 40, 40, 66, 29, 71, 31, 70, 29, 64, 18, 60, 40, 76, 33]


def _real_laps():
    laps, t = [[0, None, 11]], 0
    for d in REAL_DELTAS:
        t += d
        laps.append([t, None, 11])
    return laps


def _laps(reps=12, lap=33.0, rest=20, drift=0.0, ends=False):
    """워밍업 300m 연속 + 50m×reps (휴식 rest초). drift = 반복마다 바퀴가 느려지는 초."""
    laps, t = [], 0.0
    for _ in range(12):
        laps.append([round(t), 38.0 if ends else None, 20]); t += 38
    t += 25
    for k in range(reps):
        d = lap + drift * k
        for _ in range(2):
            laps.append([round(t), round(d, 1) if ends else None, 19]); t += d
        t += rest
    return laps


def _summary(iv_sessions=(), date_iso="2026-12-16", readiness="good", streak=0):
    return {"date": date_iso, "weekday": "수", "volume": {"last7_m": 2850, "sessions_last7": 3, "kcal_last7": 1100},
            "trend": {"pace100_last14_s": 180.0}, "recovery": {"readiness": readiness, "flags": []}, "streak_days": streak,
            "recent_sessions": [{"m": 1300}, {"m": 1000}], "data_points": {"sessions_56d": 5},
            "intervals": {"sessions": list(iv_sessions), "last": iv_sessions[0]} if iv_sessions else None}


def test_real_session_structure_is_recovered():
    a = intervals.analyze(_real_laps())
    assert a["structure"] == "워밍업 300m → 50m×4 → 100m×5 → 50m×6" and a["approx"] is True
    assert [s["n"] for s in a["sets"]] == [4, 5, 6]
    # 워치가 18초로 잘못 찍은 바퀴가 있어도 50m 한 개가 45초 밑으로 나오지 않는다
    assert all(45 <= r["time_s"] <= 100 for s in a["sets"] if s["rep_m"] == 50 for r in s["reps"])
    assert 60 <= a["by_dist"][50]["median_s"] <= 70 and 130 <= a["by_dist"][100]["median_s"] <= 160
    assert a["by_dist"][50]["held"] is False
    assert any("50m×4" in ln for ln in intervals.analysis_lines(a))


def test_synthetic_intervals_exact_and_estimated():
    for ends in (False, True):
        a = intervals.analyze(_laps(drift=1.0, ends=ends))
        s = a["sets"][0]
        assert a["warmup_m"] == 300 and s["rep_m"] == 50 and s["n"] == 12 and a["approx"] is (not ends)
        assert 17 <= s["rest_s"] <= 23 and s["best_no"] == 1 and s["worst_no"] == 12 and s["fade_pct"] >= 6
    assert intervals.analyze(_laps())["sets"][0]["held"] is True
    assert intervals.analyze([[i * 40, None, 20] for i in range(40)]) is None  # 쉬지 않고 돈 세션


def test_workout_targets_come_from_own_times():
    a = dict(intervals.analyze(_real_laps()), date="2026-12-13")
    w = workout.build(_summary([a, a]))
    assert w["kind"] == "speed50"  # 50m 시간이 흔들렸으니 50m 를 같은 시간에 맞추는 날
    main = next(s for s in w["steps"] if s["tag"] == "메인")
    t50 = a["by_dist"][50]["median_s"]
    assert main["title"] == "50m × 10" and intervals.dur_str(t50) in main["detail"]
    assert [s["tag"] for s in w["steps"]][0] == "워밍업" and w["steps"][-1]["tag"] == "마무리"
    assert 900 <= w["total_m"] <= 1500 and 20 <= w["minutes"] <= 60 and len(w["rules"]) == 3
    text = "\n".join(workout.text_lines(w))
    assert "① 워밍업" in text and "이렇게 하세요" in text


def test_day_after_intervals_is_recovery_with_next_set_preview():
    a = dict(intervals.analyze(_real_laps()), date="2026-12-15")
    w = workout.build(_summary([a, a]))
    assert w["kind"] == "tech" and "어제 인터벌" in w["note"] and w["then"].startswith("50m 반복")
    assert workout.build(_summary([a, a]), recovery_after_hard=False)["kind"] == "speed50"


def test_workout_without_interval_history_and_rest_day():
    w = workout.build(_summary())
    assert w["kind"] == "speed50" and w["measured"] is False
    assert workout.build(_summary(streak=6))["kind"] == "rest"
    assert workout.build(_summary(readiness="caution"))["kind"] == "tech"


def _ingest_real(name, hour=1):
    """실제 간격을 오늘 날짜의 단축어 본문으로 만들어 넣는다."""
    from datetime import datetime, timedelta
    from app import config, db, ingest
    db.init()
    today = config.local_today()
    base = datetime(today.year, today.month, today.day, hour, 0)
    iso = lambda s: (base + timedelta(seconds=s)).isoformat() + "+09:00"  # noqa: E731
    laps = _real_laps()
    payload = {"hourly": {"swim_dates": iso(0), "swim_values": "1300",
                          "strokes_dates": "\n".join(iso(x[0]) for x in laps), "strokes_values": "\n".join("11" for _ in laps)}}
    w, _ = ingest.parse_payload(payload)
    u = db.add_user(name, "none", sport="swim", age=28, weight_kg=90, height_cm=176, sex="M", target_weight_kg=82)
    return u, w


def test_ingest_to_briefing_and_cards():
    from app import charts_swim, db
    u, w = _ingest_real("인터벌")
    assert len(w) == 1 and len(w[0]["raw"]["laps"]) == 52
    db.upsert_workouts(u["id"], w)
    s = swim.build_summary(u)
    assert s["intervals"]["last"]["structure"].endswith("50m×6") and s["today_sessions"][0]["m"] == 1300
    assert s["volume"]["acwr"] is None  # 직전 3주 기록이 적으면 '훈련량 급증'으로 보지 않는다
    text = swim.briefing_text(s, "evening")
    assert "오늘 인터벌" in text and "다음 수영 때 할 것" in text and "메인  100m × " in text
    for png in (charts_swim.render_card(s), charts_swim.render_card(s, mode="evening"), charts_swim.render_analysis_card(s)):
        assert png[:8] == b"\x89PNG\r\n\x1a\n" and len(png) > 20000


def test_new_swim_today_is_recapped_once():
    from app import db, pipeline
    u, w = _ingest_real("즉시알림", hour=2)
    before = pipeline.swim_hours_today(u)
    db.upsert_workouts(u["id"], w)
    sent = pipeline.recap_new_swims(u, before, send=False)
    assert len(sent) == 1 and "1,300m" in sent[0] and "방금 인터벌" in sent[0] and "다음 수영 때 할 것" in sent[0]
    before = pipeline.swim_hours_today(u)  # 단축어를 다시 실행해도 또 알리지 않는다
    db.upsert_workouts(u["id"], w)
    assert pipeline.recap_new_swims(u, before, send=False) == []
