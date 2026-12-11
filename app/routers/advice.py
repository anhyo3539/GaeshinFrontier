from typing import Optional

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel

from app.domain.accident_context import AccidentContext
from app.services import ai_eval
from app.services.ai_classifier import ai_classifier
from app.services.rag_service import rag_service
from app.services.settlement_checklist import 합의체크리스트
from app.services.type_rule_engine import type_engine

router = APIRouter()


class AdviceRequest(BaseModel):
    situation: str = ""
    context: Optional[AccidentContext] = None
    accident_type: Optional[str] = None
    answers: dict[str, str] = {}


@router.post("")
def find_similar_cases(req: AdviceRequest):
    case_summary = None
    if req.answers:
        case_summary = type_engine.case_summary(type_engine.carried_from(req.context) | req.answers)
    return rag_service.find_cases(req.situation, req.accident_type, case_summary)


class TypeRequest(BaseModel):
    context: Optional[AccidentContext] = None
    answers: dict[str, str] = {}


@router.post("/type")
def judge_accident_type(req: TypeRequest):
    answers = type_engine.carried_from(req.context) | req.answers
    return type_engine.evaluate(answers)


@router.post("/settlement-checklist")
def get_settlement_checklist(context: Optional[AccidentContext] = None):
    return 합의체크리스트(bool(context and context.인명피해있음))


class AiAskRequest(BaseModel):
    text: str
    context: Optional[AccidentContext] = None


@router.post("/ai")
def ask_ai(req: AiAskRequest):
    if not req.text.strip():
        raise HTTPException(status_code=400, detail="상황을 먼저 적어 주세요.")
    return ai_classifier.classify(req.text[:1000], req.context)


@router.get("/ai/eval")
def ai_eval_summary():
    data = ai_eval.load_summary()
    return {"available": data is not None, **(data or {})}
