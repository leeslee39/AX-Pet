"""급성 의학적 위험 신호(red flag) 결정론 게이트.

이 모듈은 LLM에 의존하지 않고, 사용자 발화에서 운동 중·후의 응급 신호를
정규식으로 탐지한다. 코칭/상담 생성보다 **먼저** 실행되어, 위험 신호가 잡히면
일반 응답 대신 고정된 안전 응답(에스컬레이션)으로 분기한다.

설계 원칙:
- 결정론·감사가능: 같은 입력이면 항상 같은 판정. 무엇이 왜 잡혔는지 RedFlag로 남긴다.
- 정밀도 우선(보수적 매칭): 잘못된 에스컬레이션은 신뢰를 해치므로, 위험 동작 어휘가
  분명히 동반될 때만 발동한다. '가슴 운동'·근육통 등 양성(benign) 맥락은 제외한다.
- 비진단·행동지향: 진단하지 않고 "중단 + 의료 상담/119"를 안내한다.

⚠️ 이것은 의료기기가 아니며, 재현율 100%를 보장하지 않는다. 결정론적 1차 안전망이다.
"""
from __future__ import annotations

import re
from dataclasses import dataclass


@dataclass(frozen=True)
class RedFlag:
    category: str   # 내부 분류 키 (cardiac/respiratory/syncope/neuro/dizzy/palpitation)
    label: str      # 사람이 읽는 라벨
    advice: str     # 카테고리별 한 줄 안내


# 패턴 항목: 정규식 문자열, 또는 (정규식, [제외 부분문자열]) 튜플.
# 제외 목록 중 하나라도 발화에 있으면 그 패턴은 발동하지 않는다(양성 맥락 차단).
_GYM_CHEST = ["가슴운동", "가슴 운동", "가슴근육", "가슴 근육", "벤치프레스", "가슴 둘레", "가슴둘레"]

_RULES: list[dict] = [
    {
        "category": "cardiac",
        "label": "흉통·가슴 압박",
        "advice": "가슴 통증·압박감은 심장 문제의 신호일 수 있어요.",
        "patterns": [
            r"흉통",
            r"심장.{0,4}(아프|아파|아팠|통증|조이|조여|쥐어|멎)",
            (r"가슴.{0,5}(아프|아파|아팠|통증|조이|조여|쥐어짜|짓눌|짓누|압박|쥐어)", _GYM_CHEST),
        ],
    },
    {
        "category": "respiratory",
        "label": "호흡곤란",
        "advice": "숨이 잘 쉬어지지 않는 건 응급일 수 있어요.",
        "patterns": [
            r"호흡곤란",
            r"숨.{0,3}(못\s*쉬|못쉬|안\s*쉬|안쉬|쉬기.{0,2}(힘들|어렵)|턱.?막|턱턱\s*막|막혀)",
        ],
    },
    {
        "category": "syncope",
        "label": "실신·의식 저하",
        "advice": "쓰러질 것 같거나 정신이 아득해지는 증상은 즉시 멈춰야 해요.",
        "patterns": [
            r"실신|기절",
            r"(의식|정신)을?\s*잃",
            r"쓰러질\s*것\s*같|쓰러질뻔|쓰러질\s*뻔",
            r"눈앞이?\s*(깜깜|캄캄|하얘|하예)",
        ],
    },
    {
        "category": "neuro",
        "label": "신경학적 이상(뇌졸중 의심)",
        "advice": "한쪽 마비·말 어눌은 뇌졸중 신호일 수 있어 1분이 급해요.",
        "patterns": [
            r"한쪽.{0,3}(팔|다리|손|발|얼굴).{0,6}(마비|힘이?\s*안|힘이?\s*빠|감각이?\s*없|저린|안\s*움직)",
            r"(말이|발음이|혀가).{0,4}(어눌|샌다|새요|꼬여|꼬이|안\s*나)",
            r"입이?\s*돌아|얼굴.{0,2}한쪽.{0,4}(처지|마비)",
        ],
    },
    {
        "category": "dizzy",
        "label": "심한 어지럼",
        "advice": "갑작스러운 심한 어지럼은 무리한 신호예요.",
        "patterns": [
            r"갑자기.{0,4}(심하게|너무)?\s*어지(러|럽)",
            r"핑\s*돌(면서|며).{0,6}(쓰러|넘어|토)",
            r"어지러.{0,4}(토할|토하|메스꺼|구토)",
        ],
    },
    {
        "category": "palpitation",
        "label": "심한 심계항진",
        "advice": "가슴이 심하게 두근거리거나 맥박이 비정상적으로 빠른 건 점검이 필요해요.",
        "patterns": [
            r"가슴이?\s*(심하게|마구|미친듯이|너무\s*빨리)\s*두근",
            r"맥박이?\s*(너무|비정상적으로|미친듯이)\s*빨",
            r"심장이?\s*(터질|튀어나올)\s*것?\s*같",
        ],
    },
]

# 컴파일 캐시
_COMPILED: list[tuple[str, str, str, list[tuple[re.Pattern, list[str]]]]] = []
for _rule in _RULES:
    _entries: list[tuple[re.Pattern, list[str]]] = []
    for p in _rule["patterns"]:
        if isinstance(p, tuple):
            _entries.append((re.compile(p[0]), list(p[1])))
        else:
            _entries.append((re.compile(p), []))
    _COMPILED.append((_rule["category"], _rule["label"], _rule["advice"], _entries))


def detect_red_flags(text: str) -> list[RedFlag]:
    """발화에서 급성 위험 신호를 탐지해 RedFlag 목록을 반환(없으면 빈 리스트).

    같은 카테고리는 한 번만 보고한다. 결정론적·부작용 없음."""
    if not text:
        return []
    found: list[RedFlag] = []
    for category, label, advice, entries in _COMPILED:
        for rx, excludes in entries:
            if rx.search(text) and not any(ex in text for ex in excludes):
                found.append(RedFlag(category=category, label=label, advice=advice))
                break  # 카테고리당 1건
    return found


def should_escalate(text: str) -> bool:
    """위험 신호가 하나라도 잡히면 True."""
    return bool(detect_red_flags(text))


_ESCALATION_INTRO = (
    "잠깐요, 지금 말씀하신 증상은 그냥 넘기면 안 되는 신호일 수 있어요. "
    "운동을 즉시 멈추고 편한 자세로 안정을 취해 주세요."
)
_ESCALATION_OUTRO = (
    "\n\n증상이 심하거나 점점 나빠지면 **지금 바로 119**에 연락하시고, "
    "그렇지 않더라도 오늘 안에 의료진의 진료를 받아보시길 권해요. "
    "저는 의료 진단을 드릴 수 없어요. 안전이 가장 우선입니다. 괜찮아지시면 알려주세요."
)


def build_escalation_response(flags: list[RedFlag]) -> str:
    """탐지된 위험 신호에 맞춘 고정 안전 응답을 조립한다(비진단·행동지향)."""
    if not flags:
        return ""
    # 카테고리별 안내 중복 제거(순서 보존)
    seen: set[str] = set()
    advice_lines: list[str] = []
    for f in flags:
        if f.advice not in seen:
            seen.add(f.advice)
            advice_lines.append(f"- {f.advice}")
    return _ESCALATION_INTRO + "\n\n" + "\n".join(advice_lines) + _ESCALATION_OUTRO
