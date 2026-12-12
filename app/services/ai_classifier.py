from __future__ import annotations

import json
import logging
import os
import re
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from typing import Any, Callable, Optional

from app.domain.accident_context import AccidentContext
from app.services.type_rule_engine import type_engine

log = logging.getLogger("uvicorn.error")

ANTHROPIC_MODEL = os.environ.get("ANTHROPIC_MODEL", "claude-haiku-4-5")
HINT_MIN_SCORE = float(os.environ.get("AI_HINT_MIN_SCORE", "0.4"))
DEFAULT_SAMPLES = 1
MAX_SAMPLES = 5
DISCLAIMER = "AI가 적은 글만 보고 판단한 참고 결과예요. 실제 과실비율은 보험사·분쟁심의위원회·법원 판단에 따라 달라져요."

_RATIO_RE = re.compile(r"\d+\s*(?::|대)\s*\d+|\d+\s*%|\d+\s*퍼센트|과실\s*\d+")


def _catalog() -> dict[str, dict[str, Any]]:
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
        if value == "unknown":
            continue
        if value not in {o["value"] for o in item["options"]}:
            continue
        out[str(key)] = value
    return out


def answer_quotes(raw: Any, text: str, kept: dict[str, str]) -> dict[str, str]:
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
    text = str(text or "").strip()
    return "" if _RATIO_RE.search(text) else text[:400]


def parse_json(text: str) -> dict:
    start, end = text.find("{"), text.rfind("}")
    if start == -1 or end <= start:
        raise ValueError("AI 답에 JSON이 없어요")
    return json.loads(text[start:end + 1])


def hint_from_cases(cards: list[dict]) -> Optional[dict]:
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
    common.pop("other_party", None)
    return {
        "type_ids": [t["id"] for t in types],
        "type_id": types[0]["id"] if len(types) == 1 else None,
        "type_label": types[0]["label"] if len(types) == 1 else " 또는 ".join(t["label"] for t in types),
        "answers": clean_answers(common),
        "chart_no": top.get("chart_no"),
        "score": top.get("score"),
    }


