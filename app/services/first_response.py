"""
1단계 안전 확보: 동선 기준 4스텝 체크리스트, 위험 태그(긴급 안내), 놓친 행동.
[명세 반영 2026-10-05, 신규 파일] 명세 3.1 ~ 3.6 / F-01, F-03

체크리스트 정의는 프론트엔드가 GET /api/initial/checklist 로 받아서 그대로 그린다.
그래서 항목·문구·보이는 조건을 바꿀 때는 이 파일만 고치면 된다.

보이는 조건(show_if) 문법 — 프론트엔드(static/index.html)의 evalCond 와 같은 규칙
    {"field": "<필드>", "eq": 값}          값과 같음
    {"field": "<필드>", "in": [값, ...]}    그 중 하나
    {"all": [조건, ...]}  {"any": [조건, ...]}  {"not": 조건}
"""
from typing import Any, Dict, List, Optional

from app.domain.accident_context import AccidentContext
from app.domain.enums import DisplayTiming, OtherPartyType
from app.services import en_rule_engine, prohibition_rules

Cond = Optional[Dict[str, Any]]

# ---- 자주 쓰는 조건 ----
_이차사고위험: Cond = {"any": [
    {"field": "사고장소", "eq": "고속도로"},
    {"field": "도로위에차량정차중", "eq": True},
    {"field": "추가사고위험", "eq": True},
]}
_대피필요: Cond = {"any": [_이차사고위험, {"field": "화재위험있음", "eq": True}]}
_상대있음: Cond = {"field": "상대종류", "in": ["차", "사람", "이륜차"]}
_상대대면: Cond = {"all": [_상대있음, {"not": {"field": "상대도주함", "eq": True}}]}
_상대도주: Cond = {"all": [_상대있음, {"field": "상대도주함", "eq": True}]}


def _item(field: str, label: str, kind: str, show_if: Cond = None, **extra) -> Dict[str, Any]:
    """kind: danger(위험 질문, '예' 체크만) / condition(상황) / action(체크 자체가 대처) / select(선택)"""
    return {"field": field, "label": label, "kind": kind, "show_if": show_if, **extra}


