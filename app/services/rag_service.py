import json
from pathlib import Path
from typing import Optional

import chromadb
from sentence_transformers import SentenceTransformer

from app.services.case_chunks import group_by_case, keyword_scores, query_parts


BASE_DIR = Path(__file__).resolve().parent.parent.parent
CHROMA_DIR = BASE_DIR / "chroma_db"
DATA_PATH = BASE_DIR / "data" / "precedent_cases.json"
COLLECTION_NAME = "accident_cases"
EMBEDDING_MODEL_NAME = "jhgan/ko-sroberta-multitask"


DISCLAIMER = "참고용 정보이며 실제 과실비율은 보험사·분쟁심의위원회·법원 판단에 따라 달라집니다."


def _format_fault_ratio(ratio_dict: dict) -> str:
    if not ratio_dict:
        return "-"
    return " : ".join(f"{k} {v}%" for k, v in ratio_dict.items())


def _summary_parts(summary: Optional[dict]) -> list[str]:
    if not summary:
        return []
    parts = []
    if summary.get("type"):
        parts.append(f"사고 유형: {summary['type']}")
    parts += [line.split(" → ", 1)[1] for line in summary.get("lines", []) if " → " in line]
    parts += [f["question"] for f in summary.get("facts", []) if f.get("effect")]
    return parts


def _case_from_json(c: dict) -> dict:
    return {
        "case_id": c["id"],
        "title": c.get("title", ""),
        "summary": f"[{c.get('title', '')}] 상황: {c.get('situation', '')}",
        "fault_ratio": _format_fault_ratio(c.get("base_fault_ratio", {})),
        "base_variants": [{"when": v.get("when", ""), "fault_ratio": _format_fault_ratio(v.get("ratio", {}))}
                          for v in c.get("base_variants", [])],
        "modification_factors": c.get("modification_factors", []),
        "reference_cases": c.get("reference_cases", []),
        "related_laws": c.get("related_laws", []),
        "chart_no": c.get("chart_no", ""),
        "score": None,
        "matched_points": [],
        "accident_type": c.get("accident_type", ""),
        "source_url": c.get("source_url", ""),
    }


def _load_cases() -> dict[str, dict]:
    try:
        data = json.loads(DATA_PATH.read_text(encoding="utf-8"))
    except Exception:
        return {}
    return {c["id"]: c for c in data.get("cases", [])}


