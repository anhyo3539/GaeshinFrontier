from typing import Callable, List, Tuple

from app.domain.accident_context import AccidentContext
from app.domain.enums import OtherPartyType

Rule = Tuple[Callable[[AccidentContext], bool], str]

_필수규칙목록: List[Rule] = [
    (
        lambda ctx: ctx.화재위험있음,
        "연기나 기름 냄새가 나면 시동을 끄고 차에서 멀리 떨어진 뒤 119에 신고하세요.",
    ),
    (
        lambda ctx: ctx.이차사고위험 and not ctx.안전한곳대피함,
        "차 안에 있지 말고 가드레일 밖이나 갓길 바깥으로 먼저 피하세요. 비상등을 켜고, 삼각대·불꽃신호기는 안전이 확보될 때만 설치하세요.",
    ),
    (
        lambda ctx: ctx.이차사고위험,
        "고속도로라면 한국도로공사 콜센터(1588-2504)에도 사고 위치를 알리세요.",
    ),
    (
        lambda ctx: ctx.인명피해있음,
        "사람이 다쳤다면 가장 먼저 119에 신고하세요. 부상이 경미해 보여도 나중에 통증이 나타날 수 있으니 병원 진단서를 받아두는 게 향후 보상 처리에 유리합니다.",
    ),
    (
        lambda ctx: ctx.상대종류 == OtherPartyType.사람,
        "보행자와 부딪혔다면 즉시 구호 조치를 하고 119·112에 신고하세요.",
    ),
    (
        lambda ctx: ctx.상대도주함,
        "상대 차량번호·차종·색상·떠난 방향을 바로 적고 112에 신고하세요.",
    ),
    (
        lambda ctx: ctx.상대방음주의심,
        "상대가 음주로 의심되면 112에 신고하고 현장에서 합의하지 마세요.",
    ),
    (
        lambda ctx: ctx.상대와대면가능,
        "상대방의 인적사항(이름, 연락처, 차량번호, 보험사)을 반드시 확보하세요.",
    ),
    (
        lambda ctx: ctx.상대방정보제공거부,
        "상대가 인적사항을 알려주지 않으면 112에 신고해 공식 기록을 남기세요.",
    ),
    (
        lambda ctx: ctx.상대방대인접수거부,
        "상대방이 대인접수를 거부한다면, 대화 내용을 녹음하고 경찰에 신고해 공식 기록을 남기세요.",
    ),
    (
        lambda ctx: ctx.블랙박스있음,
        "블랙박스 영상이 삭제되지 않도록 즉시 별도 저장하거나 잠금 설정을 해두세요.",
    ),
    (
        lambda ctx: not ctx.현장사진촬영함,
        "안전이 확보되면 차량 전체, 파손 부위, 번호판, 차선이 보이게 사진을 남기세요.",
    ),
    (
        lambda ctx: ctx.보험처리원함,
        "보험사 사고 접수 센터에 연락해 사고 접수를 진행하세요.",
    ),
]

def 추천행동찾기(context: AccidentContext) -> List[str]:
    return [메시지 for 조건, 메시지 in _필수규칙목록 if 조건(context)]