CHECKLIST_STEPS: List[Dict[str, Any]] = [
    {
        "step": 1,
        "title": "위험 확인",
        "where": "그 자리에서",
        "one_per_screen": True,   # 명세 F-01: 한 화면에 질문 하나
        "items": [
            # [피드백 반영] 질문 위에 카테고리를 보여줘 왜 묻는지 바로 알 수 있게 한다.
            #   고속도로 여부 질문은 위험 확인에서 뺐다 (2차사고 위험 질문이 대신하고, 사고 장소는 2단계 T1에서 묻는다)
            _item("인명피해있음", "다친 사람이 있나요? (나, 동승자, 상대방 모두)", "danger",
                  category="인명피해 확인", reason="가장 먼저 사람이 무사한지 확인해요.",
                  hint="확실하지 않으면 체크하세요."),
            _item("화재위험있음", "차에서 연기가 나거나, 불꽃이 보이거나, 기름 냄새가 나나요?", "danger",
                  category="화재 위험 확인", reason="불이 날 수 있으면 다른 일보다 대피가 먼저예요.",
                  hint="확실하지 않으면 체크하세요."),
            _item("도로위에차량정차중", "사고 난 차가 차가 다니는 차로 위에 멈춰 서 있나요?", "danger",
                  category="2차사고 위험 확인", reason="뒤에서 오는 차에 또 부딪히는 사고를 막기 위해서예요.",
                  hint="고속도로·자동차전용도로라면 갓길에 서 있어도 체크하세요."),
        ],
    },
    {
        "step": 2,
        "title": "내 자리에서",
        "where": "내 차 / 안전한 곳",
        "start_timing": DisplayTiming.스텝2시작.value,
        "items": [
            _item("비상등켬", "비상등을 켰다", "action", importance="high"),
            _item("안전한곳대피함", "차 밖 안전한 곳(가드레일 밖·갓길 바깥)으로 피했다", "action",
                  show_if=_대피필요, importance="high"),
            _item("신고함", "필요한 신고(119·112)를 했다", "action",
                  show_if={"any": [{"field": "인명피해있음", "eq": True}, {"field": "화재위험있음", "eq": True}]},
                  importance="high"),
            _item("블랙박스있음", "차에 블랙박스가 있다", "condition"),
            _item("블랙박스보존함", "블랙박스 영상을 잠금하거나 따로 저장했다", "action",
                  show_if={"field": "블랙박스있음", "eq": True}, importance="normal"),
        ],
    },
    {
        "step": 3,
        "title": "상대에게 가서 한 번에",
        "where": "상대 차 앞",
        "start_timing": DisplayTiming.스텝3시작.value,
        # 상대종류를 먼저 고르고, '없음'이면 이 스텝의 나머지는 건너뛴다 (명세 3.4)
        "items": [
            _item("상대종류", "무엇과 부딪혔나요?", "select", options=[
                {"value": "차", "label": "다른 자동차"},
                {"value": "사람", "label": "사람(보행자)"},
                {"value": "이륜차", "label": "오토바이·자전거·킥보드"},
                {"value": "없음", "label": "상대 없음 (벽, 가드레일 등)"},
            ]),
            _item("상대도주함", "상대가 멈추지 않고 현장을 떠났다", "condition",
                  show_if={"field": "상대종류", "in": ["차", "이륜차"]},
                  answer_timing=DisplayTiming.응답즉시.value),
            # 도주한 경우 (명세 3.4: 3스텝이 '차량 정보 기록'으로 바뀜)
            _item("도주차량정보기록함", "도주 차량의 번호·차종·색상·떠난 방향을 적었다", "action",
                  show_if=_상대도주, importance="high"),
            # 상대와 만나는 경우: 출발 전 브리핑 후 다녀와서 체크
            _item("상대인적사항확보함", "이름·연락처·차량번호·보험사를 받았다", "action",
                  show_if=_상대대면, importance="high"),
            _item("상대차량촬영함", "상대 번호판과 두 차 부딪힌 부분을 찍었다", "action",
                  show_if=_상대대면, importance="high"),
            _item("상대방음주의심", "상대에게서 술 냄새가 나거나 말투·걸음이 이상했다", "condition",
                  show_if=_상대대면, answer_timing=DisplayTiming.응답즉시.value),
            _item("상대방정보제공거부", "상대가 인적사항을 알려주지 않았다", "condition", show_if=_상대대면),
            _item("상대방대인접수거부", "상대가 대인접수를 거부했다", "condition", show_if=_상대대면),
        ],
        "briefing": {
            "show_if": _상대대면,
            "title": "상대에게 가면 이것만 하고 오세요",
            "lines": [
                "이름 · 연락처 · 차량번호 · 보험사 받기",
                "상대 번호판 + 두 차 부딪힌 부분 사진",
                "술 냄새나 이상한 점이 있는지 보기",
            ],
            "highway_note": "고속도로라면 상대와는 가드레일 밖에서 만나고, 상대 차 사진은 안전할 때만 찍으세요.",
        },
    },
    {
        "step": 4,
        "title": "돌아와서",
        "where": "내 차 / 안전한 곳",
        "items": [
            _item("현장사진촬영함", "현장 전체 사진을 찍었다 (차량 위치·차선이 보이게)", "action", importance="high"),
            _item("보험처리원함", "보험으로 처리할 예정이다", "condition"),
            _item("보험접수함", "보험사에 사고 접수를 했다", "action",
                  show_if={"field": "보험처리원함", "eq": True}, importance="normal"),
        ],
    },
]

