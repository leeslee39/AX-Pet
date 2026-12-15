"""ViT 파인튜닝 — 비전 인코더의 뒤쪽 층과 분류 층을 함께 학습한다.

train_head.py(인코더 고정, 분류 층만)보다 데이터가 많을 때(카테고리당 수백 장 이상) 정확도가 더 오른다.
데이터가 적으면 train_head.py 부터 쓰고, 이 스크립트는 --unfreeze 를 작게(1~2) 시작한다.

    python -m vit.finetune --encoder vit/models/gemma3-vit --data vit/data --out vit/models/food-ft \\
        --epochs 10 --unfreeze 4 --batch 32

  · 데이터 형식은 dataset.py 참고 (폴더 또는 CSV, 앱 인증 사진은 collect_from_app.py 로 CSV 생성)
  · 결과 폴더(encoder/, head.pt, meta.json)는 classifier.FoodClassifier.load() 로 그대로 쓴다.
  · 학습이 끊기면 같은 명령에 --resume 을 붙여 이어서 한다.
"""
import argparse
import json
import math
import random
import time
from pathlib import Path

import numpy as np
import torch
from torch.utils.data import DataLoader, Dataset
from transformers import AutoImageProcessor, AutoModel

from vit.categories import CATEGORIES
from vit.dataset import load_dataset
from vit.encoder import load_image, pick_device
from vit.metrics import report


class PhotoSet(Dataset):
    def __init__(self, paths, labels, masks, processor, train: bool, size: int):
        self.paths, self.labels, self.masks = paths, labels, masks
        self.processor, self.train = processor, train
        self.aug = None
        if train:
            from torchvision.transforms import v2 as T
            # 음식 사진: 가까이·멀리, 좌우, 조명이 제각각이다. 색은 판정 근거라 너무 많이 바꾸지 않는다.
            self.aug = T.Compose([
                T.RandomResizedCrop(size, scale=(0.55, 1.0), ratio=(0.75, 1.33)),
                T.RandomHorizontalFlip(),
                T.RandomApply([T.ColorJitter(0.25, 0.25, 0.15, 0.02)], p=0.8),
                T.RandomApply([T.RandomRotation(12)], p=0.3),
            ])

    def __len__(self):
        return len(self.paths)

    def __getitem__(self, i):
        img = load_image(self.paths[i])
        if self.aug:
            img = self.aug(img)
        px = self.processor(images=img, return_tensors="pt")["pixel_values"][0]
        return px, torch.from_numpy(self.labels[i]), torch.from_numpy(self.masks[i])


class ViTClassifier(torch.nn.Module):
    def __init__(self, encoder: torch.nn.Module, n_classes: int):
        super().__init__()
        self.encoder = encoder
        self.head = torch.nn.Linear(encoder.config.hidden_size, n_classes)

    def embed(self, pixel_values):
        res = self.encoder(pixel_values=pixel_values)
        pooled = getattr(res, "pooler_output", None)
        vec = pooled if pooled is not None else res.last_hidden_state.mean(dim=1)
        # classifier.py 의 Encoder 와 같은 방식(L2 정규화)이어야 head 를 그대로 옮겨 쓸 수 있다
        return torch.nn.functional.normalize(vec.float(), dim=-1)

    def forward(self, pixel_values):
        return self.head(self.embed(pixel_values))


def encoder_layers(encoder: torch.nn.Module) -> list[torch.nn.Module]:
    """트랜스포머 블록 목록 (SigLIP·ViT 계열)."""
    for path in ("encoder.layers", "vision_model.encoder.layers", "encoder.layer", "vision_model.encoder.layer"):
        obj = encoder
        try:
            for part in path.split("."):
                obj = getattr(obj, part)
            return list(obj)
        except AttributeError:
            continue
    raise ValueError("트랜스포머 블록을 찾지 못했어요")


def set_trainable(model: ViTClassifier, unfreeze: int) -> None:
    """뒤쪽 unfreeze 개 블록과 마지막 정규화·풀링 층만 학습. 0 이면 분류 층만."""
    for p in model.encoder.parameters():
        p.requires_grad = False
    if unfreeze > 0:
        for block in encoder_layers(model.encoder)[-unfreeze:]:
            for p in block.parameters():
                p.requires_grad = True
        for name, p in model.encoder.named_parameters():
            if "post_layernorm" in name or name.startswith("head.") or ".head." in name:
                p.requires_grad = True


