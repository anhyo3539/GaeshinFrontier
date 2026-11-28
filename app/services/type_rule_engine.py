"""
2단계 사고 유형 판정 엔진. 명세 4.2 ~ 4.6 / F-02

룰은 app/rules/accident_type_rules.json 에 있고, 이 모듈은 해석만 한다.
새 유형이나 질문을 추가할 때는 JSON만 고치면 된다.

조건 문법
    {"q": "<질문·사실 id>", "eq": 값} / {"q": ..., "in": [...]}
    {"all": [...]} / {"any": [...]} / {"not": 조건}
답이 없는 id를 참조하면 그 조건은 거짓이다.
"""
from __future__ import annotations

import json
from pathlib import Path
from typing import Any, Optional

from app.domain.accident_context import AccidentContext
from app.domain.enums import OtherPartyType

RULES_PATH = Path(__file__).resolve().parent.parent / "rules" / "accident_type_rules.json"

Answers = dict[str, str]


class AmbiguousTypeError(Exception):
    """한 응답 조합이 사고 유형 두 개 이상에 걸릴 때. 룰 파일 오류다."""


class TypeRuleEngine:
    def __init__(self, rules: dict[str, Any]):
        self.rules = rules
        self.option_sets = rules.get("option_sets", {})
        self.questions = rules["questions"]
        self.question_ids = {q["id"] for q in self.questions}

    @classmethod
    def from_file(cls, path: Path | str = RULES_PATH) -> "TypeRuleEngine":
        with open(path, encoding="utf-8") as f:
            return cls(json.load(f))

    # ---------- 1단계 값 이어받기 ----------
    @staticmethod
    def carried_from(context: Optional[AccidentContext]) -> Answers:
        """1단계 답에서 다시 묻지 않을 값을 꺼낸다 (명세 4.2 '1단계에서 이어받는 값': 상대 종류, 사고 장소)."""
        if context is None:
            return {}
        carried: Answers = {}
        # [피드백 반영] 1단계에서 고속도로 질문을 뺐다. 기존 사고장소 값이 오면 T1 답으로 이어받고, 없으면 T1에서 묻는다
        place = {"고속도로": "highway", "일반도로": "road", "교차로": "intersection", "주차장": "parking_lot"}
        if context.사고장소 is not None:
            carried["place"] = place[context.사고장소.value]
        if context.상대종류 is not None:
            carried["other_party"] = context.상대종류.value
        return carried

    # ---------- 조건 ----------
    def check(self, cond: Optional[dict[str, Any]], answers: Answers) -> bool:
        if cond is None:
            return True
        if "all" in cond:
            return all(self.check(c, answers) for c in cond["all"])
        if "any" in cond:
            return any(self.check(c, answers) for c in cond["any"])
        if "not" in cond:
            return not self.check(cond["not"], answers)
        value = answers.get(cond["q"])
        if value is None:
            return False
        if "eq" in cond:
            return value == cond["eq"]
        if "in" in cond:
            return value in cond["in"]
        raise ValueError(f"알 수 없는 조건 형식: {cond}")

    def options(self, item: dict[str, Any]) -> list[dict[str, str]]:
        opts = item.get("options", "yn_unknown")
        return self.option_sets[opts] if isinstance(opts, str) else opts

    # ---------- 판정 질문 ----------
    def next_questions(self, answers: Answers) -> list[dict[str, Any]]:
        """지금 보여줄(보이는데 아직 답하지 않은) 판정 질문을 순서대로."""
        return [
            {"id": q["id"], "code": q.get("code"), "text": q["text"], "options": self.options(q)}
            for q in self.questions
            if q["id"] not in answers and self.check(q.get("show_if"), answers)
        ]

    def visible_answers(self, answers: Answers) -> Answers:
        """앞 답을 바꿔서 숨겨진 질문의 답은 버린다. 사실 질문 답·이어받은 값은 그대로 둔다."""
        cleaned = {k: v for k, v in answers.items() if k not in self.question_ids}
        for q in self.questions:
            if q["id"] in answers and self.check(q.get("show_if"), cleaned | answers):
                cleaned[q["id"]] = answers[q["id"]]
        return cleaned

    # ---------- 유형 ----------
    def matching_types(self, answers: Answers) -> list[dict[str, Any]]:
        return [t for t in self.rules["accident_types"] if self.check(t["when"], answers)]

    def accident_type(self, answers: Answers) -> Optional[dict[str, Any]]:
        matches = self.matching_types(answers)
        if len(matches) > 1:
            raise AmbiguousTypeError(f"유형이 여러 개 판정됨: {[t['id'] for t in matches]} / 응답: {answers}")
        return matches[0] if matches else None

    def type_by_id(self, type_id: str) -> Optional[dict[str, Any]]:
        return next((t for t in self.rules["accident_types"] if t["id"] == type_id), None)

    # ---------- 사실 질문과 조건별 과실 안내 ----------
    @staticmethod
    def _status(value: Optional[str], effects: dict[str, str]) -> tuple[str, Optional[str]]:
        if value is None:
            return "unanswered", None          # 아직 답 안 함
        if value == "unknown":
            return "needs_check", None         # 모름 → 증거로 확인 필요
        if value in effects:
            return "applies", effects[value]   # 해당됨 → 이런 변화가 있을 수 있음
        return "not_applicable", None          # 해당 안 됨

    def fault_guide(self, acc_type: dict[str, Any], answers: Answers) -> dict[str, Any]:
        guide = acc_type["fault_guide"]
        base, source = guide.get("base"), guide.get("base_source")
        for variant in guide.get("base_variants", []):
            if self.check(variant["when"], answers):
                base, source = variant["base"], variant["base_source"]
                break

        facts = []
        for f in guide.get("facts", []):
            if not self.check(f.get("show_if"), answers):
                continue
            status, effect = self._status(answers.get(f["fact"]), f["effects"])
            facts.append({
                "fact": f["fact"],
                "question": f["text"],
                "options": self.options(f),
                "answer": answers.get(f["fact"]),
                "status": status,
                "effect": effect,
                "possible_effects": f["effects"],
                "evidence": f["evidence"],
            })
        return {
            "base": base,
            "base_source": source,
            "todo": guide.get("todo"),
            "facts": facts,
            "disclaimer": "참고용 안내입니다. 실제 과실비율은 영상·현장 증거에 따라 보험사·분쟁심의위원회·법원이 정합니다.",
        }

    # ---------- AI에게 넘길 '내 사고 요약' [2026-10-31] ----------
    def _label(self, item: dict[str, Any], value: str) -> str:
        return next((o["label"] for o in self.options(item) if o["value"] == value), value)

    def case_summary(self, answers: Answers) -> dict[str, Any]:
        """판정 질문·사실 질문 답을 사람이 읽는 문장으로 정리한다. RAG 검색 문장과 AI 프롬프트에 쓴다."""
        answers = self.visible_answers(answers)
        lines = [f"{q['text']} → {self._label(q, answers[q['id']])}"
                 for q in self.questions if q["id"] in answers]
        summary: dict[str, Any] = {"lines": lines, "type": None, "rag_category": None,
                                   "base": None, "base_source": None, "facts": []}
        if self.next_questions(answers):
            return summary                       # 아직 판정 중
        try:
            acc_type = self.accident_type(answers)
        except AmbiguousTypeError:
            return summary
        if acc_type is None:
            summary["type"] = self.rules["fallback"]["label"]
            return summary
        guide = self.fault_guide(acc_type, answers)
        summary.update(type=acc_type["label"], rag_category=acc_type.get("rag_category"),
                       base=guide["base"], base_source=guide["base_source"])
        for f in guide["facts"]:
            if f["answer"] is None:
                continue
            summary["facts"].append({
                "question": f["question"],
                "answer": self._label(f, f["answer"]),
                "effect": f["effect"],          # 해당 안 되면 None, 모르면 None
                "needs_check": f["status"] == "needs_check",
            })
        return summary

    @staticmethod
    def summary_text(summary: dict[str, Any]) -> str:
        """검색용 한 덩어리 문장 (임베딩 검색에 쓴다)."""
        parts = []
        if summary.get("type"):
            parts.append(f"사고 유형: {summary['type']}.")
        parts += [line.split(" → ", 1)[1] for line in summary.get("lines", [])]
        parts += [f["question"] for f in summary.get("facts", []) if f.get("effect")]
        return " ".join(parts)

    def evaluate(self, answers: Answers) -> dict[str, Any]:
        answers = self.visible_answers(answers)
        other = answers.get("other_party")
        if other and other != OtherPartyType.차.value:
            return {"status": "out_of_scope", "message": self.rules["out_of_scope"].get(other, "")}

        # [2026-11-28] 지금까지 답한 판정 질문 (화면에서 'AI가 채운 답'을 보여주고 바꿀 수 있게)
        answered_questions = [{"id": q["id"], "code": q.get("code"), "text": q["text"],
                               "label": self._label(q, answers[q["id"]])}
                              for q in self.questions if q["id"] in answers]

        pending = self.next_questions(answers)
        if pending:
            return {"status": "asking", "next_question": pending[0], "answered": answers,
                    "answered_questions": answered_questions}

        acc_type = self.accident_type(answers)
        if acc_type is None:
            fb = self.rules["fallback"]
            return {"status": "unclassified",
                    "accident_type": {"id": fb["id"], "label": fb["label"]},
                    "message": fb["message"], "evidence": fb["evidence"],
                    "answered_questions": answered_questions}

        guide = self.fault_guide(acc_type, answers)
        # 위치별 조언: 유형의 position_from 답(없으면 my_position)으로 고른다
        position_key = answers.get(acc_type.get("position_from", "my_position"))
        position_advice: list[str] = acc_type.get("position_advice", {}).get(position_key, [])
        return {
            "status": "classified",
            "accident_type": {"id": acc_type["id"], "label": acc_type["label"],
                              "rag_category": acc_type.get("rag_category")},
            "fault_guide": guide,
            "next_fact": next((f for f in guide["facts"] if f["status"] == "unanswered"), None),
            "position_advice": position_advice,
            "evidence": acc_type["evidence"],
            "ask_insurer": acc_type["ask_insurer"],
            "answered_questions": answered_questions,
        }


type_engine = TypeRuleEngine.from_file()
