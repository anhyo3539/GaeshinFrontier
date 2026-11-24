from fastapi import APIRouter, HTTPException
from pydantic import BaseModel

from app.domain.accident_context import AccidentContext
from app.domain.enums import DisplayTiming
from app.services import first_response

router = APIRouter()


# ---------------------------------------------------------------------------
# 1단계 안전 확보
# ---------------------------------------------------------------------------
@router.get("/checklist")
def get_checklist():
    """동선 기준 4스텝 체크리스트 정의 + 시작 화면 배너 (명세 3.1, 3.5)."""
    return first_response.체크리스트정의()


class StepRequest(BaseModel):
    context: AccidentContext
    timing: DisplayTiming


@router.post("/step")
def get_step_guide(req: StepRequest):
    """스텝이 바뀌는 순간 보여줄 '하면 안 되는 것'.
    timing=긴급안내 면 위험 확인 → 내 자리에서 로 넘어갈 때 한 번 보여주는 요약(중복 없는 해야 할 것 포함)."""
    return first_response.시점안내(req.context, req.timing)


class ItemRequest(BaseModel):
    context: AccidentContext
    field: str


@router.post("/item")
def get_item_guide(req: ItemRequest):
    """[피드백 반영] 위험 질문 '예' 직후, 도주·음주 체크 직후: 그 항목 하나의 해야 할 일·하면 안 되는 것."""
    if req.field not in first_response.ITEM_GUIDE:
        raise HTTPException(status_code=404, detail="안내가 없는 항목입니다.")
    return first_response.항목안내(req.context, req.field)


@router.post("/result")
def get_first_result(context: AccidentContext):
    """1차 결과 화면: 해야 할 것 / 하면 안 되는 것 / 놓친 것 (명세 3.6)."""
    return first_response.일차결과(context)
