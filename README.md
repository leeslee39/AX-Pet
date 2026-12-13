# AX-Pet

PGHD(개인 생성 건강 데이터)와 LLM 에이전트를 결합한 개인 맞춤형 운동 코칭 POC에, 펫을 키우며 걷는 지도 게임을 더한 프로젝트입니다.

- 대화로 만든 운동 페르소나에 맞춰 16종 중 하나의 펫이 알에서 태어나 알 → 반쯤 부화 → 아기 → 성체로 자랍니다.
- 지도에는 펄린 노이즈로 매일 새로 깔리는 간식과 노랗게 빛나는 산책로가 있고, 산책로에 다가가면 산책이 저절로 시작됩니다.
- 산책로 위에서는 경험치 5배, 길 위 깜짝 이벤트와 화면으로 하는 미니게임 6종(장애물 달리기, 숨바꼭질, 리듬 댄스, 무궁화 꽃이 피었습니다, 공 던지기, 간식 받아먹기)이 있습니다.
- 광고 스팟은 장소 이름과 사진으로 지도에 표시됩니다.
- 코칭을 완료하거나 식습관 미션에 성공하면 펫 밥을 받습니다.
- 식습관 미션 사진은 멀티모달 LLM이 판정합니다. 멀티모달 모델에서 비전 인코더(ViT)만 떼어 가볍게 판정하는 코드는 `healthcare-ai-poc/vit/` 에 있습니다.

## 빠르게 실행해 보기

```bash
# 백엔드 — 예시 DB(가상의 사용자·펫·광고만 들어 있음)로 시작
cd healthcare-ai-poc
cp healthcare.example.db healthcare.db
cp .env.example .env            # LLM 주소 등을 환경에 맞게 수정
python -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt
uvicorn app.main:app --host 0.0.0.0 --port 8000

# 앱 — 백엔드 주소는 EXPO_PUBLIC_API_BASE_URL 로 지정 (기본값은 src/api/config.ts)
cd AX_RN
npm install
EXPO_PUBLIC_API_BASE_URL=http://<백엔드 주소>:8000 npx expo run:ios
```

예시 DB의 사용자 id 는 `demo-user-0001` 입니다. 지도 게임은 OpenStreetMap 길 정보(Overpass API)를 처음 받을 때 수십 초가 걸립니다.

## 프로젝트 구조

```text
AX/
├─ AX_RN/               # React Native 모바일 앱, Expo SDK 54
│  ├─ src/game/         #   펫·산책 엔진, 단계, 그림 레지스트리
│  ├─ src/components/   #   펫(Skia 메시 애니메이션), 미니게임, 산책 화면
│  ├─ assets/pets/png/  #   펫 16종 × 3단계 + 공용 알
│  └─ docs/             #   펫 그림·Rive 애니메이션 규격
└─ healthcare-ai-poc/   # FastAPI 백엔드 + LangGraph/LLM 에이전트
   ├─ app/game/         #   펫·간식·산책로·산책 세션·미니게임·광고
   └─ vit/              #   식습관 사진 판정용 ViT (인코더 떼기·학습·판정)
```

## AX_RN 모바일 앱

스택:
- React Native
- Expo SDK 54
- TypeScript
- HealthKit, Health Connect

주요 화면 흐름:

```text
Landing → Permission → UserInfo → AgentScreen → PersonaScreen → CoachingScreen
```

주요 기능:
- 사용자 기본 정보 입력
- SSE 스트리밍 기반 채팅 에이전트
- 페르소나 생성 및 저장
- 일일 운동 코칭 플랜 조회/생성
- 상담 모달 채팅
- iOS HealthKit 연동
- Android Health Connect 연동
- PGHD 기반 걸음 수, 활동 칼로리, 운동 시간, 거리 표시

### Android Health Connect

Android 앱은 `react-native-health-connect`를 사용합니다.

요청하는 Health Connect 권한:
- Steps
- Distance
- ActiveCaloriesBurned
- ExerciseSession
- HeartRate
- SleepSession

필수 활동 지표:
- Steps
- Distance
- ActiveCaloriesBurned
- ExerciseSession

`HeartRate`, `SleepSession`은 선택 지표로 취급합니다. 선택 권한이 없거나 데이터가 없어도 기본 활동 데이터는 계속 읽습니다.

### 실행

```bash
cd AX_RN
npm install
npx expo start
```

Android 네이티브 기능을 테스트하려면 dev client 또는 Android 빌드가 필요합니다.

```bash
cd AX_RN
npm run android
```

### Android 빌드

Debug APK:

```bash
cd AX_RN/android
./gradlew :app:assembleDebug
```

Windows PowerShell:

```powershell
cd AX_RN\android
.\gradlew.bat :app:assembleDebug
```

Release APK:

```powershell
cd AX_RN\android
.\gradlew.bat :app:assembleRelease
```

Release APK output:

```text
AX_RN/android/app/build/outputs/apk/release/app-release.apk
```

현재 release 빌드는 프로젝트 설정상 debug keystore로 서명됩니다.

### 환경 변수

`AX_RN/.env` 파일에 백엔드 주소를 설정합니다.

```env
API_BASE_URL=http://localhost:8000
```

## healthcare-ai-poc 백엔드

스택:
- FastAPI
- SQLite
- LangGraph/LLM 에이전트

실행:

```bash
cd healthcare-ai-poc
python -m venv .venv
.venv\Scripts\activate
pip install -r requirements.txt
uvicorn app.main:app --reload
```

환경 변수 예시:

```env
ANTHROPIC_API_KEY=sk-ant-...
DATABASE_URL=sqlite:///./data/healthcare.db
```

API 문서:

```text
http://localhost:8000/docs
```

주요 API:
- `POST /api/chat/start`
- `POST /api/chat/message`
- `GET /api/user/{user_id}/persona`
- `GET /api/coach/today/{user_id}`
- `POST /api/coach/trigger/{user_id}`
- `POST /api/pghd/sync/{user_id}`

## 데이터 흐름

```text
Mobile App
  ├─ HealthKit / Health Connect에서 PGHD 읽기
  ├─ 사용자 정보와 채팅 응답 수집
  └─ PGHD와 사용자 상태를 백엔드로 전송

Backend
  ├─ 페르소나 생성
  ├─ 일일 운동 코칭 생성
  └─ 상담 내용 기반 페르소나/코칭 업데이트

Storage
  ├─ SQLite
  └─ Vector DB / RAG 자료
```

## Git Ignore

루트 `.gitignore`는 다음 생성물을 제외합니다.
- Node/Expo 캐시
- Android/Gradle 빌드 산출물
- APK/AAB 파일
- Python 캐시와 가상환경
- SQLite/Chroma DB 파일
- 로컬 인증서 및 키 파일

## 개발 상태

- [x] 모바일 온보딩 플로우
- [x] 채팅 기반 대상자 분석 에이전트
- [x] 페르소나 생성
- [x] 일일 코칭 화면
- [x] 상담 모달
- [x] iOS HealthKit 연동
- [x] Android Health Connect 연동
- [x] Android 키보드/하단 내비게이션 UI 보정
- [ ] 프로덕션 서명 설정
- [ ] 배포 파이프라인 정리
