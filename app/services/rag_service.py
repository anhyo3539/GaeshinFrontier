"""
판례 검색 서비스 (벡터 검색만, AI 생성 없음).

파이프라인:
1. 판정 엔진이 만든 '내 사고 요약' + 사용자 질문으로 검색 문장을 만든다
2. sentence-transformers(ko-sroberta-multitask)로 벡터화 (PC 안에서 실행, API 키·비용 없음)
3. Chroma 벡터DB(./chroma_db)에서 판정 유형으로 먼저 거른 뒤 유사도 검색 (top-k)
4. 벡터 검색이 안 되면 판례 파일(data/precedent_cases.json)에서 유형별로 꺼낸다

[2026-10-31] Claude API로 설명 글을 만드는 부분(토큰 사용)은 보류 결정으로 제거했다.
[2026-11-17] RAG 개선 (app/services/case_chunks.py 참고)
- 판례를 조각(개요 / 가감 요소 / 판례 / 법규)으로 나눠 검색한다. 모델이 128토큰 뒤를 버려 생기던 누락 해결
- 검색 질문도 짧은 문장 여러 개로 나눠 각각 임베딩한다 (질문 쪽 잘림 방지)
- 유사도: L2 → 코사인 (벡터 정규화). score 는 코사인 유사도(1에 가까울수록 비슷)
- 조각 결과를 판례 단위로 다시 묶고, 판례마다 가장 잘 맞은 가감 요소·판례를 matched_points 로 돌려준다
제거 전 코드: _backup_before_ai_removal_20261031/app/services/rag_service.py

사전 준비:
- pip install -r requirements.txt (chromadb, sentence-transformers)
- python scripts/build_index.py  (최초 1회 + 판례 데이터 바뀔 때마다)
"""
import json
from pathlib import Path
from typing import Optional

import chromadb
from sentence_transformers import SentenceTransformer

from app.services.case_chunks import group_by_case, query_parts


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
    """'내 사고 요약'을 짧은 검색 문장 여러 개로 (summary_text 와 같은 내용을 문장별로 나눈 것)."""
    if not summary:
        return []
    parts = []
    if summary.get("type"):
        parts.append(f"사고 유형: {summary['type']}")
    parts += [line.split(" → ", 1)[1] for line in summary.get("lines", []) if " → " in line]
    # 과실에 영향이 있는 사실은 질문 문장 그대로 (가감 요소 조각과 비교된다)
    parts += [f["question"] for f in summary.get("facts", []) if f.get("effect")]
    return parts


