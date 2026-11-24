"""
사고 상황 입력 모델. FastAPI 라우터에서 요청 바디로 그대로 받는다.

1단계(안전 확보) 체크리스트와 2단계로 이어받는 값(사고장소, 상대종류)을 담는다.
"""
from typing import Optional
from pydantic import BaseModel

from app.domain.enums import AccidentLocation, OtherPartyType


class AccidentContext(BaseModel):
    # 스텝1 위험 확인
    인명피해있음: bool = False
    화재위험있음: bool = False                 # 연기·불꽃·기름 냄새
    도로위에차량정차중: bool = False
    추가사고위험: bool = False

    # 사고 장소 (2단계 T1 답으로 이어짐. 1단계에서는 묻지 않음)
    사고장소: Optional[AccidentLocation] = None

    # 스텝3 상대 확인
    상대종류: Optional[OtherPartyType] = None
    상대도주함: bool = False
    상대방정보제공거부: bool = False           # 인적사항 제공 거부 → 112 안내
    상대방대인접수거부: bool = False
    상대방음주의심: bool = False

    # 증거·보험
    블랙박스있음: bool = False
    보험처리원함: bool = False

    # 행동 확인형 항목 (체크 자체가 대처, 안 하면 결과 화면에서 리마인드)
    비상등켬: bool = False
    안전한곳대피함: bool = False
    신고함: bool = False                       # 119·112
    블랙박스보존함: bool = False
    상대인적사항확보함: bool = False
    상대차량촬영함: bool = False               # 상대 번호판 + 두 차 충돌 부위
    도주차량정보기록함: bool = False           # 도주 시: 차량번호·차종·색상·떠난 방향
    현장사진촬영함: bool = False               # 위치·차선이 보이는 현장 전체
    보험접수함: bool = False
    # [2026-10-31] 항목별 안내에서 점(•)으로만 보이던 행동도 체크할 수 있게
    시동끔: bool = False                       # 화재 위험
    고장표지설치함: bool = False               # 2차사고 위험 (안전할 때만 설치, 조건부)
    도로공사신고함: bool = False               # 2차사고 위험 (고속도로일 때, 조건부)
    경찰신고함: bool = False                   # 도주·음주 의심 시 112

    # ---- 규칙에서 쓰는 파생 값 ----
    @property
    def 고속도로임(self) -> bool:
        return self.사고장소 == AccidentLocation.고속도로

    @property
    def 이차사고위험(self) -> bool:
        return self.고속도로임 or self.도로위에차량정차중 or self.추가사고위험

    @property
    def 상대있음(self) -> bool:
        return self.상대종류 is not None and self.상대종류 != OtherPartyType.없음

    @property
    def 상대와대면가능(self) -> bool:
        """상대에게 가서 인적사항을 받을 수 있는 상황 (상대가 있고 도주하지 않음)."""
        return self.상대있음 and not self.상대도주함
