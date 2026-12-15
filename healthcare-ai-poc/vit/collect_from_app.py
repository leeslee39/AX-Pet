"""앱에서 쌓인 식습관 미션 인증 사진으로 학습용 CSV 를 만든다 (서버에서 실행).

    python -m vit.collect_from_app --out vit/data/app.csv [--db healthcare.db] [--min-confidence 0.7]

DietMissionLog 의 마지막 판정(멀티모달 LLM)을 라벨로 쓴다.
  · 성공 → 그 카테고리가 맞음, 실패 → 그 카테고리가 아님
  · 어느 쪽이든 다른 카테고리는 확인한 적이 없으므로 '모름'으로 두어 학습에서 뺀다 (known=partial)
LLM 판정이 정답은 아니므로 --min-confidence 로 확신이 낮은 판정은 거른다.
사진은 사용자 사진이므로 서버 밖으로 옮기지 말고 서버에서 학습할 것.
"""
import argparse
import csv
import os
import sqlite3
from pathlib import Path

from vit.categories import CATEGORIES


def collect(db: Path, out: Path, min_conf: float = 0.0) -> dict:
    con = sqlite3.connect(f"file:{db}?mode=ro", uri=True)
    rows = con.execute(
        "SELECT image_path, category, status, confidence FROM diet_mission_log "
        "WHERE status IN ('success', 'fail') AND image_path IS NOT NULL").fetchall()
    con.close()
    stats = {"rows": len(rows), "written": 0, "missing_file": 0, "unknown_category": 0, "low_confidence": 0}
    out.parent.mkdir(parents=True, exist_ok=True)
    with out.open("w", encoding="utf-8", newline="") as f:
        w = csv.writer(f)
        w.writerow(["path", "labels", "negatives", "known"])
        for path, category, status, conf in rows:
            if category not in CATEGORIES:
                stats["unknown_category"] += 1
            elif conf is not None and conf < min_conf:
                stats["low_confidence"] += 1
            elif not Path(path).is_file():
                stats["missing_file"] += 1
            else:
                # CSV 위치 기준 상대 경로 — dataset.load_dataset 이 CSV 폴더에서 찾는다
                rel = os.path.relpath(Path(path).resolve(), out.parent.resolve())
                w.writerow([rel, category if status == "success" else "", "" if status == "success" else category,
                            "partial"])
                stats["written"] += 1
    return stats


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--db", type=Path, default=Path("healthcare.db"))
    ap.add_argument("--out", type=Path, required=True)
    ap.add_argument("--min-confidence", type=float, default=0.0)
    a = ap.parse_args()
    stats = collect(a.db, a.out, a.min_confidence)
    print(f"인증 기록 {stats['rows']}건 → 학습용 {stats['written']}장 "
          f"(사진 없음 {stats['missing_file']}, 확신 낮음 {stats['low_confidence']}, 모르는 카테고리 {stats['unknown_category']})")
    print(f"저장: {a.out}")
    # 성공 사진만 있으면 '아님'을 배우지 못한다 — 다른 카테고리 사진과 섞어 쓰는 게 좋다


if __name__ == "__main__":
    main()
