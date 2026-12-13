"""원본 전국도시공원정보표준데이터.csv → app/data/parks.csv 정제 빌드.

- 운동 부적합 유형(어린이·묘지·소공원) 제외
- 위경도 결측·한국 범위 밖 이상치 제거
- 필요한 컬럼만(name, type, lat, lng, address, area(㎡), exercise) + UTF-8

사용법(프로젝트 루트에서): python scripts/build_parks.py [원본CSV경로]
"""
import sys
from pathlib import Path

import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
RAW = Path(sys.argv[1]) if len(sys.argv) > 1 else ROOT / "전국도시공원정보표준데이터.csv"
OUT = ROOT / "app" / "data" / "parks.csv"
EXCLUDE = {"어린이공원", "묘지공원", "소공원"}

cols = ["공원명", "공원구분", "소재지도로명주소", "위도", "경도", "공원면적", "공원보유시설(운동시설)"]
df = pd.read_csv(RAW, encoding="cp949", usecols=cols)
n0 = len(df)
df = df.dropna(subset=["위도", "경도"])
df = df[~df["공원구분"].isin(EXCLUDE)]
df = df[df["위도"].between(33, 39) & df["경도"].between(124, 132)]
df["공원면적"] = pd.to_numeric(df["공원면적"], errors="coerce").fillna(0).round().astype(int)
out = df.rename(columns={
    "공원명": "name", "공원구분": "type", "소재지도로명주소": "address",
    "위도": "lat", "경도": "lng", "공원면적": "area", "공원보유시설(운동시설)": "exercise",
})[["name", "type", "lat", "lng", "address", "area", "exercise"]]
OUT.parent.mkdir(parents=True, exist_ok=True)
out.to_csv(OUT, index=False, encoding="utf-8")
print(f"{n0} → {len(out)} 행 → {OUT}")
