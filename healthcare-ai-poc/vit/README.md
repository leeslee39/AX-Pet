# 식습관 미션 사진 판정용 ViT

멀티모달 LLM(Gemma)에서 비전 인코더(ViT)만 떼어 내고, 그 위에 식습관 미션 카테고리 분류 층을 학습한다.
26B 멀티모달 LLM을 통째로 돌리는 지금 판정(`app/agents/diet_judge.py`)보다 훨씬 빠르고 가볍다.
애매한 사진(`uncertain=True`)만 기존 LLM 판정으로 넘기는 식으로 함께 쓰면 된다.

카테고리: `vegetables` 채소 · `protein` 단백질 · `fruit` 과일 · `wholegrain` 통곡물 · `low_sugar` 저당 · `home_cooked` 집밥
(`app/prompts/coach.txt` 의 category 키와 같다)

## 설치

```bash
cd healthcare-ai-poc
pip install -r vit/requirements.txt   # GPU 서버는 CUDA 빌드 torch 로
```

## 1. 비전 인코더 떼기

```bash
# Gemma 3 에서 (Hugging Face 로그인과 Gemma 라이선스 동의가 필요)
python -m vit.build_encoder --source google/gemma-3-4b-it --out vit/models/gemma3-vit

# 또는 SigLIP 원본 — 텍스트 인코더도 함께 받아 학습 없이 바로 판정할 수 있다
python -m vit.build_encoder --source google/siglip-so400m-patch14-384 --out vit/models/siglip
```

Ollama 의 GGUF 파일이 아니라 Hugging Face 원본 가중치에서 뗀다.
Gemma 3 의 비전 인코더는 SigLIP 계열(약 4억 파라미터)이라 언어 모델 없이 1.6GB 안팎이다.
다른 버전(Gemma 4 등)은 `config.json` 의 `vision_config` 로 구조를 먼저 확인할 것 — 비전 인코더 이름이 다르면
`build_encoder._TOWER_PATHS` 에 추가한다. 떼어 낸 가중치도 원래 모델의 이용 약관을 따른다.

## 2. 분류 층 학습

사진을 카테고리 폴더에 나눠 담는다. 어디에도 안 맞는 음식은 `other/` 에 넣으면 실패 판정을 배운다.

```text
vit/data/
├─ vegetables/  salad1.jpg …
├─ protein/
├─ fruit/
├─ wholegrain/
├─ low_sugar/
├─ home_cooked/
└─ other/        라면, 케이크 …
```

한 사진이 여러 카테고리에 맞으면(예: 채소가 많은 집밥) CSV 로 준다: `path,labels` / `a.jpg,vegetables|home_cooked`.

```bash
python -m vit.train_head --encoder vit/models/gemma3-vit --data vit/data --out vit/models/food-head
```

비전 인코더는 고정하고 선형 층만 학습한다. 카테고리마다 수십~수백 장이면 시작할 수 있다.
검증 데이터에서 카테고리별 AP·F1 과 판정 기준값을 계산해 `meta.json` 에 저장한다.
앱에서 인증된 사진(`uploads/diet/`)과 LLM 판정 결과를 모으면 그대로 학습 데이터가 된다.

## 3. 판정

```python
from vit.classifier import FoodClassifier

clf = FoodClassifier.load("vit/models/food-head")
clf.judge({"category": "vegetables"}, image_bytes)
# {"success": True, "detected_food": "채소", "confidence": 0.91, "reason": "채소 사진으로 보여요!",
#  "uncertain": False, "scores": {...}}

# 데이터를 모으기 전 임시로 — SigLIP 텍스트 인코더로 학습 없이 판정
clf = FoodClassifier.zero_shot("vit/models/siglip/siglip_full")
```

결과 형태는 `judge_food` 와 같아서 `routes_diet` 에 바로 끼울 수 있다.

## 테스트

```bash
python -m pytest tests/test_vit.py   # 아주 작은 가짜 모델로 흐름 확인 (다운로드 없음)
```
