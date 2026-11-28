"""
정확도 평가: '손으로 질문에 답한 결과' vs 'AI에게 물어보기 결과' [2026-11-28]
실행: python scripts/eval_ai.py  → data/eval_result.json
화면의 비교 카드가 이 결과로 "AI 결과가 손으로 한 결과와 같았던 비율"을 보여준다 (믿을지는 사용자가 판단).

data/eval_cases.json 의 문장(직접 만든 20개)마다
  손으로 : manual_answers (그 상황을 겪은 사람이 사고 유형 확인 질문에 누를 답) → 규칙 엔진 결과
  AI     : 글을 AI에게 물어보기 → AI가 뽑은 답만으로 낸 결과 (ai_classifier.ai_outcome, 화면과 같은 계산)
두 결과를 비교한다.

지표 (사고 문장 18개 기준. 걸러야 하는 글 2개는 따로)
  ai_type_ok    : AI가 말한 유형이 정답 유형과 같은가 (AI 의견 자체)
  type_ok       : AI 결과의 유형이 손 결과와 같은가
  base_ok       : 기본 과실 기준(도표·상황별 비율)이 같은가
  effects_ok    : 해당된다고 나온 가감 요소까지 같은가 (= 과실 안내 전체가 같은가)
  wrong_answers : AI가 손 답과 다르게 뽑은 답 / extra_answers: 글에 없는데 뽑은 답 / missing: 글에 없어 못 정한 질문
걸러야 하는 글: AI가 7개 유형으로 분류하지 않았으면 맞음

--no-ai 로 돌리면 AI 대신 '판례 검색 힌트(키 없을 때 동작)'로 같은 비교를 한다.
"""
from __future__ import annotations

import json
from datetime import datetime
from pathlib import Path
from typing import Callable, Optional

from app.domain.accident_context import AccidentContext
from app.services import ai_classifier as ac
from app.services.type_rule_engine import type_engine

BASE_DIR = Path(__file__).resolve().parent.parent.parent
CASES_PATH = BASE_DIR / "data" / "eval_cases.json"
RESULT_PATH = BASE_DIR / "data" / "eval_result.json"
NONE_TYPES = (None, "unclear", "not_accident")


def load_cases() -> list[dict]:
    return json.loads(CASES_PATH.read_text(encoding="utf-8"))["cases"]


def _outcome(answers: dict) -> dict:
    """규칙 엔진 결과 중 비교할 것: 유형, 기본 과실 기준, 해당된 가감 요소."""
    r = type_engine.evaluate(answers)
    if r["status"] != "classified":
        return {"status": r["status"], "type": (r.get("accident_type") or {}).get("id"), "base": None, "effects": []}
    g = r["fault_guide"]
    return {"status": "classified", "type": r["accident_type"]["id"],
            "base": f'{g["base_source"]} | {g["base"]}',
            "effects": sorted(f["fact"] for f in g["facts"] if f["status"] == "applies")}


def run_eval(use_ai: bool = True, progress: Optional[Callable[[str], None]] = None) -> dict:
    clf = ac.ai_classifier
    saved_llm = clf.llm
    if not use_ai:
        clf.llm = lambda s, u: (_ for _ in ()).throw(RuntimeError("평가: AI 끔"))
    rows = []
    try:
        for c in load_cases():
            ctx = AccidentContext(**c.get("context", {}))
            carried = type_engine.carried_from(ctx)
            manual = c.get("manual_answers", {})
            exp_type = c.get("expected_type")

            r = clf.classify(c["text"], ctx)
            ai = r["ai"] or {}
            used_ai = r["mode"] == "ai"
            prefill = r["prefill_answers"]
            row = {"no": c["no"], "text": c["text"], "expected_type": exp_type,
                   "mode": r["mode"], "ai_type": ai.get("type_id"), "confidence": ai.get("confidence"),
                   "error": None if used_ai or not use_ai else "; ".join(r["warnings"])[:200]}

            if exp_type is None:
                row["filtered_ok"] = row["ai_type"] in NONE_TYPES
            else:
                truth = _outcome(carried | manual)
                res = r.get("ai_result") or {}
                got = {"type": (res.get("type") or {}).get("id"),
                       "base": f'{res["base_source"]} | {res["base"]}' if res.get("base") else None,
                       "effects": sorted(e["fact"] for e in res.get("effects", []))}
                row.update({
                    "ai_type_ok": row["ai_type"] == exp_type,
                    "type_ok": got["type"] == truth["type"],
                    "base_ok": got["base"] == truth["base"],
                    "effects_ok": got["type"] == truth["type"] and got["base"] == truth["base"] and got["effects"] == truth["effects"],
                    "decided_by": res.get("decided_by"),
                    "truth": truth, "got": got,
                    "wrong_answers": {k: {"ai": v, "hand": manual[k]} for k, v in prefill.items()
                                      if k in manual and manual[k] != v},
                    "extra_answers": {k: v for k, v in prefill.items() if k not in manual},
                    "missing": res.get("missing", []),
                })
            rows.append(row)
            if progress:
                if exp_type is None:
                    progress(f'{c["no"]:>2}. 걸러내기 {"O" if row["filtered_ok"] else "X"}  (AI: {row["ai_type"]})')
                else:
                    mark = lambda b: "O" if b else "X"
                    progress(f'{c["no"]:>2}. 유형 {mark(row["type_ok"])}  기본과실 {mark(row["base_ok"])}  '
                             f'가감요소까지 {mark(row["effects_ok"])}'
                             + (f'  [{row["error"]}]' if row["error"] else ""))
    finally:
        clf.llm = saved_llm

    acc = [x for x in rows if x["expected_type"]]
    flt = [x for x in rows if not x["expected_type"]]
    n = len(acc)
    return {
        "measured_at": datetime.now().strftime("%Y-%m-%d %H:%M"),
        "method": "AI" if use_ai else "판례 검색 힌트(AI 없이)",
        "model": ac.ANTHROPIC_MODEL if use_ai else None,
        "accident_cases": n,
        "ai_used": sum(1 for x in rows if x["mode"] == "ai"),
        "ai_type_ok": sum(x["ai_type_ok"] for x in acc),
        "type_ok": sum(x["type_ok"] for x in acc),
        "base_ok": sum(x["base_ok"] for x in acc),
        "effects_ok": sum(x["effects_ok"] for x in acc),
        "wrong_answers": sum(len(x["wrong_answers"]) for x in acc),
        "extra_answers": sum(len(x["extra_answers"]) for x in acc),
        "missing": sum(len(x["missing"]) for x in acc),
        "filter_cases": len(flt),
        "filter_ok": sum(x["filtered_ok"] for x in flt),
        "rows": rows,
    }


def save(summary: dict, path: Optional[Path] = None) -> None:
    (path or RESULT_PATH).write_text(json.dumps(summary, ensure_ascii=False, indent=1), encoding="utf-8")


def load_summary(path: Optional[Path] = None) -> Optional[dict]:
    """화면 비교 카드용 요약 (문장별 결과 rows 는 뺀다)."""
    try:
        data = json.loads((path or RESULT_PATH).read_text(encoding="utf-8"))
    except Exception:
        return None
    data.pop("rows", None)
    return data
