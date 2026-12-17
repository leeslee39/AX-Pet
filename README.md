# AX-Pet · vit 브랜치 — 식단 사진 판정 ViT

이 브랜치에는 Mate(AX-Pet) 식단 미션 사진 판정용 ViT의 **파인튜닝 · 앱 인증 사진 수집 · 지식 증류** 코드만 들어 있다.
앱·백엔드 전체 코드는 `main` 브랜치에 있다.

| 파일 | 역할 |
|---|---|
| `healthcare-ai-poc/vit/collect_from_app.py` | 앱 식단 인증 기록(SQLite)에서 신뢰도 기준을 넘는 사진만 골라 학습용 CSV 생성 |
| `healthcare-ai-poc/vit/finetune.py` | 교사 모델(SigLIP 계열 비전 인코더 + 카테고리 분류 층) 파인튜닝 |
| `healthcare-ai-poc/vit/distill.py` | 교사 → 학생(DeiT-Tiny, 약 570만 파라미터) 지식 증류: 교사 확률(soft BCE, 온도 T²) + 임베딩 정렬 + 정답 라벨 BCE |
| `categories.py` · `dataset.py` · `encoder.py` · `metrics.py` | 카테고리 정의, CSV 로딩, 이미지 전처리·장치 선택, 카테고리별 F1 평가 |

## 실행

```bash
cd healthcare-ai-poc
pip install -r vit/requirements.txt          # GPU 서버는 CUDA 빌드 torch
python -m vit.collect_from_app --help         # 1. 앱 인증 사진 수집
python -m vit.finetune --help                 # 2. 교사 파인튜닝
python -m vit.distill --help                  # 3. 학생으로 지식 증류
```

사용 모델: SigLIP 계열 비전 인코더(교사), `facebook/deit-tiny-patch16-224`(학생) — Hugging Face Transformers, PyTorch, torchvision.
