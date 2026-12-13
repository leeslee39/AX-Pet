"""생성된 펫 PNG 정리 — 배경 잔여 알파 제거, 테두리 색 번짐(fringe) 제거, 정사각형 크기 정규화.

사용: python3 scripts/clean_pet_png.py <입력.png> [<입력2.png> ...] --out <출력 폴더> [--size 512]
필요: pillow, numpy
"""
import argparse
from pathlib import Path

import numpy as np
from PIL import Image, ImageFilter

DEFAULT_SIZE = 512  # 앱 표시 최대 약 220pt @3x 에 맞춘 크기
ALPHA_FLOOR = 24  # 이보다 옅은 알파는 배경 잔여물로 보고 지운다


def clean(src: Path, dst: Path, size: int = DEFAULT_SIZE, floor: int = ALPHA_FLOOR) -> None:
    img = Image.open(src).convert("RGBA")
    rgba = np.array(img).astype(np.float32)
    alpha = rgba[..., 3]

    # 1) 배경 잔여물 제거
    alpha[alpha < floor] = 0

    # 2) 테두리 1px 안쪽으로 깎고 살짝 부드럽게 → 가장자리 색 번짐 제거
    a_img = Image.fromarray(alpha.astype(np.uint8), "L")
    a_img = a_img.filter(ImageFilter.MinFilter(3)).filter(ImageFilter.GaussianBlur(0.8))
    alpha = np.array(a_img).astype(np.float32)

    # 3) 반투명 가장자리의 색을 안쪽 불투명 색으로 채움 (주변 불투명 픽셀 평균)
    opaque = alpha >= 250
    rgb = rgba[..., :3]
    if opaque.any():
        weight = Image.fromarray((opaque * 255).astype(np.uint8), "L").filter(ImageFilter.BoxBlur(3))
        w = np.array(weight).astype(np.float32)[..., None] / 255.0
        blurred = np.stack(
            [np.array(Image.fromarray((rgb[..., c] * opaque).astype(np.uint8), "L").filter(ImageFilter.BoxBlur(3)))
             for c in range(3)],
            axis=-1,
        ).astype(np.float32)
        fill = np.where(w > 0.01, blurred / np.maximum(w, 1e-3), rgb)
        edge = (alpha > 0) & (alpha < 250)
        rgb[edge] = fill[edge]

    out = np.dstack([np.clip(rgb, 0, 255), alpha]).astype(np.uint8)
    result = Image.fromarray(out, "RGBA")

    # 4) 정사각형 size 로 맞춤 (가운데 정렬 유지)
    if result.size != (size, size):
        result = result.resize((size, size), Image.LANCZOS)
    dst.parent.mkdir(parents=True, exist_ok=True)
    result.save(dst, optimize=True)


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("inputs", nargs="+", type=Path)
    ap.add_argument("--out", type=Path, required=True)
    ap.add_argument("--size", type=int, default=DEFAULT_SIZE)
    ap.add_argument("--floor", type=int, default=ALPHA_FLOOR, help="이보다 옅은 알파를 지움 (배경 빛무리가 남으면 올림)")
    args = ap.parse_args()
    for src in args.inputs:
        dst = args.out / src.name
        clean(src, dst, args.size, args.floor)
        print(f"{src.name} → {dst}")


if __name__ == "__main__":
    main()
