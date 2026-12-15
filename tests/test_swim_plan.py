import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from app import swim  # noqa: E402


def _summary(date_iso, *, yesterday_hr=None, sessions7=2, acwr=None, p_recent=None, p_prev=None, readiness="good"):
    y = [{"avg_hr": yesterday_hr}] if yesterday_hr else []
    return {
        "date": date_iso,
        "user": {"goal": "체중 감량", "diet_notes": ""},
        "volume": {"last28_m": 8000, "sessions_last28": 8, "sessions_last7": sessions7, "acwr": acwr},
        "trend": {"pace100_last14_s": p_recent, "pace100_prev14_s": p_prev, "spl_last14": 20, "spl_prev14": 21},
        "fitness": {"fat_zone": (100, 130)},
        "recovery": {"readiness": readiness},
        "yesterday_sessions": y,
    }


def test_monday_interval_kept_by_default():
    # 2026-12-14 is a Monday (weekday 0): pm_by_day[0] is the interval template
    p = swim.session_plan(_summary("2026-12-14"))
    assert p["pm"].startswith("인터벌")
    assert p["adjust"] == []


def test_hard_yesterday_replaces_interval():
    p = swim.session_plan(_summary("2026-12-14", yesterday_hr=150))
    assert p["pm"].startswith("지속")
    assert any("심박" in a for a in p["adjust"])


def test_high_load_replaces_interval():
    p = swim.session_plan(_summary("2026-12-14", acwr=1.4))
    assert p["pm"].startswith("지속")


def test_improving_pace_adds_reps():
    p = swim.session_plan(_summary("2026-12-14", p_recent=100, p_prev=110))
    assert "100m×10" in p["pm"]


def test_rest_readiness_untouched():
    p = swim.session_plan(_summary("2026-12-14", yesterday_hr=150, readiness="caution"))
    assert not p["pm"].startswith("지속 · 자유형/평영 교대")


def test_tomorrow_uses_today_as_yesterday():
    s = _summary("2026-12-14")
    s["today_sessions"] = [{"avg_hr": 160}]
    t = swim.tomorrow_summary(s)
    assert t["date"] == "2026-12-15"
    assert t["yesterday_sessions"] == [{"avg_hr": 160}]


def test_plan_steps_splits_title_and_sets():
    title, steps = swim.plan_steps("인터벌 · 워밍업 200m + 자유형 100m×8 (2'04\", 휴식 20초) + 평영 200m 쿨다운")
    assert title == "인터벌" and len(steps) == 3 and steps[1].startswith("자유형 100m×8")
    title, steps = swim.plan_steps("휴식 (주 1회는 완전히 쉬어야 합니다)")
    assert title == "휴식" and steps == ["주 1회는 완전히 쉬어야 합니다"]


def test_beginner_note_graduates_with_enough_volume():
    s = _summary("2026-12-14")
    s["user"]["diet_notes"] = "수영 초보(처음 시작)"
    assert swim.session_plan(s)["beginner"] is True          # 4주 8회: 아직 초보 세트
    s["volume"].update({"sessions_last28": 12, "last28_m": 15000})
    assert swim.session_plan(s)["beginner"] is False         # 4주 12회 · 회당 1,250m: 일반 세트


def test_card_renders_morning_and_evening():
    import os
    os.environ.setdefault("DB_PATH", str(ROOT / "data" / "test_card.db"))
    from datetime import date
    from app import charts_swim, db
    db.init()
    u = db.add_user("카드테스트", "none", sport="swim", age=28, weight_kg=90, height_cm=176, sex="M", target_weight_kg=82)
    summary = swim.build_summary(u, today=date(2026, 12, 15))
    for mode in ("morning", "evening"):
        png = charts_swim.render_card(summary, mode=mode)
        assert png[:8] == b"\x89PNG\r\n\x1a\n" and len(png) > 20000


