"""vit/ 판정기 테스트 — 아주 작은 가짜 모델로 흐름만 확인한다 (다운로드·GPU 불필요).
실제 정확도는 진짜 인코더와 사진으로 train_head 를 돌려 확인한다."""
import json

import numpy as np
import pytest

torch = pytest.importorskip("torch")
transformers = pytest.importorskip("transformers")
from PIL import Image  # noqa: E402
from transformers import (  # noqa: E402
    Gemma3Config, Gemma3ForConditionalGeneration, Gemma3ImageProcessor, SiglipImageProcessor, SiglipVisionConfig,
)

from vit import build_encoder, train_head  # noqa: E402
from vit.categories import CATEGORIES  # noqa: E402
from vit.classifier import FoodClassifier  # noqa: E402

SIZE = 32
VISION = dict(hidden_size=32, intermediate_size=64, num_hidden_layers=2, num_attention_heads=2,
              image_size=SIZE, patch_size=8)
COLORS = {"vegetables": (40, 170, 60), "protein": (150, 90, 40), "fruit": (220, 40, 40)}


@pytest.fixture(scope="module")
def tiny_gemma(tmp_path_factory):
    """비전 인코더가 달린 작은 Gemma 3 멀티모달 모델."""
    torch.manual_seed(0)
    d = tmp_path_factory.mktemp("gemma")
    cfg = Gemma3Config(
        text_config=dict(hidden_size=32, intermediate_size=64, num_hidden_layers=1, num_attention_heads=2,
                         num_key_value_heads=1, head_dim=16, vocab_size=300, sliding_window=16),
        vision_config=VISION, mm_tokens_per_image=4)
    Gemma3ForConditionalGeneration(cfg).save_pretrained(d)
    Gemma3ImageProcessor(size={"height": SIZE, "width": SIZE}).save_pretrained(d)
    return d


def _photos(root, per=12):
    rng = np.random.default_rng(0)
    for cat, rgb in COLORS.items():
        (root / cat).mkdir(parents=True)
        for i in range(per):
            img = np.clip(np.array(rgb) + rng.normal(0, 18, (SIZE, SIZE, 3)), 0, 255).astype("uint8")
            Image.fromarray(img).save(root / cat / f"{i}.png")


def test_vision_tower_is_extracted_alone(tiny_gemma, tmp_path):
    meta = build_encoder.build(str(tiny_gemma), tmp_path / "vit")
    assert meta["hidden_size"] == 32
    saved = json.loads((tmp_path / "vit" / "config.json").read_text())
    assert saved["model_type"] == "siglip_vision_model"       # 언어 모델 없이 비전 인코더만
    full = sum(p.numel() for p in Gemma3ForConditionalGeneration.from_pretrained(tiny_gemma).parameters())
    assert meta["params"] < full


def test_unknown_model_without_vision_is_rejected():
    with pytest.raises(ValueError):
        build_encoder.find_vision_tower(torch.nn.Sequential(torch.nn.Linear(2, 2)))


def test_train_head_and_judge(tiny_gemma, tmp_path, monkeypatch):
    build_encoder.build(str(tiny_gemma), tmp_path / "vit")
    _photos(tmp_path / "data")
    monkeypatch.setattr("sys.argv", ["train_head", "--encoder", str(tmp_path / "vit"), "--data",
                                     str(tmp_path / "data"), "--out", str(tmp_path / "head"), "--epochs", "300"])
    train_head.main()
    meta = json.loads((tmp_path / "head" / "meta.json").read_text())
    assert meta["categories"] == CATEGORIES and (tmp_path / "head" / "embeddings.npz").exists()

    clf = FoodClassifier.load(tmp_path / "head", device="cpu")
    salad = tmp_path / "data" / "vegetables" / "0.png"
    meat = tmp_path / "data" / "protein" / "0.png"
    ok = clf.judge({"category": "vegetables"}, salad.read_bytes())
    assert set(ok) >= {"success", "detected_food", "confidence", "reason", "uncertain"}
    assert ok["success"] is True
    assert clf.judge({"category": "vegetables"}, meat)["success"] is False
    assert clf.judge({"category": "pizza"}, meat)["success"] is False
