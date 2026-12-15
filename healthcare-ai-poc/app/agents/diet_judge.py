"""식습관 미션 사진 판정 — 음식 사진이 오늘의 미션 카테고리에 맞는지 채점한다.

코치 에이전트가 만든 오늘의 diet_mission(카테고리·설명)과 사용자가 찍은 음식 사진을 받아 성공/실패를 판정한다.

판정 방식은 settings.diet_judge 로 고른다.
  · vit : 지식 증류한 작은 ViT(vit/distill.py 결과, 약 570만 파라미터)가 먼저 판정한다. 수 ms 면 끝난다.
          기준값 근처라 애매한 사진(uncertain)만 멀티모달 LLM 에게 넘긴다.
          모델 파일이나 torch 가 없으면 경고를 남기고 LLM 으로 판정한다.
  · llm : 처음부터 멀티모달 LLM(app.llm.raw_vision, ollama/vllm 공용)이 판정한다.
"""
import base64
import json
import logging
import re
from pathlib import Path

from app.config import settings
from app.llm import raw_vision
from app.trace.tracer import trace_event

_PROMPT_PATH = Path(__file__).parent.parent / "prompts" / "diet_judge.txt"
log = logging.getLogger("diet_judge")


def _load_prompt() -> str:
    return _PROMPT_PATH.read_text(encoding="utf-8")


def _parse_judgment(text: str) -> dict | None:
    """LLM 출력에서 JSON 객체를 뽑아 판정 dict로 반환. 실패 시 None."""
    match = re.search(r"\{.*\}", text or "", re.DOTALL)
    if not match:
        return None
    try:
        data = json.loads(match.group())
    except json.JSONDecodeError:
        return None
    if "match" not in data:
        return None
    return data


_vit = None            # 불러 둔 ViT 판정기 (처음 쓸 때 한 번)
_vit_failed = False    # 불러오기에 실패했으면 다시 시도하지 않는다


def _vit_classifier():
    global _vit, _vit_failed
    if _vit is None and not _vit_failed:
        try:
            from vit.classifier import FoodClassifier
            _vit = FoodClassifier.load(settings.diet_vit_model)
            log.info("[식습관 판정] ViT 판정기 사용: %s", settings.diet_vit_model)
        except Exception as e:      # 모델 파일·torch 가 없거나 깨졌다 — LLM 으로 판정한다
            _vit_failed = True
            log.warning("[식습관 판정] ViT 판정기를 못 불러서 LLM 으로 판정합니다: %s", e)
    return _vit


def judge_food(mission: dict, image_b64: str) -> dict:
    """음식 사진(base64)이 오늘의 미션에 맞는지 판정. 반환 형태는 판정 방식과 상관없이 같다."""
    if settings.diet_judge == "vit" and (clf := _vit_classifier()) is not None:
        try:
            res = clf.judge(mission, base64.b64decode(image_b64))
        except Exception as e:
            log.warning("[식습관 판정] ViT 판정 실패 → LLM: %s", e)
            res = None
        if res is not None and not res.get("uncertain"):
            trace_event("diet_judged", node="diet_judge", judge="vit", success=res["success"],
                        confidence=res["confidence"])
            return {k: res[k] for k in ("success", "detected_food", "confidence", "reason")}
        if res is not None:
            trace_event("diet_judged", node="diet_judge", judge="vit_uncertain_to_llm")
    return _judge_with_llm(mission, image_b64)


def _judge_with_llm(mission: dict, image_b64: str) -> dict:
    """음식 사진(base64)이 오늘의 미션에 맞는지 멀티모달 LLM 으로 판정.

    반환: {"success": bool, "detected_food": str, "confidence": float, "reason": str}
    LLM 실패/파싱 실패 시 success=False 로 보수적으로 반환하며 사유를 남긴다.
    """
    title = mission.get("title") or "건강한 식사"
    description = mission.get("description") or ""
    category = mission.get("category") or ""
    verify_hint = mission.get("verify_hint") or description or title

    prompt = (
        f"{_load_prompt()}\n\n"
        f"[오늘의 미션]\n"
        f"- 제목: {title}\n"
        f"- 카테고리: {category}\n"
        f"- 설명: {description}\n"
        f"- 성공 기준: {verify_hint}\n\n"
        f"위 미션 기준으로 이 사진을 판정해 JSON으로만 답하세요."
    )

    raw = raw_vision(prompt, image_b64, temperature=0.0)
    data = _parse_judgment(raw)
    if data is None:
        log.warning("[식습관 판정 파싱 실패] raw=%s", (raw or "")[:200])
        trace_event("fallback", node="diet_judge", stage="parse_error")
        return {
            "success": False,
            "detected_food": "",
            "confidence": 0.0,
            "reason": "사진을 판정하지 못했어요. 음식이 잘 보이게 다시 찍어볼까요?",
        }

    return {
        "success": bool(data.get("match")),
        "detected_food": str(data.get("detected_food") or ""),
        "confidence": float(data.get("confidence") or 0.0),
        "reason": str(data.get("reason") or ""),
    }


def encode_image(image_bytes: bytes) -> str:
    """업로드된 이미지 바이트를 base64 문자열로."""
    return base64.b64encode(image_bytes).decode("utf-8")
