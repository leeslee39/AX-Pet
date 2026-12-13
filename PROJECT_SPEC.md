# AI 기반 신체활동 증진 서비스 — POC 개발 명세

> **목적**: Claude Code로 1차 POC를 개발하기 위한 프로젝트 명세서
> **POC 1차 목표일**: 2026년 5월 25일 (전체 플로우 시뮬레이션 수준)
> **개발 원칙**: SOLID(모듈식) 방식 — 각 레이어를 독립적으로 수정 가능하게

---

## 1. 한 줄 요약

PGHD(워치/스마트폰 활동 데이터)와 사용자의 챗봇 응답을 기반으로 **디지털 페르소나**를 생성하고, 3개의 LLM Agent가 양방향 루프로 협력하여 사용자에게 **개인화된 일일 운동 코칭과 상담**을 제공하는 시스템.

---

## 2. 1차 POC 범위

### 포함되는 것 (MUST)
- [ ] 3개 Agent의 기본 동작 (대상자 분석 / 코치 / 상담)
- [ ] Vector DB + SQL DB 분리 구조
- [ ] PGHD **더미 데이터** 입력 (실제 연동은 2차)
- [ ] 챗봇 기반 사용자 입력 처리 (자연어 + 객관식)
- [ ] 양방향 피드백 루프 (상담 → 페르소나 갱신 → 코치 조정)
- [ ] 웹 인터페이스 (앱은 2차)
- [ ] 트리거 기반 일일 코칭 (예: 매일 오전 9시)

### 제외되는 것 (1차 POC에서 안 함)
- ❌ 정형화 Agent (보건소 데이터 부재로 보류)
- ❌ React Native 앱 (2차로 이연)
- ❌ PGHD 실연동 (앱 + SDK 방식이라 2차로 이연)
- ❌ 보건소 데이터 처리
- ❌ 대시보드 (관리자용)
- ❌ 정교한 RAG 문서 큐레이션 (러프하게만 준비)

---

## 3. 시스템 아키텍처

```
┌─────────────────────────────────────────────────┐
│  UI 인터페이스 계층 (Web · React 또는 Streamlit)  │
└─────────────────────────────────────────────────┘
                       ↓
┌─────────────────────────────────────────────────┐
│  FastAPI 백엔드 계층                              │
│   - LangGraph 그래프 오케스트레이션               │
│   - 트리거 스케줄러 (APScheduler)                 │
└─────────────────────────────────────────────────┘
                       ↓
┌─────────────────────────────────────────────────┐
│  Agent 계층 (LangGraph + LlamaIndex + Ollama)   │
│   ┌─────────────┬──────────┬───────────┐       │
│   │ 대상자 분석  │  코치    │   상담    │       │
│   │   Agent     │  Agent   │   Agent   │       │
│   │ (LangGraph  │(LangGraph│(LangGraph │       │
│   │  Node)      │  Node)   │  Node)    │       │
│   └─────────────┴──────────┴───────────┘       │
│          ↕ LlamaIndex RAG (페르소나 조회)        │
└─────────────────────────────────────────────────┘
                       ↓
┌─────────────────────────────────────────────────┐
│  데이터 계층                                      │
│   ┌──────────────┐    ┌────────────────┐       │
│   │  Vector DB   │    │    SQL DB      │       │
│   │ (ChromaDB ·  │    │ (운동 목표·     │       │
│   │  LlamaIndex  │    │  통계·이력)     │       │
│   │  인덱스 관리) │    │                │       │
│   └──────────────┘    └────────────────┘       │
└─────────────────────────────────────────────────┘
```

---

## 4. 데이터 모델

### 4-1. 입력 데이터

#### PGHD (1차는 더미)
```python
{
  "user_id": "user_001",
  "timestamp": "2026-05-08T09:00:00",
  "step_count": 3800,
  "active_minutes": 12,
  "sedentary_minutes": 540,
  "heart_rate_avg": 72,
  "sleep_hours": 6.5
}
```

#### 사용자 챗봇 입력
```python
{
  "user_id": "user_001",
  "session_type": "onboarding | daily_check | free_chat",
  "message_type": "natural_language | multiple_choice | star_rating",
  "content": "회의가 늦게 끝나서 오늘은 못 했어요",
  "timestamp": "2026-05-08T23:00:00"
}
```

