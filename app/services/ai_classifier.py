"""
AI에게 물어보기: 사용자가 적은 상황으로 어떤 사고인지, 과실 기준이 어떻게 되는지 AI가 판단한다. [2026-11-28]
[2026-11-28 저녁] 손으로 하는 '사고 유형 확인'에 답을 미리 채우지 않는다. 두 결과를 따로 두고 화면에서 나란히 비교한다.

흐름 (RAG)
1. R: 적은 글로 비슷한 판례를 벡터 검색한다 (rag_service, 지금 쓰는 검색 그대로)
2. G: Claude 에게 [적은 글 + 1단계에서 이어받은 값 + 판정 질문 목록 + 사고 유형 목록 + 검색된 판례 + 그 판례의 실제 판결]를 주고
      ① 질문 답 (답마다 글의 근거 문구, 근거 없으면 'AI 추측')  ② 닮은 실제 판결 (닮은 점·다른 점)  을 JSON 으로 받는다
      근거 문구는 글에 실제로 있는지 코드가 확인한다. 판결 내용·비율은 판례 데이터 그대로 쓴다 (AI가 쓴 숫자 안 씀)
3. 코드 검사: 없는 질문 id·없는 선택지·'모르겠어요'·상대 종류(1단계 값)는 버린다.
   설명에 과실 비율 숫자가 들어가면 설명을 지운다 (비율은 규칙 판정 결과 화면에서만)
4. AI가 뽑은 답으로 규칙 엔진을 돌려 'AI 결과'(유형·기본 과실·가감 요소)를 만든다 (ai_outcome)
   → AI가 말한 유형과 그 답의 규칙 판정이 다르면 화면에 알려준다

API 키가 없거나(ANTHROPIC_API_KEY), anthropic 패키지가 없거나, 호출이 실패하면
→ 검색된 1번 판례만으로 '판례 기준 힌트'를 주고, 그 유형의 판정 조건 중 확실한 것만 미리 채운다.
   (이 경우 AI 설명은 없다. 화면은 멈추지 않는다)

AI에게 보내는 것: 사용자가 적은 글, 상대 종류·사고 장소(1단계), 질문·유형·판례 목록.
보내지 않는 것: 상대 차량번호·연락처, 사진, 위치, 그 밖의 1단계 기록.
"""
from __future__ import annotations

import json
import os
import re
from typing import Any, Callable, Optional

from app.domain.accident_context import AccidentContext
from app.services.type_rule_engine import type_engine

ANTHROPIC_MODEL = os.environ.get("ANTHROPIC_MODEL", "claude-haiku-4-5")
# 키 없이 판례 검색만으로 힌트를 줄 때, 1번 판례 비슷한 정도가 이보다 낮으면 힌트를 주지 않는다.
# 실제 모델(ko-sroberta)로 아직 측정하지 않은 값. 20개 테스트 문구 결과를 보고 맞춘다.
HINT_MIN_SCORE = float(os.environ.get("AI_HINT_MIN_SCORE", "0.4"))
DISCLAIMER = "AI가 적은 글만 보고 판단한 참고 결과예요. 실제 과실비율은 보험사·분쟁심의위원회·법원 판단에 따라 달라져요."

# 비율을 말하는 표현: "60:40", "60 대 40", "40%", "과실 30" 등
_RATIO_RE = re.compile(r"\d+\s*(?::|대)\s*\d+|\d+\s*%|\d+\s*퍼센트|과실\s*\d+")


# ---------------------------------------------------------------------------
# 질문·유형 목록 (프롬프트와 답 검사에 같이 쓴다)
# ---------------------------------------------------------------------------
def _catalog() -> dict[str, dict[str, Any]]:
    """미리 채울 수 있는 항목: 판정 질문(T1~T12) + 모든 유형의 사실 질문. id → {kind, text, options, show_if}"""
    items: dict[str, dict[str, Any]] = {}
    for q in type_engine.questions:
        items[q["id"]] = {"kind": "question", "code": q.get("code"), "text": q["text"],
                          "options": type_engine.options(q), "show_if": q.get("show_if")}
    for t in type_engine.rules["accident_types"]:
        for f in t["fault_guide"].get("facts", []):
            items.setdefault(f["fact"], {"kind": "fact", "code": None, "text": f["text"],
                                         "options": type_engine.options(f), "show_if": f.get("show_if"),
                                         "types": []})
            items[f["fact"]].setdefault("types", []).append(t["id"])
    return items


