from fastapi import APIRouter, HTTPException
from pydantic import BaseModel

from app.domain.accident_context import AccidentContext
from app.domain.enums import DisplayTiming
from app.services import first_response

router = APIRouter()


@router.get("/checklist")
def get_checklist():
    return first_response.체크리스트정의()


class StepRequest(BaseModel):
    context: AccidentContext
    timing: DisplayTiming


@router.post("/step")
def get_step_guide(req: StepRequest):
    return first_response.시점안내(req.context, req.timing)


class ItemRequest(BaseModel):
    context: AccidentContext
    field: str


@router.post("/item")
def get_item_guide(req: ItemRequest):
    if req.field not in first_response.ITEM_GUIDE:
        raise HTTPException(status_code=404, detail="안내가 없는 항목입니다.")
    return first_response.항목안내(req.context, req.field)


@router.post("/result")
def get_first_result(context: AccidentContext):
    return first_response.일차결과(context)
