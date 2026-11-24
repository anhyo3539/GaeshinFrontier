"""
개신프론티어 (Gaeshin Frontier)
자동차 사고 대응 룰베이스 + RAG 하이브리드 조언 프로그램

FastAPI 진입점
"""
from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from fastapi.staticfiles import StaticFiles
from fastapi.responses import FileResponse

from app.routers import initial_response, advice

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