def clean_answers(raw: Any) -> dict[str, str]:
    """AI가 준 답에서 쓸 수 있는 것만 남긴다. 값은 "value" 또는 {"value": ..., "quote": ...} 둘 다 받는다."""
    if not isinstance(raw, dict):
        return {}
    catalog = _catalog()
    out: dict[str, str] = {}
    for key, value in raw.items():
        if isinstance(value, dict):
            value = value.get("value")
        item = catalog.get(str(key))
        if item is None or not isinstance(value, str):
            continue
        if value == "unknown":                       # 모르면 비워 둬야 그 질문을 다시 묻는다
            continue
        if value not in {o["value"] for o in item["options"]}:
            continue
        out[str(key)] = value
    return out


def answer_quotes(raw: Any, text: str, kept: dict[str, str]) -> dict[str, str]:
    """
    답마다 AI가 댄 근거 문구. 근거가 사용자 글에 실제로 있을 때만 인정한다 (띄어쓰기 무시).
    근거가 없거나 글에 없는 문구면 그 답은 'AI 추측'으로 본다 → 여기서 빠진다.
    """
    norm = lambda t: re.sub(r"\s+", "", str(t or ""))
    body = norm(text)
    out: dict[str, str] = {}
    if not isinstance(raw, dict):
        return out
    for key, value in raw.items():
        if key in kept and isinstance(value, dict):
            q = str(value.get("quote") or "").strip()
            if q and norm(q) in body:
                out[key] = q[:80]
    return out


def match_precedents(raw: Any, candidates: dict[str, dict]) -> list[dict]:
    """
    AI가 고른 판결 id(J1..)를 판례 데이터의 실제 판결로 바꾼다. 판결 내용·비율은 데이터 그대로 (AI가 쓴 숫자는 안 씀).
    닮은 점·다른 점 문구에 비율 숫자가 있으면 그 문구는 버린다. 없는 id 는 버린다. 최대 3개.
    """
    out: list[dict] = []
    if not isinstance(raw, list):
        return out
    seen = set()
    for p in raw:
        if not isinstance(p, dict):
            continue
        pid = str(p.get("id") or "")
        if pid not in candidates or pid in seen:
            continue
        seen.add(pid)
        clean = lambda xs: [strip_ratio(x)[:60] for x in (xs if isinstance(xs, list) else []) if strip_ratio(x)][:4]
        out.append({**candidates[pid], "similar": clean(p.get("similar")), "different": clean(p.get("different"))})
        if len(out) == 3:
            break
    return out


def precedent_candidates(cards: list[dict]) -> dict[str, dict]:
    """검색된 판례(도표) 1~3개의 실제 판결을 J1, J2.. 번호로. 프롬프트와 결과 매핑에 같이 쓴다."""
    out: dict[str, dict] = {}
    for c in cards[:3]:
        for rc in c.get("reference_cases", []):
            out[f"J{len(out) + 1}"] = {
                "chart_no": c.get("chart_no"), "chart_title": c.get("title"),
                "court": rc.get("court", ""), "date": rc.get("date", ""), "case_no": rc.get("case_no", ""),
                "result": rc.get("result", ""),
            }
    return out


def strip_ratio(text: Any) -> str:
    """설명에 과실 비율 숫자가 있으면 설명을 쓰지 않는다 (비율 단정 금지)."""
    text = str(text or "").strip()
    return "" if _RATIO_RE.search(text) else text[:400]


def parse_json(text: str) -> dict:
    """모델 답에서 JSON 객체 하나를 꺼낸다 (```json 감싸기 등 허용)."""
    start, end = text.find("{"), text.rfind("}")
    if start == -1 or end <= start:
        raise ValueError("AI 답에 JSON이 없어요")
    return json.loads(text[start:end + 1])


