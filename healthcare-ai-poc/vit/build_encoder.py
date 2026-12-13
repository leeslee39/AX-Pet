"""멀티모달 모델에서 비전 인코더(ViT)만 떼어 저장한다.

    # Gemma 3 에서 떼기 (Hugging Face 로그인·라이선스 동의 필요)
    python -m vit.build_encoder --source google/gemma-3-4b-it --out vit/models/gemma3-vit

    # SigLIP 원본 (텍스트 인코더도 함께 저장 → 학습 없이 바로 판정 가능)
    python -m vit.build_encoder --source google/siglip-so400m-patch14-384 --out vit/models/siglip

저장된 폴더는 encoder.Encoder 가 그대로 불러 쓴다. Gemma 에서 뗀 가중치는 Gemma 이용 약관을 따른다.
"""
import argparse
import json
from pathlib import Path

import torch
from transformers import AutoConfig, AutoImageProcessor, AutoModel, AutoProcessor

# 멀티모달 모델마다 비전 인코더가 붙어 있는 이름이 다르다
_TOWER_PATHS = ["vision_tower", "model.vision_tower", "vision_model", "model.vision_model", "visual", "model.visual"]


def find_vision_tower(model: torch.nn.Module) -> tuple[str, torch.nn.Module]:
    for path in _TOWER_PATHS:
        obj = model
        try:
            for part in path.split("."):
                obj = getattr(obj, part)
        except AttributeError:
            continue
        if isinstance(obj, torch.nn.Module):
            return path, obj
    names = [n for n, _ in model.named_children()]
    raise ValueError(f"비전 인코더를 찾지 못했어요. 최상위 모듈: {names}")


def build(source: str, out: Path, dtype: torch.dtype = torch.float32) -> dict:
    out.mkdir(parents=True, exist_ok=True)
    cfg = AutoConfig.from_pretrained(source)

    if cfg.model_type == "siglip":
        # 이미지·텍스트 인코더를 모두 가진 원본 — 통째로 저장해 둔다 (학습 없는 판정에 텍스트 쪽을 쓴다)
        full = AutoModel.from_pretrained(source, torch_dtype=dtype)
        full.save_pretrained(out / "siglip_full")
        AutoProcessor.from_pretrained(source).save_pretrained(out / "siglip_full")
        vision = full.vision_model
        kind = "siglip"
    else:
        from transformers import AutoModelForImageTextToText
        mm = AutoModelForImageTextToText.from_pretrained(source, torch_dtype=dtype, low_cpu_mem_usage=True)
        path, vision = find_vision_tower(mm)
        print(f"비전 인코더: {path} ({type(vision).__name__})")
        kind = cfg.model_type

    # 비전 인코더만 독립 모델로 저장 — AutoModel 로 다시 불러올 수 있는 형태
    vision.save_pretrained(out)
    AutoImageProcessor.from_pretrained(source).save_pretrained(out)
    n_params = sum(p.numel() for p in vision.parameters())
    meta = {"source": source, "kind": kind, "params": n_params, "hidden_size": vision.config.hidden_size,
            "image_size": getattr(vision.config, "image_size", None)}
    (out / "vit_meta.json").write_text(json.dumps(meta, ensure_ascii=False, indent=2))
    print(f"저장: {out}  ({n_params / 1e6:.0f}M 파라미터)")
    return meta


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--source", required=True, help="Hugging Face 모델 id 또는 로컬 경로")
    ap.add_argument("--out", required=True, type=Path)
    ap.add_argument("--bf16", action="store_true", help="bfloat16 으로 저장 (용량 절반)")
    a = ap.parse_args()
    build(a.source, a.out, torch.bfloat16 if a.bf16 else torch.float32)


if __name__ == "__main__":
    main()
