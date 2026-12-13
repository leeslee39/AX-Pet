"""카테고리 사진으로 분류 층을 학습한다. 비전 인코더는 고정하고 위에 얹은 선형 층만 학습한다(linear probe).

데이터 — 둘 중 하나
  · 폴더: data/<카테고리>/*.jpg            (사진 한 장 = 카테고리 하나)
  · CSV : path,labels  예) a.jpg,vegetables|home_cooked   (여러 카테고리, 빈 칸 = 어디에도 안 맞음)
  카테고리 이름은 categories.CATEGORIES 와 같아야 한다. other/ 폴더는 '어디에도 안 맞는 사진'으로 쓴다.

    python -m vit.train_head --encoder vit/models/gemma3-vit --data vit/data --out vit/models/food-head

임베딩은 --cache 에 저장해 두어 다시 학습할 때 사진을 또 읽지 않는다.
"""
import argparse
import csv
import hashlib
import json
import random
from pathlib import Path

import numpy as np
import torch

from vit.categories import CATEGORIES
from vit.encoder import Encoder

IMAGE_EXT = {".jpg", ".jpeg", ".png", ".webp", ".heic"}


def load_dataset(data: Path) -> tuple[list[Path], np.ndarray]:
    """(사진 경로, [N, C] 0/1 라벨)"""
    paths, labels = [], []
    if data.is_file():
        with data.open(encoding="utf-8") as f:
            for row in csv.DictReader(f):
                names = [x for x in (row.get("labels") or "").split("|") if x]
                unknown = set(names) - set(CATEGORIES)
                if unknown:
                    raise ValueError(f"모르는 카테고리 {unknown}: {row['path']}")
                paths.append((data.parent / row["path"]).resolve())
                labels.append([c in names for c in CATEGORIES])
    else:
        for sub in sorted(p for p in data.iterdir() if p.is_dir()):
            if sub.name not in CATEGORIES and sub.name != "other":
                raise ValueError(f"모르는 카테고리 폴더: {sub.name}")
            for img in sorted(sub.rglob("*")):
                if img.suffix.lower() in IMAGE_EXT:
                    paths.append(img)
                    labels.append([c == sub.name for c in CATEGORIES])
    if not paths:
        raise ValueError(f"사진이 없어요: {data}")
    return paths, np.array(labels, dtype=np.float32)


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


def average_precision(y: np.ndarray, s: np.ndarray) -> float:
    if y.sum() == 0:
        return float("nan")
    order = np.argsort(-s)
    y = y[order]
    hits = np.cumsum(y)
    return float((hits / np.arange(1, len(y) + 1))[y == 1].mean())


def best_threshold(y: np.ndarray, p: np.ndarray) -> tuple[float, float]:
    """F1 이 가장 높은 기준값 (검증 데이터에서). 양성이 없으면 0.5."""
    if y.sum() == 0:
        return 0.5, float("nan")
    best = (0.5, -1.0)
    for t in np.linspace(0.05, 0.95, 37):
        pred = p >= t
        tp = float((pred & (y == 1)).sum())
        f1 = 2 * tp / (pred.sum() + y.sum()) if tp else 0.0
        if f1 > best[1]:
            best = (float(t), f1)
    return best


def train(x: np.ndarray, y: np.ndarray, tr: np.ndarray, va: np.ndarray, epochs: int, lr: float, wd: float,
          seed: int) -> torch.nn.Linear:
    torch.manual_seed(seed)
    head = torch.nn.Linear(x.shape[1], y.shape[1])
    opt = torch.optim.AdamW(head.parameters(), lr=lr, weight_decay=wd)
    # 카테고리마다 양성이 적으면 가중치를 올려 균형을 맞춘다
    pos = y[tr].sum(0)
    pos_weight = torch.tensor(np.clip((len(tr) - pos) / np.maximum(pos, 1), 1, 20), dtype=torch.float32)
    loss_fn = torch.nn.BCEWithLogitsLoss(pos_weight=pos_weight)
    xt, yt = torch.from_numpy(x[tr]), torch.from_numpy(y[tr])
    xv, yv = torch.from_numpy(x[va]), torch.from_numpy(y[va])
    best, best_state, patience = float("inf"), None, 0
    for epoch in range(epochs):
        head.train()
        for b in torch.randperm(len(tr)).split(64):
            opt.zero_grad()
            loss_fn(head(xt[b]), yt[b]).backward()
            opt.step()
        head.eval()
        with torch.no_grad():
            val = float(loss_fn(head(xv), yv))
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

    paths, y = load_dataset(a.data)
    print(f"사진 {len(paths)}장 · 카테고리별: " + ", ".join(f"{c} {int(n)}" for c, n in zip(CATEGORIES, y.sum(0))))
    enc = Encoder(a.encoder, a.device)
    x = embed_cached(enc, paths, a.cache or a.out / "embeddings.npz")
    tr, va = split(len(paths), a.val, a.seed)
    head = train(x, y, tr, va, a.epochs, a.lr, a.wd, a.seed)

    with torch.no_grad():
        pv = torch.sigmoid(head(torch.from_numpy(x[va]))).numpy()
    report, thresholds = {}, {}
    for j, c in enumerate(CATEGORIES):
        t, f1 = best_threshold(y[va, j], pv[:, j])
        thresholds[c] = t
        report[c] = {"val_pos": int(y[va, j].sum()), "ap": average_precision(y[va, j], pv[:, j]), "f1": f1, "threshold": t}
        print(f"  {c:12s} 검증 양성 {report[c]['val_pos']:3d}  AP {report[c]['ap']:.3f}  F1 {f1:.3f}  기준 {t:.2f}")

    a.out.mkdir(parents=True, exist_ok=True)
    torch.save(head.state_dict(), a.out / "head.pt")
    meta = {"encoder": str(a.encoder.resolve()), "categories": CATEGORIES, "dim": x.shape[1],
            "thresholds": thresholds, "report": report, "n_train": int(len(tr)), "n_val": int(len(va))}
    (a.out / "meta.json").write_text(json.dumps(meta, ensure_ascii=False, indent=2))
    print(f"저장: {a.out}")


if __name__ == "__main__":
    main()
