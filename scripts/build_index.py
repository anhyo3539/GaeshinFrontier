import json
import sys
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(BASE_DIR))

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

    limit = model.max_seq_length
    lengths = [len(model.tokenizer(ch["text"])["input_ids"]) for ch in chunks]
    over = [(ch["id"], n) for ch, n in zip(chunks, lengths) if n > limit]
    print(f"[build_index] 모델 최대 길이 {limit}토큰 / 조각 길이 최대 {max(lengths)}, 평균 {sum(lengths) // len(lengths)}토큰")
    if over:
        print(f"[build_index] 경고: {len(over)}개 조각이 {limit}토큰을 넘어서 뒷부분이 잘려요 → 데이터를 더 짧게 나눠 주세요")
        for cid, n in over:
            print(f"    {cid}: {n}토큰")

    client = chromadb.PersistentClient(path=str(CHROMA_DIR))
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
