# Mate (AX-Pet) — PGHD 기반 적응형 AI 운동 코칭 앱

PGHD(개인 생성 건강 데이터: 걸음 수·활동 칼로리·운동 시간·심박·수면)와 LLM 에이전트를 결합해 사용자별 **강화형 페르소나**를 만들고,
그 페르소나에 맞춘 일일 운동 코칭·상담을 제공하며, 펫을 키우며 걷는 지도 게임으로 운동을 이어가게 하는 모바일 서비스입니다.

> 가천대학교 P-실무프로젝트 · 팀원: 이수아(조장), 김승구, 김승환, 유홍준
>
> 이 저장소에는 검증이 쉽도록 백엔드 PoC 단계의 **모놀리식 코드**를 올렸습니다. 실제 운영 환경은 같은 코드를 바탕으로
> 온프레미스 Kubernetes 클러스터(GB10 GPU 노드 + 미니 PC 노드)에 서비스를 나누어 배치하고, DB(SQLite)와 미디어 서버는 따로 둡니다.

## 목차

1. [주요 기능](#주요-기능)
2. [시스템 구성](#시스템-구성)
3. [저장소 구조](#저장소-구조)
4. [개발 환경](#개발-환경)
5. [빠르게 실행해 보기](#빠르게-실행해-보기)
6. [백엔드 설치와 실행](#백엔드-설치와-실행-healthcare-ai-poc)
7. [모바일 앱 설치와 실행](#모바일-앱-설치와-실행-ax_rn)
8. [LLM 서버 준비](#llm-서버-준비)
9. [환경 변수](#환경-변수)
10. [API](#api)
11. [테스트](#테스트)
12. [브랜치](#브랜치)
13. [외부 라이브러리·모델·데이터 출처](#외부-라이브러리모델데이터-출처)

## 주요 기능

| 구분 | 내용 |
|---|---|
| AI 인터뷰 · 페르소나 | 대화형 인터뷰로 운동 습관·목표·제약을 수집해 페르소나 생성, 매일 상담·PGHD로 강화(재합성) |
| 일일 코칭 | 매일 아침 페르소나·PGHD·날씨·근처 공원을 바탕으로 오늘의 운동 계획 생성 (ReAct 도구 선택) |
| 상담 | 저녁 상담 대화, 위험 신호(통증·흉통 등) 감지 시 운동 중단·진료 권고 |
| RAG | WHO·국내 신체활동 지침을 BGE-M3로 임베딩해 ChromaDB에서 검색, 근거 있는 답변 |
| 펫 게임 | 페르소나에 맞춘 펫 16종이 알 → 부화 → 아기 → 성체로 성장, 경험치·아이템·도감 |
| 지도 · 산책로 | 펄린 노이즈로 매일 새로 놓이는 간식, OpenStreetMap 보행로에서 다익스트라로 만든 순환 산책로 |
| 미니게임 | 산책 중 이벤트와 미니게임 6종(장애물 달리기, 숨바꼭질, 리듬 댄스, 무궁화 꽃이 피었습니다, 공 던지기, 간식 받아먹기) |
| 식단 미션 | 음식 사진을 ViT(지식 증류한 DeiT-Tiny)로 판정, 애매한 사진만 멀티모달 LLM이 재판정 |
| 위치 기반 광고 | 지도 위 광고 장소 방문 보상 |
| 보안 | 사용자 토큰 인증, 앱 ↔ 서버 암호화 터널(RSA-3072-OAEP + AES-256-GCM) |

## 시스템 구성

```text
모바일 앱 (React Native / Expo)
  ├─ HealthKit · Health Connect 에서 PGHD 읽기, GPS 위치
  └─ HTTPS + 암호화 터널 ──▶ FastAPI 백엔드
                               ├─ LangGraph 에이전트: 페르소나 / 코치 / 상담 / 강화
                               │    └─ 도구(skills): PGHD, 날씨, 근처 공원, GPS, RAG, 코칭 이력
                               ├─ 게임 엔진: 펫·간식(펄린 노이즈)·산책로(다익스트라)·미니게임·광고
                               ├─ 스케줄러(APScheduler): 아침 코칭, 저녁 상담, 페르소나 강화
                               ├─ SQLite (사용자·PGHD·코칭·게임)  ·  ChromaDB (지침·페르소나 벡터)
                               └─ LLM: vLLM(Gemma 4 26B / e4b) · Ollama 중 선택, 임베딩 BGE-M3
```

자세한 설계는 `healthcare-ai-poc/docs/ARCHITECTURE.md` 와 `PROJECT_SPEC.md` 를 참고하세요.

## 저장소 구조

```text
.
├─ AX_RN/                    # React Native 모바일 앱 (Expo SDK 54, RN 0.81, React 19)
│  ├─ App.tsx                #   화면 흐름
│  ├─ src/api/               #   백엔드 API 클라이언트, 인증·암호화 터널
│  ├─ src/components/        #   펫(Skia 애니메이션), 미니게임, 산책 화면, 식단 카메라
│  ├─ src/game/              #   펫 그림 레지스트리, 거리 계산, 아이템
│  ├─ assets/pets/png/       #   펫 16종 × 3단계 + 공용 알
│  └─ docs/                  #   Android 권한, 펫 그림·Rive 규격
├─ healthcare-ai-poc/        # FastAPI 백엔드
│  ├─ app/main.py            #   앱 진입점, 라우터 등록
│  ├─ app/api/               #   REST API (users, chat, coach, pghd, goals, diet, game, settings)
│  ├─ app/agents/            #   페르소나·코치·상담·강화 에이전트, ReAct, 도구(skills)
│  ├─ app/graph/             #   LangGraph 상태·노드·엣지
│  ├─ app/rag/               #   지침 문서 색인·검색, 페르소나 벡터 저장소
│  ├─ app/game/              #   펫·간식(noise.py)·산책로(trails.py)·산책·광고·OSM
│  ├─ app/scheduler/         #   정해진 시각의 코칭·상담·강화 실행
│  ├─ app/safety/            #   위험 신호 감지
│  ├─ app/crypto/            #   암호화 터널
│  ├─ app/prompts/           #   에이전트 프롬프트(.txt)
│  ├─ vit/                   #   식단 사진 판정 ViT (파인튜닝·앱 사진 수집·지식 증류)
│  ├─ tests/                 #   pytest
│  ├─ healthcare.example.db  #   예시 DB (가상의 사용자·펫·광고만 포함)
│  ├─ docker-compose.yml     #   Ollama + ChromaDB (선택)
│  └─ .env.example           #   환경 변수 예시
└─ PROJECT_SPEC.md           # 초기 설계 명세
```

## 개발 환경

| 항목 | 버전 / 비고 |
|---|---|
| OS | 백엔드: Ubuntu 22.04 이상 또는 Windows 10/11 · 앱 빌드: macOS(iOS), Windows/macOS/Linux(Android) |
| Python | 3.12 (3.11 이상) |
| Node.js | 20 LTS 권장 (Expo SDK 54) |
| 모바일 | Xcode 16 이상(iOS), Android Studio + JDK 17(Android) |
| LLM 서버 | NVIDIA GPU + vLLM (Gemma 4 26B NVFP4), 또는 Ollama |
| 선택 | Docker (Ollama·ChromaDB 컨테이너) |

## 빠르게 실행해 보기

```bash
# 1) 백엔드 — 예시 DB로 시작
cd healthcare-ai-poc
cp healthcare.example.db healthcare.db
cp .env.example .env              # LLM 주소 등 환경에 맞게 수정
python -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt
uvicorn app.main:app --host 0.0.0.0 --port 8000

# 2) 앱 — 백엔드 주소를 지정해 실행
cd AX_RN
npm install
EXPO_PUBLIC_API_BASE_URL=http://<백엔드 주소>:8000 npx expo run:ios   # Android: npx expo run:android
```

- 예시 DB의 사용자 id 는 `demo-user-0001` 입니다.
- 지도 게임은 OpenStreetMap 길 정보(Overpass API)를 처음 받을 때 수십 초가 걸립니다.
- 백엔드가 뜨면 `http://localhost:8000/docs` 에서 API 문서를 볼 수 있습니다(`API_DOCS=true`).

## 백엔드 설치와 실행 (healthcare-ai-poc)

```bash
cd healthcare-ai-poc
python -m venv .venv
source .venv/bin/activate            # Windows: .venv\Scripts\activate
pip install -r requirements.txt
cp .env.example .env                 # Windows: copy .env.example .env
cp healthcare.example.db healthcare.db   # 빈 DB로 시작하려면 생략 (처음 실행 때 테이블 생성)

# (선택) Ollama·ChromaDB를 컨테이너로
docker compose up -d

# (선택) RAG 지침 문서 색인
python -m app.rag.ingest

uvicorn app.main:app --host 0.0.0.0 --port 8000
```

개발 중 확인용 화면(Streamlit): `streamlit run frontend/app.py`

## 모바일 앱 설치와 실행 (AX_RN)

```bash
cd AX_RN
npm install
npx expo start                       # Expo 개발 서버
npm run android                      # Android dev client (Health Connect 등 네이티브 기능)
npx expo run:ios                     # iOS (HealthKit)
```

- 백엔드 주소: 빌드할 때 `EXPO_PUBLIC_API_BASE_URL` 로 지정합니다 (기본값은 `src/api/config.ts`).
- Android Health Connect 권한: Steps, Distance, ActiveCaloriesBurned, ExerciseSession(필수), HeartRate, SleepSession(선택).
  선택 권한이 없거나 데이터가 없어도 기본 활동 데이터는 계속 읽습니다. 자세한 내용은 `AX_RN/docs/ANDROID_PERMISSIONS.md`.

Android APK 빌드:

```bash
cd AX_RN/android
./gradlew :app:assembleDebug         # Windows: .\gradlew.bat :app:assembleDebug
./gradlew :app:assembleRelease       # 결과: android/app/build/outputs/apk/release/app-release.apk
```

현재 release 빌드는 프로젝트 설정상 debug keystore로 서명됩니다.

## LLM 서버 준비

`.env` 의 `LLM_BACKEND` 로 고릅니다.

| 값 | 설명 |
|---|---|
| `vllm` | 운영 구성. OpenAI 호환 vLLM 서버 2개 — 메인 `gemma4-26b`(`nvidia/Gemma-4-26B-A4B-NVFP4`, 답변·합성·RAG), 작은 모델 `gemma4-small`(Gemma 4 e4b, 도구 선택·추출) |
| `ollama` | 기본값. 로컬 Ollama(`gemma4:26b`) — `docker compose up -d` 또는 직접 설치 |
| `openai` | PoC 비교용. OpenAI API (건강 데이터가 외부로 나가므로 테스트에서만 사용) |

vLLM 예시:

```bash
vllm serve nvidia/Gemma-4-26B-A4B-NVFP4 --served-model-name gemma4-26b --port 8001 --max-model-len 16384
```

## 환경 변수

`healthcare-ai-poc/.env.example` 을 복사해 수정합니다. 주요 항목:

| 변수 | 설명 |
|---|---|
| `LLM_BACKEND` | `vllm` / `ollama` / `openai` |
| `VLLM_BASE_URL`, `VLLM_MODEL`, `VLLM_QUESTION_BASE_URL`, `VLLM_QUESTION_MODEL` | vLLM 엔드포인트·모델 이름 |
| `OLLAMA_BASE_URL`, `OLLAMA_MODEL`, `OLLAMA_QUESTION_MODEL` | Ollama 주소·모델 |
| `CHROMA_MODE`, `CHROMA_HOST`, `CHROMA_PORT` | ChromaDB — `local`(기본, `./chroma_data` 파일) 또는 `server`(HTTP 서버) |
| `SQLITE_PATH` | SQLite 파일 경로 (기본 `./healthcare.db`) |
| `EMBED_MODEL` | 임베딩 모델 (기본 `BAAI/bge-m3`) |
| `COACH_TRIGGER_HOUR`, `COUNSEL_TRIGGER_HOUR` | 아침 코칭·저녁 상담 자동 실행 시각 |
| `KMA_SERVICE_KEY` | 기상청 단기예보 API 키 (공공데이터포털에서 발급) |
| `GAME_CLAIM_RADIUS_M` | 간식·광고를 받을 수 있는 거리(m) |
| `AUTH_MODE` | 사용자 토큰 인증 (`enforce` 권장) |
| `API_ENCRYPTION`, `API_RSA_KEY_PATH` | 앱 ↔ 서버 암호화 터널 (`optional` / `required`) |
| `DIET_JUDGE`, `DIET_VIT_MODEL` | 식단 판정 방식(`vit` / `llm`)과 ViT 가중치 폴더 |
| `ADMIN_KEY`, `GAME_ADMIN_KEY`, `API_DOCS` | 관리자 API 키, API 문서 공개 여부 (운영은 `API_DOCS=false`) |

키 값은 저장소에 올리지 않습니다 (`.env`, `*.pem` 등은 `.gitignore` 에 포함).

## API

| 경로 | 내용 |
|---|---|
| `/api/users` | 회원 생성·인증 토큰, 프로필 |
| `/api/chat` | AI 인터뷰·상담 대화 (SSE 스트리밍) |
| `/api/coach` | 오늘의 코칭 조회·생성·완료 |
| `/api/pghd` | HealthKit / Health Connect 데이터 동기화 |
| `/api/goals` | 운동 목표 |
| `/api/diet` | 식단 미션 사진 업로드·판정 |
| `/api/game` | 펫·인벤토리·간식·산책로·산책 세션·미니게임·광고 |
| `/api/settings` | 관리자 설정 (X-Admin-Key) |

전체 목록과 요청·응답 형식은 `/docs` (Swagger UI)에서 확인할 수 있습니다.

## 테스트

```bash
cd healthcare-ai-poc
pip install pytest
python -m pytest -q
```

에이전트·안전성 평가, 게임 엔진(펫·산책로·산책), 인증·암호화 터널, 위치 기록 등을 검사합니다.

## 브랜치

| 브랜치 | 내용 |
|---|---|
| `main` | 앱 + 백엔드 전체 코드 |
| `vit` | 식단 사진 판정 ViT의 **파인튜닝 · 앱 인증 사진 수집 · 지식 증류** 코드만 따로 정리 |

### vit 브랜치 — 식단 사진 판정 ViT

식단 미션은 사용자가 찍은 음식 사진이 미션 카테고리에 맞는지 판정합니다.
카테고리는 `vegetables`(채소), `protein`(단백질), `fruit`(과일), `wholegrain`(통곡물), `low_sugar`(저당), `home_cooked`(집밥) 6가지입니다.
처음에는 26B 멀티모달 LLM이 사진을 판정했지만, 느리고 GPU를 많이 써서 **작은 ViT가 먼저 판정하고 애매한 사진만 LLM이 다시 보도록** 바꾸었습니다.
`vit` 브랜치는 이 ViT를 만드는 학습 코드만 모은 것입니다.

**학습 흐름**

```text
① 앱 인증 사진 수집          ② 교사 파인튜닝                    ③ 지식 증류
collect_from_app.py  ──▶   finetune.py                  ──▶   distill.py
앱 DB의 식단 인증 기록       SigLIP 계열 비전 인코더(약 4억)      교사 → 학생 DeiT-Tiny(약 570만)
→ 학습용 CSV                 + 6개 카테고리 분류 층               → 서버 CPU에서 빠르게 판정
```

| 단계 | 파일 | 하는 일 |
|---|---|---|
| ① 수집 | `vit/collect_from_app.py` | 앱의 식단 인증 기록(`DietMissionLog`)에서 사진과 마지막 판정을 라벨로 CSV를 만든다. 성공이면 해당 카테고리 '맞음', 실패면 '아님', 확인하지 않은 다른 카테고리는 '모름'으로 두어 학습에서 뺀다. `--min-confidence`로 확신이 낮은 판정은 거른다. 사용자 사진이므로 서버 안에서만 실행한다. |
| ② 파인튜닝 | `vit/finetune.py` | 교사 비전 인코더의 뒤쪽 블록(`--unfreeze`)과 분류 층을 함께 학습한다. 인코더·분류 층 학습률을 따로 두고 워밍업, 그래디언트 누적, 이어 학습(`--resume`)을 지원한다. |
| ③ 지식 증류 | `vit/distill.py` | 학생(DeiT-Tiny)이 교사를 따라 배운다. 손실은 세 가지의 합이다: 교사 확률(soft label, 온도 T, 기본 2.0) + 교사 임베딩 방향 맞추기(투영 층, `--beta`) + 정답 라벨(`--alpha`, 라벨 있는 칸만). 라벨 없는 사진(`--unlabeled`)도 교사가 라벨을 달아 학습에 쓴다. |
| 공통 | `categories.py`, `dataset.py`, `encoder.py`, `metrics.py` | 카테고리 정의, 폴더·CSV 데이터 로딩, 이미지 전처리·장치 선택, 카테고리별 F1 평가와 판정 기준값 계산 |

**실행 예시** (GPU 서버, `healthcare-ai-poc` 폴더에서)

```bash
git checkout vit
cd healthcare-ai-poc
pip install -r vit/requirements.txt          # torch(CUDA 빌드), torchvision, transformers, pillow, numpy

# ① 앱 인증 사진으로 학습 데이터 만들기
python -m vit.collect_from_app --db healthcare.db --out vit/data/app.csv --min-confidence 0.7

# ② 교사 파인튜닝 (교사 인코더는 main 브랜치의 vit/build_encoder.py 로 준비)
python -m vit.finetune --encoder vit/models/siglip --data vit/data/app.csv --out vit/models/food-ft \
    --epochs 10 --unfreeze 4 --batch 32

# ③ 학생으로 지식 증류
python -m vit.distill --teacher vit/models/food-ft --data vit/data/app.csv \
    --unlabeled uploads/diet --out vit/models/food-tiny --epochs 30
```

**서비스에 적용**: 증류 결과 폴더(`vit/models/food-tiny`)를 백엔드에 두고 `.env`에서
`DIET_JUDGE=vit`, `DIET_VIT_MODEL=vit/models/food-tiny`로 지정하면, 식단 사진을 먼저 ViT가 판정하고
기준값 근처의 애매한 사진만 멀티모달 LLM이 다시 판정합니다 (`app/agents/diet_judge.py`).
운영 환경에서는 GB10 GPU 노드에서 학습하고, 가중치를 앱 서비스의 판정기에 배포해 CPU 노드에서 추론합니다.

## 외부 라이브러리·모델·데이터 출처

이 저장소의 코드는 팀이 직접 작성하였으며, 아래의 공개 라이브러리·모델·데이터를 사용한다. 각 항목의 라이선스는 해당 프로젝트의 원문을 따른다.

### 모바일 앱 (AX_RN, `package.json`)
- React Native, Expo (expo-camera, expo-location, expo-task-manager, expo-background-fetch, expo-secure-store, expo-crypto, expo-sensors, expo-haptics, expo-linear-gradient 등)
- react-native-maps, react-native-svg, react-native-reanimated, react-native-worklets, @shopify/react-native-skia, rive-react-native
- @kingstinct/react-native-healthkit (iOS HealthKit), react-native-health-connect (Android Health Connect)
- @noble/ciphers, node-forge (앱–서버 암호화 통신), @react-native-async-storage/async-storage

### 백엔드·AI (healthcare-ai-poc, `requirements.txt`)
- FastAPI, Uvicorn, Pydantic, SQLAlchemy(SQLite), APScheduler, httpx, Pillow, cryptography
- LangGraph(langgraph-checkpoint-sqlite), LangChain Core, LlamaIndex, ChromaDB, pypdf, Streamlit(개발용 화면), pytest
- ViT(vit/): PyTorch, Hugging Face Transformers

### 모델
- 답변·사진 재판정: Gemma 4 26B (`nvidia/Gemma-4-26B-A4B-NVFP4`, vLLM으로 서빙), 도구 선택: Gemma 4 e4b
- 임베딩: BGE-M3 (`BAAI/bge-m3`)
- 식단 사진 판정: 교사 SigLIP 계열 비전 인코더 → 학생 DeiT-Tiny (`facebook/deit-tiny-patch16-224`) 지식 증류

### 데이터·외부 API
- 보행로: OpenStreetMap (Overpass API), © OpenStreetMap contributors, ODbL
- 날씨: 기상청 단기예보 조회 서비스(공공데이터포털)
- 운동 지침 검색(RAG): WHO 신체활동 및 좌식행동 가이드라인, 한국인 신체활동 지침서 등 공식 지침 문서
- 광고 장소 사진 중 출처 표기가 필요한 자유 이용 사진은 사진 위에 출처를 표시한다 (`app/game/ad_photos.py`)
