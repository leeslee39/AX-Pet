"""카테고리 사진으로 분류 층을 학습한다. 비전 인코더는 고정하고 위에 얹은 선형 층만 학습한다(linear probe).

데이터 형식은 dataset.py 참고 (폴더 data/<카테고리>/*.jpg 또는 CSV). 인코더까지 학습하려면 finetune.py.

    python -m vit.train_head --encoder vit/models/gemma3-vit --data vit/data --out vit/models/food-head

임베딩은 --cache 에 저장해 두어 다시 학습할 때 사진을 또 읽지 않는다.
"""
import argparse
import hashlib
import json
import random
from pathlib import Path

import numpy as np
import torch

from vit.categories import CATEGORIES
from vit.dataset import load_dataset
from vit.encoder import Encoder
from vit.metrics import report as evaluate

def embed_cached(enc: Encoder, paths: list[Path], cache: Path | None) -> np.ndarray:
    """파일 내용 해시로 임베딩을 캐시한다 (인코더가 바뀌면 캐시 파일 이름을 바꿔 쓰면 된다)."""
    store = dict(np.load(cache)) if cache and cache.exists() else {}
    keys = [hashlib.sha1(p.read_bytes()).hexdigest() for p in paths]
    todo = [i for i, k in enumerate(keys) if k not in store]
    if todo:
        print(f"임베딩 계산: {len(todo)}장")
        vecs = enc.embed([paths[i] for i in todo])
        for i, v in zip(todo, vecs):
            store[keys[i]] = v
        if cache:
            cache.parent.mkdir(parents=True, exist_ok=True)
            np.savez(cache, **store)
    return np.stack([store[k] for k in keys]).astype(np.float32)


def split(n: int, val_ratio: float, seed: int) -> tuple[np.ndarray, np.ndarray]:
    idx = list(range(n))
    random.Random(seed).shuffle(idx)
    k = max(1, int(n * val_ratio))
    return np.array(idx[k:]), np.array(idx[:k])


def train(x: np.ndarray, y: np.ndarray, m: np.ndarray, tr: np.ndarray, va: np.ndarray, epochs: int, lr: float,
          wd: float, seed: int) -> torch.nn.Linear:
    torch.manual_seed(seed)
    head = torch.nn.Linear(x.shape[1], y.shape[1])
    opt = torch.optim.AdamW(head.parameters(), lr=lr, weight_decay=wd)
    # 카테고리마다 양성이 적으면 가중치를 올려 균형을 맞춘다
    pos = (y[tr] * m[tr]).sum(0)
    neg = ((1 - y[tr]) * m[tr]).sum(0)
    pos_weight = torch.tensor(np.clip(neg / np.maximum(pos, 1), 1, 20), dtype=torch.float32)

    def loss_fn(logits, target, known):     # 모르는 칸(known=0)은 손실에서 뺀다
        raw = torch.nn.functional.binary_cross_entropy_with_logits(logits, target, pos_weight=pos_weight,
                                                                   reduction="none")
        return (raw * known).sum() / known.sum().clamp(min=1)

    xt, yt, mt = torch.from_numpy(x[tr]), torch.from_numpy(y[tr]), torch.from_numpy(m[tr])
    xv, yv, mv = torch.from_numpy(x[va]), torch.from_numpy(y[va]), torch.from_numpy(m[va])
    best, best_state, patience = float("inf"), None, 0
    for epoch in range(epochs):
        head.train()
        for b in torch.randperm(len(tr)).split(64):
            opt.zero_grad()
            loss_fn(head(xt[b]), yt[b], mt[b]).backward()
            opt.step()
        head.eval()
        with torch.no_grad():
            val = float(loss_fn(head(xv), yv, mv))
        if val < best - 1e-4:
            best, best_state, patience = val, {k: v.clone() for k, v in head.state_dict().items()}, 0
        else:
            patience += 1
            if patience >= 30:
                break
    head.load_state_dict(best_state)
    print(f"학습 종료: {epoch + 1}회, 검증 손실 {best:.4f}")
    return head


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--encoder", required=True, type=Path)
    ap.add_argument("--data", required=True, type=Path, help="카테고리 폴더 또는 CSV")
    ap.add_argument("--out", required=True, type=Path)
    ap.add_argument("--cache", type=Path, help="임베딩 캐시 .npz (기본: <out>/embeddings.npz)")
    ap.add_argument("--val", type=float, default=0.2)
    ap.add_argument("--epochs", type=int, default=400)
    ap.add_argument("--lr", type=float, default=3e-3)
    ap.add_argument("--wd", type=float, default=1e-3)
    ap.add_argument("--seed", type=int, default=0)
    ap.add_argument("--device")
    a = ap.parse_args()

    paths, y, m = load_dataset(a.data)
    print(f"사진 {len(paths)}장 · 카테고리별 양성: " + ", ".join(f"{c} {int(n)}" for c, n in zip(CATEGORIES, y.sum(0))))
    enc = Encoder(a.encoder, a.device)
    x = embed_cached(enc, paths, a.cache or a.out / "embeddings.npz")
    tr, va = split(len(paths), a.val, a.seed)
    head = train(x, y, m, tr, va, a.epochs, a.lr, a.wd, a.seed)

    with torch.no_grad():
        pv = torch.sigmoid(head(torch.from_numpy(x[va]))).numpy()
    report, thresholds = evaluate(y[va], m[va], pv)

    a.out.mkdir(parents=True, exist_ok=True)
    torch.save(head.state_dict(), a.out / "head.pt")
    meta = {"encoder": str(a.encoder.resolve()), "categories": CATEGORIES, "dim": x.shape[1],
            "thresholds": thresholds, "report": report, "n_train": int(len(tr)), "n_val": int(len(va))}
    (a.out / "meta.json").write_text(json.dumps(meta, ensure_ascii=False, indent=2))
    print(f"저장: {a.out}")


if __name__ == "__main__":
    main()
