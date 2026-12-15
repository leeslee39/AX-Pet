"""학습 데이터 읽기 — 폴더 또는 CSV. 라벨은 [N, C] 0/1, mask 는 그 칸을 알고 있는지(1) 모르는지(0).

  · 폴더: data/<카테고리>/*.jpg     사진 한 장 = 카테고리 하나. other/ = 어디에도 안 맞음. 모든 칸을 안다.
  · CSV : path,labels[,negatives][,known]
          labels    = 맞는 카테고리 (| 로 여러 개)
          negatives = 아닌 것으로 확인된 카테고리
          known     = partial 이면 labels·negatives 에 적힌 칸만 알고 나머지는 '모름'(학습에서 뺀다).
                      비어 있으면 labels 에 없는 칸은 모두 '아님'으로 본다.
          앱 인증 사진은 '채소인가?' 하나만 확인된 것이라 partial 이다 — collect_from_app.py 가 그렇게 만든다.
"""
import csv
from pathlib import Path

import numpy as np

from vit.categories import CATEGORIES

IMAGE_EXT = {".jpg", ".jpeg", ".png", ".webp"}


def _names(cell: str | None, where: str) -> list[str]:
    names = [x.strip() for x in (cell or "").split("|") if x.strip()]
    unknown = set(names) - set(CATEGORIES)
    if unknown:
        raise ValueError(f"모르는 카테고리 {unknown}: {where}")
    return names


def load_dataset(data: Path) -> tuple[list[Path], np.ndarray, np.ndarray]:
    """(사진 경로, 라벨 [N, C], 아는 칸 mask [N, C])"""
    paths, labels, masks = [], [], []
    if data.is_file():
        with data.open(encoding="utf-8") as f:
            for row in csv.DictReader(f):
                pos = _names(row.get("labels"), row["path"])
                neg = _names(row.get("negatives"), row["path"])
                partial = (row.get("known") or "").strip() == "partial"
                paths.append((data.parent / row["path"]).resolve())
                labels.append([c in pos for c in CATEGORIES])
                masks.append([(c in pos or c in neg) if partial else True for c in CATEGORIES])
    else:
        for sub in sorted(p for p in data.iterdir() if p.is_dir()):
            if sub.name not in CATEGORIES and sub.name != "other":
                raise ValueError(f"모르는 카테고리 폴더: {sub.name}")
            for img in sorted(sub.rglob("*")):
                if img.suffix.lower() in IMAGE_EXT:
                    paths.append(img)
                    labels.append([c == sub.name for c in CATEGORIES])
                    masks.append([True] * len(CATEGORIES))
    if not paths:
        raise ValueError(f"사진이 없어요: {data}")
    return paths, np.array(labels, dtype=np.float32), np.array(masks, dtype=np.float32)
