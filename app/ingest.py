"""iPhone 건강 데이터 파서.

지원 포맷
1) Health Auto Export 앱 (REST API 자동화, JSON)
   {"data": {"workouts": [...], "metrics": [...]}}
2) 단축어(Shortcuts)로 직접 보내는 단순 포맷
   {"workouts": [{"start", "end", "distance_km", "duration_s", "avg_hr"}], "metrics": {"resting_hr": 52, ...}}

어떤 키가 와도 최대한 관대하게 읽고, 원본은 raw 로 보관한다.
"""
from __future__ import annotations

import re
from datetime import datetime, timedelta
from typing import Any, Optional

RUN_NAMES = ("running", "run", "달리기", "러닝", "treadmill")
HR_SAMPLE_INTERVAL_S = 4.5  # 애플워치 운동 중 심박 기록 간격 (실측: 4.0~5.1초)
HR_RUN_MIN_BPM = 100  # 이 값 이상 샘플만 러닝 구간으로 계산 (실측 비교에서 오차 최소)

try:
    from zoneinfo import ZoneInfo
    from . import config as _config
    LOCAL_TZ = ZoneInfo(_config.TZ)
except Exception:  # noqa: BLE001  (tzdata 없는 환경)
    from datetime import timezone as _tz
    LOCAL_TZ = _tz(timedelta(hours=9), "KST")


def _to_local(d: datetime) -> datetime:
    """시간대가 붙은 datetime 을 한국 시각(naive)으로. 없는 건 그대로."""
    return d if d.tzinfo is None else d.astimezone(LOCAL_TZ).replace(tzinfo=None)


def _num(v: Any) -> Optional[float]:
    if v is None:
        return None
    if isinstance(v, dict):  # {"qty": 5.2, "units": "km"}
        return _num(v.get("qty", v.get("value")))
    if isinstance(v, bool):
        return None
    if isinstance(v, (int, float)):
        return float(v)
    if isinstance(v, str):
        m = re.search(r"-?\d+(\.\d+)?", v.replace(",", ""))
        return float(m.group()) if m else None
    return None


def _units(v: Any) -> str:
    if isinstance(v, dict):
        return str(v.get("units") or "").lower()
    if isinstance(v, str):  # 단축어가 보내는 "6.42 km", "6,420 m", "3.9 mi" 형태
        m = re.search(r"[a-zA-Z]+\s*$", v.strip())
        return m.group().strip().lower() if m else ""
    return ""


def parse_dt(s: Any) -> Optional[datetime]:
    """여러 날짜 포맷을 로컬 naive datetime 으로 변환."""
    if s is None:
        return None
    if isinstance(s, (int, float)):
        return datetime.fromtimestamp(s)
    s = str(s).strip()
    for fmt in ("%Y-%m-%d %H:%M:%S %z", "%Y-%m-%d %H:%M:%S", "%Y-%m-%dT%H:%M:%S%z", "%Y-%m-%dT%H:%M:%S"):
        try:
            d = datetime.strptime(s, fmt)
            return _to_local(d)
        except ValueError:
            continue
    try:
        d = datetime.fromisoformat(s.replace("Z", "+00:00"))
        return _to_local(d)
    except ValueError:
        pass
    # 한국식: "2026. 9. 7. 오전 6:00", "2026년 9월 7일 오후 3:05:10", "9/7/26, 6:00 AM"
    m = re.search(r"(\d{4})\D+(\d{1,2})\D+(\d{1,2})", s)
    if m:
        y, mo, d = int(m.group(1)), int(m.group(2)), int(m.group(3))
        rest = s[m.end():]
        t = re.search(r"(\d{1,2}):(\d{2})(?::(\d{2}))?", rest)
        hh, mm, ss = (int(t.group(1)), int(t.group(2)), int(t.group(3) or 0)) if t else (0, 0, 0)
        a = re.search(r"오전|오후|AM|PM", rest, re.I)
        ampm = a.group().upper() if a else ""
        if ampm in ("오후", "PM") and hh < 12:
            hh += 12
        if ampm in ("오전", "AM") and hh == 12:
            hh = 0
        try:
            return datetime(y, mo, d, hh, mm, ss)
        except ValueError:
            return None
    return None


def _is_run(w: dict) -> bool:
    name = str(w.get("name") or w.get("type") or w.get("workoutActivityType") or "").lower()
    return any(k in name for k in RUN_NAMES)


