import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from app.services.ai_classifier import HINT_MIN_SCORE  # noqa: E402
from app.services.case_chunks import query_parts  # noqa: E402
from app.services.rag_service import rag_service  # noqa: E402

CASES_PATH = ROOT / "data" / "eval_cases.json"
OUT_PATH = ROOT / "data" / "search_check.json"


def check_case(c: dict) -> dict:
    text = c["text"]
    found = rag_service.find_cases(text)
    cards = found.get("similar_cases", [])[:3]
    top = [{"chart": k["chart_no"], "score": k["score"],
            "points": [p["text"] for p in k.get("matched_points", [])]} for k in cards]
    charts = [t["chart"] for t in top]
    expected = c.get("expected_chart")
    rank = charts.index(expected) + 1 if expected in charts else None

    sentences = []
    for part in query_parts([], text):
        best = rag_service.search_similar_cases([part], top_k=1)
        if best:
            sentences.append({"text": part, "chart": best[0]["chart_no"], "score": best[0]["score"]})

    return {"no": c["no"], "text": text, "expected": expected, "mode": found.get("search_mode"),
            "top": top, "rank": rank, "sentences": sentences}


def main():
    cases = json.loads(CASES_PATH.read_text(encoding="utf-8"))["cases"]
    rows = []
    for c in cases:
        r = check_case(c)
        rows.append(r)
        mark = "정답 없음" if r["expected"] is None else ("1등" if r["rank"] == 1 else
                                                          f"{r['rank']}등" if r["rank"] else "3등 밖")
        tops = ", ".join(f"{t['chart']} {round(t['score'] * 100)}%" for t in r["top"])
        print(f"{r['no']:>2}. [{mark}] 정답 {r['expected']} | 검색 {tops}")

    accident = [r for r in rows if r["expected"]]
    others = [r for r in rows if not r["expected"]]
    first = [r for r in accident if r["rank"] == 1]
    in_top3 = [r for r in accident if r["rank"]]
    right_scores = [r["top"][0]["score"] for r in first]
    wrong_scores = [r["top"][0]["score"] for r in accident if r["rank"] != 1 and r["top"]]
    other_scores = [r["top"][0]["score"] for r in others if r["top"]]

    print()
    print(f"사고 문장 {len(accident)}개 중 정답 도표가 1등 {len(first)}개, 3등 안 {len(in_top3)}개")
    if right_scores:
        print(f"1등이 맞았을 때 점수: 최저 {min(right_scores):.2f}, 최고 {max(right_scores):.2f}")
    if wrong_scores:
        print(f"1등이 틀렸을 때 점수: 최저 {min(wrong_scores):.2f}, 최고 {max(wrong_scores):.2f}")
    if other_scores:
        print(f"사고가 아닌 글의 1등 점수: {', '.join(f'{s:.2f}' for s in other_scores)}")
    hint_right = sum(1 for s in right_scores if s >= HINT_MIN_SCORE)
    hint_wrong = sum(1 for s in wrong_scores + other_scores if s >= HINT_MIN_SCORE)
    print(f"힌트 기준 {HINT_MIN_SCORE}: 맞는 힌트 {hint_right}개, 틀린 힌트 {hint_wrong}개")

    print()
    print("1등이 틀린 것 (문장별 1등 도표):")
    for r in accident:
        if r["rank"] == 1:
            continue
        print(f"  {r['no']:>2}. {r['text']}")
        for s in r["sentences"]:
            print(f"      - {s['chart']} {round(s['score'] * 100)}% : {s['text']}")
        if r["top"] and r["top"][0]["points"]:
            print(f"      근거로 잡힌 조각: {' / '.join(r['top'][0]['points'])}")

    OUT_PATH.write_text(json.dumps({"hint_min_score": HINT_MIN_SCORE, "rows": rows},
                                   ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"\n자세한 결과: {OUT_PATH}")


if __name__ == "__main__":
    main()
