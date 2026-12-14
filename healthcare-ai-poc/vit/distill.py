"""지식 증류 — 큰 ViT(선생)가 판정하는 법을 작은 ViT(학생)에게 가르친다.

선생: finetune.py / train_head.py 로 만든 판정기 (Gemma·SigLIP 비전 인코더 약 4억 파라미터 + 분류 층).
학생: ImageNet 으로 미리 학습된 작은 ViT (기본 DeiT-Tiny 약 570만). 휴대폰·CPU 에서도 빠르다.

    python -m vit.distill --teacher vit/models/food-ft --data vit/data/app.csv \\
        --unlabeled uploads/diet --out vit/models/food-tiny --epochs 30

학생이 배우는 것 (세 가지를 더한다)
  1. 선생의 확률 (soft label)   — 카테고리마다 선생 확률을 따라간다. '채소 0.83, 집밥 0.41' 처럼 애매함까지 배운다.
  2. 선생의 임베딩 (feature)    — 사진을 보는 방향(임베딩)을 선생과 맞춘다. 학생 임베딩을 선생 차원으로 옮기는
                                  투영 층을 함께 학습하고, 다 배우면 버린다.
  3. 정답 라벨 (hard label)     — 라벨이 있는 칸만 (dataset.py 의 mask). 없으면 선생만 보고 배운다.

라벨 없는 사진(--unlabeled)도 선생이 라벨을 대신 달아 주므로 그대로 학습 데이터가 된다.
앱에 올라온 식단 사진 전부를 쓸 수 있다는 것이 증류의 가장 큰 장점이다.

선생과 학생에게는 매번 '같은 자른 사진'을 보여 준다(일관된 선생, Beyer et al. 2022).
선생 출력을 미리 계산해 두면 빠르지만, 자를 때마다 선생 답이 달라지는 것을 못 배워서 성능이 떨어진다.

결과 폴더(encoder/, head.pt, meta.json)는 finetune.py 와 같아서 classifier.FoodClassifier.load() 로 그대로 쓴다.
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
from vit.dataset import IMAGE_EXT, load_dataset
from vit.encoder import load_image, pick_device
from vit.finetune import ViTClassifier, masked_bce
from vit.metrics import report

DEFAULT_STUDENT = "facebook/deit-tiny-patch16-224"


# ── 선생 ────────────────────────────────────────────────────────────────────
class Teacher(torch.nn.Module):
    """학습이 끝난 판정기 폴더(encoder + head.pt + meta.json). 고정해 두고 답만 낸다."""

    def __init__(self, head_dir: Path):
        super().__init__()
        meta = json.loads((head_dir / "meta.json").read_text())
        if meta["categories"] != CATEGORIES:
            raise ValueError("선생의 카테고리 목록이 지금과 달라요. 선생을 다시 학습하세요.")
        enc_path = Path(meta["encoder"])
        if not enc_path.is_absolute():
            enc_path = head_dir / enc_path
        self.meta = meta
        self.processor = AutoImageProcessor.from_pretrained(enc_path)
        self.net = ViTClassifier(AutoModel.from_pretrained(enc_path), len(CATEGORIES))
        self.net.head.load_state_dict(torch.load(head_dir / "head.pt", map_location="cpu"))
        self.net.eval().requires_grad_(False)

    @property
    def dim(self) -> int:
        return self.net.head.in_features

    @torch.no_grad()
    def forward(self, pixel_values):
        emb = self.net.embed(pixel_values)
        return self.net.head(emb), emb          # 로짓 [N, C], L2 정규화 임베딩 [N, D]


# ── 데이터 ──────────────────────────────────────────────────────────────────
def list_images(dirs: list[Path]) -> list[Path]:
    out = []
    for d in dirs:
        out += sorted(p for p in d.rglob("*") if p.suffix.lower() in IMAGE_EXT)
    return out


class TwoViewSet(Dataset):
    """같은 사진을 한 번만 자르고, 선생·학생 각자의 전처리(크기·정규화)로 바꿔 돌려준다."""

    def __init__(self, paths, labels, masks, s_proc, t_proc, train: bool, size: int):
        self.paths, self.labels, self.masks = paths, labels, masks
        self.s_proc, self.t_proc = s_proc, t_proc
        self.aug = None
        if train:
            from torchvision.transforms import v2 as T
            self.aug = T.Compose([
                T.RandomResizedCrop(size, scale=(0.4, 1.0), ratio=(0.75, 1.33)),
                T.RandomHorizontalFlip(),
                T.RandomApply([T.ColorJitter(0.25, 0.25, 0.15, 0.02)], p=0.8),
            ])

    def __len__(self):
        return len(self.paths)

    def __getitem__(self, i):
        img = load_image(self.paths[i])
        if self.aug:
            img = self.aug(img)
        s_px = self.s_proc(images=img, return_tensors="pt")["pixel_values"][0]
        t_px = self.t_proc(images=img, return_tensors="pt")["pixel_values"][0]
        return s_px, t_px, torch.from_numpy(self.labels[i]), torch.from_numpy(self.masks[i])


# ── 손실 ────────────────────────────────────────────────────────────────────
def soft_bce(student_logits, teacher_logits, temperature: float):
    """카테고리마다 시그모이드라 KL 대신 '선생 확률을 정답으로 둔 BCE'. 온도를 높이면 애매함을 더 많이 전한다.
    T² 를 곱해 온도가 바뀌어도 그래디언트 크기가 비슷하게 유지되게 한다 (Hinton et al. 2015)."""
    target = torch.sigmoid(teacher_logits / temperature)
    loss = torch.nn.functional.binary_cross_entropy_with_logits(student_logits / temperature, target)
    return loss * temperature ** 2


def feature_loss(student_emb, teacher_emb, proj):
    """학생 임베딩을 선생 차원으로 옮겨 방향(코사인)을 맞춘다."""
    p = torch.nn.functional.normalize(proj(student_emb), dim=-1)
    return (1 - (p * teacher_emb).sum(-1)).mean()


@torch.no_grad()
def run_both(student, teacher, loader, device, dtype):
    """검증용 — 학생·선생 확률을 함께 돌려준다."""
    student.eval()
    s_out, t_out = [], []
    for s_px, t_px, _, _ in loader:
        with torch.autocast(device.type, dtype=dtype, enabled=dtype != torch.float32):
            s_out.append(torch.sigmoid(student(s_px.to(device))).float().cpu().numpy())
            t_out.append(torch.sigmoid(teacher(t_px.to(device))[0]).float().cpu().numpy())
    return np.concatenate(s_out), np.concatenate(t_out)


def fidelity(p_student: np.ndarray, p_teacher: np.ndarray, thresholds: dict[str, float]) -> dict:
    """학생이 선생을 얼마나 닮았나 — 확률 차이와, 선생 기준값으로 판정했을 때 같은 답을 낸 비율."""
    t = np.array([thresholds[c] for c in CATEGORIES])
    agree = ((p_student >= t) == (p_teacher >= t)).mean(0)
    return {"mean_abs_diff": float(np.abs(p_student - p_teacher).mean()),
            "agreement": float(agree.mean()),
            "agreement_by_category": {c: round(float(a), 4) for c, a in zip(CATEGORIES, agree)}}


@torch.no_grad()
def ms_per_image(model, pixel_values, device, repeat: int = 5) -> float:
    model.eval()
    x = pixel_values[:1].to(device)
    model(x)
    t0 = time.perf_counter()
    for _ in range(repeat):
        model(x)
    if device.type == "cuda":
        torch.cuda.synchronize()
    return (time.perf_counter() - t0) / repeat * 1000


def count_params(m: torch.nn.Module) -> int:
    return sum(p.numel() for p in m.parameters())


# ── 학습 ────────────────────────────────────────────────────────────────────
def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--teacher", required=True, type=Path, help="finetune.py / train_head.py 결과 폴더")
    ap.add_argument("--student", default=DEFAULT_STUDENT, help="학생 ViT (Hugging Face 이름 또는 폴더)")
    ap.add_argument("--data", type=Path, help="라벨 있는 데이터 (폴더 또는 CSV, dataset.py 형식)")
    ap.add_argument("--unlabeled", type=Path, action="append", default=[],
                    help="라벨 없는 사진 폴더 — 선생이 라벨을 달아 준다 (여러 번 줄 수 있다)")
    ap.add_argument("--out", required=True, type=Path)
    ap.add_argument("--epochs", type=int, default=30, help="증류는 오래 할수록 좋아진다 (선생이 매번 다른 자른 사진에 답한다)")
    ap.add_argument("--batch", type=int, default=64)
    ap.add_argument("--lr", type=float, default=2e-4, help="학생 인코더 학습률")
    ap.add_argument("--head-lr", type=float, default=2e-3, help="분류 층·투영 층 학습률")
    ap.add_argument("--wd", type=float, default=0.05)
    ap.add_argument("--warmup", type=float, default=0.05)
    ap.add_argument("--temperature", type=float, default=2.0, help="soft label 온도")
    ap.add_argument("--alpha", type=float, default=0.3, help="정답 라벨 손실 비중 (나머지는 선생 확률)")
    ap.add_argument("--beta", type=float, default=1.0, help="임베딩 맞추기 손실 비중 (0 이면 끈다)")
    ap.add_argument("--val", type=float, default=0.15)
    ap.add_argument("--workers", type=int, default=4)
    ap.add_argument("--seed", type=int, default=0)
    ap.add_argument("--device")
    ap.add_argument("--resume", action="store_true")
    a = ap.parse_args()
    if not a.data and not a.unlabeled:
        ap.error("--data 또는 --unlabeled 중 하나는 있어야 해요")

    random.seed(a.seed)
    np.random.seed(a.seed)
    torch.manual_seed(a.seed)
    device = pick_device(a.device)
    dtype = torch.bfloat16 if device.type == "cuda" and torch.cuda.is_bf16_supported() else torch.float32
    C = len(CATEGORIES)

    # 라벨 있는 사진은 학습/검증으로 나누고(검증은 정확도·판정 기준값 계산용), 라벨 없는 사진은 학습에 쓴다.
    # 라벨 있는 사진이 없으면 라벨 없는 사진 일부로 '선생을 얼마나 닮았나'만 잰다.
    lab_paths, lab_y, lab_m = (load_dataset(a.data) if a.data else ([], np.zeros((0, C), np.float32),
                                                                       np.zeros((0, C), np.float32)))
    unl = [p for p in list_images(a.unlabeled) if p.resolve() not in {q.resolve() for q in lab_paths}]
    idx = np.random.permutation(len(lab_paths))
    n_val = max(1, int(len(lab_paths) * a.val)) if len(lab_paths) else 0
    va, tr = idx[:n_val], idx[n_val:]
    labeled_val = n_val > 0
    if not labeled_val:
        u_idx = np.random.permutation(len(unl))
        n_uval = max(1, int(len(unl) * a.val))
        val_paths, unl = [unl[i] for i in u_idx[:n_uval]], [unl[i] for i in u_idx[n_uval:]]
        val_y, val_m = np.zeros((len(val_paths), C), np.float32), np.zeros((len(val_paths), C), np.float32)
    else:
        val_paths, val_y, val_m = [lab_paths[i] for i in va], lab_y[va], lab_m[va]
    tr_paths = [lab_paths[i] for i in tr] + unl
    tr_y = np.concatenate([lab_y[tr], np.zeros((len(unl), C), np.float32)])
    tr_m = np.concatenate([lab_m[tr], np.zeros((len(unl), C), np.float32)])   # 라벨 없는 사진은 정답 손실에서 빠진다
    print(f"학습 {len(tr_paths)}장 (라벨 있음 {len(tr)} · 없음 {len(unl)}) / 검증 {len(val_paths)}장 · "
          f"장치 {device} · {dtype}")

    teacher = Teacher(a.teacher).to(device)
    s_proc = AutoImageProcessor.from_pretrained(a.student)
    student = ViTClassifier(AutoModel.from_pretrained(a.student), C)
    proj = torch.nn.Linear(student.head.in_features, teacher.dim)
    student.to(device)
    proj.to(device)
    print(f"선생 {count_params(teacher) / 1e6:.1f}M → 학생 {count_params(student) / 1e6:.1f}M 파라미터")

    s_cfg = student.encoder.config
    size = getattr(s_cfg, "image_size", 224)
    train_dl = DataLoader(TwoViewSet(tr_paths, tr_y, tr_m, s_proc, teacher.processor, True, size),
                          batch_size=a.batch, shuffle=True, num_workers=a.workers,
                          drop_last=len(tr_paths) > a.batch, persistent_workers=a.workers > 0)
    val_dl = DataLoader(TwoViewSet(val_paths, val_y, val_m, s_proc, teacher.processor, False, size),
                        batch_size=a.batch, num_workers=a.workers)

    opt = torch.optim.AdamW([
        {"params": student.encoder.parameters(), "lr": a.lr, "weight_decay": a.wd},
        {"params": [*student.head.parameters(), *proj.parameters()], "lr": a.head_lr, "weight_decay": 1e-4},
    ])
    steps = max(1, len(train_dl) * a.epochs)
    warm = max(1, int(steps * a.warmup))
    sched = torch.optim.lr_scheduler.LambdaLR(
        opt, lambda s: (s + 1) / warm if s < warm else 0.5 * (1 + math.cos(math.pi * (s - warm) / max(1, steps - warm))))

    pos = (tr_y * tr_m).sum(0)
    neg = ((1 - tr_y) * tr_m).sum(0)
    pos_weight = torch.tensor(np.clip(neg / np.maximum(pos, 1), 1, 20), dtype=torch.float32, device=device)
    has_labels = bool(tr_m.sum() > 0)

    a.out.mkdir(parents=True, exist_ok=True)
    ckpt = a.out / "checkpoint.pt"
    start, best = 0, -math.inf
    if a.resume and ckpt.exists():
        state = torch.load(ckpt, map_location="cpu")
        student.load_state_dict(state["student"])
        proj.load_state_dict(state["proj"])
        opt.load_state_dict(state["opt"])
        sched.load_state_dict(state["sched"])
        start, best = state["epoch"] + 1, state["best"]
        print(f"이어서 학습: {start + 1}번째 에폭부터")

    for epoch in range(start, a.epochs):
        student.train()
        proj.train()
        t0, sums, n = time.time(), {"kd": 0.0, "feat": 0.0, "hard": 0.0}, 0
        for s_px, t_px, yb, mb in train_dl:
            s_px, t_px, yb, mb = s_px.to(device), t_px.to(device), yb.to(device), mb.to(device)
            with torch.autocast(device.type, dtype=dtype, enabled=dtype != torch.float32):
                t_logits, t_emb = teacher(t_px)
                s_emb = student.embed(s_px)
                s_logits = student.head(s_emb)
            kd = soft_bce(s_logits.float(), t_logits.float(), a.temperature)
            loss = (1 - a.alpha) * kd if has_labels else kd
            feat = feature_loss(s_emb.float(), t_emb.float(), proj) if a.beta > 0 else torch.zeros((), device=device)
            loss = loss + a.beta * feat
            hard = torch.zeros((), device=device)
            if has_labels and mb.sum() > 0:
                hard = masked_bce(s_logits.float(), yb, mb, pos_weight)
                loss = loss + a.alpha * hard
            opt.zero_grad()
            loss.backward()
            torch.nn.utils.clip_grad_norm_([*student.parameters(), *proj.parameters()], 1.0)
            opt.step()
            sched.step()
            for k, v in (("kd", kd), ("feat", feat), ("hard", hard)):
                sums[k] += float(v.detach()) * len(s_px)
            n += len(s_px)

        p_s, p_t = run_both(student, teacher, val_dl, device, dtype)
        fid = fidelity(p_s, p_t, teacher.meta["thresholds"])
        if labeled_val:
            metrics, thresholds = report(val_y, val_m, p_s, verbose=False)
            aps = [m["ap"] for m in metrics.values() if not math.isnan(m["ap"])]
            mean_ap = float(np.mean(aps)) if aps else 0.0
            # AP 가 같으면(작은 검증 세트에서 쉽게 꽉 찬다) 선생을 더 닮은 쪽을 고른다
            score = mean_ap + 0.1 * (fid["agreement"] - fid["mean_abs_diff"])
            shown = f"검증 평균 AP {mean_ap:.3f}"
        else:
            # 정답이 없으면 선생 기준값을 그대로 쓰고, 선생과 얼마나 같게 판정하는지로 고른다
            metrics, thresholds = {}, dict(teacher.meta["thresholds"])
            score = fid["agreement"] - fid["mean_abs_diff"]
            shown = "검증(라벨 없음)"
        avg = {k: v / max(n, 1) for k, v in sums.items()}
        print(f"에폭 {epoch + 1}/{a.epochs}  손실 선생확률 {avg['kd']:.4f} · 임베딩 {avg['feat']:.4f} · 정답 {avg['hard']:.4f}"
              f"  {shown}  선생과 같은 판정 {fid['agreement']:.1%}  ({time.time() - t0:.0f}초)")
        if score > best:
            best = score
            student.encoder.save_pretrained(a.out / "encoder")
            s_proc.save_pretrained(a.out / "encoder")
            torch.save(student.head.state_dict(), a.out / "head.pt")
            meta = {"encoder": "encoder", "categories": CATEGORIES, "dim": student.head.in_features,
                    "thresholds": thresholds, "report": metrics, "score": best, "epoch": epoch + 1,
                    "distilled_from": str(a.teacher), "student_base": a.student,
                    "teacher_params": count_params(teacher), "student_params": count_params(student),
                    "fidelity": fid, "temperature": a.temperature, "alpha": a.alpha, "beta": a.beta,
                    "n_train": len(tr_paths), "n_train_labeled": int(len(tr)), "n_val": len(val_paths),
                    "val_labeled": labeled_val}
            (a.out / "meta.json").write_text(json.dumps(meta, ensure_ascii=False, indent=2))
            print(f"  가장 좋은 학생 저장 (점수 {best:.3f})")
        torch.save({"student": student.state_dict(), "proj": proj.state_dict(), "opt": opt.state_dict(),
                    "sched": sched.state_dict(), "epoch": epoch, "best": best}, ckpt)

    # 크기·속도 비교 (사진 한 장)
    s_px, t_px, _, _ = next(iter(val_dl))
    meta = json.loads((a.out / "meta.json").read_text())
    meta["ms_per_image"] = {"device": device.type, "teacher": round(ms_per_image(teacher.net, t_px, device), 2),
                            "student": round(ms_per_image(student, s_px, device), 2)}
    (a.out / "meta.json").write_text(json.dumps(meta, ensure_ascii=False, indent=2))
    print(f"\n선생 {meta['teacher_params'] / 1e6:.1f}M · {meta['ms_per_image']['teacher']}ms  →  "
          f"학생 {meta['student_params'] / 1e6:.1f}M · {meta['ms_per_image']['student']}ms  "
          f"(선생과 같은 판정 {meta['fidelity']['agreement']:.1%})")
    print(f"저장: {a.out}")


if __name__ == "__main__":
    main()