def _distance_km(w: dict) -> Optional[float]:
    for key in ("distance_km", "distance", "totalDistance"):
        if key in w:
            q = _num(w[key])
            if q is None:
                continue
            u = _units(w[key])
            if u in ("m", "meter", "meters"):
                return q / 1000
            if u in ("mi", "mile", "miles"):
                return q * 1.609344
            if u in ("km", "kilometer", "kilometers", "") and q > 200:
                return q / 1000  # 단위 없이 큰 숫자면 미터로 간주
            return q  # km
    return None


def _hr(w: dict):
    avg = _num(w.get("avg_hr")) or _num(w.get("avgHeartRate")) or _num(w.get("averageHeartRate"))
    mx = _num(w.get("max_hr")) or _num(w.get("maxHeartRate"))
    hr = w.get("heartRate") or w.get("heart_rate")
    if isinstance(hr, dict):
        avg = avg or _num(hr.get("avg") or hr.get("Avg") or hr.get("average"))
        mx = mx or _num(hr.get("max") or hr.get("Max"))
    samples = w.get("heartRateData")
    if isinstance(samples, list) and samples:
        avgs = [x for x in (_num(s.get("Avg") or s.get("avg") or s.get("qty")) for s in samples) if x]
        maxs = [x for x in (_num(s.get("Max") or s.get("max")) for s in samples) if x]
        avg = avg or (sum(avgs) / len(avgs) if avgs else None)
        mx = mx or (max(maxs) if maxs else (max(avgs) if avgs else None))
    return avg, mx


def parse_workouts(payload: dict) -> list:
    data = payload.get("data", payload)
    items = data.get("workouts") or []
    out = []
    for w in items:
        if not isinstance(w, dict) or not _is_run(w):
            continue
        start, end = parse_dt(w.get("start")), parse_dt(w.get("end"))
        if not start:
            continue
        dur = _num(w.get("duration_s"))
        if dur is None:
            dur = _num(w.get("duration"))
        if dur is None and end:
            dur = (end - start).total_seconds()
        elif dur is not None and end and dur < 300 and (end - start).total_seconds() > 600:
            dur = dur * 60  # 분 단위로 온 경우
        dist = _distance_km(w)
        if not dist or dist < 0.3:
            continue
        avg_hr, max_hr = _hr(w)
        energy = _num(w.get("activeEnergyBurned") or w.get("activeEnergy") or w.get("energy_kcal"))
        elev = _num(w.get("elevationUp") or w.get("elevation_gain_m") or w.get("elevation"))
        out.append({
            "start": start.isoformat(timespec="seconds"),
            "end": end.isoformat(timespec="seconds") if end else None,
            "duration_s": dur,
            "distance_km": round(dist, 3),
            "avg_hr": avg_hr,
            "max_hr": max_hr,
            "energy_kcal": energy,
            "elev_gain_m": elev,
            "source": "shortcut" if "distance_km" in w else "health_auto_export",
            "raw": {k: v for k, v in w.items() if k not in ("route", "heartRateData", "stepCount", "heartRateRecovery")},
        })
    return out


# Health Auto Export metric 이름 -> daily_metrics 컬럼
METRIC_MAP = {
    "resting_heart_rate": "resting_hr",
    "heart_rate_variability": "hrv",
    "sleep_analysis": "sleep_h",
    "step_count": "steps",
    "weight_body_mass": "weight_kg",
    "vo2_max": "vo2max",
    # 단축어 단순 포맷
    "resting_hr": "resting_hr",
    "hrv": "hrv",
    "sleep_h": "sleep_h",
    "steps": "steps",
    "weight_kg": "weight_kg",
    "vo2max": "vo2max",
}


