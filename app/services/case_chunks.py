"""
판례 데이터를 검색용 '조각(chunk)'으로 나누고, 검색 결과를 판례 단위로 다시 묶는다.
[2026-11-17] RAG 개선: 분리(청킹) + 태그 + 코사인 유사도

왜 나누나
    임베딩 모델(ko-sroberta-multitask)은 한 번에 앞쪽 일정 길이(기본 128토큰)까지만 읽고 뒤는 잘라 버린다.
    예전에는 도표 하나(상황 + 비율 + 가감 요소 여러 개 + 판례 여러 건)를 문서 하나로 넣어서
    가감 요소·판례 대부분이 벡터에 들어가지 않았다. 이제 조각 하나에 내용 하나만 담는다.

조각 종류 (chunk_type 태그)
    overview  : 도표 제목 + 사고 상황 + 기본 과실비율
    factor    : 가감 요소 하나
    precedent : 참고 판례 하나
    law       : 관련 법규 (묶어서 하나)

모든 조각에는 어느 판례(case_id)·유형(accident_type)·도표(chart_no)인지 태그가 붙는다.
이 파일은 모델·DB 없이 돌아가는 순수 함수만 둔다 (테스트하기 쉽게, build_index.py 와 rag_service.py 가 같이 씀).
"""
import json
import re
from typing import Any, Iterable, Optional

CHUNK_TYPE_LABEL = {"overview": "사고 상황", "factor": "가감 요소", "precedent": "참고 판례", "law": "관련 법규"}


def _ratio_text(ratio: dict) -> str:
    return ", ".join(f"{k} {v}%" for k, v in ratio.items())


def _signed(n: int) -> str:
    return f"+{n}" if n > 0 else str(n)


def case_to_chunks(case: dict) -> list[dict[str, Any]]:
    """판례 하나 → 조각 여러 개. 각 조각: {id, text, metadata}"""
    title = case.get("title", "")
    base_meta = {
        "case_id": case["id"],
        "chart_no": case.get("chart_no", ""),
        "accident_type": case.get("accident_type", ""),
        "title": title,
        # 화면에 판례 전체를 보여줄 때 쓰는 값 (조각마다 같은 값)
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
            # key: 원본 판례의 어느 항목인지 (가감 요소 = factor 문구, 판례 = 사건번호). 화면에서 중복을 뺄 때 쓴다
            "metadata": {**base_meta, "chunk_type": kind, "display": display, "key": key},
        })

    # 1) 개요: 제목 + 상황 + 기본 비율
    overview = [f"{title}.", case.get("situation", "")]
    if case.get("base_fault_ratio"):
        overview.append(f"기본 과실비율 {_ratio_text(case['base_fault_ratio'])}.")
    for v in case.get("base_variants", []):
        overview.append(f"{v.get('when', '')}: {_ratio_text(v.get('ratio', {}))}.")
    add("overview", 0, " ".join(x for x in overview if x), case.get("situation", ""))

    # 2) 가감 요소 하나씩 (어떤 사고의 가감 요소인지 알 수 있게 제목을 앞에 붙인다)
    for i, m in enumerate(case.get("modification_factors", [])):
        effect = f"{m['target']} 과실 {_signed(m['adjust'])}%"
        add("factor", i, f"{title}. 가감 요소: {m['factor']} → {effect}", f"{m['factor']} → {effect}", m["factor"])

    # 3) 참고 판례 하나씩
    for i, r in enumerate(case.get("reference_cases", [])):
        head = " ".join(x for x in (r.get("court", ""), r.get("date", ""), r.get("case_no", "")) if x)
        add("precedent", i, f"{title}. 판례: {r.get('result', '')}", f"{head}: {r.get('result', '')}",
            r.get("case_no") or r.get("result", ""))

    # 4) 관련 법규 (묶어서 하나)
    if case.get("related_laws"):
        laws = ", ".join(case["related_laws"])
        add("law", 0, f"{title}. 관련 법규: {laws}", laws)
    return chunks


def query_parts(summary_lines: Iterable[str], user_text: str = "") -> list[str]:
    """
    검색 질문도 길면 잘리므로 짧은 문장 여러 개로 나눈다.
    summary_lines: 판정 요약에서 나온 문장들 (유형, 답, 해당되는 사실)
    user_text    : 사용자가 직접 쓴 글 → 문장 단위로 나눈다
    """
    parts = [s.strip() for s in summary_lines if s and s.strip()]
    for sent in re.split(r"(?<=[.!?。])\s+|\n+", user_text or ""):
        sent = sent.strip()
        if len(sent) >= 2:
            parts.append(sent)
    # 같은 문장이 두 번 들어가지 않게
    seen, out = set(), []
    for p in parts:
        if p not in seen:
            seen.add(p)
            out.append(p)
    return out


def group_by_case(hits: Iterable[dict], top_k: int = 3, points_per_case: int = 3,
                  point_parts: Optional[set] = None, point_margin: float = 0.1) -> list[dict]:
    """
    조각 검색 결과 → 판례 단위로 묶기.
    hits: [{chunk_id, score(코사인 유사도), metadata, part(질문 문장 번호)}, ...]
    - 같은 조각이 여러 질문 문장에서 나오면 가장 높은 점수 하나만 쓴다 (중복 없음)
    - 판례 점수 = 그 판례 조각 중 가장 높은 점수 (모든 질문 문장 기준)
    - points('내 상황과 가까운 부분'): [2026-11-18]
        · point_parts 에 든 구체적인 문장(사용자가 쓴 글, 해당되는 사실)에서 나온 점수만 쓴다
          ('사고 유형: …' 같은 일반 문장이 아무 가감 요소나 끌어오지 않게). None 이면 모든 문장
        · 가감 요소·판례 조각만 (개요·법규 제외)
        · 보여줄 판례들 전체에서 가장 잘 맞은 조각보다 point_margin 넘게 낮으면 버린다 (억지로 3개 채우지 않음)
    """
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
    # 기준은 '보여줄 판례 전체에서 가장 잘 맞은 요소'. 덜 비슷한 판례에서 억지로 요소를 채우지 않는다
    all_points = [p["score"] for c in ranked for p in c["points"]]
    floor = (max(all_points) - point_margin) if all_points else 0
    for c in ranked:
        pts = sorted((p for p in c["points"] if p["score"] >= floor), key=lambda p: p["score"], reverse=True)
        c["points"] = pts[:points_per_case]
    return ranked
