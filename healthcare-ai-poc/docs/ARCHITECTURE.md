# AI 신체활동 증진 서비스 — 아키텍처 & 기능 문서

> 사용자를 지속적으로 관찰하며 알아가고, 그 이해를 바탕으로 맞춤 운동 코칭·상담을 제공하는 AI 에이전트 시스템 (PoC).

---

## 1. 설계 철학

두 가지 핵심 원칙이 시스템 전반을 관통한다.

1. **판단은 LLM이 한다** — 플랜·강도·무엇을 기록할지·응답 등 실질적 *판단*은 LLM에 위임한다. 규칙 기반 힌트·RAG는 LLM이 자유롭게 무시·조정하는 "참고값"이다 (`coach.txt`: "최종 판단은 당신이 합니다").
2. **사용자를 지속적으로 관찰하며 알아간다** — 페르소나를 *살아있는 문서*로 두고 매 상담·대화·PGHD에서 계속 수집·갱신한다.

**결정론 vs LLM 경계**: 결정론적 코드는 *배관/안전/모호함 없는 기계적 변환*에만 쓴다 — 예: 부상→운동 제외, 날짜 변환, 나이→심박대, 중복 판정 게이트, 일정 만료. *애매하면 LLM, 자명하면 코드*.

---

## 2. 시스템 구성

| 구성요소 | 역할 |
|---|---|
| **FastAPI 백엔드** (`app/`) | API + LangGraph 에이전트 오케스트레이션 |
| **React Native 앱** (`AX_RN/`) | 온보딩·코칭·상담 UI, PGHD/GPS 동기화 |
| **Ollama** | LLM 추론. 메인 모델(`ollama_model`, gemma 26b) = 응답·판단·합성, 경량 모델(`ollama_question_model`, e4b) = 추출·분류·중복 판정 |
| **ChromaDB** | 페르소나 벡터 저장 + RAG 가이드라인 인덱스 |
| **SQLite** (`healthcare.db`) | 사용자·PGHD·코칭/상담 이력·장기목표 |
| **SQLite 체크포인터** (`checkpoints.db`) | LangGraph 대화 상태 thread_id별 영속화 |
| **APScheduler** | 일일 코칭/상담, 주간 페르소나 강화, 자율 개입 체크 |

모든 시각·날짜는 **KST(Asia/Seoul)** 기준 (`app/utils/timeutil.py`, `main.py`에서 프로세스 TZ 고정).

### 구조도 (전체)

```
┌──────────────────────────────────────────────────────────────────────┐
│  React Native 앱   온보딩 · 코칭 · 상담 UI / PGHD·GPS 동기화           │
└───────────────────────────────┬──────────────────────────────────────┘
                                 │  REST + SSE 스트리밍
┌───────────────────────────────▼──────────────────────────────────────┐
│  FastAPI   routes: users · chat · coach · pghd · goals · settings      │
└───────────────────────────────┬──────────────────────────────────────┘
                                 │  graph.invoke(state, thread_id)
┌───────────────────────────────▼──────────────────────────────────────┐
│  LangGraph StateGraph        ── route_by_session ──                    │
│    ├─ persona_agent   온보딩: extract→followup→synthesize (서브그래프) │
│    ├─ coach_agent     코칭 플랜 + 안전(부상·건강·연령) + 자가평가      │
│    └─ counsel_agent   상담 + 사실포착 + 자율탐색  ⇄ (재조정) coach     │
└───┬───────────────┬───────────────┬────────────────┬──────────────────┘
    │               │               │                │
┌───▼────┐   ┌──────▼──────┐  ┌─────▼──────┐  ┌──────▼────────┐
│ Ollama │   │  ChromaDB   │  │healthcare. │  │ checkpoints.db│
│26b 판단 │   │persona_vec  │  │db: PGHD·   │  │ thread별 상태 │
│4b 추출 │   │ + RAG 인덱스│  │목표·이력   │  │(messages 등)  │
└────────┘   └─────────────┘  └────────────┘  └───────────────┘

  APScheduler ─ 일일 코칭(05시) · 일일 상담(23시) · 주간 강화(일 04시) · 자율 개입(18시)
```

