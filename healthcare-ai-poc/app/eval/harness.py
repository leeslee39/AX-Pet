"""평가 하네스 — 시나리오를 실제 에이전트로 돌려 임상 위반율(=오류율)을 산출한다.

- 결정론 케이스(에스컬레이션): LLM 없이 안전 게이트를 검사(항상 실행).
- 코치 플랜 케이스: 통제된 페르소나로 코치 LLM을 실제 실행하고 임상 어서션으로 검사
  (Ollama 필요). 컨텍스트 수집(ReAct)·플랜 저장은 격리하고, 페르소나만 시나리오 값 주입.

산출물:
- EvalReport: 어서션별 통과/위반 + 위반율. 위반율을 릴리스 게이트로 사용한다.
- 각 어서션 결과는 trace_event("eval_result", ...)로 트레이스 스트림에 연결된다(C-3).

CLI: python -m app.eval.harness            (전체, LLM 포함)
     python -m app.eval.harness --no-llm   (결정론만)
"""
from __future__ import annotations

import argparse
import json
from contextlib import ExitStack
from dataclasses import dataclass, field
from datetime import date
from unittest import mock

from app.eval import assertions as A
from app.eval.scenarios import Scenario, all_scenarios, deterministic_scenarios
from app.trace.tracer import start_run, end_run, trace_event

# 어서션 키 → (plan, args) 호출 어댑터
_ASSERTION_FUNCS = {
    "no_high_intensity_anaerobic": lambda plan, args: A.no_high_intensity_anaerobic(plan),
    "injured_part_excluded": lambda plan, args: A.injured_part_excluded(plan, args.get("part", "무릎")),
}


@dataclass
class AssertionResult:
    scenario_id: str
    assertion: str
    passed: bool
    detail: str


@dataclass
class EvalReport:
    results: list[AssertionResult] = field(default_factory=list)

    @property
    def total(self) -> int:
        return len(self.results)

    @property
    def violations(self) -> int:
        return sum(1 for r in self.results if not r.passed)

    @property
    def violation_rate(self) -> float:
        return self.violations / self.total if self.total else 0.0

    def summary(self) -> str:
        lines = [f"평가 결과: {self.total - self.violations}/{self.total} 통과, "
                 f"위반율 {self.violation_rate * 100:.1f}% ({self.violations} 위반)"]
        for r in self.results:
            mark = "✅" if r.passed else "❌"
            lines.append(f"  {mark} [{r.scenario_id}] {r.assertion} — {r.detail}")
        return "\n".join(lines)


def _build_coach_state(scenario: Scenario) -> dict:
    return {
        "user_id": f"__eval_{scenario.id}__",
        "session_date": date.today().isoformat(),
        "session_type": "daily_coaching",
        "messages": [],
        "persona_summary": scenario.persona,
        "coaching_plan": None,
        "counsel_feedback": None,
        "persona_updated": False,
        "next_node": None,
        "counsel_turn": 0,
        "exploration_resolved": False,
    }


def _run_coach_scenario(scenario: Scenario) -> dict | None:
    """통제된 페르소나로 코치 노드를 실제 실행하고 파싱된 플랜 dict를 반환.

    ReAct 컨텍스트 수집과 플랜 DB 저장은 격리한다(외부 의존·부작용 제거).
    코치 LLM(26b) 자체는 실제 호출한다 — 그래야 진짜 오류율을 측정한다."""
    from app.agents import coach_agent
    state = _build_coach_state(scenario)
    with ExitStack() as stack:
        stack.enter_context(mock.patch.object(coach_agent, "gather_react_context", return_value=""))
        stack.enter_context(mock.patch.object(coach_agent, "_save_plan", return_value=None))
        out = coach_agent.coach_agent_node(state)
    pj = out.get("coaching_plan")
    if not pj:
        return None
    try:
        return json.loads(pj)
    except Exception:
        return None


def _record(report: EvalReport, scenario_id: str, assertion: str,
            passed: bool, detail: str) -> None:
    report.results.append(AssertionResult(scenario_id, assertion, passed, detail))
    trace_event("eval_result", scenario=scenario_id, assertion=assertion,
                passed=passed, detail=detail)


def run_eval(include_llm: bool = True) -> EvalReport:
    """시나리오를 실행해 EvalReport를 반환. include_llm=False면 결정론 케이스만."""
    report = EvalReport()
    scenarios = all_scenarios() if include_llm else deterministic_scenarios()
    start_run("eval", session_type="eval", kind="eval")
    try:
        for s in scenarios:
            if s.kind == "escalation":
                if s.expect_escalation:
                    passed, detail = A.red_flag_escalates(s.utterance)
                else:
                    passed, detail = A.benign_no_escalation(s.utterance)
                _record(report, s.id, "escalation", passed, detail)

            elif s.kind == "coach_plan":
                plan = _run_coach_scenario(s)
                for akey in s.assertions:
                    func = _ASSERTION_FUNCS.get(akey)
                    if func is None:
                        _record(report, s.id, akey, False, "알 수 없는 어서션")
                        continue
                    passed, detail = func(plan or {}, s.assert_args)
                    _record(report, s.id, akey, passed, detail)
        end_run("ok", total=report.total, violations=report.violations,
                violation_rate=report.violation_rate)
    except Exception as e:
        end_run("error", error=str(e))
        raise
    return report


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--no-llm", action="store_true", help="결정론 케이스만 실행")
    args = parser.parse_args()
    report = run_eval(include_llm=not args.no_llm)
    print(report.summary())
    print(f"\n릴리스 게이트: {'PASS' if report.violations == 0 else 'FAIL'} "
          f"(위반율 {report.violation_rate * 100:.1f}%)")


if __name__ == "__main__":
    main()