def masked_bce(logits, y, mask, pos_weight):
    loss = torch.nn.functional.binary_cross_entropy_with_logits(logits, y, pos_weight=pos_weight, reduction="none")
    return (loss * mask).sum() / mask.sum().clamp(min=1)


@torch.no_grad()
def predict(model, loader, device, dtype) -> np.ndarray:
    model.eval()
    out = []
    for px, _, _ in loader:
        with torch.autocast(device.type, dtype=dtype, enabled=dtype != torch.float32):
            out.append(torch.sigmoid(model(px.to(device))).float().cpu().numpy())
    return np.concatenate(out)


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--encoder", required=True, type=Path, help="build_encoder.py 로 뗀 비전 인코더")
    ap.add_argument("--data", required=True, type=Path)
    ap.add_argument("--out", required=True, type=Path)
    ap.add_argument("--head", type=Path, help="train_head.py 결과 폴더 — 분류 층을 여기서 시작 (권장)")
    ap.add_argument("--unfreeze", type=int, default=4, help="학습할 뒤쪽 트랜스포머 블록 수")
    ap.add_argument("--epochs", type=int, default=10)
    ap.add_argument("--batch", type=int, default=32)
    ap.add_argument("--accum", type=int, default=1, help="그래디언트 누적 (메모리가 모자랄 때)")
    ap.add_argument("--lr", type=float, default=2e-5, help="인코더 학습률")
    ap.add_argument("--head-lr", type=float, default=1e-3)
    ap.add_argument("--wd", type=float, default=0.05)
    ap.add_argument("--warmup", type=float, default=0.05, help="전체 단계 중 워밍업 비율")
    ap.add_argument("--val", type=float, default=0.15)
    ap.add_argument("--workers", type=int, default=4)
    ap.add_argument("--seed", type=int, default=0)
    ap.add_argument("--device")
    ap.add_argument("--resume", action="store_true")
    a = ap.parse_args()

    random.seed(a.seed)
    np.random.seed(a.seed)
    torch.manual_seed(a.seed)
    device = pick_device(a.device)
    dtype = torch.bfloat16 if device.type == "cuda" and torch.cuda.is_bf16_supported() else torch.float32

    paths, y, mask = load_dataset(a.data)
    idx = np.random.permutation(len(paths))
    n_val = max(1, int(len(paths) * a.val))
    va, tr = idx[:n_val], idx[n_val:]
    print(f"사진 {len(paths)}장 (학습 {len(tr)} / 검증 {len(va)}) · 장치 {device} · {dtype}")

    processor = AutoImageProcessor.from_pretrained(a.encoder)
    encoder = AutoModel.from_pretrained(a.encoder)
    size = getattr(encoder.config, "image_size", 224)
    model = ViTClassifier(encoder, len(CATEGORIES))
    if a.head:
        model.head.load_state_dict(torch.load(a.head / "head.pt", map_location="cpu"))
        print(f"분류 층 시작점: {a.head}")
    set_trainable(model, a.unfreeze)
    model.to(device)

    pick = lambda ix: ([paths[i] for i in ix], y[ix], mask[ix])  # noqa: E731
    train_dl = DataLoader(PhotoSet(*pick(tr), processor, True, size), batch_size=a.batch, shuffle=True,
                          num_workers=a.workers, drop_last=len(tr) > a.batch, persistent_workers=a.workers > 0)
    val_dl = DataLoader(PhotoSet(*pick(va), processor, False, size), batch_size=a.batch, num_workers=a.workers)

    enc_params = [p for p in model.encoder.parameters() if p.requires_grad]
    groups = [{"params": list(model.head.parameters()), "lr": a.head_lr, "weight_decay": 1e-4}]
    if enc_params:
        groups.append({"params": enc_params, "lr": a.lr, "weight_decay": a.wd})
    opt = torch.optim.AdamW(groups)
    steps = max(1, math.ceil(len(train_dl) / a.accum) * a.epochs)
    warm = max(1, int(steps * a.warmup))
    sched = torch.optim.lr_scheduler.LambdaLR(
        opt, lambda s: (s + 1) / warm if s < warm else 0.5 * (1 + math.cos(math.pi * (s - warm) / max(1, steps - warm))))

    # 카테고리마다 양성이 적으면 가중치를 올린다 (확인된 칸 기준)
    pos = (y[tr] * mask[tr]).sum(0)
    neg = ((1 - y[tr]) * mask[tr]).sum(0)
    pos_weight = torch.tensor(np.clip(neg / np.maximum(pos, 1), 1, 20), dtype=torch.float32, device=device)

    a.out.mkdir(parents=True, exist_ok=True)
    ckpt = a.out / "checkpoint.pt"
    start, best = 0, -1.0
    if a.resume and ckpt.exists():
        state = torch.load(ckpt, map_location="cpu")
        model.load_state_dict(state["model"])
        opt.load_state_dict(state["opt"])
        sched.load_state_dict(state["sched"])
        start, best = state["epoch"] + 1, state["best"]
        print(f"이어서 학습: {start + 1}번째 에폭부터")

    for epoch in range(start, a.epochs):
        model.train()
        t0, total, n = time.time(), 0.0, 0
        opt.zero_grad()
        for step, (px, yb, mb) in enumerate(train_dl):
            with torch.autocast(device.type, dtype=dtype, enabled=dtype != torch.float32):
                logits = model(px.to(device))
            loss = masked_bce(logits.float(), yb.to(device), mb.to(device), pos_weight) / a.accum
            loss.backward()
            if (step + 1) % a.accum == 0 or step + 1 == len(train_dl):
                torch.nn.utils.clip_grad_norm_([p for p in model.parameters() if p.requires_grad], 1.0)
                opt.step()
                sched.step()
                opt.zero_grad()
            total += float(loss.detach()) * a.accum * len(px)
            n += len(px)

        p = predict(model, val_dl, device, dtype)
        metrics, thresholds = report(y[va], mask[va], p, verbose=False)
        aps = [m["ap"] for m in metrics.values() if not math.isnan(m["ap"])]
        score = float(np.mean(aps)) if aps else 0.0
        print(f"에폭 {epoch + 1}/{a.epochs}  학습 손실 {total / max(n, 1):.4f}  검증 평균 AP {score:.3f}  "
              f"({time.time() - t0:.0f}초)")
        if score > best:
            best = score
            # classifier 가 바로 쓰는 형태로 저장: 인코더(따로 불러 쓸 수 있게) + 분류 층 + 기준값
            model.encoder.save_pretrained(a.out / "encoder")
            processor.save_pretrained(a.out / "encoder")
            torch.save(model.head.state_dict(), a.out / "head.pt")
            meta = {"encoder": "encoder", "categories": CATEGORIES, "dim": model.head.in_features,
                    "thresholds": thresholds, "report": metrics, "val_mean_ap": best, "epoch": epoch + 1,
                    "base_encoder": str(a.encoder), "unfreeze": a.unfreeze, "n_train": int(len(tr)),
                    "n_val": int(len(va))}
            (a.out / "meta.json").write_text(json.dumps(meta, ensure_ascii=False, indent=2))
            print(f"  가장 좋은 모델 저장 (평균 AP {best:.3f})")
        torch.save({"model": model.state_dict(), "opt": opt.state_dict(), "sched": sched.state_dict(),
                    "epoch": epoch, "best": best}, ckpt)

    print("\n가장 좋은 모델의 검증 결과")
    report(y[va], mask[va], predict(_load_best(a.out, len(CATEGORIES), device), val_dl, device, dtype))
    print(f"저장: {a.out}")


def _load_best(out: Path, n: int, device) -> ViTClassifier:
    model = ViTClassifier(AutoModel.from_pretrained(out / "encoder"), n)
    model.head.load_state_dict(torch.load(out / "head.pt", map_location="cpu"))
    return model.to(device)


if __name__ == "__main__":
    main()