def hint_from_cases(cards: list[dict]) -> Optional[dict]:
    """
    키 없이 쓰는 힌트: 1번 판례의 유형(type_ids)을 보고, 그 유형들에 공통인 판정 조건(eq)만 미리 채운다.
    예) 차41-1 은 고속도로·일반도로 후방추돌 둘 다 → 공통인 '같은 방향 · 뒤를 받았다'만 채우고 장소는 묻는다.
    """
    if not cards:
        return None
    top = cards[0]
    if top.get("score") is None or top["score"] < HINT_MIN_SCORE:
        return None
    from app.services.rag_service import _load_cases
    src = _load_cases().get(top["case_id"], {})
    type_ids = src.get("type_ids", [])
    types = [t for t in (type_engine.type_by_id(i) for i in type_ids) if t]
    if not types:
        return None

    def eq_conds(cond: dict) -> dict[str, str]:
        out: dict[str, str] = {}
        for c in cond.get("all", [cond]):
            if "eq" in c and "q" in c:
                out[c["q"]] = c["eq"]
        return out

    common = eq_conds(types[0]["when"])
    for t in types[1:]:
        other = eq_conds(t["when"])
        common = {k: v for k, v in common.items() if other.get(k) == v}
    common.pop("other_party", None)                 # 상대 종류는 1단계 값만 쓴다
    return {
        "type_ids": [t["id"] for t in types],          # 후보 유형 (판례 하나가 여러 유형에 쓰이면 여러 개)
        "type_id": types[0]["id"] if len(types) == 1 else None,
        "type_label": types[0]["label"] if len(types) == 1 else " 또는 ".join(t["label"] for t in types),
        "answers": clean_answers(common),
        "chart_no": top.get("chart_no"),
        "score": top.get("score"),
    }


# ---------------------------------------------------------------------------
# 프롬프트
# ---------------------------------------------------------------------------
SYSTEM_PROMPT = """너는 자동차 사고 상황을 읽고 (1) 정해진 질문에 답하고 (2) 실제 판결과 비교하는 도우미다.
규칙 (1) 질문에 답하기:
- 글에 적혀 있거나 글에서 분명히 알 수 있는 답은 quote 에 그 근거가 된 글의 문구를 그대로 옮겨 적는다.
- 글에 직접 없지만 상황상 매우 그럴듯한 판정 질문(장소·방향 등)은 답하되 quote 를 빈 문자열로 둔다 (화면에 'AI 추측'으로 표시된다).
- 그럴듯하지도 않은 질문은 answers 에 넣지 않는다 ('unknown'도 넣지 않는다).
- 질문의 show_if 조건이 맞을 때만 그 질문이 나온다. 조건이 안 맞는 질문은 답하지 않는다.
- 선택지 value 만 쓴다. 목록에 없는 질문 id·값을 만들지 않는다.
- 과실 비율 숫자(예: 60:40, 30%)를 절대 말하지 않는다. 비율은 다른 화면에서 규칙으로 안내한다.
- 사고 유형 목록 중 어디에도 맞지 않거나 글만으로 정하기 어려우면 type_id 를 "unclear" 로 한다.
- 자동차 사고와 관계없는 글이면 type_id 를 "not_accident" 로 하고 answers 는 비운다.
- explanation 은 한국어 존댓말 한두 문장으로, 글의 어떤 부분 때문에 그 유형으로 봤는지 쓴다.
규칙 (2) 실제 판결과 비교하기:
- [실제 판결 후보] 중 사용자 상황과 사실관계가 가장 닮은 것을 닮은 순서로 최대 3개 고른다.
- similar 에는 닮은 점, different 에는 다른 점이나 글로는 알 수 없는 점을 짧은 구절로 쓴다 (각 4개 이하).
- 판결의 과실 비율 숫자는 쓰지 않는다 (화면에 판결 원문이 그대로 나온다). 판결 후보가 없으면 precedents 는 빈 목록.
반드시 아래 형식의 JSON 하나만 출력한다.
{"type_id": "...", "confidence": "high|medium|low", "explanation": "...",
 "answers": {"질문id": {"value": "선택지 value", "quote": "근거 문구 또는 빈 문자열"}},
 "precedents": [{"id": "J1", "similar": ["..."], "different": ["..."]}]}"""