def parse_metrics(payload: dict) -> list:
    data = payload.get("data", payload)
    metrics = data.get("metrics") or []
    by_date: dict = {}

    def put(date: str, col: str, val):
        if val is None:
            return
        by_date.setdefault(date, {"date": date})
        if col == "steps":  # 걸음은 하루 합계
            by_date[date][col] = (by_date[date].get(col) or 0) + val
        else:
            by_date[date][col] = val

    if isinstance(metrics, dict):  # 단순 포맷
        d = parse_dt(metrics.get("date")) or datetime.now()
        for k, v in metrics.items():
            if k in METRIC_MAP:
                put(d.strftime("%Y-%m-%d"), METRIC_MAP[k], _num(v))
        return list(by_date.values())

    for m in metrics:
        if not isinstance(m, dict):
            continue
        col = METRIC_MAP.get(str(m.get("name", "")).lower())
        if not col:
            continue
        units = _units(m)
        for s in m.get("data") or []:
            if not isinstance(s, dict):
                continue
            d = parse_dt(s.get("date"))
            if not d:
                continue
            if col == "sleep_h":
                val = _num(s.get("asleep") or s.get("totalSleep") or s.get("qty"))
                if val is not None and (units in ("min", "minutes") or val > 24):
                    val = val / 60
                put(d.strftime("%Y-%m-%d"), col, val)
            else:
                raw = s.get("qty") if "qty" in s else s.get("Avg", s.get("value"))
                put(d.strftime("%Y-%m-%d"), col, _num(raw))
    return list(by_date.values())


def _speed_kmh(v: Any) -> Optional[float]:
    """'10.6 km/h', '2.9 m/s', '5:40 /km' 같은 표기를 km/h 로."""
    if v is None:
        return None
    if isinstance(v, (int, float)):
        return float(v)
    s = str(v).strip().lower()
    m = re.match(r"(\d+):(\d{1,2})", s)  # 분:초 /km 페이스
    if m and ("/km" in s or "min" in s):
        sec = int(m.group(1)) * 60 + int(m.group(2))
        return 3600 / sec if sec else None
    q = _num(s)
    if q is None:
        return None
    if "m/s" in s:
        return q * 3.6
    if "min/km" in s or "/km" in s:
        return 60 / q if q else None
    if "mph" in s or "mi/h" in s:
        return q * 1.609344
    return q


def _hour_key(s: Any) -> Optional[str]:
    d = parse_dt(s)
    return d.strftime("%Y-%m-%dT%H:00:00") if d else None


