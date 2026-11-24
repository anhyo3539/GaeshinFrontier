"""
1단계 '하면 안 되는 것' 규칙 (명세 3.5 / F-06).  [명세 반영 2026-10-05, 신규 파일]

경고는 결과 화면이 아니라 '그 행동을 할 수 있게 되는 순간 직전'에 보여준다.
그래서 규칙마다 표시 시점을 두고, 안전 안내와 충돌하는 경고는 예외 조건으로 숨긴다.
"""
from dataclasses import dataclass
from typing import Callable, List

from app.domain.accident_context import AccidentContext
from app.domain.enums import DisplayTiming


@dataclass(frozen=True)
class 금지규칙:
    id: str
    조건: Callable[[AccidentContext], bool]            # 이 상황이면 보여줌
    문구: str                                          # 하면 안 되는 것
    이유: str                                          # 왜 안 되는지 한 줄 ('왜?' 펼치기)
    시점: DisplayTiming
    예외: Callable[[AccidentContext], bool] = lambda ctx: False   # 참이면 숨김
    시작화면배너: bool = False                         # 가장 손해가 큰 3가지


_금지규칙목록: List[금지규칙] = [
    금지규칙(
        id="stay_in_car",
        조건=lambda ctx: ctx.이차사고위험,
        문구="차 안이나 차 바로 옆에 머무르지 마세요.",
        이유="고속도로나 차로 위에서는 2차사고가 첫 사고보다 훨씬 위험해요.",
        시점=DisplayTiming.긴급안내,
    ),
    금지규칙(
        id="move_injured",
        조건=lambda ctx: ctx.인명피해있음,
        문구="다친 사람을 함부로 옮기지 마세요.",
        이유="척추 손상이 있으면 더 악화될 수 있어요.",
        시점=DisplayTiming.긴급안내,
        예외=lambda ctx: ctx.화재위험있음,   # 불이 나면 옮기는 게 우선
    ),
    금지규칙(
        id="move_before_photo",
        조건=lambda ctx: not ctx.현장사진촬영함,
        문구="사진을 찍기 전에는 차를 옮기지 마세요.",
        이유="사고 위치와 충돌 각도를 입증하기 어려워져요.",
        시점=DisplayTiming.스텝2시작,
        예외=lambda ctx: ctx.이차사고위험 or ctx.화재위험있음,   # 안전 우선
    ),
    금지규칙(
        id="admit_fault",
        조건=lambda ctx: ctx.상대와대면가능,
        문구="'제가 잘못했어요' 같은 과실 인정 발언을 하지 마세요.",
        이유="과실비율을 정할 때 불리한 근거로 쓰일 수 있어요.",
        시점=DisplayTiming.스텝3시작,
        시작화면배너=True,
    ),
    금지규칙(
        id="cash_settlement",
        조건=lambda ctx: ctx.상대와대면가능,
        문구="현장에서 현금으로 바로 합의하지 마세요.",
        이유="나중에 생긴 통증이나 추가 수리비를 청구하기 어려워져요.",
        시점=DisplayTiming.스텝3시작,
        시작화면배너=True,
    ),
    금지규칙(
        id="sign_on_site",
        조건=lambda ctx: ctx.상대와대면가능,
        문구="각서나 합의서에 그 자리에서 서명하지 마세요.",
        이유="내용을 확인하지 않고 권리를 포기하게 될 수 있어요.",
        시점=DisplayTiming.스텝3시작,
        시작화면배너=True,
    ),
    금지규칙(
        id="chase_runaway",
        조건=lambda ctx: ctx.상대도주함,
        문구="도주 차량을 직접 쫓아가지 마세요.",
        이유="2차사고 위험이 크고, 번호 기록과 신고로 충분해요.",
        시점=DisplayTiming.응답즉시,
    ),
    금지규칙(
        id="settle_with_drunk",
        조건=lambda ctx: ctx.상대방음주의심,
        문구="음주가 의심되는 상대와 개인적으로 합의하지 마세요.",
        이유="보험 처리와 형사 처리 모두에서 불리해질 수 있어요.",
        시점=DisplayTiming.응답즉시,
    ),
]


def _표시(규칙: 금지규칙) -> dict:
    return {"id": 규칙.id, "문구": 규칙.문구, "이유": 규칙.이유, "시점": 규칙.시점.value}


def 금지행동찾기(context: AccidentContext, 시점: DisplayTiming) -> List[dict]:
    """시점이 '결과'면 지금 상황에 해당하는 모든 경고를, 아니면 그 시점의 경고만 돌려준다."""
    return [
        _표시(r)
        for r in _금지규칙목록
        if (시점 == DisplayTiming.결과 or r.시점 == 시점)
        and r.조건(context)
        and not r.예외(context)
    ]


def 시작화면배너() -> List[dict]:
    """시작 화면 '이것만은 하지 마세요' 배너. 상황과 무관하게 항상 보여준다."""
    return [_표시(r) for r in _금지규칙목록 if r.시작화면배너]


def 금지행동_id로(context: AccidentContext, ids: List[str]) -> List[dict]:
    """[피드백 반영] 항목별 안내용. 표시 시점과 관계없이 지정한 경고만, 지금 상황에 맞는 것만 돌려준다."""
    by_id = {r.id: r for r in _금지규칙목록}
    return [_표시(by_id[i]) for i in ids if i in by_id and by_id[i].조건(context) and not by_id[i].예외(context)]
