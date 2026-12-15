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
    p = swim.session_plan(_summary("2026-12-14", sessions7=5))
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
