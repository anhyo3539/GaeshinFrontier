import json
import re
from typing import Any, Iterable, Optional

CHUNK_TYPE_LABEL = {"overview": "사고 상황", "factor": "가감 요소", "precedent": "참고 판례", "law": "관련 법규"}


def _ratio_text(ratio: dict) -> str:
    return ", ".join(f"{k} {v}%" for k, v in ratio.items())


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

    overview = [f"{title}.", case.get("situation", "")]
    if case.get("base_fault_ratio"):
        overview.append(f"기본 과실비율 {_ratio_text(case['base_fault_ratio'])}.")
    for v in case.get("base_variants", []):
        overview.append(f"{v.get('when', '')}: {_ratio_text(v.get('ratio', {}))}.")
    add("overview", 0, " ".join(x for x in overview if x), case.get("situation", ""))

    for i, m in enumerate(case.get("modification_factors", [])):
        effect = f"{m['target']} 과실 {_signed(m['adjust'])}%"
        add("factor", i, f"{title}. 가감 요소: {m['factor']} → {effect}", f"{m['factor']} → {effect}", m["factor"])

    for i, r in enumerate(case.get("reference_cases", [])):
        head = " ".join(x for x in (r.get("court", ""), r.get("date", ""), r.get("case_no", "")) if x)
        add("precedent", i, f"{title}. 판례: {r.get('result', '')}", f"{head}: {r.get('result', '')}",
            r.get("case_no") or r.get("result", ""))

    if case.get("related_laws"):
        laws = ", ".join(case["related_laws"])
        add("law", 0, f"{title}. 관련 법규: {laws}", laws)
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


def group_by_case(hits: Iterable[dict], top_k: int = 3, points_per_case: int = 3,
                  point_parts: Optional[set] = None, point_margin: float = 0.1) -> list[dict]:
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
        c = cases.setdefault(case_id, {"case_id": case_id, "metadata": m, "score": h["score"], "points": []})
        c["score"] = max(c["score"], h["score"])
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
