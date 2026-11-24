"""
data/precedent_cases.json 의 판례/과실비율 사례를 조각으로 나눠 임베딩하고 Chroma 벡터DB에 저장하는
인덱싱 스크립트. 데이터가 바뀔 때마다(사례 추가/수정) 이 스크립트를 다시 실행하면 됨.

실행:
    (venv) python scripts/build_index.py

주의: 최초 실행 시 sentence-transformers가 ko-sroberta-multitask 모델을
huggingface hub에서 다운로드함 (몇백MB, 인터넷 연결 필요, 한 번만).

[2026-11-17] RAG 개선
- 판례 하나를 통째로 넣지 않고 조각(개요 / 가감 요소 하나씩 / 판례 하나씩 / 법규)으로 나눠 넣는다
  → 모델이 앞쪽 128토큰만 읽고 뒤를 버려서 가감 요소·판례가 검색에 안 잡히던 문제 해결
- 조각마다 case_id, accident_type, chart_no, chunk_type 태그
- 유사도: L2(기본값) → 코사인. 컬렉션을 hnsw:space=cosine 으로 만들고 벡터를 정규화한다
- 실행할 때 조각 길이를 모델 토큰 한도와 비교해서, 잘리는 조각이 있으면 알려 준다
"""
import json
import sys
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(BASE_DIR))   # app 패키지를 쓰기 위해 (scripts 폴더에서 실행해도 되게)

import chromadb  # noqa: E402
from sentence_transformers import SentenceTransformer  # noqa: E402

from app.services.case_chunks import case_to_chunks  # noqa: E402

DATA_PATH = BASE_DIR / "data" / "precedent_cases.json"
CHROMA_DIR = BASE_DIR / "chroma_db"
COLLECTION_NAME = "accident_cases"
EMBEDDING_MODEL_NAME = "jhgan/ko-sroberta-multitask"


def main():
    with open(DATA_PATH, encoding="utf-8") as f:
        data = json.load(f)
    cases = data["cases"]
    chunks = [ch for c in cases for ch in case_to_chunks(c)]

    print(f"[build_index] 판례 {len(cases)}건 → 조각 {len(chunks)}개")
    print(f"[build_index] 임베딩 모델 로딩 중: {EMBEDDING_MODEL_NAME} (최초 실행 시 다운로드에 시간이 걸릴 수 있습니다)")
    model = SentenceTransformer(EMBEDDING_MODEL_NAME)

    # 잘리는 조각이 있는지 확인 (모델이 읽는 최대 길이 = max_seq_length 토큰)
    limit = model.max_seq_length
    lengths = [len(model.tokenizer(ch["text"])["input_ids"]) for ch in chunks]
    over = [(ch["id"], n) for ch, n in zip(chunks, lengths) if n > limit]
    print(f"[build_index] 모델 최대 길이 {limit}토큰 / 조각 길이 최대 {max(lengths)}, 평균 {sum(lengths) // len(lengths)}토큰")
    if over:
        print(f"[build_index] 경고: {len(over)}개 조각이 {limit}토큰을 넘어서 뒷부분이 잘려요 → 데이터를 더 짧게 나눠 주세요")
        for cid, n in over:
            print(f"    {cid}: {n}토큰")

    client = chromadb.PersistentClient(path=str(CHROMA_DIR))
    # 기존 컬렉션이 있으면 지우고 새로 생성 (재인덱싱 시 중복 방지)
    try:
        client.delete_collection(COLLECTION_NAME)
    except Exception:
        pass
    collection = client.create_collection(COLLECTION_NAME, metadata={"hnsw:space": "cosine"})

    print("[build_index] 임베딩 계산 중...")
    embeddings = model.encode([ch["text"] for ch in chunks], normalize_embeddings=True,
                              show_progress_bar=True).tolist()

    collection.add(
        ids=[ch["id"] for ch in chunks],
        embeddings=embeddings,
        documents=[ch["text"] for ch in chunks],
        metadatas=[ch["metadata"] for ch in chunks],
    )
    print(f"[build_index] 완료: {CHROMA_DIR} 에 조각 {len(chunks)}개 저장됨 (컬렉션: {COLLECTION_NAME}, 코사인 유사도)")


if __name__ == "__main__":
    main()