def parse_hourly(payload: dict) -> list:
    """단축어가 보내는 '시간별 그룹' 샘플로 러닝을 복원한다 (iOS 단축어는 운동 기록을 직접 못 꺼내므로).

    {"hourly": {"speed": [{"start": "...", "value": "10.6 km/h"}], "distance": [{"start","value":"6.4 km"}],
                "hr": [{"start","value":"148 count/min"}]}}
    - 달리기 속도 샘플은 애플워치 러닝 워크아웃 중에만 기록되므로 그 시간대 = 러닝.
    - 연속된 시간대는 한 번의 러닝으로 합치고, 거리는 그 시간대 걷기+달리기 거리 합, 시간은 거리/속도로 추정.
    """
    h = payload.get("hourly")
    if not isinstance(h, dict):
        return []

    def items(name: str) -> list:
        """단축어가 [[...]] 로 한 겹 더 싸거나, 사전을 JSON 문자열로 보내도 풀어준다."""
        raw = h.get(name) or []
        if isinstance(raw, (dict, str)):
            raw = [raw]
        out = []
        for x in raw:
            if isinstance(x, list):
                out.extend(x)
            else:
                out.append(x)
        import json
        fixed = []
        for x in out:
            if isinstance(x, str):
                # 단축어는 목록을 "{...}\n{...}\n{...}" 한 덩어리 문자열로 보낸다
                for line in x.splitlines():
                    line = line.strip()
                    if line.startswith("{"):
                        try:
                            fixed.append(json.loads(line))
                        except ValueError:
                            pass
            else:
                fixed.append(x)
        return fixed

    def lines(v) -> list:
        if v is None:
            return []
        if isinstance(v, list):
            out = []
            for x in v:
                out += lines(x)
            return out
        return [ln.strip() for ln in str(v).splitlines() if ln.strip()]

    def pairs(name: str, conv):
        """(시간키, 값) 목록. 같은 시간대에 여러 개가 올 수 있다(원본 심박 샘플)."""
        out = []
        for s in items(name):  # 형식 1: [{"start","value"}, ...] (반복문 방식)
            if not isinstance(s, dict):
                continue
            k = _hour_key(s.get("start") or s.get("date"))
            v = conv(s.get("value") if "value" in s else s.get("qty"))
            if k and v is not None:
                out.append((k, v))
        # 형식 2: "<name>_dates" / "<name>_values" 줄바꿈 목록 (반복문 없는 빠른 방식)
        dates, values = lines(h.get(f"{name}_dates")), lines(h.get(f"{name}_values"))
        if dates and values and len(dates) == len(values):
            for d, v in zip(dates, values):
                k, val = _hour_key(d), conv(v)
                if k and val is not None:
                    out.append((k, val))
        elif dates or values:
            import logging
            logging.getLogger(__name__).warning("hourly %s: dates=%d values=%d 개수 불일치", name, len(dates), len(values))
        return out

    def table(name: str, conv):
        return dict(pairs(name, conv))

    speed = table("speed", _speed_kmh)
    dist = table("distance", lambda v: _num(v) / 1000 if _units(v) in ("m", "meters") else _num(v))
    # 심박: 원본 샘플(시간대당 여러 개, 값 100~220)이면 정확 모드. 시간별 그룹(합계, 수만 단위)이면 무시.
    hr_samples: dict = {}
    for k, v in pairs("hr", _num):
        if HR_RUN_MIN_BPM <= v <= 250:  # 러닝 중 심박만 (걷기/휴식 샘플 제외)
            hr_samples.setdefault(k, []).append(v)
    hr_raw_mode = any(len(v) >= 3 for v in hr_samples.values())
    hr = {} if hr_raw_mode else {k: v[0] for k, v in hr_samples.items() if len(v) == 1}
    # 케이던스 재료: 달리기 보폭 길이(m, 시간별 평균) 또는 걸음 수(시간별 합계)
    stride = table("stride", lambda v: (_num(v) / 100 if _units(v) == "cm" else _num(v)))
    steps = table("steps", _num)
    # 'steps' 로 보냈지만 값이 0.5~2.5 면 보폭 길이(m) 를 잘못 이름 붙인 것 → 보폭으로 처리
    if steps and max(steps.values()) < 5:
        stride = {**stride, **steps}
        steps = {}
    energy = table("energy", lambda v: (_num(v) / 4.184 if _units(v) in ("kj", "kilojoule", "kilojoules") else _num(v)))
    # 수영: 수영 거리(m, 시간별 합계, Watch) · 스트로크 수(시간별 합계)
    swim = table("swim", lambda v: (_num(v) * 1000 if _units(v) == "km" else (_num(v) * 0.9144 if _units(v) in ("yd", "yard", "yards") else _num(v))))
    strokes = table("strokes", _num)

    def points(name: str, conv) -> list:
        """(정확한 시각, 값) 목록 — 시간별로 뭉개지 않은 원본 샘플."""
        out = []
        dates, values = lines(h.get(f"{name}_dates")), lines(h.get(f"{name}_values"))
        if dates and values and len(dates) == len(values):
            for d_, v_ in zip(dates, values):
                dt, val = parse_dt(d_), conv(v_)
                if dt and val is not None:
                    out.append((dt, val))
        for s in items(name):
            if isinstance(s, dict):
                dt, val = parse_dt(s.get("start") or s.get("date")), conv(s.get("value") if "value" in s else s.get("qty"))
                if dt and val is not None:
                    out.append((dt, val))
        out.sort()
        return out

    # (선택) 바퀴 종료 시각: ##strokes_ends 를 strokes_dates 와 같은 순서로 보내면 바퀴 시간·휴식이 정확해진다
    stroke_ends = {}
    sd, se = lines(h.get("strokes_dates")), lines(h.get("strokes_ends") or h.get("strokes_end"))
    if sd and len(sd) == len(se):
        for d_, e_ in zip(sd, se):
            a_, b_ = parse_dt(d_), parse_dt(e_)
            if a_ and b_ and 5 <= (b_ - a_).total_seconds() <= 300:
                stroke_ends[a_] = b_
    payload.setdefault("_swim", {"swim": swim, "strokes": strokes, "hr_samples": hr_samples, "hr_raw_mode": hr_raw_mode, "energy": energy,
                                 "stroke_points": points("strokes", _num), "hr_points": points("hr", _num), "stroke_ends": stroke_ends})

    run_hours = sorted(k for k, v in speed.items() if v >= 5.5)
    runs, block = [], []
    for k in run_hours:
        if block and (parse_dt(k) - parse_dt(block[-1])).total_seconds() > 3600:
            runs.append(block)
            block = []
        block.append(k)
    if block:
        runs.append(block)

    out = []
    for hours in runs:
        d_sum = sum(dist.get(k, 0) for k in hours)  # 시간대 걷기+달리기 거리 합 (걷기 포함이라 과대)
        v = sum(speed[k] for k in hours) / len(hours)
        if not v:
            continue
        samples = [x for k in hours for x in hr_samples.get(k, [])] if hr_raw_mode else []
        avg_hr = max_hr = None
        if len(samples) >= 30:
            # 애플워치는 운동 중 약 4.5초마다 심박을 기록 → 샘플 수로 러닝 시간, 속도×시간으로 거리 (실측 대비 오차 ≈ 0)
            dur = len(samples) * HR_SAMPLE_INTERVAL_S
            d_km = v * dur / 3600
            avg_hr, max_hr = round(sum(samples) / len(samples), 1), max(samples)
            method = "hr_samples"
        else:
            if d_sum < 1.0:
                continue
            d_km, dur = d_sum, d_sum / v * 3600
            hrs = [hr[k] for k in hours if hr.get(k)]
            avg_hr = round(sum(hrs) / len(hrs), 1) if hrs else None
            method = "hourly_sum"
        if d_km < 1.0:
            continue
        # 케이던스(분당 걸음): 속도(m/min) ÷ 보폭(m). 보폭이 없으면 시간대 걸음 수 ÷ 러닝 시간
        # 걸음 수(워치) ÷ 러닝 시간이 애플 피트니스 앱의 케이던스와 같은 방식이라 우선. 보폭은 걷기 샘플이 섞여 부정확 → 보조
        cadence = None
        st = sum(steps.get(k, 0) for k in hours)
        if st and dur:
            cadence = round(st / (dur / 60))
        else:
            strides = [stride[k] for k in hours if stride.get(k) and 0.8 <= stride[k] <= 1.6]
            if strides:
                cadence = round(v * 1000 / 60 / (sum(strides) / len(strides)))
        if not cadence or not 120 <= cadence <= 220:
            cadence = None
        kcal = sum(energy.get(k, 0) for k in hours) or None
        start = parse_dt(hours[0])
        out.append({
            "start": start.isoformat(timespec="seconds"),
            "end": (start + timedelta(seconds=dur)).isoformat(timespec="seconds"),
            "duration_s": round(dur), "distance_km": round(d_km, 3),
            "avg_hr": avg_hr, "max_hr": max_hr, "cadence": cadence, "sport": "run",
            "energy_kcal": round(kcal) if kcal else None, "elev_gain_m": None, "source": "shortcut_hourly",
            "raw": {"hours": hours, "speed_kmh": round(v, 2), "method": method, "hr_samples": len(samples),
                    "hourly_distance_sum": round(d_sum, 2), "note": "단축어 시간별 샘플로 복원"},
        })
    return out


