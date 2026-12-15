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


def test_finetune_trains_encoder_and_classifier_loads_it(tiny_gemma, tmp_path, monkeypatch):
    from vit import finetune
    build_encoder.build(str(tiny_gemma), tmp_path / "vit")
    _photos(tmp_path / "data", per=16)
    before = {k: v.clone() for k, v in transformers.AutoModel.from_pretrained(tmp_path / "vit").state_dict().items()}
    monkeypatch.setattr("sys.argv", ["finetune", "--encoder", str(tmp_path / "vit"), "--data", str(tmp_path / "data"),
                                     "--out", str(tmp_path / "ft"), "--epochs", "25", "--batch", "8",
                                     "--unfreeze", "1", "--workers", "0", "--lr", "1e-3", "--head-lr", "3e-2",
                                     "--device", "cpu"])
    finetune.main()
    meta = json.loads((tmp_path / "ft" / "meta.json").read_text())
    assert meta["encoder"] == "encoder" and meta["unfreeze"] == 1

    after = transformers.AutoModel.from_pretrained(tmp_path / "ft" / "encoder").state_dict()
    changed = [k for k in before if not torch.equal(before[k], after[k])]
    assert changed and all("layers.1." in k or "post_layernorm" in k or "head" in k for k in changed)   # 뒤쪽만 학습

    clf = FoodClassifier.load(tmp_path / "ft", device="cpu")            # 상대 경로 인코더를 찾아 쓴다
    assert clf.judge({"category": "fruit"}, tmp_path / "data" / "fruit" / "3.png")["success"] is True
    assert clf.judge({"category": "fruit"}, tmp_path / "data" / "vegetables" / "3.png")["success"] is False

    # 끊긴 학습 이어 하기 — 이미 다 한 에폭은 건너뛴다
    monkeypatch.setattr("sys.argv", [*__import__("sys").argv, "--resume"])
    finetune.main()


def test_partial_labels_from_app_logs(tmp_path):
    import sqlite3
    from vit.collect_from_app import collect
    from vit.dataset import load_dataset
    photos = tmp_path / "uploads"
    photos.mkdir()
    for name in ("a.jpg", "b.jpg", "c.jpg"):
        Image.new("RGB", (8, 8)).save(photos / name)
    db = tmp_path / "h.db"
    con = sqlite3.connect(db)
    con.execute("create table diet_mission_log (image_path text, category text, status text, confidence real)")
    con.executemany("insert into diet_mission_log values (?,?,?,?)", [
        (str(photos / "a.jpg"), "vegetables", "success", 0.9),
        (str(photos / "b.jpg"), "protein", "fail", 0.8),
        (str(photos / "c.jpg"), "fruit", "success", 0.3),        # 확신 낮음 → 제외
        (str(photos / "gone.jpg"), "fruit", "success", 0.9),     # 사진 없음 → 제외
        (str(photos / "a.jpg"), "vegetables", "pending", None),  # 판정 전 → 제외
    ])
    con.commit()
    con.close()
    stats = collect(db, tmp_path / "data" / "app.csv", min_conf=0.5)
    assert (stats["written"], stats["low_confidence"], stats["missing_file"]) == (2, 1, 1)

    paths, y, mask = load_dataset(tmp_path / "data" / "app.csv")
    veg, pro = CATEGORIES.index("vegetables"), CATEGORIES.index("protein")
    assert [p.name for p in paths] == ["a.jpg", "b.jpg"]
    assert y[0, veg] == 1 and mask[0, veg] == 1 and mask[0].sum() == 1     # 성공: 채소만 확인됨
    assert y[1, pro] == 0 and mask[1, pro] == 1 and mask[1].sum() == 1     # 실패: '단백질 아님'만 확인됨

    # known 이 비어 있는 CSV 줄은 적히지 않은 칸을 모두 '아님'으로 본다
    (tmp_path / "data" / "full.csv").write_text("path,labels\n../uploads/a.jpg,vegetables|home_cooked\n")
    _, y2, m2 = load_dataset(tmp_path / "data" / "full.csv")
    assert m2.sum() == len(CATEGORIES) and y2.sum() == 2