# 항목별 안내 (명세 3.3 위험 태그 + 3.5 하면 안 되는 것을 항목 단위로 묶음)
#   [피드백 반영] 위험 질문에 '예'를 하면 그 항목의 해야 할 일·하면 안 되는 것만 크게 보여준다.
#   같은 행동(field가 같은 것)은 여러 항목에 있어도 한 번만 체크하면 되고, 요약에서는 한 번만 나온다.
#   field가 있는 행동은 체크리스트 행동 항목과 같은 값이라, 여기서 체크하면 '내 자리에서'에 다시 나오지 않는다.
ITEM_GUIDE: Dict[str, Dict[str, Any]] = {
    "인명피해있음": {
        "tag": "injury", "label": "인명피해", "priority": 2, "emergency": True,
        "category": "인명피해 확인", "title": "다친 사람이 있어요",
        "actions": [
            {"text": "119에 신고하세요. 사람이 다친 사고는 경찰(112) 신고도 해야 해요.", "field": "신고함"},
        ],
        "dont_ids": ["move_injured"],
    },
    "화재위험있음": {
        "tag": "fire_risk", "label": "화재 위험", "priority": 1, "emergency": True,
        "category": "화재 위험 확인", "title": "불이 날 수 있어요",
        "actions": [
            {"text": "시동을 끄세요.", "field": "시동끔"},
            {"text": "차에서 멀리 떨어지세요.", "field": "안전한곳대피함"},
            {"text": "119에 신고하세요.", "field": "신고함"},
        ],
        "dont_ids": [],
    },
    "도로위에차량정차중": {
        "tag": "secondary_risk", "label": "2차사고 위험", "priority": 3, "emergency": True,
        # 기존 필드 사고장소=고속도로 / 추가사고위험 으로 들어와도 같은 태그로 본다
        "tag_when": {"any": [{"field": "도로위에차량정차중", "eq": True},
                             {"field": "사고장소", "eq": "고속도로"},
                             {"field": "추가사고위험", "eq": True}]},
        "category": "2차사고 위험 확인", "title": "뒤에서 오는 차를 조심해야 해요",
        "actions": [
            {"text": "비상등을 켜세요.", "field": "비상등켬"},
            {"text": "차 밖, 가드레일 밖이나 갓길 바깥으로 피하세요.", "field": "안전한곳대피함"},
            {"text": "삼각대·불꽃신호기는 안전이 확보될 때만 설치하세요.", "field": "고장표지설치함"},   # [2026-10-31] 조건부 안내, 일단 체크 가능하게 (추후 정리)
            {"text": "고속도로라면 한국도로공사(1588-2504)에도 알리세요.", "field": "도로공사신고함"},   # [2026-10-31] 조건부 안내, 일단 체크 가능하게 (추후 정리)
        ],
        "dont_ids": ["stay_in_car"],
    },
    # 3스텝에서 체크하는 순간 보여주는 항목 (응답즉시)
    "상대도주함": {
        "tag": "hit_and_run", "label": "도주", "priority": 4, "emergency": False,
        "tag_when": _상대도주,
        "category": "도주 차량", "title": "상대가 현장을 떠났어요",
        "actions": [
            {"text": "차량번호·차종·색상·떠난 방향을 바로 적으세요.", "field": "도주차량정보기록함"},
            {"text": "블랙박스 영상을 보존하세요.", "field": "블랙박스보존함"},
            {"text": "112에 신고하세요.", "field": "경찰신고함"},
        ],
        "dont_ids": ["chase_runaway"],
    },
    "상대방음주의심": {
        "tag": "dui_suspect", "label": "음주 의심", "priority": 5, "emergency": False,
        "category": "음주 의심", "title": "상대가 음주로 의심돼요",
        "actions": [
            {"text": "112에 신고하세요.", "field": "경찰신고함"},
        ],
        "dont_ids": ["settle_with_drunk"],
    },
}

# 결과 화면용 위험 태그 (항목별 안내에서 만든다)
DANGER_TAGS: List[Dict[str, Any]] = [
    {"id": g["tag"], "label": g["label"], "priority": g["priority"], "emergency": g["emergency"],
     "when": g.get("tag_when", {"field": field, "eq": True}),
     "actions": [a["text"] for a in g["actions"]]}
    for field, g in ITEM_GUIDE.items()
]


# ---------------------------------------------------------------------------
def _값(context: AccidentContext, field: str) -> Any:
    value = getattr(context, field, None)
    return value.value if hasattr(value, "value") else value


def 조건확인(cond: Cond, context: AccidentContext) -> bool:
    if cond is None:
        return True
    if "all" in cond:
        return all(조건확인(c, context) for c in cond["all"])
    if "any" in cond:
        return any(조건확인(c, context) for c in cond["any"])
    if "not" in cond:
        return not 조건확인(cond["not"], context)
    value = _값(context, cond["field"])
    if "eq" in cond:
        return value == cond["eq"]
    if "in" in cond:
        return value in cond["in"]
    raise ValueError(f"알 수 없는 조건: {cond}")


def 위험태그찾기(context: AccidentContext, 긴급만: bool = False) -> List[Dict[str, Any]]:
    tags = [t for t in DANGER_TAGS if 조건확인(t["when"], context) and (t["emergency"] or not 긴급만)]
    return [{"id": t["id"], "label": t["label"], "actions": t["actions"]}
            for t in sorted(tags, key=lambda t: t["priority"])]


