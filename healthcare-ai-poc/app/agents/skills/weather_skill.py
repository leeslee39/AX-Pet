"""날씨 스킬 — 사용자의 최신 위치(GPS)로 기상청 단기예보를 조회해 야외 운동 적합도를 판단.

흐름: 최신 LocationHistory 좌표 → 기상청 격자(nx/ny) 변환 → 단기예보(getVilageFcst) → 요약.
API 키(settings.kma_service_key)가 없거나 위치가 없으면 안전하게 '정보 없음'을 반환한다.
"""
import math
from datetime import timedelta

import httpx

from app.agents.skills.base import SkillResult
from app.config import settings
from app.utils.timeutil import now_kst

name = "weather"
description = "현재 위치의 오늘 날씨(강수·기온·하늘)를 조회해 야외/실내 운동 적합도를 판단"

_KMA_URL = "https://apis.data.go.kr/1360000/VilageFcstInfoService_2.0/getVilageFcst"
_PTY = {"0": "없음", "1": "비", "2": "비/눈", "3": "눈", "4": "소나기"}
_SKY = {"1": "맑음", "3": "구름많음", "4": "흐림"}


def _latlon_to_grid(lat: float, lon: float) -> tuple[int, int]:
    """위경도 → 기상청 격자(nx, ny). (Lambert Conformal Conic, 기상청 공식 파라미터)"""
    RE, GRID = 6371.00877, 5.0
    SLAT1, SLAT2, OLON, OLAT, XO, YO = 30.0, 60.0, 126.0, 38.0, 43, 136
    D = math.pi / 180.0
    re = RE / GRID
    sn = math.tan(math.pi * 0.25 + SLAT2 * D * 0.5) / math.tan(math.pi * 0.25 + SLAT1 * D * 0.5)
    sn = math.log(math.cos(SLAT1 * D) / math.cos(SLAT2 * D)) / math.log(sn)
    sf = math.tan(math.pi * 0.25 + SLAT1 * D * 0.5)
    sf = (sf ** sn) * math.cos(SLAT1 * D) / sn
    ro = math.tan(math.pi * 0.25 + OLAT * D * 0.5)
    ro = re * sf / (ro ** sn)
    ra = math.tan(math.pi * 0.25 + lat * D * 0.5)
    ra = re * sf / (ra ** sn)
    theta = lon * D - OLON * D
    if theta > math.pi:
        theta -= 2.0 * math.pi
    if theta < -math.pi:
        theta += 2.0 * math.pi
    theta *= sn
    nx = int(ra * math.sin(theta) + XO + 0.5)
    ny = int(ro - ra * math.cos(theta) + YO + 0.5)
    return nx, ny


def _base_datetime():
    """단기예보 발표시각(02,05,08,11,14,17,20,23시) 중 현재 이용 가능한 최신값."""
    now = now_kst()
    slots = [2, 5, 8, 11, 14, 17, 20, 23]
    avail = [h for h in slots if now >= now.replace(hour=h, minute=10, second=0, microsecond=0)]
    if avail:
        return now.strftime("%Y%m%d"), f"{max(avail):02d}00"
    return (now - timedelta(days=1)).strftime("%Y%m%d"), "2300"


def run(user_id: str, **kwargs) -> SkillResult:
    from app.agents.skills.location import resolve_current_location

    if not settings.kma_service_key:
        return SkillResult(name=name, content="날씨 정보 없음 (기상청 API 키 미설정)")
    # 날씨는 도시 단위 판단이라 마지막 저장 GPS면 충분 — 나이 제한 없이 사용
    # (라이브 상담이면 실시간 갱신, 백그라운드 코칭이면 마지막 GPS 그대로).
    loc = resolve_current_location(user_id, max_age_min=None)
    if not loc:
        return SkillResult(name=name, content="날씨 정보 없음 (저장된 위치 없음)")

    nx, ny = _latlon_to_grid(loc.lat, loc.lng)
    base_date, base_time = _base_datetime()
    try:
        resp = httpx.get(_KMA_URL, params={
            "serviceKey": settings.kma_service_key, "pageNo": 1, "numOfRows": 300,
            "dataType": "JSON", "base_date": base_date, "base_time": base_time,
            "nx": nx, "ny": ny,
        }, timeout=8.0)
        resp.raise_for_status()
        items = resp.json()["response"]["body"]["items"]["item"]
    except Exception as e:
        return SkillResult(name=name, content="", error=f"기상청 조회 실패: {e}")

    today = now_kst().strftime("%Y%m%d")
    tmn = tmx = None
    pop_max = 0
    pty_set = set()
    sky_today = None
    for it in items:
        if it.get("fcstDate") != today:
            continue
        cat, val = it.get("category"), it.get("fcstValue")
        if cat == "TMN":
            tmn = val
        elif cat == "TMX":
            tmx = val
        elif cat == "POP":
            try:
                pop_max = max(pop_max, int(val))
            except ValueError:
                pass
        elif cat == "PTY" and val != "0":
            pty_set.add(_PTY.get(val, val))
        elif cat == "SKY" and sky_today is None:
            sky_today = _SKY.get(val, val)

    parts = []
    if sky_today:
        parts.append(f"하늘: {sky_today}")
    if tmn or tmx:
        parts.append(f"기온: {tmn or '?'}~{tmx or '?'}℃")
    parts.append(f"강수확률 최대 {pop_max}%")
    if pty_set:
        parts.append(f"강수: {'/'.join(pty_set)} 예상")

    # 야외 적합도 판단 (안전): 강수·폭염·한파·높은 강수확률이면 실내 권장
    unsuit = []
    if pty_set:
        unsuit.append("강수")
    if pop_max >= 60:
        unsuit.append("높은 강수확률")
    try:
        if tmx and int(tmx) >= 33:
            unsuit.append("폭염")
        if tmn and int(tmn) <= -12:
            unsuit.append("한파")
    except ValueError:
        pass
    verdict = (f"야외 운동 부적합({', '.join(unsuit)}) → 실내 운동 권장"
               if unsuit else "야외 운동 가능")

    return SkillResult(name=name, content=f"오늘 날씨 — {', '.join(parts)}. {verdict}")
