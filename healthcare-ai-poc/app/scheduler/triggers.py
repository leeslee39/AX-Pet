from datetime import date
from apscheduler.schedulers.background import BackgroundScheduler
from apscheduler.triggers.cron import CronTrigger
from app.config import settings

_scheduler: BackgroundScheduler | None = None


def _run_daily_coaching():
    from app.graph.graph import graph
    from app.db.sql_store import get_session, User

    session = get_session()
    users = session.query(User).all()
    for user in users:
        state = {
            "user_id": user.user_id,
            "session_date": date.today().isoformat(),
            "session_type": "daily_coaching",
            "messages": [],
            "persona_summary": None,
            "coaching_plan": None,
            "counsel_feedback": None,
            "persona_updated": False,
            "next_node": None,
            "counsel_turn": 0,
        }
        config = {"configurable": {"thread_id": f"coach:{user.user_id}:{date.today().isoformat()}"}}
        _invoke_traced(graph, state, config, user.user_id, "daily_coaching", "batch")
    session.close()


def _invoke_traced(graph, state, config, user_id, session_type, kind):
    """그래프 invoke를 트레이스 run으로 감싼다(배치/자율 경로의 감사가능성)."""
    from app.trace.tracer import start_run, end_run
    start_run(config["configurable"]["thread_id"], user_id=user_id,
              session_type=session_type, kind=kind)
    try:
        graph.invoke(state, config)
        end_run("ok")
    except Exception:
        end_run("error")
        raise


def _run_daily_counseling():
    from app.graph.graph import graph
    from app.db.sql_store import get_session, User

    session = get_session()
    users = session.query(User).all()
    for user in users:
        state = {
            "user_id": user.user_id,
            "session_date": date.today().isoformat(),
            "session_type": "counseling",
            "messages": [],
            "persona_summary": None,
            "coaching_plan": None,
            "counsel_feedback": None,
            "persona_updated": False,
            "next_node": None,
            "counsel_turn": 0,
        }
        config = {"configurable": {"thread_id": f"counsel:{user.user_id}:{date.today().isoformat()}"}}
        _invoke_traced(graph, state, config, user.user_id, "counseling", "batch")
    session.close()


def _run_persona_reinforcement():
    """전 유저의 성격 페르소나를 누적 행동·상담 근거로 점진적으로 강화한다."""
    from app.agents.persona_reinforcer import reinforce_persona, generate_exploration_goals
    from app.db.sql_store import get_session, User

    session = get_session()
    users = session.query(User).all()
    session.close()
    for user in users:
        try:
            reinforce_persona(user.user_id)
            generate_exploration_goals(user.user_id)   # 사용자를 더 알기 위한 탐색 목표 갱신
        except Exception:
            pass  # 한 유저 실패가 전체 잡을 막지 않도록 fail-soft


def _run_autonomy_check():
    """메타 자율성(개입 시점): 정해진 코칭/상담 시간 밖이라도, 이행 끊김·목표 정체를
    감지하면 에이전트가 스스로 선제 코칭을 재생성한다(낮은 이행률은 coach가 전략을 조정).

    ※ 실제 푸시 알림 전달은 앱 알림 인프라 몫이며, 여기서는 자율적 '판단 + 선제 재생성'을 담당한다."""
    import logging
    from app.graph.graph import graph
    from app.db.sql_store import get_session, User
    from app.agents.coach_agent import _should_intervene

    log = logging.getLogger("coach_agent")
    session = get_session()
    users = session.query(User).all()
    session.close()
    today = date.today().isoformat()
    for user in users:
        try:
            need, reason = _should_intervene(user.user_id)
            if not need:
                continue
            log.info("[자율 개입] user=%s — %s", user.user_id, reason)
            from app.trace.tracer import trace_event
            trace_event("autonomy_intervene", user_id=user.user_id, reason=reason)
            state = {
                "user_id": user.user_id,
                "session_date": today,
                "session_type": "daily_coaching",
                "messages": [],
                "persona_summary": None,
                "coaching_plan": None,
                "counsel_feedback": None,
                "persona_updated": False,
                "next_node": None,
                "counsel_turn": 0,
            }
            config = {"configurable": {"thread_id": f"coach:{user.user_id}:{today}:autonomy"}}
            _invoke_traced(graph, state, config, user.user_id, "daily_coaching", "autonomy")
        except Exception:
            pass  # 한 유저 실패가 전체 잡을 막지 않도록 fail-soft


def start_scheduler():
    global _scheduler
    _scheduler = BackgroundScheduler()
    _scheduler.add_job(
        _run_daily_coaching,
        CronTrigger(hour=settings.coach_trigger_hour, minute=0),
        id="daily_coaching",
    )
    _scheduler.add_job(
        _run_daily_counseling,
        CronTrigger(hour=settings.counsel_trigger_hour, minute=0),
        id="daily_counseling",
    )
    _scheduler.add_job(
        _run_persona_reinforcement,
        CronTrigger(day_of_week=settings.persona_reinforce_dow,
                    hour=settings.persona_reinforce_hour, minute=0),
        id="persona_reinforcement",
    )
    _scheduler.add_job(
        _run_autonomy_check,
        CronTrigger(hour=settings.autonomy_check_hour, minute=0),
        id="autonomy_check",
    )
    _scheduler.start()


def stop_scheduler():
    if _scheduler and _scheduler.running:
        _scheduler.shutdown()
