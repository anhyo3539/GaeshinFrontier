from typing import Optional

from fastapi import APIRouter
from pydantic import BaseModel

from app.domain.accident_context import AccidentContext
from app.services.rag_service import rag_service
from app.services.settlement_checklist import 합의체크리스트
from app.services.type_rule_engine import type_engine

router = APIRouter()


class AdviceRequest(BaseModel):
    situation: str = ""  # 사용자가 적은 질문/상황. 판정 답(answers)이 있으면 비워도 된다
    context: Optional[AccidentContext] = None  # 1단계 정보 (사고장소·상대종류를 판정 답으로 이어받음)
    accident_type: Optional[str] = None  # 판정 유형의 rag_category (선택, 유형 1차 필터용)
    answers: dict[str, str] = {}  # 2단계 판정 질문·사실 질문 답 → '내 사고 요약'으로 검색에 사용


@router.post("")
def find_similar_cases(req: AdviceRequest):
    """
    AI에게 물어보기 화면: 비슷한 과실비율 판례 찾기 (벡터 검색).
    [2026-10-31] AI(Claude API) 설명 생성은 보류로 제거. 판례와 '내 사고 요약'만 돌려준다.
    """
    case_summary = None
    if req.answers:
        case_summary = type_engine.case_summary(type_engine.carried_from(req.context) | req.answers)
    return rag_service.find_cases(req.situation, req.accident_type, case_summary)


# ---------------------------------------------------------------------------
# [명세 반영 2026-10-05] 2단계: 사고 유형 판정 · 과실 참고 · 합의 체크리스트
# ---------------------------------------------------------------------------
class TypeRequest(BaseModel):
    context: Optional[AccidentContext] = None   # 1단계 답 (고속도로 여부·상대 종류를 이어받음)
    answers: dict[str, str] = {}                # 2단계 판정 질문(T1~T12)·사실 질문 답


@router.post("/type")
def judge_accident_type(req: TypeRequest):
    """
    판정 질문을 한 개씩 물어보고, 유형이 정해지면 조건별 과실 안내를 돌려준다 (명세 4.2~4.6).

    status
      asking       : next_question 을 물어보면 됨
      classified   : 유형 확정. fault_guide.facts 중 status=unanswered 인 사실 질문을 이어서 물어봄
      unclassified : 유형 판정 어려움 → 기본 증거 안내 후 합의 체크리스트로
      out_of_scope : 차대차가 아님 (보행자·이륜차·단독사고)
    """
    answers = type_engine.carried_from(req.context) | req.answers
    return type_engine.evaluate(answers)


@router.post("/settlement-checklist")
def get_settlement_checklist(context: Optional[AccidentContext] = None):
    """합의 단계 체크리스트 (명세 4.9 / F-10). 인명피해 여부에 따라 항목이 달라진다."""
    return 합의체크리스트(bool(context and context.인명피해있음))
