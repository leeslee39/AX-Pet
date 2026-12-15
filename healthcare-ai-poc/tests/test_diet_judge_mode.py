"""식습관 사진 판정 방식 고르기 — vit(지식 증류 ViT 먼저) / llm. 모델·LLM 없이 가짜로 흐름만 본다."""
import base64

import pytest

from app.agents import diet_judge
from app.config import settings

IMG = base64.b64encode(b"fake-image").decode()
MISSION = {"category": "vegetables", "title": "채소 한 접시"}
LLM_ANSWER = '{"match": true, "detected_food": "샐러드", "confidence": 0.8, "reason": "LLM 판정"}'


class FakeVit:
    def __init__(self, uncertain=False, boom=False):
        self.uncertain, self.boom, self.calls = uncertain, boom, 0

    def judge(self, mission, image):
        self.calls += 1
        assert image == b"fake-image"
        if self.boom:
            raise RuntimeError("깨진 사진")
        return {"success": True, "detected_food": "채소", "confidence": 0.93, "reason": "ViT 판정",
                "uncertain": self.uncertain, "scores": {}}


@pytest.fixture
def llm_calls(monkeypatch):
    calls = []
    monkeypatch.setattr(diet_judge, "raw_vision", lambda p, img, temperature=0.0: calls.append(img) or LLM_ANSWER)
    monkeypatch.setattr(diet_judge, "trace_event", lambda *a, **k: None)
    return calls


def _use(monkeypatch, mode, vit=None, failed=False):
    monkeypatch.setattr(settings, "diet_judge", mode)
    monkeypatch.setattr(diet_judge, "_vit", vit)
    monkeypatch.setattr(diet_judge, "_vit_failed", failed)


def test_vit_mode_answers_without_llm_when_confident(monkeypatch, llm_calls):
    vit = FakeVit()
    _use(monkeypatch, "vit", vit)
    res = diet_judge.judge_food(MISSION, IMG)
    assert res == {"success": True, "detected_food": "채소", "confidence": 0.93, "reason": "ViT 판정"}
    assert vit.calls == 1 and llm_calls == []


def test_vit_mode_sends_uncertain_photos_to_llm(monkeypatch, llm_calls):
    _use(monkeypatch, "vit", FakeVit(uncertain=True))
    assert diet_judge.judge_food(MISSION, IMG)["reason"] == "LLM 판정" and llm_calls == [IMG]


def test_vit_errors_fall_back_to_llm(monkeypatch, llm_calls):
    _use(monkeypatch, "vit", FakeVit(boom=True))
    assert diet_judge.judge_food(MISSION, IMG)["reason"] == "LLM 판정"
    _use(monkeypatch, "vit", None, failed=True)              # 모델을 못 불러온 서버
    assert diet_judge.judge_food(MISSION, IMG)["reason"] == "LLM 판정"


def test_llm_mode_never_touches_vit(monkeypatch, llm_calls):
    vit = FakeVit()
    _use(monkeypatch, "llm", vit)
    assert diet_judge.judge_food(MISSION, IMG)["reason"] == "LLM 판정" and vit.calls == 0


def test_missing_model_is_tried_once(monkeypatch, llm_calls, tmp_path):
    _use(monkeypatch, "vit")
    monkeypatch.setattr(settings, "diet_vit_model", str(tmp_path / "없음"))
    diet_judge.judge_food(MISSION, IMG)
    diet_judge.judge_food(MISSION, IMG)
    assert diet_judge._vit_failed is True and len(llm_calls) == 2
