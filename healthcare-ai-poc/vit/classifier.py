"""식습관 미션 사진 판정기 — 비전 인코더 + 학습한 분류 층.

    from vit.classifier import FoodClassifier
    clf = FoodClassifier.load("vit/models/food-head")
    clf.judge({"category": "vegetables"}, image_bytes)
    → {"success": True, "detected_food": "채소", "confidence": 0.91, "reason": "...", "uncertain": False}

결과 형태는 app/agents/diet_judge.judge_food 와 같다. uncertain=True 이면 기준값 근처라 확신이 낮다는 뜻이니
기존 멀티모달 LLM 판정으로 넘기면 된다. 분류 층 없이 SigLIP 텍스트 인코더로 판정하려면 FoodClassifier.zero_shot().
"""
import json
from pathlib import Path

import numpy as np
import torch

from vit.categories import CATEGORIES, LABELS_KO, ZERO_SHOT_PROMPTS
from vit.encoder import Encoder, load_image, pick_device

UNCERTAIN_BAND = 0.15   # 기준값 ± 이 범위면 LLM 에게 넘긴다


class FoodClassifier:
    def __init__(self, encoder: Encoder, scorer, thresholds: dict[str, float]):
        self.encoder = encoder
        self._score = scorer             # [N, D] 임베딩 → [N, C] 확률
        self.thresholds = thresholds

    @classmethod
    def load(cls, head_dir: str | Path, encoder_dir: str | Path | None = None, device: str | None = None):
        head_dir = Path(head_dir)
        meta = json.loads((head_dir / "meta.json").read_text())
        if meta["categories"] != CATEGORIES:
            raise ValueError("학습할 때와 카테고리 목록이 달라요. 분류 층을 다시 학습하세요.")
        enc_path = Path(encoder_dir or meta["encoder"])
        if not enc_path.is_absolute():          # finetune.py 결과처럼 head 폴더 안에 인코더가 있는 경우
            enc_path = head_dir / enc_path
        enc = Encoder(enc_path, device)
        head = torch.nn.Linear(meta["dim"], len(CATEGORIES))
        head.load_state_dict(torch.load(head_dir / "head.pt", map_location="cpu"))
        head.eval()

        def score(x: np.ndarray) -> np.ndarray:
            with torch.no_grad():
                return torch.sigmoid(head(torch.from_numpy(x))).numpy()

        return cls(enc, score, meta["thresholds"])

    @classmethod
    def zero_shot(cls, siglip_dir: str | Path, device: str | None = None, threshold: float = 0.1):
        """학습 데이터 없이 SigLIP 의 텍스트 인코더로 판정 (build_encoder 로 받은 siglip_full 폴더).
        정확도는 분류 층을 학습한 것보다 낮으니 데이터를 모으기 전 임시용으로 쓴다."""
        from transformers import AutoModel, AutoProcessor
        dev = pick_device(device)
        model = AutoModel.from_pretrained(siglip_dir).to(dev).eval()
        proc = AutoProcessor.from_pretrained(siglip_dir)

        class _Enc:   # Encoder 와 같은 모양
            def embed(self, images):
                px = proc(images=[load_image(i) for i in images], return_tensors="pt")["pixel_values"].to(dev)
                with torch.no_grad():
                    return torch.nn.functional.normalize(model.get_image_features(pixel_values=px), dim=-1).cpu().numpy()

        with torch.no_grad():
            text = {}
            for c in CATEGORIES:
                t = proc(text=ZERO_SHOT_PROMPTS[c], padding="max_length", return_tensors="pt").to(dev)
                v = torch.nn.functional.normalize(model.get_text_features(**t), dim=-1).mean(0)
                text[c] = torch.nn.functional.normalize(v, dim=-1).cpu().numpy()
            t_mat = np.stack([text[c] for c in CATEGORIES])
            scale, bias = float(model.logit_scale.exp()), float(model.logit_bias)

        def score(x: np.ndarray) -> np.ndarray:
            return 1 / (1 + np.exp(-(x @ t_mat.T * scale + bias)))   # SigLIP 은 카테고리마다 시그모이드

        return cls(_Enc(), score, {c: threshold for c in CATEGORIES})

    def predict(self, image) -> dict[str, float]:
        """카테고리별 확률 (사진 한 장)."""
        p = self._score(self.encoder.embed([image]))[0]
        return {c: float(v) for c, v in zip(CATEGORIES, p)}

    def judge(self, mission: dict, image) -> dict:
        category = mission.get("category")
        probs = self.predict(image)
        if category not in probs:
            return {"success": False, "detected_food": "", "confidence": 0.0, "uncertain": True,
                    "reason": f"모르는 미션 카테고리예요: {category}"}
        p, t = probs[category], self.thresholds[category]
        top = max(probs, key=probs.get)
        success = p >= t
        name = LABELS_KO[category]
        return {
            "success": success,
            "detected_food": LABELS_KO[top] if probs[top] >= self.thresholds[top] else "",
            # 기준값에서 멀수록 확신이 높다 (0.5~1)
            "confidence": round(0.5 + min(0.5, abs(p - t) / max(t, 1 - t) / 2), 3),
            "reason": f"{name} 사진으로 보여요!" if success else f"{name}(으)로 보기 어려워요. 다시 찍어볼까요?",
            "uncertain": abs(p - t) < UNCERTAIN_BAND,
            "scores": {k: round(v, 3) for k, v in probs.items()},
        }