def _case_from_json(c: dict) -> dict:
    """
    precedent_cases.json 의 판례 하나를 화면용 카드 모양으로 바꾼다.
    [2026-11-18] 벡터 검색 결과도 이 함수로 만든다 → 어느 조각이 걸렸든 항상 원본 판례 전체 형태
    (상황별 기본 비율, 가감 요소 전체, 참고 판례 전체, 관련 법규)로 나온다.
    """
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

    # 무거운 리소스(임베딩 모델, DB 연결, API 클라이언트)는 실제로 쓰일 때 한 번만 로드(지연 초기화)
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
        """사용자 입력과 비슷한 판례를 top_k개 찾는다. query_text 는 문장 하나 또는 문장 목록."""
        return self._search(query_text, top_k, accident_type)[0]

    def _search(self, query, top_k: int = 3, accident_type: Optional[str] = None,
                point_parts: Optional[set] = None) -> tuple[list[dict], list[str]]:
        """
        [2026-11-17] 조각 검색 → 판례로 묶기.
        1. 질문 문장마다 임베딩(정규화)
        2. accident_type 태그로 먼저 거른 뒤 코사인 유사도로 조각 검색 (걸린 게 없으면 전체에서)
        3. 같은 판례의 조각을 묶어 판례 점수 = 가장 잘 맞은 조각 점수
        """
        warnings: list[str] = []
        parts = [q for q in (query if isinstance(query, list) else [query]) if q and q.strip()]
        if not parts:
            raise ValueError("검색할 내용이 없어요")
        col = self.collection
        cosine = (col.metadata or {}).get("hnsw:space") == "cosine"
        if not cosine:
            warnings.append("예전 방식 벡터DB예요(조각 없음, L2 거리). `python scripts/build_index.py`를 다시 실행해 주세요.")

        embeddings = self.embedding_model.encode(parts, normalize_embeddings=True).tolist()
        n = max(1, min(col.count(), top_k * 8))   # 판례 하나에 조각이 여러 개라 넉넉히 가져온다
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
                # 코사인 거리 = 1 - 코사인 유사도. 예전 L2 인덱스는 순서만 맞추려고 -거리를 쓴다
                hits.append({"chunk_id": cid, "metadata": meta, "part": i,
                             "score": (1 - dist) if cosine else -dist})

        # 판례 카드는 데이터 파일의 원본 판례로 만든다 (조각 정보로 만들면 참고 판례·상황별 비율이 빠짐) [2026-11-18]
        originals = _load_cases()
        cases, missing = [], []
        for g in group_by_case(hits, top_k=top_k, point_parts=point_parts):
            src = originals.get(g["case_id"])
            if src is None:
                missing.append(g["case_id"])
                continue
            card = _case_from_json(src)
            card["score"] = round(g["score"], 4) if cosine else None
            card["matched_points"] = g["points"] if cosine else []   # 내 상황과 가장 비슷한 가감 요소·판례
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
        """
        비슷한 과실비율 판례를 찾는다.
        accident_type: 판정된 유형의 rag_category (없으면 case_summary 의 유형, 그것도 없으면 전체)
        case_summary : 판정 엔진의 '내 사고 요약' (type_engine.case_summary). 있으면 검색 문장에 넣는다
        """
        warnings: list[str] = []
        user_text = (user_text or "").strip()
        if case_summary and not accident_type:
            accident_type = case_summary.get("rag_category")
        # 검색 문장 = 내 사고 요약 + 사용자가 쓴 글. 길면 모델이 뒤를 자르므로 짧은 문장 여러 개로 나눈다 [2026-11-17]
        parts = query_parts(_summary_parts(case_summary), user_text)
        # '내 상황과 가까운 부분'은 구체적인 문장(사용자가 쓴 글, 과실에 영향이 있는 사실)으로만 고른다 [2026-11-18]
        specific = set(query_parts([], user_text))
        specific |= {f["question"] for f in (case_summary or {}).get("facts", []) if f.get("effect")}
        point_parts = {i for i, p in enumerate(parts) if p in specific}

        # 벡터 검색이 안 되면(인덱스 없음, 임베딩 모델 로드 실패, 검색 문장 없음 등) 판례 파일에서 유형으로 직접 꺼낸다
        search_mode = "vector"
        try:
            if not parts:
                raise ValueError("검색할 내용이 없어요")
            if "search_similar_cases" in self.__dict__:      # 테스트에서 바꿔 끼운 경우
                similar_cases = self.search_similar_cases(parts, accident_type=accident_type)
            else:
                similar_cases, search_warnings = self._search(parts, accident_type=accident_type,
                                                              point_parts=point_parts)
                warnings += search_warnings
        except Exception as e:
            search_mode = "fallback"
            warnings.append(f"벡터 검색을 못 해서 유형별 판례를 그대로 보여줘요 ({type(e).__name__}: {str(e)[:120]})")
            similar_cases = self.cases_by_type(accident_type)
        # 벡터DB가 예전 데이터라 유형 필터에 걸린 게 없으면 판례 파일 기준으로 보여준다
        if accident_type and not any(c["accident_type"] == accident_type for c in similar_cases):
            from_file = self.cases_by_type(accident_type)
            if from_file:
                if search_mode == "vector":
                    warnings.append("벡터DB에 이 유형 판례가 없어요. `python scripts/build_index.py`로 다시 만들어 주세요.")
                similar_cases = from_file
                search_mode = "fallback"

        return {
            "similar_cases": similar_cases,
            "case_summary": case_summary,   # 검색에 쓴 '내 사고 요약' (화면에서 펼쳐 볼 수 있게)
            "disclaimer": DISCLAIMER,
            "search_mode": search_mode,      # vector(의미 검색) / fallback(유형별 판례 그대로)
            "warnings": warnings,
        }

    def cases_by_type(self, accident_type: Optional[str]) -> list[dict]:
        """판례 파일에서 유형(accident_type)이 같은 판례를 꺼낸다. 유형이 없으면 전체."""
        cases = list(_load_cases().values())
        if accident_type:
            cases = [c for c in cases if c.get("accident_type") == accident_type]
        return [_case_from_json(c) for c in cases]


rag_service = RagService()