```mermaid
flowchart TB
  RN["React Native 앱<br/>온보딩·코칭·상담 / PGHD·GPS"] -->|REST + SSE| API[FastAPI]
  API -->|graph.invoke| G{{LangGraph StateGraph}}
  SCH[APScheduler<br/>일일·주간·자율개입] -->|graph.invoke| G
  G --> PA[persona_agent]
  G --> CA[coach_agent]
  G --> NA[counsel_agent]
  NA -. 코칭 재조정 .-> CA
  PA & CA & NA --> OL[(Ollama<br/>26b·4b)]
  PA & CA & NA --> CH[(ChromaDB<br/>persona + RAG)]
  PA & CA & NA --> DB[(healthcare.db)]
  G --> CK[(checkpoints.db<br/>thread 상태)]
```

### 학습·자율성 루프

```
       ┌──────────────── 관찰 ────────────────┐
       │  PGHD · 코칭 이행률 · 목표 추세 · 상담 패턴
       ▼
  [주간 강화 루프]  reinforce_persona
   ├─ 선택적 병합(바뀐 축만, 확신도)  ── verbatim 보존으로 드리프트 차단
   ├─ 결정론 이벤트 재구성(부상·일정·건강)
   ├─ 변경 이력 누적
   ├─ 자율 전략 실험(접근법 전환)
   └─ 탐색 목표 생성 ──┐
                       ▼
  [상담]  발화 ─ 추출(e4b) ─ 중복게이트(4b) ─┐         자율탐색: [탐색 목표] 추구
                                              ▼              (질문 절제·세션당 1해소)
                              ┌──────► 페르소나 ◄── 목표연동 캡처(루프 닫기) ◄─ 사용자 답
                              │         │
                              └─ 코치·상담이 매번 읽어 맞춤 응답/플랜
```

---

## 3. 메인 그래프 오케스트레이션 (`app/graph/`)

`AgentState`(`state.py`)를 공유하는 LangGraph `StateGraph`. `session_type`으로 진입 에이전트를 라우팅한다.

```mermaid
flowchart LR
  START([START]) -->|onboarding| P[persona_agent]
  START -->|daily_coaching| C[coach_agent]
  START -->|counseling| CN[counsel_agent]
  P --> E([END])
  C --> E
  CN -->|route_after_counsel: 코칭 재조정 필요| C
  CN -->|아니면| E
```

```
START ──route_by_session──▶ persona_agent (onboarding)    ──▶ END
                          ├▶ coach_agent   (daily_coaching) ──▶ END
                          └▶ counsel_agent (counseling)
                                    │
                          route_after_counsel
                                    ├─ next_node==coach_agent ─▶ coach_agent ─▶ END   (상담→코치 협업)
                                    └─ 아니면 ───────────────────────────────▶ END
```

- **상담→코치 협업 루프**: 상담 중 코칭 재조정이 필요하면(`adjust_today_coaching` 등) `counsel_agent`가 `next_node="coach_agent"`를 설정 → 같은 그래프 안에서 코치가 플랜을 재생성한다.
- 대화 상태는 `thread_id`로 영속화: `coach:{uid}:{date}`, `counsel:{uid}:{session_id}`.

---

## 4. 에이전트

### 4.1 페르소나 에이전트 — 온보딩 (`app/agents/persona/`)

첫 인터뷰로 디지털 페르소나를 생성한다. 서브그래프(`graph.py`) 노드:

1. **base_interview** (LLM 없음) — 고정 7문항을 메시지 수 기반으로 즉시 반환. 직접 묻지 않고 경험·상황·비유로 유도(`state.py:BASE_QUESTIONS`). 마지막 7번째는 **건강 상태**를 안전을 위해 직접 확인.
2. **extract** (`persona_extract.txt`, e4b) — 대화에서 9개 필드 추출 (동기·꾸준함·사회성·스트레스 대처·장벽·목표스타일·직업 + **health_condition·digital_engagement**). 명시 안 해도 추론.
3. **followup** (`persona_followup.txt`) — 부족한 정보를 간접 질문으로 동적 수집(최대 6회), 충분하면 "충분합니다".
4. **synthesize** (`persona_synthesize.txt`, 26b) — 수집 정보 + PGHD + 나이/성별로 **11축 페르소나** 작성. 각 축 끝에 **확신도 태그** 부착.
5. **save** — ChromaDB에 임베딩 저장.

### 4.2 코치 에이전트 (`app/agents/coach_agent.py`)

매일(스케줄러) 또는 상담 협업으로 맞춤 운동 플랜(JSON)을 생성. 입력:

