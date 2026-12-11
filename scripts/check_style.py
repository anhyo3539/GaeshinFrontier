import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from app.services.rag_service import rag_service  # noqa: E402

CASES_PATH = ROOT / "data" / "style_cases.json"
OUT_PATH = ROOT / "data" / "style_check.json"


def best_chunk(text: str) -> dict:
    emb = rag_service.embedding_model.encode([text], normalize_embeddings=True).tolist()
    res = rag_service.collection.query(query_embeddings=emb, n_results=1)
    meta = res["metadatas"][0][0]
    return {"chart": meta.get("chart_no", ""), "type": meta.get("chunk_type", ""),
            "text": res["documents"][0][0], "score": 1 - res["distances"][0][0]}


def main():
    cases = json.loads(CASES_PATH.read_text(encoding="utf-8"))["cases"]
    groups: dict[str, list[dict]] = {}
    for c in cases:
        cards = rag_service.find_cases(c["text"]).get("similar_cases", [])[:3]
        top = [{"chart": k["chart_no"], "score": k["score"]} for k in cards]
        charts = [t["chart"] for t in top]
        rank = charts.index(c["expected_chart"]) + 1 if c["expected_chart"] in charts else None
        groups.setdefault(c["group"], []).append({**c, "top": top, "rank": rank, "best_chunk": best_chunk(c["text"])})

    for g, rows in groups.items():
        ok = sum(1 for r in rows if r["rank"] == 1)
        print(f"\n[{g}] 정답 도표 1등 {ok}/{len(rows)}")
        for r in rows:
            mark = "1등" if r["rank"] == 1 else (f"{r['rank']}등" if r["rank"] else "3등 밖")
            tops = ", ".join(f"{t['chart']} {round(t['score'] * 100)}%" for t in r["top"])
            b = r["best_chunk"]
            print(f"  {r['no']}. [{mark}] 정답 {r['expected_chart']} | 검색 {tops}")
            print(f"      글: {r['text']}")
            if r.get("mimics"):
                print(f"      흉내 낸 문장: {r['mimics']}")
            print(f"      가장 가까운 조각: {b['chart']} {b['type']} {round(b['score'] * 100)}% : {b['text']}")

    OUT_PATH.write_text(json.dumps(groups, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"\n자세한 결과: {OUT_PATH}")


if __name__ == "__main__":
    main()
