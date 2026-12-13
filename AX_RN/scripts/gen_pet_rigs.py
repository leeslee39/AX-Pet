"""assets/pets/png 의 각 그림에서 몸 범위(알파 > 150)를 재서 src/game/petRigs.ts 를 생성한다.
앱의 자동 뼈대(SkinnedPet)가 이 범위로 발·몸통·머리·윗부분 구간을 나눈다.

사용: python3 scripts/gen_pet_rigs.py   (pillow 필요)
"""
import json
from pathlib import Path

from PIL import Image

ROOT = Path(__file__).resolve().parent.parent
SRC = ROOT / "assets/pets/png"
OUT = ROOT / "src/game/petRigs.ts"
SIZE = 512  # 좌표계 (PNG 한 변)


def bounds(path: Path) -> list[int]:
    alpha = Image.open(path).convert("RGBA").getchannel("A").resize((SIZE, SIZE))
    box = alpha.point(lambda a: 255 if a > 150 else 0).getbbox() or (0, 0, SIZE, SIZE)
    return [int(v) for v in box]  # x0, y0, x1, y1


def main() -> None:
    rigs = {p.stem: bounds(p) for p in sorted(SRC.glob("*.png"))}
    body = ",\n".join(f"  {json.dumps(k)}: {v}" for k, v in rigs.items())
    OUT.write_text(
        "// 자동 생성 — scripts/gen_pet_rigs.py. 직접 수정하지 말 것.\n"
        "// 그림 이름(<species>_<stage> 또는 egg) → 512 좌표계의 몸 범위 [x0, y0, x1, y1]\n"
        f"export const PET_RIGS: Record<string, [number, number, number, number]> = {{\n{body},\n}};\n"
    )
    print(f"{len(rigs)}개 → {OUT.relative_to(ROOT)}")


if __name__ == "__main__":
    main()