def build_user_prompt(text: str, carried: dict[str, str], cards: list[dict],
                      judgments: Optional[dict[str, dict]] = None) -> str:
    catalog = _catalog()
    q_lines = []
    for qid, item in catalog.items():
        opts = ", ".join(f'{o["value"]}={o["label"]}' for o in item["options"])
        cond = f' (show_if: {json.dumps(item["show_if"], ensure_ascii=False)})' if item.get("show_if") else ""
        scope = f' [사실 질문: {", ".join(item["types"])} 유형일 때]' if item["kind"] == "fact" else " [판정 질문]"
        q_lines.append(f'- {qid}: {item["text"]}{scope} 선택지: {opts}{cond}')
    t_lines = [f'- {t["id"]}: {t["label"]} (조건: {json.dumps(t["when"], ensure_ascii=False)})'
               for t in type_engine.rules["accident_types"]]
    c_lines = [f'- 도표 {c.get("chart_no")} {c.get("title")}: {c.get("summary", "")}' for c in cards[:3]]
    carried_txt = ", ".join(f"{k}={v}" for k, v in carried.items()) or "없음"
    j_lines = [f'- {jid}: {j["court"]} {j["date"]} {j["case_no"]} (도표 {j["chart_no"]}) — {j["result"]}'
               for jid, j in (judgments or {}).items()]
    return f"""[사용자가 적은 사고 상황]
{text}

[1단계에서 이미 확인한 값] (그대로 사실로 본다)
{carried_txt}

[사고 유형 목록] (조건의 q 는 질문 id)
{chr(10).join(t_lines)}

[질문 목록]
{chr(10).join(q_lines)}

[비슷한 판례 검색 결과] (참고용. 글과 다르면 글을 따른다)
{chr(10).join(c_lines) or "- 없음"}

[실제 판결 후보] (id: 법원 날짜 사건번호 — 사실관계 → 결과)
{chr(10).join(j_lines) or "- 없음"}
"""


# ---------------------------------------------------------------------------
# AI 결과 (손으로 한 결과와 섞지 않고 따로 보여주는 결과) [2026-11-28 저녁]
# ---------------------------------------------------------------------------
def ai_outcome(answers: dict[str, str], ai_type_id: Optional[str] = None) -> dict:
    """
    AI가 글에서 뽑은 답만으로 낸 결과. 유형은 규칙 조건으로 하나로 정해지면 그것(decided_by=rule),
    글에 정보가 모자라 규칙으로 못 정하면 AI가 말한 유형(decided_by=ai). 과실 안내는 그 유형의 규칙 그대로.
    """
    answers = type_engine.visible_answers(answers)
    matches = type_engine.matching_types(answers)
    acc, decided_by = (matches[0], "rule") if len(matches) == 1 else (type_engine.type_by_id(ai_type_id or ""), "ai")
    missing = [q["text"] for q in type_engine.next_questions(answers)]
    if acc is None:
        return {"type": None, "decided_by": None, "base": None, "base_source": None, "effects": [], "missing": missing}
    g = type_engine.fault_guide(acc, answers)
    return {
        "type": {"id": acc["id"], "label": acc["label"]},
        "decided_by": decided_by,
        "base": g["base"], "base_source": g["base_source"],
        "effects": [{"fact": f["fact"], "question": f["question"], "effect": f["effect"]}
                    for f in g["facts"] if f["status"] == "applies"],
        "missing": missing,                       # 글에 없어서 AI가 답하지 못한 판정 질문
    }