def parse_swim_hourly(payload: dict) -> list:
    """수영 세션 복원: 수영 거리가 있는 시간대 = 수영. 시간은 심박 샘플 수 × 4.5초, 스트로크·칼로리는 그 시간대 합계."""
    if "_swim" not in payload:
        parse_hourly(payload)  # 시간별 표를 채운다
    sw = payload.get("_swim") or {}
    swim, strokes, energy = sw.get("swim") or {}, sw.get("strokes") or {}, sw.get("energy") or {}
    hr_samples, raw_mode = sw.get("hr_samples") or {}, sw.get("hr_raw_mode")
    hours_all = sorted(k for k, v in swim.items() if v >= 100)
    blocks, blk = [], []
    for k in hours_all:
        if blk and (parse_dt(k) - parse_dt(blk[-1])).total_seconds() > 3600:
            blocks.append(blk)
            blk = []
        blk.append(k)
    if blk:
        blocks.append(blk)
    stroke_points = sw.get("stroke_points") or []
    hr_points = sw.get("hr_points") or []
    out = []
    for hours in blocks:
        meters = sum(swim.get(k, 0) for k in hours)
        if meters < 100:
            continue
        h0, h1 = parse_dt(hours[0]), parse_dt(hours[-1]) + timedelta(hours=1)
        # 바퀴(25m)마다 남는 스트로크 샘플(그룹화 없음으로 보낸 경우): 첫 바퀴~마지막 바퀴 시각 = 세션 시간
        laps = [(t, v) for t, v in stroke_points if h0 <= t < h1]
        if len(laps) >= 3:
            start, last = laps[0][0], laps[-1][0]
            dur = (last - start).total_seconds() + 35  # 마지막 바퀴 시간 보정
            st = sum(v for _, v in laps)
            span_hr = [v for t, v in hr_points if start <= t <= last + timedelta(seconds=60) and 60 <= v <= 220]
            avg_hr = round(sum(span_hr) / len(span_hr), 1) if span_hr else None
            max_hr = max(span_hr) if span_hr else None
            method, lengths = "lap_samples", len(laps)
            ends = sw.get("stroke_ends") or {}
            # 인터벌 분석용: [시작부터의 초, 바퀴 소요 초(종료 시각이 온 경우만), 스트로크 수]
            lap_rows = [[round((t - start).total_seconds()), round((ends[t] - t).total_seconds(), 1) if t in ends else None, v] for t, v in laps]
        else:
            lap_rows = None
            start = h0
            samples = [x for k in hours for x in hr_samples.get(k, [])] if raw_mode else []
            if len(samples) >= 30:
                dur = len(samples) * HR_SAMPLE_INTERVAL_S
                avg_hr, max_hr, method = round(sum(samples) / len(samples), 1), max(samples), "hr_samples"
            else:
                dur = meters / 100 * 150  # 심박 없으면 100m 2:30 가정
                avg_hr, max_hr, method = None, None, "assumed_pace"
            st = sum(strokes.get(k, 0) for k in hours) or None
            lengths = None
        kcal = sum(energy.get(k, 0) for k in hours) or None
        out.append({
            "start": start.replace(second=0).isoformat(timespec="seconds"),
            "end": (start + timedelta(seconds=dur)).isoformat(timespec="seconds"),
            "duration_s": round(dur), "distance_km": round(meters / 1000, 3),
            "avg_hr": avg_hr, "max_hr": max_hr, "cadence": None, "sport": "swim",
            "strokes": round(st) if st else None, "energy_kcal": round(kcal) if kcal else None, "elev_gain_m": None,
            "source": "shortcut_hourly",
            "raw": {"hours": hours, "method": method, "lengths": lengths, "meters": round(meters), "laps": lap_rows},
        })
    return out