### 4-2. 저장 구조

#### Vector DB — 페르소나 (임베딩 저장)
- 사용자의 디지털 페르소나를 임베딩 벡터로 저장
- 양방향 루프에서 코치/상담 Agent가 직접 조회·갱신
- 후보: ChromaDB, FAISS, Qdrant 중 1차는 ChromaDB 권장 (간단함)

저장 항목 예시:
- 페르소나 벡터 (전체 요약)
- 성향 벡터 (책임감 강함, 재시작 허들 높음 등)
- 선호 운동 벡터
- 생활 패턴 벡터
- 과거 활동 벡터
- 상담 이력 벡터

#### SQL DB — 정형 데이터
- 후보: PostgreSQL 또는 SQLite (1차는 SQLite로 충분)

테이블 구조 (러프):
```sql
users (user_id, name, age, gender, created_at, ...)
exercise_goals (id, user_id, goal_type, target_value, set_date, ...)
daily_stats (id, user_id, date, step_count, active_minutes, ...)
coaching_history (id, user_id, date, plan_json, completion_status, ...)
counseling_history (id, user_id, timestamp, message, response, rating, ...)
```

---

## 5. 3개 Agent 명세

### 5-1. 대상자 분석 Agent (페르소나 탐색)

**역할**: 회원가입 시 **최초 1회만** 실행되어 디지털 페르소나를 생성

**입력**: 사용자의 챗봇 응답 (5~10분 분량)

**처리 흐름**:
1. 정해진 템플릿 질문으로 시작 (운동 경험, 일정, 자유 시간 등)
2. 수집된 응답을 기반으로 동적으로 추가 질문 생성
3. 누락된 핵심 정보가 있으면 보충 질문
4. 최종 페르소나 텍스트 → 임베딩 → Vector DB 저장

**출력**:
- Vector DB에 페르소나 임베딩 저장
- SQL DB에 기본 정보(나이, 성별 등) 저장
- 코치 Agent용 초기 전략 메타데이터 (예: "고정 시간 X · 유연 알림형")

**구현 노트**:
- 시스템 프롬프트로 질문 템플릿 + 동적 질문 가이드라인 제공
- 응답 누적 후 한 번에 페르소나 요약 생성
- 토큰 비용 절감을 위해 누적 컨텍스트 관리 필요

---

### 5-2. 코치 Agent (신설 · 1차 POC 핵심)

**역할**: 사용자의 운동 강도, 운동 종류, 주기를 결정하고 일일 코칭 플랜을 생성

**트리거**:
- 정해진 시간 (예: 매일 오전 9시) — APScheduler로 구현
- 사용자가 직접 호출 ("오늘 운동 추천해줘")

**입력**:
- Vector DB에서 사용자 페르소나 조회
- SQL DB에서 최근 7일 PGHD 통계 조회
- 전날 상담 Agent의 피드백 결과
- (옵션) RAG 문서 — 신체활동 가이드라인 등

**처리 흐름**:
1. Vector DB 기반 사용자 이해
2. RAG 기반 전략 수립
3. 운동 종류 / 횟수 / 강도 설정
4. 목표 / 주의사항 설정
5. 코칭 시나리오 생성 (자연어 텍스트 형태)

**출력**:
- 오늘의 코칭 카드 (자연어 텍스트)
- SQL DB에 coaching_history 저장

**구현 노트**:
- 페르소나 변화에 따라 강도를 유기적으로 조정하는 로직이 핵심
- "수행 운동 분석 → 강도 변경" 로직은 일단 단순 룰 기반 + LLM 판단 혼합

---

### 5-3. 상담 Agent

**역할**: 사용자와의 지속적 소통 창구. 하루 마무리 시점 + 상시 호출

**호출 시점**:
- 하루 마무리 시점 (예: 밤 11시 푸시)
- 사용자가 자유롭게 채팅창 진입

**입력 형태 2가지**:
1. **객관식 응답** — 별점 5단계, 선택지 (생성형 AI가 사용자 상황에 맞게 선택지 생성)
2. **자연어 응답** — 자유 채팅, 운동 강도/일정 조정 요청

