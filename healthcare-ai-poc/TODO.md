# 앞으로 할 일 (TODO)

에이전트 아키텍처 천장을 올리기 위한 남은 작업. #1(반복 도구 루프)·#2(체크포인터)는 완료.

---

## ⚠️ 상담 세션 격리 — 현재 퀵픽스의 한계와 정식 수정안

### 증상 (해결됨, 퀵픽스 적용)
운동 완료 체크 후 자동으로 열리는 구조화 상담이, 그날 먼저 일반 채팅(예: "내일 일정 있었나?")을
한 적이 있으면 **계속 일반 모드에 갇혀** "좋아요 우리 기분좋게 시작해 봐요" 같은 엉뚱한 응답을 냈다.

### 원인
- #2에서 상담 thread를 **하루 단위**(`counsel:{uid}:{date}`)로 잡고 `_make_input`이 기존 스레드면
  **새 메시지만 append** → 앱이 보낸 `history=[]`(세션 리셋 신호)를 무시.
- 그날 먼저 한 일반 채팅과 운동완료 후 "시작"이 한 스레드에 누적 → `counsel_agent`의
  구조화 모드 감지 `user_msgs[0] == "시작"`가 깨짐(첫 메시지가 일반 질문으로 고정).
- AX_RN `CounselingModal`은 세션마다 history를 전부 보내고 닫을 때 비운다(세션 격리는 앱 책임).
  백엔드가 그걸 무시하고 누적한 게 충돌의 핵심.

### 지금 적용한 퀵픽스 (백엔드 only)
- `routes_chat._thread_id`: 상담은 **요청당 1회성 thread**(`counsel:{uid}:{uuid4}`).
  → 항상 fresh 상태 → `_make_input`이 클라이언트 history로 full-seed → `user_msgs[0]=="시작"` 복구.
- `counsel_agent`: phase를 `state.get("counsel_turn")+1` → **`len(user_msgs)`** 로 환원(클라 history 기준).

### 이 퀵픽스의 한계 (남은 빚)
1. **상담에서 #2 영속성 포기**: 요청당 thread라 서버측 대화 상태가 영속되지 않는다.
   phase가 다시 `len(user_msgs)` 의존 → 앱이 history를 잘못 보내면(중복·누락) 단계가 흔들릴 수 있다.
   (현재는 앱이 세션 history를 정확히 관리하므로 실사용 무방.)
2. **버려지는 체크포인트 누적**: 상담 매 턴마다 uuid thread가 `checkpoints.db`에 1개씩 쌓이고
   재사용되지 않는다 → 느린 용량 증가(누수). POC라 무방하나 운영 시 정리 필요.
