"""저장된 비전 인코더를 불러 사진 → 임베딩 벡터로 바꾼다."""
import io
from pathlib import Path

import numpy as np
import torch
from PIL import Image, ImageOps
from transformers import AutoImageProcessor, AutoModel


def pick_device(prefer: str | None = None) -> torch.device:
    if prefer:
        return torch.device(prefer)
    if torch.cuda.is_available():
        return torch.device("cuda")
    if torch.backends.mps.is_available():
        return torch.device("mps")
    return torch.device("cpu")


def load_image(src) -> Image.Image:
    """경로·바이트·PIL 이미지 모두 받는다. 휴대폰 사진의 회전 정보(EXIF)를 반영한다."""
    if isinstance(src, Image.Image):
        img = src
    elif isinstance(src, (bytes, bytearray)):
        img = Image.open(io.BytesIO(src))
    else:
        img = Image.open(src)
    return ImageOps.exif_transpose(img).convert("RGB")


class Encoder:
    """비전 인코더. embed() 는 L2 정규화된 [N, D] 벡터를 돌려준다."""

    def __init__(self, path: str | Path, device: str | None = None, dtype: torch.dtype | None = None):
        self.device = pick_device(device)
        self.dtype = dtype or (torch.bfloat16 if self.device.type == "cuda" else torch.float32)
        self.processor = AutoImageProcessor.from_pretrained(path)
        self.model = AutoModel.from_pretrained(path, torch_dtype=self.dtype).to(self.device).eval()

    @property
    def dim(self) -> int:
        cfg = self.model.config
        return getattr(cfg, "hidden_size", None) or getattr(cfg.vision_config, "hidden_size")

    @torch.inference_mode()
    def embed(self, images, batch_size: int = 16) -> np.ndarray:
        out = []
        for i in range(0, len(images), batch_size):
            batch = [load_image(x) for x in images[i:i + batch_size]]
            pixels = self.processor(images=batch, return_tensors="pt")["pixel_values"]
            res = self.model(pixel_values=pixels.to(self.device, self.dtype))
            # pooler 가 있으면(SigLIP 의 어텐션 풀링) 쓰고, 없으면 패치 평균
            pooled = getattr(res, "pooler_output", None)
            vec = pooled if pooled is not None else res.last_hidden_state.mean(dim=1)
            out.append(torch.nn.functional.normalize(vec.float(), dim=-1).cpu().numpy())
        return np.concatenate(out) if out else np.zeros((0, self.dim), dtype=np.float32)