**처리 흐름**:
1. 사용자 응답 수집 (객관식 + 자연어)
2. 응답을 페르소나 갱신용 텍스트로 정제
3. Vector DB의 페르소나 갱신 (임베딩 재생성)
4. 코치 Agent에 피드백 전달 (다음 날 코칭에 반영)

**출력**:
- 갱신된 사용자 Vector DB
- counseling_history SQL 저장
- 코치 Agent용 피드백 메시지

**구현 노트**:
- 응답 누적 패턴이 페르소나 진화의 근거 (예: "회의 늦게 끝남" 답변이 화·목 반복 → 자동 휴식 모드)
- "못 해도 괜찮아요" 톤을 시스템 프롬프트에 반드시 포함

---

## 6. 양방향 루프 흐름 (핵심)

```
[사용자 응답]
    ↓
[상담 Agent] — 응답 분석
    ↓
[Vector DB 페르소나 갱신]
    ↓
[코치 Agent] — 다음 날 플랜 재조정
    ↓
[사용자에게 새로운 코칭 전달]
    ↓
[PGHD 자동 수집]
    ↓
[하루 마무리 → 상담 Agent 호출] (루프 반복)
```

---

## 7. 기술 스택

| 영역 | 기술 | 비고 |
|------|------|------|
| Frontend | React 또는 Streamlit | 1차는 Streamlit 권장 (빠름) |
| Backend | FastAPI | Python |
| LLM 런타임 | Ollama | 로컬 LLM 호스팅 |
| LLM 모델 | Llama 3.1 / Qwen 2.5 등 | 한국어 성능 확인 필요 |
| Agent 프레임워크 | LangGraph | 3개 Agent 간 양방향 루프 오케스트레이션 |
| RAG / 인덱싱 | LlamaIndex | 페르소나 Vector DB 조회 · RAG 파이프라인 |
| Vector DB | ChromaDB | 1차 추천 (LlamaIndex와 연동) |
| SQL DB | SQLite | 1차 추천 (PostgreSQL은 2차) |
| 스케줄러 | APScheduler | 트리거 구현 |
| 임베딩 모델 | bge-m3 또는 ko-sroberta | 한국어 임베딩 |

---

## 8. 디렉토리 구조 (제안)

```
healthcare-ai-poc/
├── README.md
├── requirements.txt
├── .env.example
├── docker-compose.yml         # Ollama + ChromaDB 컨테이너
│
├── app/
│   ├── main.py                # FastAPI 진입점
│   ├── config.py
│   │
│   ├── graph/
│   │   ├── __init__.py
│   │   ├── state.py           # LangGraph 공유 State 정의
│   │   ├── graph.py           # LangGraph 그래프 빌더 (노드 연결)
│   │   └── edges.py           # 조건부 엣지 / 라우팅 로직
│   │
│   ├── agents/
│   │   ├── __init__.py
│   │   ├── persona_agent.py   # 대상자 분석 (LangGraph Node)
│   │   ├── coach_agent.py     # 코치 (LangGraph Node)
│   │   └── counsel_agent.py   # 상담 (LangGraph Node)
│   │
│   ├── rag/
│   │   ├── index.py           # LlamaIndex 인덱스 빌드 / 로드
│   │   ├── persona_query.py   # 페르소나 벡터 조회 엔진
│   │   └── doc_query.py       # 가이드라인 RAG 조회 엔진
│   │
│   ├── prompts/
│   │   ├── persona.txt
│   │   ├── coach.txt
│   │   └── counsel.txt
│   │
│   ├── db/
│   │   ├── vector_store.py    # ChromaDB 래퍼 (LlamaIndex VectorStore)
│   │   ├── sql_store.py       # SQLAlchemy 모델
│   │   └── schemas.sql
│   │
│   ├── data/
│   │   ├── pghd_dummy.py      # 더미 PGHD 생성기
│   │   └── rag_documents/     # 가이드라인 문서
│   │
│   ├── scheduler/
│   │   └── triggers.py        # APScheduler 정의
│   │
│   └── api/
│       ├── routes_user.py
│       ├── routes_chat.py
│       └── routes_coach.py
│
├── frontend/                  # Streamlit or React
│   └── app.py
│
└── tests/
    ├── test_persona_agent.py
    ├── test_coach_agent.py
    └── test_loop.py
```

