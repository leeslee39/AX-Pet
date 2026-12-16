"""근처 공원 추천 스킬 — 사용자 GPS 기준 '운동 가능한' 근처 공원을 거리(m)와 함께 찾는다.

전국도시공원정보표준데이터.csv를 사용. 묘지공원·어린이공원·소공원처럼 운동하기 어려운 유형은 제외.
위치는 GPS와 동일하게 앱에 실시간 요청(gps_request) 후 최신 LocationHistory를 사용한다.
"""
import math
from functools import lru_cache
from pathlib import Path

from app.agents.skills.base import SkillResult

name = "park"
description = "현재 위치 기준 근처에서 운동할 수 있는 공원을 거리(m)와 함께 찾는다 (묘지·어린이·소공원 등 제외)"

# 사전 정제된 공원 데이터. 원본 전국도시공원정보표준데이터.csv를 scripts/build_parks.py로 가공:
# 운동 부적합 유형(어린이·묘지·소공원) 제외 + 이상 좌표 제거 + 필요한 컬럼만 + UTF-8.
# 컬럼: name, type, lat, lng, address, area(㎡), exercise(운동시설)
_CSV = Path(__file__).parents[2] / "data" / "parks.csv"


@lru_cache(maxsize=1)
def _load():
    """정제된 공원 데이터를 1회 로드해 캐시."""
    import pandas as pd
    return pd.read_csv(_CSV)


def run(user_id: str, radius_m: int = 2000, limit: int = 5,
        prefer_large: bool = False, **kwargs) -> SkillResult:
    """prefer_large=True면 '넓은 곳' 요청 — 반경을 넓혀 면적순으로 정렬."""
    from app.agents.skills.location import resolve_current_location
    import numpy as np

    # 실시간 현재 위치 확보 — 앱이 응답 안 하면 옛 좌표로 추측하지 않고 정직하게 안내
    # 지도·산책 중 3분마다 위치가 쌓이므로 30분 안의 위치면 근처 공원을 찾기에 충분하다
    loc = resolve_current_location(user_id, max_age_min=30)
    if not loc:
        return SkillResult(name=name, content=(
            "현재 위치를 확인하지 못했어요. 앱에서 위치 권한을 켜고 다시 시도하거나, "
            "지금 어디 계신지(동/역 이름) 알려주시면 근처 공원을 찾아드릴게요."))

    try:
        df = _load()
    except Exception as e:
        return SkillResult(name=name, content="", error=f"공원 데이터 로드 실패: {e}")

    lat = np.radians(df["lat"].to_numpy())
    lon = np.radians(df["lng"].to_numpy())
    lat0, lon0 = math.radians(loc.lat), math.radians(loc.lng)
    a = np.sin((lat - lat0) / 2) ** 2 + math.cos(lat0) * np.cos(lat) * np.sin((lon - lon0) / 2) ** 2
    dist = 2 * 6371000 * np.arcsin(np.sqrt(a))   # 미터

    rad = max(radius_m, 3000) if prefer_large else radius_m   # '넓은 곳'은 조금 더 멀리까지 탐색
    near = df.assign(dist_m=dist)
    near = near[near["dist_m"] <= rad]
    if near.empty:
        return SkillResult(name=name, content=f"반경 {rad}m 내에 운동 가능한 공원이 없음")

    if prefer_large:
        near = near.sort_values(["area", "dist_m"], ascending=[False, True]).head(limit)
        title = f"근처 넓은 공원 (면적순, 반경 {rad // 1000}km 내)"
    else:
        near = near.sort_values("dist_m").head(limit)
        title = "근처 운동 가능 공원 (가까운 순)"

    lines = []
    for _, r in near.iterrows():
        area = int(r["area"])
        area_txt = f" · 약 {area:,}㎡" if area > 0 else ""
        ex = r["exercise"]
        ex_txt = f" · 운동시설: {ex.strip()}" if isinstance(ex, str) and ex.strip() else ""
        lines.append(f"{r['name']}({r['type']}) — 약 {int(round(r['dist_m']))}m{area_txt}{ex_txt}")
    return SkillResult(name=name, content=f"{title}:\n" + "\n".join(lines))