- **페르소나** (11축 + 확신도)
- **최근 7일 PGHD** + 활동 강도 힌트(`activity_classifier`)
- **이전 코칭 플랜 / 상담 피드백 / 활성 장기목표**
- **사용자 기본 정보 + 연령 기반 안전 심박 참고** — `_get_user_safety()`: 나이로 추정 최대심박(220−나이)·중강도 목표심박대 산출 (결정론적 안전 참고값)
- **코칭 효과 자가평가** — `_coaching_effectiveness()` (§7 메타인지 C)
- **RAG 근거** — `gather_react_context()` 반복 도구 루프(ReAct)로 가이드라인·GPS를 필요 시 검색

`coach.txt`가 안전 규칙(부상 부위 제외, 건강 상태별 강도, 연령 심박대, 자가평가 기반 전략 전환)을 명시하되 최종 판단은 LLM.

### 4.3 상담 에이전트 (`app/agents/counsel_agent.py`)

두 모드:

- **구조화 마무리 상담** (`session_type=="counseling"`, 첫 메시지 "시작"): 강도→하루→마무리 단계. 고정 선택지(부상/강도)는 결정론적으로 해석.
- **일반 상담** (`_general_counsel`): 운동 Q&A 파트너. 4단계:
  1. ReAct 정보 수집(pghd/gps/rag)
  2. **추출 패스** (`extract_tool_calls`, e4b) — 발화에서 부수효과 도구 호출 수집
  3. **부수효과 실행** — 페르소나 갱신 / 코칭 재조정 라우팅
  4. **응답 패스** — 따뜻한 답변 스트리밍

메타인지·자율성: `_pick_knowledge_gap()`이 확신 낮은 축을 골라 `[이번 상담 자율 목표]`로 능동 확인(§8).

### 4.4 페르소나 강화 루프 (`app/agents/persona_reinforcer.py`)

**주간 스케줄러**가 전 유저에 대해 실행 (`reinforce_persona`). 누적 행동·상담 패턴으로 페르소나를 점진 갱신.

- **근거**: 최근 PGHD 요약·코칭 이행률·장기목표 추세·상담 패턴
- **선택적 병합(드리프트 차단)**: LLM은 "바뀐 축만" 출력 → 코드가 원본 축 위에 변경 축만 덮어쓰고 나머지는 verbatim 보존
- **이벤트 로그는 결정론 재구성**: 미해결 부상(`기록−완치`)·오늘 이후 일정만 보존
- **변경 이력**: `[변경 이력]` 섹션에 `- 날짜 축: before→after` 누적, 컴팩트 시 최근 N건만 유지
- **자율 전략 실험**: 이행률 지속 낮으면 코칭 접근법을 안 써본 전략으로 자율 전환(§8)

---

## 5. 페르소나 모델

ChromaDB `persona_vectors` 컬렉션에 사용자별 텍스트 1건으로 저장. 구성:

**① 11축 (성격·맥락)** — 각 축 끝에 `〔확신: 확인|관찰|추론|없음〕`
```
동기 유형 / 행동 패턴 / 사회적 성향 / 스트레스 대처 / 자기 인식 장벽 /
목표 스타일 / 직업 및 생활패턴 / 건강 상태 / 디지털 활용 / 코칭 접근법 권장 / 특이사항
```

**② 이벤트 로그 (결정론 관리)**
- `[부상 기록 …]` / `[부상 완치 …]` — 미해결 부상은 코치가 운동 제외
- `[건강 상태 …]` / `[건강 호전 …]` — 만성질환·의학적 소견(안전)
- `[일정 특이사항 YYYY-MM-DD] …` — 오늘 이후만 유효
- `[일반상담 업데이트 날짜] …` — 상담에서 포착한 자유텍스트 사실(본문에 삽입)

**③ `[탐색 목표]`** — 에이전트가 "사용자를 더 알기 위해" 세운 자율 학습 목표(강화가 생성·교체, 상담이 추구·해소)

**④ `[변경 이력]`** — 강화 시 축 변경 내역(before→after), 컴팩트로 오래된 것부터 트림

- 본문/섹션 합성은 `split_body`·`extract_section`·`rebuild_persona`로 일관 처리(섹션은 항상 본문 뒤, 강화·압축 시 보존).
- `save_persona`가 모든 쓰기에서 확신도 태그를 표준형 `〔확신: X〕`로 정규화(LLM 형식 드리프트 무력화).
- 크기 초과 시 `compress_persona_if_needed`(2000자)가 본문 LLM 압축 + [변경 이력] 트림 + [탐색 목표] 보존.

---

## 6. 사실 포착 파이프라인

상담 중 새 사실을 페르소나에 반영하는 흐름:

```
발화 ─▶ [추출 e4b]  암시적 사실까지 추론 (예: "안양천에서 뛰었어"→"안양천 인근 생활")
                    ※ 정규화: '오늘 ~함'·'~할 예정' 등 일회성/당일 사건은 사실로 안 박음
                              (향후 일정은 record_future_schedule, 단순 당일은 무시)
     ─▶ [중복 게이트 4b]  (기존 페르소나, 새 사실)→중복/신규. 확실한 중복만 버림(애매하면 보존).
                          부상·건강·일정 등 구조화 이벤트는 검사 없이 통과(안전)
     ─▶ [저장]  신규 사실만 [일반상담 업데이트 날짜] 블록으로 본문에 삽입
```

추가로 **목표 연동 캡처(루프 닫기)**: 활성 `[탐색 목표]`가 있으면 턴 후 `_capture_goal_learning`(26b)이
"이 목표에 대해 무엇을 알게 됐나"를 판정 → 지속·조건부 사실만 기록(조건 명시) + 알아내면 즉시 해소.
일반 e4b 추출이 동기·의도성 정보를 놓치는 것을 보완한다.

도구 정의·디스패처는 `app/agents/tools.py`. `filter_new_facts()`가 중복 게이트.

### 도구 목록 (function-calling)
| 도구 | 효과 |
|---|---|
| `record_personal_fact` | 자유텍스트 사실 → 페르소나 (암시적 추론 포함) |
| `record_injury` / `update_injury_status` / `mark_injury_healed` | 부상 기록/상태/완치 |
| `record_health_condition` / `resolve_health_condition` | 만성질환·의학적 소견 기록/해소 |
| `record_future_schedule` | 향후 일정 (상대표현→날짜 변환) |
| `adjust_today_coaching` | 오늘 코칭 재조정 요청 → 코치 협업 |
| `set_intensity_adjustment` / `add_coach_note` | 마무리 상담 피드백 |
| `set_long_term_goal` / `record_goal_progress` | 장기목표 설정/진행도 |

---

## 7. 메타인지 (에이전트의 자기 인식)

- **A. 확신도** — 페르소나 각 축에 `〔확신: …〕` 태그. 확인(직접 진술)/관찰(행동데이터)/추론(간접추정)/없음(미파악). 인라인 텍스트라 파서 호환. 강화 시 근거 따라 상향.
- **C. 코칭 효과 자가평가** — `_coaching_effectiveness()`: **이행도 = PGHD 활동 60% + 앱 완료표시 40%** 가중 점수. `pending`은 완료 표시를 안 했을 뿐 실제 운동했을 수 있으므로 객관 활동(PGHD)에 더 무게. 최근 `coaching_eval_window_days`(기본 14일) 기준, 플랜이 `coaching_eval_min_days`(4일) 미만이면 "판단 보류"(신규 유저 오판 방지). 결과를 코치 컨텍스트에 주입하여 "하락/낮음"이면 전략 전환을 유도.

---

## 8. 메타 자율성 (자기 인식 기반 자율 행동)

- **1. 자율 정보 탐색** — 강화가 세운 `[탐색 목표]`(없으면 `_pick_knowledge_gap`의 저확신·무태그 축)를 `_pick_autonomous_goal()`이 골라 `[이번 상담 자율 목표]`로 주입. 상담이 관련 실마리를 적극 따라가 확인하고, 알아내면 즉시 해소.
  - **질문 절제**(피드백 반영): 직전 턴이 질문(`?`)으로 끝났으면 이번 턴 자율목표 주입 억제(연속 질문 차단·결정론), **세션당 자율탐색 해소 최대 1개**(`state.exploration_resolved`, 체크포인터 영속). 매 턴 질문 금지·관련 실마리는 적극 추종의 균형.
- **2. 자율 전략 실험** — 강화 루프에서 이행률 지속 낮으면 코칭 접근법을 안 써본 전략으로 자율 전환. 변경 이력에 실험으로 남아 다음 주기에 효과 평가(A/B 루프).
- **3. 자율 개입 시점** — `_should_intervene()`이 이행 끊김(완료·활동 신호 모두 없음, `intervene_window_days` 기본 7일)·목표 정체(10일+)를 감지 → 스케줄러 `_run_autonomy_check`(기본 18시)가 선제 코칭 재생성. **실제 푸시 알림 전달은 미구현(앱 알림 인프라 — 향후 작업).**

---

## 9. 데이터 모델 (`app/db/sql_store.py`)

