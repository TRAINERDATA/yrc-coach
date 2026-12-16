"""하루 한 번 도는 파이프라인: 분석 → 브리핑 생성 → 전송 → 저장."""
from __future__ import annotations

import logging
from datetime import date

from . import analysis, coach, db, notify, strava

log = logging.getLogger(__name__)


def run_for_user(user: dict, send: bool = True, force: bool = False, mode: str = "morning") -> dict:
    from . import config
    today = config.local_today().isoformat()
    key = today if mode == "morning" else f"{today}-{mode}"
    existing = db.latest_briefing(user["id"])
    if existing and existing["date"] == key and not force:
        return {"user": user["name"], "skipped": True, "reason": "already briefed today"}

    try:
        strava.sync(user)
    except Exception as e:  # noqa: BLE001
        log.warning("strava sync failed for %s: %s", user["name"], e)
    png = None
    if (user.get("sport") or "run") == "swim":
        from . import charts_swim, swim
        summary = swim.build_summary(user)
        text, generator = swim.briefing_text(summary, mode=mode), "rules-swim"
        try:
            png = charts_swim.render_card(summary, mode=mode)
        except Exception as e:  # noqa: BLE001
            log.warning("swim chart render failed for %s: %s", user["name"], e)
    else:
        summary = analysis.build_summary(user)
        text, generator = coach.make_briefing(user, summary)
        try:
            from . import charts
            png = charts.render_card(summary)
        except Exception as e:  # noqa: BLE001
            log.warning("chart render failed for %s: %s", user["name"], e)
    delivered = False
    if send:
        try:
            delivered = notify.deliver(user, text, png=png)
        except Exception as e:  # noqa: BLE001
            log.exception("delivery failed for %s: %s", user["name"], e)
    db.save_briefing(user["id"], key, summary, text, user.get("channel"), delivered)
    return {"user": user["name"], "generator": generator, "delivered": delivered, "text": text, "summary": summary}


def run_all(send: bool = True) -> list:
    results = []
    for u in db.list_users():
        try:
            results.append(run_for_user(u, send=send))
        except Exception as e:  # noqa: BLE001
            log.exception("briefing failed for %s", u["name"])
            results.append({"user": u["name"], "error": str(e)})
    return results


def run_evening(send: bool = True) -> list:
    """저녁 브리핑: 수영 사용자만 (오늘 결과 + 내일 계획·식단)."""
    results = []
    for u in db.list_users():
        if (u.get("sport") or "run") != "swim":
            continue
        try:
            results.append(run_for_user(u, send=send, mode="evening"))
        except Exception as e:  # noqa: BLE001
            log.exception("evening briefing failed for %s", u["name"])
            results.append({"user": u["name"], "error": str(e)})
    return results


def swim_hours_today(user: dict) -> dict:
    """오늘(한국 날짜) 수영 기록을 {시작 시각의 'YYYY-MM-DDTHH': 거리 m} 로. 새 기록 판별용."""
    from . import config
    today = config.local_today().isoformat()
    return {w["start"][:13]: round((w.get("distance_km") or 0) * 1000)
            for w in db.workouts_since(user["id"], 2, sport="swim") if w["start"][:10] == today}


def recap_new_swims(user: dict, before: dict, send: bool = True) -> list:
    """데이터 수신 직후 호출: 오늘 새로 들어온(또는 100m 이상 늘어난) 수영 세션을 바로 알려 준다.
    정해진 시간의 아침·저녁 브리핑과 별개이며 그쪽 중복 방지 기록은 건드리지 않는다."""
    if (user.get("sport") or "run") != "swim":
        return []
    after = swim_hours_today(user)
    fresh = {k for k, m in after.items() if m >= before.get(k, 0) + 100}
    if not fresh:
        return []
    from . import charts_swim, swim
    summary = swim.build_summary(user)
    sent = []
    for s in summary.get("today_sessions") or []:
        if f"{s['date']}T{s['time'][:2]}" not in fresh:
            continue
        text = swim.recap_text(summary, s)
        if send:
            png = None
            try:  # 인터벌 기록이 있으면 구간별 분석 카드, 없으면 다음 훈련 카드
                png = charts_swim.render_analysis_card(summary, s["date"]) or charts_swim.render_card(summary, mode="evening")
            except Exception as e:  # noqa: BLE001
                log.warning("recap card render failed for %s: %s", user["name"], e)
            try:
                notify.deliver(user, text, png=png)
            except Exception as e:  # noqa: BLE001
                log.exception("recap delivery failed for %s: %s", user["name"], e)
        sent.append(text)
    return sent