def parse_body(body: bytes):
    """요청 본문이 JSON 이면 그대로, 아니면 '##이름' 구역으로 나뉜 텍스트를 hourly 사전으로 변환.

    ##speed_dates
    2026-09-08T20:05:49+09:00
    ##speed_values
    10.06 km/h
    ...
    """
    import json
    text = body.decode("utf-8", errors="replace").lstrip("﻿").strip()
    if not text:
        return {}
    if text[0] in "{[":
        try:
            return json.loads(text)
        except ValueError:
            pass
    sections, current = {}, None
    for line in text.splitlines():
        s = line.strip()
        if s.startswith("##"):
            # 키 정규화: 공백 제거, 오타 허용 (energy_ dates → energy_dates, energy_value → energy_values)
            key = re.sub(r"\s+", "", s[2:].lower())
            key = re.sub(r"_date$", "_dates", key)
            key = re.sub(r"_value$", "_values", key)
            current = key
            sections[current] = []
        elif current and s:
            sections[current].append(s)
    if not sections:
        return {}
    return {"hourly": {k: "\n".join(v) for k, v in sections.items()}}


def hourly_counts(payload: dict) -> dict:
    """디버깅용: 시간별 샘플이 종류별로 몇 시간대 들어왔는지."""
    h = payload.get("hourly")
    if not isinstance(h, dict):
        return {}
    counts = {}
    for name in ("speed", "distance", "hr", "stride", "steps", "swim", "strokes", "energy"):
        raw = h.get(name) or h.get(f"{name}_dates") or []
        if isinstance(raw, (dict, str)):
            raw = [raw]
        n = 0
        for x in raw:
            if isinstance(x, str):
                n += sum(1 for line in x.splitlines() if line.strip())
            elif isinstance(x, list):
                n += len(x)
            else:
                n += 1
        counts[name] = n
    return counts


def parse_payload(payload: dict):
    workouts = parse_workouts(payload) + parse_hourly(payload) + parse_swim_hourly(payload)
    payload.pop("_swim", None)
    return workouts, parse_metrics(payload)
