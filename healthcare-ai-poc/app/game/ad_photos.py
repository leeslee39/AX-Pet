"""광고 스팟 장소 사진 — uploads/ads/<spot_id>.jpg 한 장. 파일이 있으면 그 광고에 사진이 붙는다.
출처를 밝혀야 하는 사진(CC BY 등)은 <spot_id>.txt 에 출처를 함께 저장하고 앱이 사진 위에 보여준다.

올리는 방법
  · API : POST /api/game/sponsored/{id}/photo (관리자 키, multipart image)
  · 서버: python -m app.game.ad_photos <spot_id> <사진 파일> [출처]
"""
import io
import sys
from pathlib import Path

from PIL import Image, ImageOps

PHOTO_DIR = Path(__file__).parents[2] / "uploads" / "ads"
MAX_SIDE = 1200
MAX_BYTES = 15 * 1024 * 1024


def photo_path(spot_id: int) -> Path:
    return PHOTO_DIR / f"{spot_id}.jpg"


def photo_url(spot_id: int) -> str | None:
    """앱이 쓰는 상대 주소. 사진을 바꾸면 v 가 달라져 앱 캐시가 갱신된다."""
    p = photo_path(spot_id)
    return f"/api/game/sponsored/{spot_id}/photo?v={int(p.stat().st_mtime)}" if p.is_file() else None


def photo_credit(spot_id: int) -> str | None:
    p = photo_path(spot_id).with_suffix(".txt")
    return (p.read_text(encoding="utf-8").strip() or None) if p.is_file() and photo_path(spot_id).is_file() else None


def save_photo(spot_id: int, data: bytes, credit: str | None = None) -> None:
    """사진을 줄여 JPEG 로 저장한다. 위치 등 촬영 정보(EXIF)는 남기지 않는다. 이미지가 아니면 ValueError."""
    if not data or len(data) > MAX_BYTES:
        raise ValueError("사진은 15MB 이하여야 합니다")
    try:
        img = ImageOps.exif_transpose(Image.open(io.BytesIO(data))).convert("RGB")
    except Exception as e:
        raise ValueError("사진 파일을 읽을 수 없습니다") from e
    img.thumbnail((MAX_SIDE, MAX_SIDE))
    PHOTO_DIR.mkdir(parents=True, exist_ok=True)
    tmp = photo_path(spot_id).with_suffix(".tmp")
    img.save(tmp, "JPEG", quality=85)
    tmp.replace(photo_path(spot_id))
    note = photo_path(spot_id).with_suffix(".txt")
    if credit:
        note.write_text(credit, encoding="utf-8")
    else:
        note.unlink(missing_ok=True)      # 새 사진에 예전 출처가 남지 않게


if __name__ == "__main__":
    if len(sys.argv) not in (3, 4) or not sys.argv[1].isdigit():
        sys.exit("사용법: python -m app.game.ad_photos <spot_id> <사진 파일> [출처]")
    save_photo(int(sys.argv[1]), Path(sys.argv[2]).read_bytes(), sys.argv[3] if len(sys.argv) == 4 else None)
    print(photo_url(int(sys.argv[1])))