# ---------------------------------------------------------------------------
# 서비스
# ---------------------------------------------------------------------------
class AiClassifier:
    def __init__(self):
        # 테스트에서 가짜 함수를 끼울 수 있게: llm(system, user) -> str
        self.llm: Optional[Callable[[str, str], str]] = None
        self._client = None

    def _call_claude(self, system: str, user: str) -> str:
        if not os.environ.get("ANTHROPIC_API_KEY"):
            raise RuntimeError("API 키가 없어요 (.env 에 ANTHROPIC_API_KEY)")
        if self._client is None:
            try:
                import anthropic
            except ImportError as e:
                raise RuntimeError("anthropic 패키지가 없어요 (pip install anthropic)") from e
            self._client = anthropic.Anthropic(timeout=30.0)
        msg = self._client.messages.create(
            model=ANTHROPIC_MODEL, max_tokens=800, system=system,
            messages=[{"role": "user", "content": user}],
        )
        return "".join(b.text for b in msg.content if hasattr(b, "text"))

    def ai_available(self) -> bool:
        return self.llm is not None or bool(os.environ.get("ANTHROPIC_API_KEY"))

    def classify(self, text: str, context: Optional[AccidentContext] = None) -> dict:
        from app.services.rag_service import rag_service
        warnings: list[str] = []
        text = (text or "").strip()
        carried = type_engine.carried_from(context)

        # 1) R: 비슷한 판례
        search = rag_service.find_cases(text)
        cards = search.get("similar_cases", [])[:3] if search.get("search_mode") == "vector" else []
        warnings += search.get("warnings", [])

        # 2) G: AI 판단 (실패하면 판례 힌트로)
        mode, ai, precedents = "search_only", None, []
        judgments = precedent_candidates(cards)
        if self.ai_available():
            try:
                raw = (self.llm or self._call_claude)(SYSTEM_PROMPT, build_user_prompt(text, carried, cards, judgments))
                data = parse_json(raw)
                type_id = str(data.get("type_id") or "")
                acc = type_engine.type_by_id(type_id)
                ai = {
                    "type_id": acc["id"] if acc else (type_id if type_id in ("unclear", "not_accident") else "unclear"),
                    "type_label": acc["label"] if acc else None,
                    "confidence": data.get("confidence") if data.get("confidence") in ("high", "medium", "low") else "low",
                    "explanation": strip_ratio(data.get("explanation")),
                    "answers": clean_answers(data.get("answers")),
                }
                ai["quotes"] = answer_quotes(data.get("answers"), text, ai["answers"])
                if ai["type_id"] == "not_accident":
                    ai["answers"], ai["quotes"] = {}, {}
                else:
                    precedents = match_precedents(data.get("precedents"), judgments)
                mode = "ai"
            except Exception as e:
                warnings.append(f"AI 판단을 하지 못해서 판례 검색 결과로만 알려줘요 ({type(e).__name__}: {str(e)[:120]})")
        else:
            warnings.append("AI 키가 설정되지 않아서 판례 검색 결과로만 알려줘요.")

        if ai is None:
            hint = hint_from_cases(cards)
            if hint:
                ai = {"type_id": hint["type_id"] or "unclear", "type_label": hint["type_label"],
                      "confidence": "low",
                      "explanation": f"적은 글이 판례 도표 {hint['chart_no']}와 가장 비슷해요.",
                      "answers": hint["answers"], "quotes": {}}

        # 3) 규칙 엔진으로 다시 판정 (1단계 상대 종류는 1단계 값 우선)
        prefill = dict(ai["answers"]) if ai else {}
        answers = carried | prefill
        if "other_party" in carried:
            answers["other_party"] = carried["other_party"]
        rule = type_engine.evaluate(answers)
        rule_type = rule.get("accident_type") if rule["status"] in ("classified", "unclassified") else None
        if rule["status"] == "asking":
            # 유형은 정해졌는데 위치 질문(앞차/뒤차 등)만 남은 경우도 유형을 보여준다
            matches = type_engine.matching_types(type_engine.visible_answers(answers))
            if len(matches) == 1:
                rule_type = {"id": matches[0]["id"], "label": matches[0]["label"]}
        agree = None
        if ai and ai["type_id"] not in ("unclear", "not_accident") and rule_type and rule_type["id"] != "unclassified":
            agree = rule_type["id"] == ai["type_id"]

        catalog = _catalog()
        kept = type_engine.visible_answers(answers)          # 앞 답 때문에 안 나오는 질문의 답은 버려진다
        prefill_list = [
            {"id": k, "kind": catalog[k]["kind"], "text": catalog[k]["text"],
             "value": v, "label": type_engine._label(catalog[k], v),
             "quote": (ai or {}).get("quotes", {}).get(k),           # 근거 문구 (글에 실제로 있는 것만)
             "guessed": k not in (ai or {}).get("quotes", {})}       # 근거 없음 → AI 추측
            for k, v in prefill.items() if k in kept
        ]
        result = ai_outcome(answers, ai["type_id"] if ai else None) if ai and ai["type_id"] != "not_accident" else None
        return {
            "mode": mode,                                   # ai / search_only
            "ai_result": result,                            # AI가 판단한 결과 (유형·기본 과실·가감 요소). 손 결과와 따로 보여줌
            "precedents": precedents,                       # AI가 고른 닮은 실제 판결 (판결 내용은 데이터 그대로)
            "ai": ai,                                       # AI(또는 판례) 의견. 없으면 None
            "prefill": prefill_list,                        # 미리 채운 답 (화면에서 확인)
            "prefill_answers": {p["id"]: p["value"] for p in prefill_list},
            "rule": {"status": rule["status"],
                     "type": rule_type,
                     "next_question": rule.get("next_question")},
            "agree": agree,                                 # AI 유형 == 규칙 판정? (판정 끝났을 때만)
            "similar_cases": cards,
            "warnings": warnings,
            "disclaimer": DISCLAIMER,
        }


ai_classifier = AiClassifier()
