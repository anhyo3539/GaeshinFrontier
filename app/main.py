"""
개신프론티어 (Gaeshin Frontier)
자동차 사고 대응 룰베이스 + RAG 하이브리드 조언 프로그램

FastAPI 진입점
"""
import os
from pathlib import Path

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from fastapi.staticfiles import StaticFiles
from fastapi.responses import FileResponse



def _load_dotenv(path: Path = Path(__file__).resolve().parent.parent / ".env") -> None:
    """[2026-11-28] 프로젝트 폴더의 .env (KEY=VALUE 한 줄씩)를 환경변수로 읽는다. 이미 있는 값은 덮지 않는다.
    API 키(ANTHROPIC_API_KEY)를 코드에 적지 않으려고 쓴다. .env 는 .gitignore 에 있어서 GitHub 에 안 올라간다."""
    if not path.exists():
        return
    for line in path.read_text(encoding="utf-8-sig").splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        os.environ.setdefault(key.strip(), value.strip().strip('"').strip("'"))


_load_dotenv()

from app.routers import initial_response, advice  # noqa: E402  (.env 를 읽은 뒤에 불러온다)

app = FastAPI(
    title="개신프론티어 API",
    description="자동차 사고 초기 대처 및 합의 조언 프로그램",
    version="0.1.0",
)

# 개발 단계에서는 전체 허용, 배포 시 도메인 제한 필요
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_methods=["*"],
    allow_headers=["*"],
)

# 라우터 등록
app.include_router(initial_response.router, prefix="/api/initial", tags=["초기대처"])
app.include_router(advice.router, prefix="/api/advice", tags=["조언(RAG)"])

# 정적 프론트엔드 서빙
app.mount("/static", StaticFiles(directory="static"), name="static")


@app.get("/")
def serve_index():
    # 1단계 안전 확보 4스텝 → 2단계 사고 유형·보험
    return FileResponse("static/index.html")


@app.get("/api/health")
def health_check():
    return {"status": "ok", "service": "gaeshin-frontier"}