@pytest.fixture
def tiny_teacher(tiny_gemma, tmp_path, monkeypatch):
    """색으로 카테고리를 가르는 작은 선생 (작은 Gemma 비전 인코더 + 분류 층)."""
    build_encoder.build(str(tiny_gemma), tmp_path / "vit")
    _photos(tmp_path / "data", per=16)
    monkeypatch.setattr("sys.argv", ["train_head", "--encoder", str(tmp_path / "vit"), "--data",
                                     str(tmp_path / "data"), "--out", str(tmp_path / "teacher"), "--epochs", "300"])
    train_head.main()
    return tmp_path / "teacher"


def _tiny_student(path):
    """다운로드 없이 쓰는 아주 작은 학생 ViT."""
    from transformers import ViTConfig, ViTImageProcessor, ViTModel
    torch.manual_seed(1)
    ViTModel(ViTConfig(hidden_size=16, intermediate_size=32, num_hidden_layers=1, num_attention_heads=2,
                       image_size=SIZE, patch_size=8)).save_pretrained(path)
    ViTImageProcessor(size={"height": SIZE, "width": SIZE}).save_pretrained(path)
    return path


def _distill_args(tmp_path, teacher, out, *extra):
    return ["distill", "--teacher", str(teacher), "--student", str(_tiny_student(tmp_path / "student-base")),
            "--out", str(out), "--epochs", "40", "--batch", "8", "--workers", "0", "--device", "cpu",
            "--lr", "3e-3", "--head-lr", "3e-2", *extra]


def test_distill_student_learns_teacher_and_classifier_loads_it(tiny_teacher, tmp_path, monkeypatch):
    from vit import distill
    monkeypatch.setattr("sys.argv", _distill_args(tmp_path, tiny_teacher, tmp_path / "small",
                                                  "--data", str(tmp_path / "data")))
    distill.main()
    meta = json.loads((tmp_path / "small" / "meta.json").read_text())
    assert meta["student_params"] < meta["teacher_params"]                 # 학생이 더 작다
    assert meta["fidelity"]["agreement"] >= 0.9 and meta["val_labeled"] is True
    assert set(meta["ms_per_image"]) == {"device", "teacher", "student"}

    clf = FoodClassifier.load(tmp_path / "small", device="cpu")            # 기존 판정기로 그대로 쓴다
    assert clf.judge({"category": "fruit"}, tmp_path / "data" / "fruit" / "2.png")["success"] is True
    assert clf.judge({"category": "fruit"}, tmp_path / "data" / "protein" / "2.png")["success"] is False

    # 끊긴 학습 이어 하기
    monkeypatch.setattr("sys.argv", [*__import__("sys").argv, "--resume"])
    distill.main()


def test_distill_from_unlabeled_photos_only(tiny_teacher, tmp_path, monkeypatch):
    """라벨이 하나도 없어도 선생이 답을 달아 주므로 배울 수 있다 (선생 기준값을 그대로 쓴다)."""
    from vit import distill
    unl = tmp_path / "unlabeled"
    _photos(unl, per=16)                                                   # 폴더 이름은 학습에 쓰지 않는다
    monkeypatch.setattr("sys.argv", _distill_args(tmp_path, tiny_teacher, tmp_path / "small-u",
                                                  "--unlabeled", str(unl), "--alpha", "0"))
    distill.main()
    meta = json.loads((tmp_path / "small-u" / "meta.json").read_text())
    teacher_meta = json.loads((tiny_teacher / "meta.json").read_text())
    assert meta["val_labeled"] is False and meta["n_train_labeled"] == 0
    assert meta["thresholds"] == teacher_meta["thresholds"]
    assert meta["fidelity"]["agreement"] >= 0.85


def test_soft_bce_matches_teacher_best_at_its_own_probabilities():
    from vit.distill import soft_bce
    t = torch.tensor([[2.0, -1.0, 0.5]])
    same = soft_bce(t.clone(), t, 2.0)
    off = soft_bce(torch.tensor([[-2.0, 1.0, -0.5]]), t, 2.0)
    assert same < off