class RagService:
    def __init__(self, persist_directory: str = str(CHROMA_DIR)):
        self.persist_directory = persist_directory
        self._embedding_model: Optional[SentenceTransformer] = None
        self._collection = None

    @property
    def embedding_model(self) -> SentenceTransformer:
        if self._embedding_model is None:
            self._embedding_model = SentenceTransformer(EMBEDDING_MODEL_NAME)
        return self._embedding_model

    @property
    def collection(self):
        if self._collection is None:
            client = chromadb.PersistentClient(path=self.persist_directory)
            try:
                self._collection = client.get_collection(COLLECTION_NAME)
            except Exception as e:
                raise RuntimeError(
                    "Chroma 컬렉션을 찾을 수 없습니다. "
                    "먼저 `python scripts/build_index.py`를 실행해서 인덱싱해주세요."
                ) from e
        return self._collection

    def search_similar_cases(self, query_text, top_k: int = 3, accident_type: Optional[str] = None) -> list[dict]:
        return self._search(query_text, top_k, accident_type)[0]

    def _search(self, query, top_k: int = 3, accident_type: Optional[str] = None,
                point_parts: Optional[set] = None) -> tuple[list[dict], list[str]]:
        warnings: list[str] = []
        parts = [q for q in (query if isinstance(query, list) else [query]) if q and q.strip()]
        if not parts:
            raise ValueError("검색할 내용이 없어요")
        col = self.collection
        cosine = (col.metadata or {}).get("hnsw:space") == "cosine"
        if not cosine:
            warnings.append("예전 방식 벡터DB예요(조각 없음, L2 거리). `python scripts/build_index.py`를 다시 실행해 주세요.")

        embeddings = self.embedding_model.encode(parts, normalize_embeddings=True).tolist()
        n = max(1, col.count())
        results = None
        if accident_type:
            try:
                results = col.query(query_embeddings=embeddings, n_results=n, where={"accident_type": accident_type})
                if not any(results.get("ids", [[]])[i] for i in range(len(parts))):
                    results = None
            except Exception:
                results = None
        if results is None:
            results = col.query(query_embeddings=embeddings, n_results=n)

        hits = []
        for i in range(len(parts)):
            for cid, meta, dist in zip(results["ids"][i], results["metadatas"][i], results["distances"][i]):
                hits.append({"chunk_id": cid, "metadata": meta, "part": i,
                             "score": (1 - dist) if cosine else -dist})

        originals = _load_cases()
        keywords = keyword_scores(" ".join(parts), originals.values())
        cases, missing = [], []
        for g in group_by_case(hits, top_k=top_k, point_parts=point_parts, keywords=keywords):
            src = originals.get(g["case_id"])
            if src is None:
                missing.append(g["case_id"])
                continue
            card = _case_from_json(src)
            card["score"] = round(g["score"], 4) if cosine else None
            card["matched_points"] = g["points"] if cosine else []
            card["vector_score"] = round(g["vector"], 4) if cosine else None
            card["keywords_found"] = g["keywords_found"]
            cases.append(card)
        if missing:
            warnings.append(f"벡터DB에만 있고 판례 파일에는 없는 판례가 있어요({', '.join(missing)}). "
                            "`python scripts/build_index.py`를 다시 실행해 주세요.")
        return cases, warnings

    def find_cases(
        self,
        user_text: str = "",
        accident_type: Optional[str] = None,
        case_summary: Optional[dict] = None,
    ) -> dict:
        warnings: list[str] = []
        user_text = (user_text or "").strip()
        if case_summary and not accident_type:
            accident_type = case_summary.get("rag_category")
        parts = query_parts(_summary_parts(case_summary), user_text)
        specific = set(query_parts([], user_text))
        specific |= {f["question"] for f in (case_summary or {}).get("facts", []) if f.get("effect")}
        point_parts = {i for i, p in enumerate(parts) if p in specific}

        search_mode = "vector"
        try:
            if not parts:
                raise ValueError("검색할 내용이 없어요")
            if "search_similar_cases" in self.__dict__:
                similar_cases = self.search_similar_cases(parts, accident_type=accident_type)
            else:
                similar_cases, search_warnings = self._search(parts, accident_type=accident_type,
                                                              point_parts=point_parts)
                warnings += search_warnings
        except Exception as e:
            search_mode = "fallback"
            warnings.append(f"벡터 검색을 못 해서 유형별 판례를 그대로 보여줘요 ({type(e).__name__}: {str(e)[:120]})")
            similar_cases = self.cases_by_type(accident_type)
        if accident_type and not any(c["accident_type"] == accident_type for c in similar_cases):
            from_file = self.cases_by_type(accident_type)
            if from_file:
                if search_mode == "vector":
                    warnings.append("벡터DB에 이 유형 판례가 없어요. `python scripts/build_index.py`로 다시 만들어 주세요.")
                similar_cases = from_file
                search_mode = "fallback"

        return {
            "similar_cases": similar_cases,
            "case_summary": case_summary,
            "disclaimer": DISCLAIMER,
            "search_mode": search_mode,
            "warnings": warnings,
        }

    def cases_by_type(self, accident_type: Optional[str]) -> list[dict]:
        cases = list(_load_cases().values())
        if accident_type:
            cases = [c for c in cases if c.get("accident_type") == accident_type]
        return [_case_from_json(c) for c in cases]


rag_service = RagService()