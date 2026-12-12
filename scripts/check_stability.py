import json
import sys
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

import app.main  # noqa: E402,F401
from app.domain.accident_context import AccidentContext  # noqa: E402
from app.services import ai_eval  # noqa: E402
from app.services.ai_classifier import ai_classifier  # noqa: E402

DEFAULT_CASES = [1, 2, 5, 9, 13]
DEFAULT_REPEAT = 5


def option(name: str, default: int) -> int:
    if name in sys.argv:
        return int(sys.argv[sys.argv.index(name) + 1])
    return default


def case_numbers() -> list[int]:
    nums, skip = [], False
    for a in sys.argv[1:]:
        if skip:
            skip = False
            continue
        if a.startswith("--"):
            skip = True
            continue
        nums.append(int(a))
    return nums or DEFAULT_CASES


def outcome(r: dict) -> str:
    res = r.get("ai_result") or {}
    if r["mode"] != "ai":
        return "AI 실패"
    t = (res.get("type") or {}).get("label") or (r.get("ai") or {}).get("type_id")
    base = res.get("base") or "-"
    effects = ", ".join(sorted(e["fact"] for e in res.get("effects", []))) or "없음"
    return f"{t} | {base} | 가감 {effects}"


def main():
    ai_classifier.samples = option("--samples", 0) or None
    n = ai_classifier.sample_count()
    repeat = option("--repeat", DEFAULT_REPEAT)
    cases = {c["no"]: c for c in ai_eval.load_cases()}
    nums = case_numbers()
    print(f"같은 글을 {repeat}번씩 돌려요. AI는 한 번에 {n}번 물어서 다수결 (AI 호출 총 {len(nums) * repeat * n}번)\n")

    rows = []
    for no in nums:
        c = cases[no]
        ctx = AccidentContext(**c.get("context", {}))
        results = [outcome(ai_classifier.classify(c["text"], ctx)) for _ in range(repeat)]
        counts = Counter(results)
        top, top_n = counts.most_common(1)[0]
        rows.append({"no": no, "text": c["text"], "same": top_n, "repeat": repeat, "results": dict(counts)})
        print(f"{no:>2}. {top_n}/{repeat}번 같은 결과  {c['text']}")
        for res, k in counts.most_common():
            print(f"      {k}번: {res}")

    stable = sum(1 for r in rows if r["same"] == repeat)
    same = sum(r["same"] for r in rows)
    print(f"\n{len(rows)}개 문장 중 {repeat}번 모두 같은 결과: {stable}개")
    print(f"가장 많이 나온 결과와 같았던 비율: {same}/{len(rows) * repeat}")
    out = ROOT / "data" / f"stability_s{n}.json"
    out.write_text(json.dumps({"samples": n, "repeat": repeat, "stable": stable, "rows": rows},
                              ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"저장: {out}")


if __name__ == "__main__":
    main()