3. **`counsel_turn` 필드가 사장(死藏)됨**: `state.py`·각 seed dict에 남아 있으나 더는 쓰이지 않음.
4. 코칭/온보딩은 여전히 영속 day-thread(#2) → 상담만 모델이 달라 일관성↓.

### 정식 수정안 (세션 ID 방식 — 앱+백엔드)
- **AX_RN**: `CounselingModal`이 열릴 때 `session_id`(uuid)를 1회 생성해 닫을 때까지 유지,
  `/api/chat` 요청 바디에 `session_id`로 함께 전송.
- **백엔드**: `thread_id = counsel:{uid}:{session_id}` 로 사용.
  → 세션별 격리(버그 해결) + 세션 내 영속성(#2 복원: refresh·재전송에도 phase 안전).
  → `_make_input`은 같은 session_id면 append, 신규면 seed. `counsel_turn` 다시 활용.
- **정리**: 만료된 상담 thread 주기적 삭제(또는 `SqliteSaver` TTL/정리 잡).

### 영향 파일
- 퀵픽스: `app/api/routes_chat.py`, `app/agents/counsel_agent.py`
- 정식안 추가: `AX_RN/src/components/CounselingModal.tsx`, `AX_RN/src/api/chatApi.ts`,
  `app/graph/state.py`(counsel_turn 재사용)

---

## #3 그래프 내 에이전트 협업 — 상담↔코치 핸드오프를 cron/DB가 아닌 그래프 엣지로

### 목표
3개 에이전트(persona·coach·counsel)가 **LangGraph 런타임 안에서** 협력하도록 만든다.
지금은 "단일 노드 라우터 + DB/cron 경유 루프" 구조라, 에이전트 간 연결이 그래프 밖에서 일어난다.

### 현재 상태 (코드 기준)
- `app/graph/graph.py`: `START → route_by_session → {persona | coach | counsel}` 단일 라우터.
- `app/graph/edges.py:route_after_counsel`: 상담이 `next_node="coach_agent"`를 세팅하면 코치로 1회 이어짐.
  → **부분적으로는 이미 그래프 엣지로 핸드오프가 구현되어 있다.** (상담 중 부상/사용자 요청 시 코치 재생성)
- 한계:
  1. 핸드오프가 **단방향 1-hop**(counsel→coach)에서 끝남. 코치가 다시 상담에게 확인하거나, 여러 번 오가는 협업 불가.
  2. **일일 사이클**(아침 코칭 / 밤 상담)은 `app/scheduler/triggers.py`의 cron이 각각 독립 invoke로 돌린다 — 그래프가 사이클을 모름.
  3. 에이전트 간 전달이 `counsel_feedback`/`feedback_json`(DB) 문자열로 직렬화돼 느슨하게 연결됨.

### 해야 할 일
- [ ] **양방향/다단계 핸드오프**: coach가 플랜 생성 후 제약(예: 부상으로 대안이 마땅찮음)을 만나면
      상담에게 되물을 수 있도록 `coach → counsel` 조건부 엣지 추가. 무한 루프 방지를 위해
      `handoff_count` 같은 상태 필드 + 상한 도입.
- [ ] **Command 기반 라우팅 검토**: LangGraph `Command(goto=..., update=...)`로 노드가 직접
      다음 목적지를 지정하게 해, `next_node` 플래그 + 별도 조건부 엣지 조합을 단순화.
- [ ] **구조화된 핸드오프 페이로드**: 에이전트 간 전달을 문자열(`counsel_feedback`)이 아닌
      타입드 객체(예: `HandoffRequest{reason, intensity, injury, constraints}`)로 상태에 싣기.
      → `app/agents/tools.py`의 `Effects`를 그대로 핸드오프 페이로드로 승격하는 방안.
- [ ] **일일 사이클을 그래프로 표현(선택)**: cron은 "트리거"만 담당하고, 코칭→(하루 경과)→상담→
      다음날 코칭의 흐름을 LangGraph `interrupt`/체크포인터 재개로 모델링할지 검토.
      (과설계 위험 있음 — 비용 대비 효과 먼저 판단)
- [ ] **관찰 가능성**: 핸드오프 발생 시 어떤 에이전트가 왜 호출됐는지 로그/이벤트로 남기기
      (이미 `coach_agent.log`/`counsel_agent.log` 있음 — 핸드오프 경로 추가).

### 검증 시나리오
1. 상담 중 "무릎 다쳤어" → 코치 재생성 → 코치가 무릎 제외 대안 부족 판단 → 상담에게 확인 요청 → 사용자 응답 → 코치 최종 플랜. (다단계 왕복)
2. 핸드오프 상한 초과 시 안전하게 종료되는지.
3. 단순 상담(핸드오프 없음)은 기존과 동일하게 종료되는지(회귀 없음).

### 영향 파일
- `app/graph/graph.py`, `app/graph/edges.py`, `app/graph/state.py`
- `app/agents/coach_agent.py`, `app/agents/counsel_agent.py`
- `app/agents/tools.py` (Effects→핸드오프 페이로드)

### 차원 목표
- 오케스트레이션 ★★★½ → ★★★★½
- 자율 판단 ★★★½ → ★★★★

---

## 관련 후속 작업 (#2에서 미룬 것)

- [ ] **온보딩 페르소나 서브그래프 phase 로직**: `app/agents/persona/`는 아직 자체 phase 로직 사용.
      #2의 체크포인터 패턴(영속 카운터)을 동일하게 적용.
- [ ] **일일 상담 cron ↔ 앱 세션 결합 확인**: 현재 같은 `counsel:{uid}:{date}` 스레드를 공유한다.
      앱의 상담 오픈 흐름이 cron이 미리 생성한 상태를 이어받는지(또는 "시작"을 재전송하는지)
      앱에서 확인. 어색하면 cron 전용 thread 네임스페이스로 분리.

## 신뢰성 티어 (아키텍처와 별개로 운영 전 보완)

- [ ] **API 인증/인가**: 현재 `user_id`를 요청 바디로 그대로 신뢰 → 임의 사용자 데이터 접근 가능.
      헬스케어 민감정보(PGHD·GPS·부상 이력)라 운영 전 필수.
- [ ] **페르소나 SQL 백업**: 현재 ChromaDB 단일 저장 → `chroma_data` 손실 시 페르소나 전소.
- [ ] **임베딩 워밍업**: 서버 기동 시 `get_embed_model()` 1회 프리로드해 첫 RAG 호출 지연 제거
      (#1에서 싱글톤화 완료, 워밍업만 추가).
- [ ] **`Settings.embed_model` 전역 매 호출 변경**: `app/rag/doc_query.py`에서 1회만 설정하도록 정리.
- [ ] **stale 테스트 정비**: `tests/` 10건 전부 옛 시그니처/마커 기반으로 실패 중.
      현행 시그니처(`_get_recent_pghd` 튜플 반환 등)와 function-calling 구조에 맞게 갱신.
- [ ] **`datetime.utcnow()` deprecated**: `app/db/sql_store.py` 등 → `datetime.now(UTC)`.