def 놓친행동찾기(context: AccidentContext) -> List[Dict[str, str]]:
    """보이는(=지금 상황과 관련 있는) 행동 항목 중 체크하지 않은 것. 중요도 높은 것 먼저 (명세 F-03)."""
    missed = []
    for step in CHECKLIST_STEPS:
        for item in step["items"]:
            if item["kind"] != "action" or not 조건확인(item["show_if"], context):
                continue
            if not getattr(context, item["field"]):
                missed.append({"field": item["field"], "label": item["label"],
                               "importance": item.get("importance", "normal"), "step": step["step"]})
    return sorted(missed, key=lambda m: m["importance"] != "high")


def 체크리스트정의() -> Dict[str, Any]:
    return {
        "steps": CHECKLIST_STEPS,
        "banner": prohibition_rules.시작화면배너(),
        # 프론트엔드가 '내 자리에서'에서 이미 안내·체크한 행동을 숨길 때 쓴다
        "guide_fields": {f: [a["field"] for a in g["actions"] if a.get("field")] for f, g in ITEM_GUIDE.items()},
    }


def _행동(action: Dict[str, Any], context: AccidentContext) -> Dict[str, Any]:
    field = action.get("field")
    return {"text": action["text"], "field": field, "done": bool(field and getattr(context, field))}


def 항목안내(context: AccidentContext, field: str) -> Dict[str, Any]:
    """[피드백 반영] 위험 질문에 '예'를 한 직후(또는 도주·음주 체크 직후) 그 항목 하나의 안내만 크게 보여준다."""
    g = ITEM_GUIDE[field]
    return {
        "field": field,
        "category": g["category"],
        "title": g["title"],
        "해야할것": [_행동(a, context) for a in g["actions"]],
        "하면안되는것": prohibition_rules.금지행동_id로(context, g["dont_ids"]),
    }


def 위험확인요약(context: AccidentContext) -> Dict[str, Any]:
    """[피드백 반영] 위험 확인 → 내 자리에서 로 넘어갈 때 딱 한 번 보여주는 정리.
    여러 항목에 같은 행동(예: 119 신고)이 있어도 한 번만 나온다."""
    tags, actions, seen, dont_ids = [], [], set(), []
    for field, g in sorted(ITEM_GUIDE.items(), key=lambda kv: kv[1]["priority"]):   # 위험한 것부터
        if not g["emergency"] or not 조건확인(g.get("tag_when", {"field": field, "eq": True}), context):
            continue
        tags.append({"id": g["tag"], "label": g["label"], "priority": g["priority"]})
        for a in g["actions"]:
            key = a.get("field") or a["text"]
            if key not in seen:
                seen.add(key)
                actions.append(_행동(a, context))
            else:
                # 같은 행동이 또 나오면 설명이 더 자세한 문구 하나만 남긴다 (예: 119 신고 + 112 안내)
                i = next(i for i, x in enumerate(actions) if (x["field"] or x["text"]) == key)
                if len(a["text"]) > len(actions[i]["text"]):
                    actions[i] = _행동(a, context)
        dont_ids += [d for d in g["dont_ids"] if d not in dont_ids]
    return {
        "위험태그": tags,
        "해야할것": actions,
        "하면안되는것": prohibition_rules.금지행동_id로(context, dont_ids),
    }


def 시점안내(context: AccidentContext, 시점: DisplayTiming) -> Dict[str, Any]:
    """스텝이 바뀌는 순간 프론트엔드가 호출. 그 시점의 경고만 돌려준다.
    (긴급안내 시점은 위험확인요약 을, 응답즉시 시점은 항목안내 를 쓴다)"""
    if 시점 == DisplayTiming.긴급안내:
        return {"시점": 시점.value, **위험확인요약(context)}
    return {"시점": 시점.value, "하면안되는것": prohibition_rules.금지행동찾기(context, 시점)}


def 일차결과(context: AccidentContext) -> Dict[str, Any]:
    """1차 결과 화면: 해야 할 것 / 하면 안 되는 것 / 놓친 것 (명세 3.6)."""
    return {
        "위험태그": 위험태그찾기(context),
        "해야할것": en_rule_engine.추천행동찾기(context),
        "하면안되는것": prohibition_rules.금지행동찾기(context, DisplayTiming.결과),
        "놓친것": 놓친행동찾기(context),
        "다음단계가능": context.상대종류 == OtherPartyType.차,   # 2단계 유형 판정은 차대차만
    }