def test_new_swim_today_is_recapped_once():
    import os
    os.environ.setdefault("DB_PATH", str(ROOT / "data" / "test_card.db"))
    from datetime import datetime, timedelta
    from app import config, db, pipeline
    db.init()
    u = db.add_user("즉시알림", "none", sport="swim", age=28)
    today = config.local_today()
    st = datetime(today.year, today.month, today.day, 0, 5)
    row = {"start": st.isoformat(), "end": (st + timedelta(minutes=30)).isoformat(), "duration_s": 1800, "distance_km": 1.2,
           "avg_hr": 140, "sport": "swim", "strokes": 1000, "energy_kcal": 400, "source": "shortcut_hourly", "raw": {}}
    before = pipeline.swim_hours_today(u)
    db.upsert_workouts(u["id"], [row])
    sent = pipeline.recap_new_swims(u, before, send=False)
    assert len(sent) == 1 and "1,200m" in sent[0] and "수영 기록 반영" in sent[0]
    # 같은 데이터를 다시 보내면 (단축어 재실행) 또 알리지 않는다
    before = pipeline.swim_hours_today(u)
    db.upsert_workouts(u["id"], [row])
    assert pipeline.recap_new_swims(u, before, send=False) == []


def _interval_laps(reps=12, lap=33.0, rest=20, drift=0.0, ends=False):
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


def test_interval_analysis_finds_reps_rest_and_fade():
    from app import intervals
    for ends in (False, True):  # 종료 시각이 없어도(추정) 있어도(정확) 같은 구조를 찾는다
        a = intervals.analyze(_interval_laps(drift=1.0, ends=ends))
        assert a["rep_m"] == 50 and a["n"] == 12 and a["warmup_m"] == 300 and a["approx"] is (not ends)
        assert 17 <= a["avg_rest_s"] <= 23
        assert a["best"]["no"] == 1 and a["worst"]["no"] == 12 and a["fade_pct"] >= 6 and a["bad"] >= 1
        nxt = intervals.prescribe(a)
        assert nxt["method"] == "USRPT" and "50m×12" in nxt["main"]
    steady = intervals.analyze(_interval_laps(drift=0.0))
    assert steady["bad"] == 0 and abs(steady["fade_pct"]) < 3
    assert intervals.prescribe(steady)["method"] == "CSS" and "100m×" in intervals.prescribe(steady)["main"]
    assert intervals.analyze([[i * 40, None, 20] for i in range(40)]) is None  # 쉬지 않고 돈 세션은 인터벌 아님


def test_ingest_keeps_laps_and_summary_reports_intervals():
    import os
    os.environ.setdefault("DB_PATH", str(ROOT / "data" / "test_card.db"))
    from datetime import datetime, timedelta
    from app import config, db, ingest
    db.init()
    today = config.local_today()
    base = datetime(today.year, today.month, today.day, 1, 0)
    laps = _interval_laps(drift=1.0, ends=True)
    iso = lambda s: (base + timedelta(seconds=s)).isoformat() + "+09:00"  # noqa: E731
    payload = {"hourly": {"swim_dates": iso(0), "swim_values": "900",
                          "strokes_dates": "\n".join(iso(x[0]) for x in laps), "strokes_values": "\n".join("19" for _ in laps),
                          "strokes_ends": "\n".join(iso(x[0] + x[1]) for x in laps)}}
    w, _ = ingest.parse_payload(payload)
    assert len(w) == 1 and len(w[0]["raw"]["laps"]) == len(laps) and w[0]["raw"]["laps"][0][1] == 38.0
    u = db.add_user("인터벌", "none", sport="swim", age=28)
    db.upsert_workouts(u["id"], w)
    s = swim.build_summary(u)
    assert s["intervals"]["last"]["n"] == 12 and s["intervals"]["next"]["method"] == "USRPT"
    text = swim.briefing_text(s)
    assert "인터벌 분석" in text and "다음 인터벌" in text
