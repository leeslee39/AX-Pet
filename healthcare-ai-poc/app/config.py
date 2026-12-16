from pydantic_settings import BaseSettings


class Settings(BaseSettings):
    # LLM 백엔드 선택: "ollama"(기본) | "vllm"(OpenAI 호환)
    # .env의 LLM_BACKEND=vllm 로 전환. 모델 선택은 아래 vllm_* 값으로 .env에서 제어.
    llm_backend: str = "ollama"
    # vLLM 메인 엔드포인트 (큰 모델 — coach/counsel/persona 합성/RAG)
    vllm_base_url: str = "http://localhost:8001/v1"
    vllm_model: str = "gemma4-26b"                       # served-model-name (클라이언트 호출용)
    vllm_model_path: str = "nvidia/Gemma-4-26B-A4B-NVFP4"  # HF repo/경로 (서버 기동용)
    # vLLM 작은(질문/추출/분류) 엔드포인트 — react·tools·extract 등.
    # vllm_question_model 을 비우면 메인 엔드포인트를 그대로 사용(단일 서버).
    vllm_question_base_url: str = "http://localhost:8002/v1"
    vllm_question_model: str = "gemma4-small"
    vllm_question_model_path: str = ""                   # 비우면 작은 서버 미기동(메인 폴백)
    vllm_api_key: str = "dummy"          # vLLM은 키 검증 안 함
    vllm_context_window: int = 16384     # 서버 --max-model-len 과 일치
    vllm_enable_thinking: bool = False
    # LLM_BACKEND=openai — OpenAI API (운영 서버에서만 쓴다. 건강 데이터가 OpenAI 로 나간다)
    openai_api_key: str = ""
    openai_base_url: str = "https://api.openai.com/v1"
    openai_model: str = "gpt-4.1"              # 코칭·상담 답변, 식단 사진 판정
    openai_small_model: str = "gpt-4.1-mini"   # 도구 고르기·질문 생성·분류 (OLLAMA_QUESTION_MODEL 자리)
    openai_context_window: int = 128000
    openai_reasoning_effort: str = "low"       # gpt-5·o 계열(추론 모델)일 때만 쓴다   # 추론 블록(<think>) 사용 여부 (Qwen 등)

    ollama_base_url: str = "http://localhost:11434"
    ollama_model: str = "gemma4:26b"
    ollama_question_model: str = "gemma4:26b"   # 정보 추출 전용 (extract_node)
    ollama_interview_model: str = "gemma4:26b"  # 질문 생성 전용 (followup_node) — 프리패치로 속도 커버
    ollama_timeout: float = 300.0
    ollama_keep_alive: int = -1          # -1: VRAM에 영구 유지
    # 모든 Ollama 호출에 같은 값을 보낸다. 호출마다 다르거나 비어 있으면(모델 기본 256K) Ollama 가
    # 모델을 내렸다 다시 올린다(한 번에 약 4초). 상담 프롬프트(대화+페르소나+검색 결과)가 들어갈 만큼.
    ollama_num_ctx: int = 16384
    live_sync_wait_s: float = 3.0        # 상담 중 앱에 실시간 위치·건강 데이터를 요청하고 기다리는 최대 시간
    fresh_location_min: int = 10         # 이 안에 저장된 위치가 있으면 앱에 묻지 않고 바로 쓴다
    ollama_num_predict_extract: int = 256   # JSON 출력은 짧음
    ollama_num_predict_question: int = 150  # 질문 1개 분량
    ollama_think: bool = False

    # task별 temperature — 낮을수록 빠르고 결정론적, 높을수록 창의적
    temp_extract: float = 0.1           # JSON 추출: 결정론적
    temp_interview: float = 0.7         # 질문 생성: 자연스러운 표현
    temp_synthesize: float = 0.4        # 페르소나 합성: 균형
    temp_coach: float = 0.6             # 코칭 플랜 생성
    temp_counsel: float = 0.7           # 상담: 공감·창의성

    chroma_mode: str = "local"
    chroma_host: str = "localhost"
    chroma_port: int = 8001
    chroma_local_path: str = "./chroma_data"
    sqlite_path: str = "./healthcare.db"
    checkpoint_path: str = "./checkpoints.db"   # LangGraph 대화 상태 영속화
    embed_model: str = "BAAI/bge-m3"
    coach_trigger_hour: int = 5
    counsel_trigger_hour: int = 23
    kma_service_key: str = ""            # 기상청 공공데이터포털 서비스키(Decoding) — 날씨 스킬
    persona_reinforce_dow: str = "sun"   # 주간 페르소나 강화 요일
    persona_reinforce_hour: int = 4      # 강화 실행 시각 (코칭 트리거보다 앞)
    autonomy_check_hour: int = 18        # 자율 개입 판단(이행 끊김·목표 정체) 실행 시각
    coaching_eval_window_days: int = 14  # 코칭 효과 자가평가 기준 기간(최근 N일) — 습관 주기 반영
    coaching_eval_min_days: int = 4      # 효과 판단에 필요한 최소 플랜 일수(미만이면 보류)
    intervene_window_days: int = 7       # 자율 개입(이행 끊김) 판단 기간
    game_claim_radius_m: float = 60.0    # 지도 스팟 수령 가능 반경(m) — GPS 오차 감안
    game_admin_key: str = ""             # 광고 스팟 등록 API 키 (비우면 등록 비활성)
    admin_key: str = ""                  # 설정 변경 등 관리자 API 키 (X-Admin-Key). 비우면 관리자 API 비활성
    auth_mode: str = "enforce"          # 사용자 토큰 검사: off(안 봄) | warn(기록만) | enforce(막음)
    auth_legacy_claim: bool = False      # 토큰이 없는 기존 사용자가 한 번 토큰을 받아 갈 수 있게 (전환 기간에만 true)
    # 식습관 사진 판정: vit = 지식 증류한 작은 ViT 가 먼저 판정하고 애매한 사진만 멀티모달 LLM 으로 넘긴다
    #                   llm = 처음부터 멀티모달 LLM 이 판정한다 (지금 운영 서버 설정)
    diet_judge: str = "vit"
    diet_vit_model: str = "vit/models/food-tiny"   # vit/distill.py 결과 폴더
    # 앱 ↔ 서버 통신 암호화(RSA-OAEP + AES-GCM 터널, app/crypto/tunnel.py)
    #   off: 끔 · optional: 암호화·평문 둘 다 받음(전환 기간) · required: 평문 API 거절(공개 정보 제외)
    api_encryption: str = "optional"
    api_rsa_key_path: str = "secrets/api_rsa.pem"   # python -m app.crypto.keys 로 만든 서버 개인키
    api_docs: bool = True                # /docs·/redoc·/openapi.json 공개 여부. 운영 서버는 false
    game_osm_enabled: bool = True        # OSM 보행로로 핀을 길 위에 놓고 산책 코스를 만든다
    # Overpass 서버 — 쉼표로 여러 개 적으면 앞에서부터 차례로 시도한다
    game_osm_url: str = "https://overpass-api.de/api/interpreter,https://maps.mail.ru/osm/tools/overpass/api/interpreter"
    game_osm_timeout_s: float = 60.0     # Overpass 응답 대기(초) — 붐빌 때 30초 넘게 걸린다
    game_walk_default_m: int = 2000      # 산책 코스 기본 길이(m)
    game_route_cafes: int = 2            # 산책 코스에 넣으려는 광고 카페 수 (닿는 곳이 없으면 0)

    class Config:
        env_file = ".env"


settings = Settings()
