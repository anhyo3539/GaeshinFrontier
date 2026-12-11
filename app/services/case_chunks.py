import json
import re
from typing import Any, Iterable, Optional

CHUNK_TYPE_LABEL = {"overview": "사고 상황", "example": "상황 예시", "factor": "가감 요소", "precedent": "참고 판례", "law": "관련 법규"}


def _signed(n: int) -> str:
    return f"+{n}" if n > 0 else str(n)


def case_to_chunks(case: dict) -> list[dict[str, Any]]:
    title = case.get("title", "")
    base_meta = {
        "case_id": case["id"],
        "chart_no": case.get("chart_no", ""),
        "accident_type": case.get("accident_type", ""),
        "title": title,
        "situation": case.get("situation", ""),
        "base_fault_ratio": json.dumps(case.get("base_fault_ratio", {}), ensure_ascii=False),
        "modification_factors": json.dumps(case.get("modification_factors", []), ensure_ascii=False),
        "source_url": case.get("source_url", ""),
    }
    chunks: list[dict[str, Any]] = []

    def add(kind: str, idx: int, text: str, display: str, key: str = ""):
        chunks.append({
            "id": f"{case['id']}#{kind}-{idx}",
            "text": text,
            "metadata": {**base_meta, "chunk_type": kind, "display": display, "key": key},
        })

    add("overview", 0, f"{title}. {case.get('situation', '')}", case.get("situation", ""))

    for i, e in enumerate(case.get("examples", [])):
        add("example", i, e, e)

    for i, m in enumerate(case.get("modification_factors", [])):
        effect = f"{m['target']} 과실 {_signed(m['adjust'])}%"
        add("factor", i, m["factor"], f"{m['factor']} → {effect}", m["factor"])

    for i, r in enumerate(case.get("reference_cases", [])):
        head = " ".join(x for x in (r.get("court", ""), r.get("date", ""), r.get("case_no", "")) if x)
        add("precedent", i, r.get("result", ""), f"{head}: {r.get('result', '')}",
            r.get("case_no") or r.get("result", ""))

    if case.get("related_laws"):
        laws = ", ".join(case["related_laws"])
        add("law", 0, laws, laws)
    return chunks


def query_parts(summary_lines: Iterable[str], user_text: str = "") -> list[str]:
    parts = [s.strip() for s in summary_lines if s and s.strip()]
    for sent in re.split(r"(?<=[.!?。])\s+|\n+", user_text or ""):
        sent = sent.strip()
        if len(sent) >= 2:
            parts.append(sent)
    seen, out = set(), []
    for p in parts:
        if p not in seen:
            seen.add(p)
            out.append(p)
    return out


SITUATION_TYPES = ("overview", "example")
DETAIL_WEIGHT = 0.2
KEYWORD_WEIGHT = 0.2
KEYWORD_FULL_HITS = 2


def keyword_scores(text: str, cases: Iterable[dict], full_hits: int = KEYWORD_FULL_HITS) -> dict[str, dict]:
    body = re.sub(r"\s+", " ", text or "")
    out: dict[str, dict] = {}
    for c in cases:
        found = [k for k in c.get("keywords", []) if k.strip() and (k in body or k.replace(" ", "") in body)]
        out[c["id"]] = {"score": min(1.0, len(found) / full_hits), "found": found}
    return out


def group_by_case(hits: Iterable[dict], top_k: int = 3, points_per_case: int = 3,
                  point_parts: Optional[set] = None, point_margin: float = 0.1,
                  detail_weight: float = DETAIL_WEIGHT, keywords: Optional[dict[str, dict]] = None,
                  keyword_weight: float = KEYWORD_WEIGHT) -> list[dict]:
    best_chunk: dict[str, dict] = {}
    best_point: dict[str, dict] = {}
    for h in hits:
        cid = h["chunk_id"]
        if cid not in best_chunk or h["score"] > best_chunk[cid]["score"]:
            best_chunk[cid] = h
        if point_parts is None or h.get("part") in point_parts:
            if cid not in best_point or h["score"] > best_point[cid]["score"]:
                best_point[cid] = h

    cases: dict[str, dict] = {}
    for h in best_chunk.values():
        m = h["metadata"]
        case_id = m.get("case_id") or h["chunk_id"].split("#")[0]
        c = cases.setdefault(case_id, {"case_id": case_id, "metadata": m, "situation": 0.0, "detail": 0.0,
                                       "points": []})
        side = "situation" if m.get("chunk_type") in SITUATION_TYPES else "detail"
        c[side] = max(c[side], h["score"])
    for c in cases.values():
        c["vector"] = (1 - detail_weight) * c["situation"] + detail_weight * c["detail"]
        kw = (keywords or {}).get(c["case_id"], {"score": 0.0, "found": []})
        c["keyword"], c["keywords_found"] = kw["score"], kw["found"]
        c["score"] = (1 - keyword_weight) * c["vector"] + keyword_weight * c["keyword"] if keywords else c["vector"]
    for h in best_point.values():
        m = h["metadata"]
        case_id = m.get("case_id") or h["chunk_id"].split("#")[0]
        kind = m.get("chunk_type")
        if case_id in cases and kind in ("factor", "precedent"):
            cases[case_id]["points"].append({"type": kind, "label": CHUNK_TYPE_LABEL[kind], "key": m.get("key", ""),
                                             "text": m.get("display", ""), "score": round(h["score"], 4)})

    ranked = sorted(cases.values(), key=lambda c: c["score"], reverse=True)[:top_k]
    all_points = [p["score"] for c in ranked for p in c["points"]]
    floor = (max(all_points) - point_margin) if all_points else 0
    for c in ranked:
        pts = sorted((p for p in c["points"] if p["score"] >= floor), key=lambda p: p["score"], reverse=True)
        c["points"] = pts[:points_per_case]
    return ranked