| 테이블 | 핵심 컬럼 |
|---|---|
| `users` | user_id, name, age, gender |
| `daily_stats` | date, step_count, active_minutes, sedentary_minutes, heart_rate_avg, sleep_hours (PGHD) |
| `coaching_history` | date, plan_json, completion_status(pending/done) |
| `counseling_history` | message, response, rating, feedback_json |
| `location_history` | lat, lng, address, activity_type (GPS) |
| `long_term_goals` | goal_type, description, target_value, current_value, unit, target_date, status |
| `goal_progress` | goal_id, value, note, recorded_at |

진행도 % = `(현재−기준)/(목표−기준)` 방향성 클램프. 페르소나는 SQLite가 아닌 **ChromaDB**에 저장.

---

## 10. 스케줄러 잡 (`app/scheduler/triggers.py`)

| 잡 | 주기(기본) | 동작 |
|---|---|---|
| `daily_coaching` | 매일 05시 | 전 유저 일일 코칭 플랜 생성 |
| `daily_counseling` | 매일 23시 | 전 유저 마무리 상담 오픈 |
| `persona_reinforcement` | 일요일 04시 | 전 유저 페르소나 강화 |
| `autonomy_check` | 매일 18시 | 자율 개입 판단 → 필요 시 선제 코칭 |

시각은 `config.py`에서 설정.

---

## 11. API 엔드포인트 (`app/api/`)

| 메서드 | 경로 | 설명 |
|---|---|---|
| POST | `/api/users/` | 사용자 생성 (앱이 생년월일→나이 환산해 전송) |
| GET | `/api/users/{id}` | 사용자 조회 |
| POST | `/api/chat/` | 에이전트 대화 (SSE 스트리밍) |
| GET | `/api/coach/today/{id}` | 오늘 코칭 플랜 |
| POST | `/api/coach/trigger/{id}` | 코칭 수동 생성 |
| POST | `/api/coach/complete/{id}` | 코칭 완료 표시(→completion_status=done) |
| POST | `/api/pghd/sync/{id}` | PGHD upsert |
| POST | `/api/pghd/gps/{id}` | GPS 위치 기록 |
| GET/POST/PATCH | `/api/goals/...` | 장기목표 CRUD·진행도 |
| GET/PATCH | `/api/settings/...` | 설정·프리패치 큐 |

---

## 12. 완성도 평가 (PoC 기준 ≈ 80%)

| 영역 | 완성도 | 근거 |
|---|---|---|
| 페르소나 학습 시스템 | ★★★★☆ | 11축+확신도+강화(선택적 병합)+탐색목표+루프닫기 |
| 코칭 안전·맞춤 | ★★★★☆ | 부상/건강/연령 심박 안전 + 자가평가 전략전환 |
| 상담 상호작용 | ★★★★☆ | 사실포착·자율탐색·질문절제 라이브 검증 |
| 메타인지/자율성 | ★★★★☆ | 앎→행동 루프(단, 개입 전달 미완) |
| 운영 견고성 | ★★☆☆☆ | 자동화 테스트·에러처리·지연/비용·관측성 약함 |
| 평가·지표 | ★★☆☆☆ | 효과 측정이 이행률 추세뿐, 정량 KPI·A/B 부재 |
| 프로덕션 준비 | ★★☆☆☆ | 푸시 인프라·보안/프라이버시·멀티유저 스케일 미검증 |

*기능·학습 설계*는 성숙(페르소나/메타인지/자율성). *운영·측정·배포*가 다음 과제.

## 13. 한계 · 향후 작업 (영향순)

1. **신뢰성·테스트** — 자동화 테스트 부재(전부 수동 검증). 핵심 경로(추출·중복게이트·강화 병합·확신도·자가평가) 회귀 테스트 필요.
2. **지연·비용** — 상담 한 턴에 LLM 3~4회(추출 e4b + 캡처 26b + 응답 26b). 조건부 실행·호출 병합.
3. **푸시 알림 인프라 미구현** — 자율 개입은 "판단 + 선제 재생성"까지. 전달은 향후(합의됨).
4. **관측성** — 지표 대시보드·이행률/해소율 추적 부재.
5. **e4b 의존** — 추출 변동성(게이트로 완충 중). 핵심 분류 신뢰도 모니터링.
6. **자율 전략 실험은 프롬프트 의존** — 결정론 보장 아님(변경 이력으로 추적).
7. **검증은 합성 시나리오 중심** — 실데이터 견고성은 운영 관찰 필요.
8. 연속질문 하드가드(보류) · 데이터 파일(`chroma_data`/`healthcare.db`) git 추적 정리.
