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

## 2-1. 앱 인증 사진으로 데이터 만들기 (서버에서)

```bash
python -m vit.collect_from_app --db healthcare.db --out vit/data/app.csv --min-confidence 0.7
```

식습관 미션 인증 기록(멀티모달 LLM의 판정)을 라벨로 쓴다. 성공이면 '그 카테고리가 맞음', 실패면 '아님'이고,
다른 카테고리는 확인한 적이 없으므로 '모름'으로 두어 학습에서 뺀다(`known=partial`).
LLM 판정이 정답은 아니라 틀린 라벨이 섞일 수 있으니 `--min-confidence` 로 거르고, 가능하면 직접 확인한 사진과 섞어 쓴다.
사용자 사진이므로 서버 밖으로 옮기지 말고 서버에서 학습할 것.

## 2-2. ViT 파인튜닝 (인코더까지 학습)

데이터가 카테고리당 수백 장을 넘으면 인코더의 뒤쪽 층까지 함께 학습해 정확도를 더 올릴 수 있다.

```bash
# 분류 층을 먼저 학습해 두고(train_head) 거기서 시작하는 것을 권장
python -m vit.finetune --encoder vit/models/gemma3-vit --head vit/models/food-head \
    --data vit/data/app.csv --out vit/models/food-ft --epochs 10 --unfreeze 4 --batch 32
```

- `--unfreeze N`: 학습할 뒤쪽 트랜스포머 블록 수. 데이터가 적으면 1~2, 많으면 4~8.
- 학습률은 인코더 `--lr 2e-5`, 분류 층 `--head-lr 1e-3`. 워밍업 후 코사인으로 줄인다.
- 자르기·뒤집기·밝기 바꾸기로 데이터를 늘리고, GPU 에서는 bfloat16 으로 학습한다.
- 에폭마다 검증 평균 AP가 가장 좋은 모델만 `encoder/`, `head.pt`, `meta.json` 으로 저장한다. 끊기면 `--resume`.
- 결과 폴더는 아래 판정기로 그대로 불러 쓴다.


## 2-3. 지식 증류 — 작은 ViT 로 줄이기

파인튜닝한 큰 판정기(선생, 약 4억 파라미터)가 판정하는 법을 작은 ViT(학생, DeiT-Tiny 약 570만)에게 가르친다.
학생은 선생보다 수십 배 작아서 CPU·휴대폰에서도 빠르게 돌고, 결과 폴더 형식이 같아 `FoodClassifier.load()` 로 그대로 쓴다.

```bash
python -m vit.distill --teacher vit/models/food-ft --data vit/data/app.csv \
    --unlabeled uploads/diet --out vit/models/food-tiny --epochs 30
```

학생은 세 가지를 함께 배운다.

| 손실 | 무엇을 | 비중 |
|---|---|---|
| 선생 확률 (soft label) | 카테고리마다 선생 확률을 따라간다. 애매한 사진의 애매함까지 배운다 | `1 - --alpha` |
| 임베딩 맞추기 (feature) | 학생 임베딩을 선생 차원으로 옮겨 방향을 맞춘다 (투영 층은 학습 뒤 버린다) | `--beta` |
| 정답 라벨 (hard label) | 라벨이 있는 칸만 (`dataset.py` 의 mask) | `--alpha` |

- **라벨 없는 사진도 쓴다** (`--unlabeled`, 여러 번 줄 수 있다). 선생이 라벨을 대신 달아 주므로 앱에 올라온 식단 사진 전부가 학습 데이터가 된다.
  라벨 있는 사진이 하나도 없으면 선생의 판정 기준값을 그대로 쓰고, '선생과 같은 판정 비율'로 가장 좋은 학생을 고른다.
- **선생과 학생은 매번 같은 자른 사진을 본다.** 선생 출력을 미리 계산해 두면 빠르지만, 자를 때마다 달라지는 선생 답을 못 배워 성능이 떨어진다
  (Beyer et al., *Knowledge distillation: A good teacher is patient and consistent*, 2022). 그래서 증류는 에폭을 길게(30 이상) 잡는다.
- `--temperature` (기본 2): 높을수록 선생의 애매함을 더 많이 전한다. 손실에 T² 를 곱해 온도가 바뀌어도 학습 세기가 비슷하다 (Hinton et al., 2015).
- 학생은 `--student` 로 바꿀 수 있다 — `facebook/deit-small-patch16-224`(2200만, 더 정확), `WinKawaks/vit-tiny-patch16-224` 등 Hugging Face ViT 계열.
- `meta.json` 에 선생·학생 파라미터 수, 사진 한 장 처리 시간, 선생과 같은 판정 비율(`fidelity`, 카테고리별)이 남는다.
  학생을 실제로 쓰기 전에 `fidelity.agreement` 와 검증 AP 를 선생과 비교할 것.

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
python -m pytest tests/test_vit.py   # 아주 작은 가짜 모델로 인코더 떼기·학습·파인튜닝·판정 흐름 확인 (다운로드 없음)
```
