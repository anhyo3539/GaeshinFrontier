"""
정확도 평가: '손으로 질문에 답한 결과' vs 'AI에게 물어보기 결과'. 프로젝트 루트에서:  python scripts/eval_ai.py
  --no-ai : AI 대신 판례 검색 힌트(키 없을 때 동작)로 같은 비교 (비용 없음)
AI를 켜면 문장 수만큼 Claude API를 부른다 (20개 ≈ 200원 안팎).
결과는 data/eval_result.json 에 저장되고, 화면의 비교 카드가 이 숫자를 보여준다.
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import app.main  # noqa: E402,F401  (.env 의 API 키를 읽는다)
from app.services import ai_eval  # noqa: E402


def main():
    use_ai = "--no-ai" not in sys.argv
    print("평가 시작:", "손으로 vs AI" if use_ai else "손으로 vs 판례 검색 힌트(AI 없이)")
    s = ai_eval.run_eval(use_ai=use_ai, progress=print)
    n = s["accident_cases"]
    print()
    if use_ai and s["ai_used"] == 0:
        print("AI가 한 번도 불리지 않았어요: .env 의 ANTHROPIC_API_KEY, pip install anthropic, 잔액을 확인하세요.\n")
    print(f"손으로 한 결과와 같았던 수 (사고 문장 {n}개, 방식: {s['method']})")
    print(f"  유형          {s['type_ok']}/{n}")
    print(f"  기본 과실     {s['base_ok']}/{n}")
    print(f"  가감 요소까지 {s['effects_ok']}/{n}")
    print(f"  (AI 의견 유형 {s['ai_type_ok']}/{n})")
    print(f"걸러야 하는 글 {s['filter_ok']}/{s['filter_cases']}")
    print(f"AI가 손 답과 다르게 뽑은 답 {s['wrong_answers']}개, 글에 없는데 뽑은 답 {s['extra_answers']}개, 글에 없어 못 정한 질문 {s['missing']}개")
    print()
    print("다른 것:")
    for r in s["rows"]:
        if r["expected_type"] is None:
            if not r["filtered_ok"]:
                print(f"  {r['no']:>2}. 걸러야 하는데 AI가 {r['ai_type']}로 분류")
            continue
        if r["effects_ok"] and not r["wrong_answers"] and not r["error"]:
            continue
        parts = []
        if not r["type_ok"]:
            parts.append(f"유형 손={r['truth']['type']} AI={r['got']['type']}")
        elif not r["base_ok"]:
            parts.append(f"기본과실 손=[{r['truth']['base']}] AI=[{r['got']['base']}]")
        elif not r["effects_ok"]:
            parts.append(f"가감요소 손={r['truth']['effects']} AI={r['got']['effects']}")
        if r["wrong_answers"]:
            parts.append("다른 답 " + ", ".join(f"{k}: AI {v['ai']} / 손 {v['hand']}" for k, v in r["wrong_answers"].items()))
        if r["error"]:
            parts.append("오류 " + r["error"])
        print(f"  {r['no']:>2}. " + " | ".join(parts))
    ai_eval.save(s)
    print("\n저장:", ai_eval.RESULT_PATH)


if __name__ == "__main__":
    main()