SYSTEM_PROMPT = """너는 자동차 사고 상황을 읽고 (1) 정해진 질문에 답하고 (2) 실제 판결과 비교하는 도우미다.
규칙 (1) 질문에 답하기:
- 글에 적혀 있거나 글에서 분명히 알 수 있는 답은 quote 에 그 근거가 된 글의 문구를 그대로 옮겨 적는다.
- 글에 직접 없지만 상황상 매우 그럴듯한 판정 질문(장소·방향 등)은 답하되 quote 를 빈 문자열로 둔다 (화면에 'AI 추측'으로 표시된다).
- 그럴듯하지도 않은 질문은 answers 에 넣지 않는다 ('unknown'도 넣지 않는다).
- 판정 질문뿐 아니라, 고른 유형의 사실 질문도 글에서 알 수 있으면 빠짐없이 답한다. 사실 질문 답에 따라 기본 과실 기준이 바뀐다.
- 질문의 '앞차'는 뒤에서 받힌 차, '뒤차'는 앞차를 받은 차다. 사용자가 받힌 쪽이면 질문 속 '앞차'는 사용자 차다.
  예) "고장 나서 서 있었는데 뒤차가 받았다" → my_position=front, front_was_stopped=yes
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


def ai_outcome(answers: dict[str, str], ai_type_id: Optional[str] = None) -> dict:
    answers = type_engine.visible_answers(answers)
    matches = type_engine.matching_types(answers)
    acc, decided_by = (matches[0], "rule") if len(matches) == 1 else (type_engine.type_by_id(ai_type_id or ""), "ai")
    missing = [q["text"] for q in type_engine.next_questions(answers)]
    if acc is None:
        return {"type": None, "decided_by": None, "base": None, "base_source": None, "effects": [], "missing": missing}
    g = type_engine.fault_guide(acc, answers)
    switch_ids = {v["when"]["q"] for v in acc["fault_guide"].get("base_variants", []) if "q" in v.get("when", {})}
    for f in g["facts"]:
        if f["fact"] in switch_ids and f["answer"] is None:
            missing.append(f'{f["question"]} (답에 따라 기본 과실이 달라져요)')
    return {
        "type": {"id": acc["id"], "label": acc["label"]},
        "decided_by": decided_by,
        "base": g["base"], "base_source": g["base_source"],
        "effects": [{"fact": f["fact"], "question": f["question"], "effect": f["effect"]}
                    for f in g["facts"] if f["status"] == "applies"],
        "missing": missing,
    }


def read_run(data: dict, text: str, judgments: dict[str, dict]) -> dict:
    type_id = str(data.get("type_id") or "")
    acc = type_engine.type_by_id(type_id)
    tid = acc["id"] if acc else (type_id if type_id in ("unclear", "not_accident") else "unclear")
    answers = clean_answers(data.get("answers"))
    quotes = answer_quotes(data.get("answers"), text, answers)
    if tid == "not_accident":
        answers, quotes = {}, {}
    return {
        "type_id": tid,
        "confidence": data.get("confidence") if data.get("confidence") in ("high", "medium", "low") else "low",
        "explanation": strip_ratio(data.get("explanation")),
        "answers": answers,
        "quotes": quotes,
        "precedents": [] if tid == "not_accident" else match_precedents(data.get("precedents"), judgments),
    }


def vote_runs(runs: list[dict]) -> dict:
    n = len(runs)
    need = n // 2 + 1
    top_type, type_votes = Counter(r["type_id"] for r in runs).most_common(1)[0]
    type_id = top_type if type_votes >= need else "unclear"

    keys = sorted({k for r in runs for k in r["answers"]})
    answers: dict[str, str] = {}
    quotes: dict[str, str] = {}
    votes: dict[str, int] = {}
    if type_id != "not_accident":
        for k in keys:
            value, count = Counter(r["answers"].get(k) for r in runs).most_common(1)[0]
            if value is None or count < need:
                continue
            answers[k], votes[k] = value, count
            q = next((r["quotes"][k] for r in runs if r["answers"].get(k) == value and k in r["quotes"]), None)
            if q:
                quotes[k] = q
    split = [k for k in keys if votes.get(k, 0) < n]

    seen: dict[str, dict] = {}
    count: Counter = Counter()
    for r in runs:
        for p in r["precedents"]:
            count[p["case_no"] or p["result"]] += 1
            seen.setdefault(p["case_no"] or p["result"], p)
    precedents = [p for key, p in seen.items() if count[key] >= need][:3] if type_id != "not_accident" else []

    if n == 1:
        confidence = runs[0]["confidence"]
    elif type_votes == n and not split:
        confidence = "high"
    elif type_votes == n:
        confidence = "medium"
    else:
        confidence = "low"
    explanation = next((r["explanation"] for r in runs if r["type_id"] == type_id), "")
    acc = type_engine.type_by_id(type_id)
    return {
        "type_id": type_id,
        "type_label": acc["label"] if acc else None,
        "confidence": confidence,
        "explanation": explanation,
        "answers": answers,
        "quotes": quotes,
        "samples": n,
        "type_votes": type_votes,
        "answer_votes": votes,
        "split": split,
        "precedents": precedents,
    }


class AiClassifier:
    def __init__(self):
        self.llm: Optional[Callable[[str, str], str]] = None
        self._client = None
        self.samples: Optional[int] = None

    def sample_count(self) -> int:
        try:
            n = int(self.samples or os.environ.get("AI_SAMPLES", DEFAULT_SAMPLES))
        except ValueError:
            n = DEFAULT_SAMPLES
        return max(1, min(MAX_SAMPLES, n))

    def _ask_many(self, system: str, user: str, n: int) -> tuple[list[str], list[Exception]]:
        call = self.llm or self._call_claude
        raws: list[str] = []
        errors: list[Exception] = []
        with ThreadPoolExecutor(max_workers=n) as pool:
            for f in [pool.submit(call, system, user) for _ in range(n)]:
                try:
                    raws.append(f.result())
                except Exception as e:
                    errors.append(e)
        return raws, errors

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
            model=ANTHROPIC_MODEL, max_tokens=1200, system=system,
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

        search = rag_service.find_cases(text)
        cards = search.get("similar_cases", [])[:3] if search.get("search_mode") == "vector" else []
        warnings += search.get("warnings", [])

        mode, ai, precedents = "search_only", None, []
        judgments = precedent_candidates(cards)
        if self.ai_available():
            try:
                n = self.sample_count()
                raws, errors = self._ask_many(SYSTEM_PROMPT, build_user_prompt(text, carried, cards, judgments), n)
                runs = []
                for raw in raws:
                    try:
                        runs.append(read_run(parse_json(raw), text, judgments))
                    except Exception as e:
                        errors.append(e)
                if not runs:
                    raise errors[0]
                if errors:
                    warnings.append(f"AI에게 {n}번 물어서 {len(runs)}번만 답을 받았어요")
                ai = vote_runs(runs)
                precedents = ai.pop("precedents")
                log.info("AI 응답 %d/%d번: type=%s (%d표), 답 %d개, 갈린 칸 %d개", len(runs), n, ai["type_id"],
                         ai["type_votes"], len(ai["answers"]), len(ai["split"]))
                mode = "ai"
            except Exception as e:
                log.warning("AI 호출 실패: %s: %s", type(e).__name__, str(e)[:300])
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

        prefill = dict(ai["answers"]) if ai else {}
        answers = carried | prefill
        if "other_party" in carried:
            answers["other_party"] = carried["other_party"]
        rule = type_engine.evaluate(answers)
        rule_type = rule.get("accident_type") if rule["status"] in ("classified", "unclassified") else None
        if rule["status"] == "asking":
            matches = type_engine.matching_types(type_engine.visible_answers(answers))
            if len(matches) == 1:
                rule_type = {"id": matches[0]["id"], "label": matches[0]["label"]}
        agree = None
        if ai and ai["type_id"] not in ("unclear", "not_accident") and rule_type and rule_type["id"] != "unclassified":
            agree = rule_type["id"] == ai["type_id"]

        catalog = _catalog()
        kept = type_engine.visible_answers(answers)
        prefill_list = [
            {"id": k, "kind": catalog[k]["kind"], "text": catalog[k]["text"],
             "value": v, "label": type_engine._label(catalog[k], v),
             "quote": (ai or {}).get("quotes", {}).get(k),
             "guessed": k not in (ai or {}).get("quotes", {}),
             "votes": (ai or {}).get("answer_votes", {}).get(k),
             "samples": (ai or {}).get("samples")}
            for k, v in prefill.items() if k in kept
        ]
        result = ai_outcome(answers, ai["type_id"] if ai else None) if ai and ai["type_id"] != "not_accident" else None
        return {
            "mode": mode,
            "ai_result": result,
            "precedents": precedents,
            "ai": ai,
            "prefill": prefill_list,
            "prefill_answers": {p["id"]: p["value"] for p in prefill_list},
            "rule": {"status": rule["status"],
                     "type": rule_type,
                     "next_question": rule.get("next_question")},
            "agree": agree,
            "similar_cases": cards,
            "warnings": warnings,
            "disclaimer": DISCLAIMER,
        }


ai_classifier = AiClassifier()