---

## 9. 개발 단계 (5/7 ~ 5/25)

### Week 1 (5/7 ~ 5/13): 환경 + 기반
- [ ] 프로젝트 초기화 (FastAPI + Ollama + ChromaDB 도커 구성)
- [ ] DB 스키마 설계 및 초기화 코드
- [ ] 더미 PGHD 생성기 작성
- [ ] Agent 추상 클래스 + 시스템 프롬프트 초안 (3종)
- [ ] 5/11~12 자체 회의에서 진행 점검

### Week 2 (5/14 ~ 5/20): Agent 구현
- [ ] 대상자 분석 Agent — 챗봇 대화 흐름 구현
- [ ] 코치 Agent — 트리거 + 일일 플랜 생성
- [ ] 상담 Agent — 객관식 + 자연어 입력 처리
- [ ] Vector DB 페르소나 저장/갱신 로직
- [ ] 양방향 루프 통합 테스트

### Week 3 (5/21 ~ 5/25): 통합 + 시뮬레이션
- [ ] Streamlit UI로 전체 플로우 연결
- [ ] 이수연 페르소나 시나리오로 7일치 시뮬레이션 데모
- [ ] 데모 시나리오 녹화 + 발표 자료 준비
- [ ] 5/25 POC 1차 발표

---

## 10. 데모 시나리오 (검증용)

**페르소나**: 이수연 (23/F · 대학생 · 학생회 활동)

**시나리오 흐름** (7일치를 빠르게 시뮬레이션):
1. Day 0 — 온보딩 → 챗봇 인터뷰 → 페르소나 생성
2. Day 1 — 코치 첫 플랜 (5분 스트레칭) → PGHD 더미 → 상담 (★★)
3. Day 2 — 어제 응답 반영해 강도 조정된 새 플랜
4. Day 3 — 갑작스런 학생회 일정 → 상담에서 "양치하면서 까치발" 제안
5. Day 7 — 7일치 응답 누적 → 페르소나 진화 → 다음 주 강도 상향 제안

이 시나리오가 끝까지 자동으로 돌아가면 1차 POC 성공.

---

## 11. 미해결 논점 (추가 결정 필요)

- [ ] LLM 모델 최종 선정 (한국어 성능 + 로컬 가동 비용 트레이드오프)
- [ ] 온보딩 UI 진입 방식 (챗봇이 첫 화면이면 부담스러움 → 대안 설계)
- [ ] RAG 문서 우선순위 (보사연이 5/13 전후 자료 회신 예정)
- [ ] PGHD 더미 데이터의 현실성 수준 (단순 랜덤 vs 패턴 기반)
- [ ] 평가 지표 (공주대 측에 요청 예정)
- [ ] 외부 포트 개방 — 교수님께 고정 IP / 포트포워딩 요청 필수

---

## 12. Claude Code 사용 가이드

이 문서를 기반으로 Claude Code에서 작업할 때:

1. **첫 명령**: "이 명세서 기반으로 디렉토리 구조 잡고 FastAPI + Ollama + ChromaDB 도커 컴포즈 만들어줘"
2. **프레임워크 역할 분담**:
   - **LangGraph**: 3개 Agent 간 양방향 루프 제어 (State 공유, 노드/엣지 정의)
   - **LlamaIndex**: ChromaDB 기반 페르소나 인덱싱 및 RAG 쿼리 엔진
3. **Agent 구현 순서**: `graph/state.py` → 대상자 분석 → 코치 → 상담 → `graph/graph.py` 연결
4. **테스트 주도**: 각 Agent마다 단위 테스트부터 작성
5. **시스템 프롬프트는 별도 파일**: `app/prompts/*.txt`로 분리해 수정 용이
6. **모듈 간 의존성 최소화**: SOLID 원칙대로, 한 모듈 수정이 다른 모듈에 영향 안 가도록

---

## 부록 A. 이전 회의록 참조

- **2026-05-01 회의**: 초기 3-Agent 구조(정형화·페르소나 분석·상담) 합의 — 보건소 데이터 기반
- **2026-05-06 회의**: 보건소 데이터 제외 → 정형화 Agent 보류 + 코치 Agent 신설로 재설계
