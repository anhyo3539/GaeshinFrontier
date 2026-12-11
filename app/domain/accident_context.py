from typing import Optional
from pydantic import BaseModel

from app.domain.enums import AccidentLocation, OtherPartyType


class AccidentContext(BaseModel):
    인명피해있음: bool = False
    화재위험있음: bool = False
    도로위에차량정차중: bool = False
    추가사고위험: bool = False

    사고장소: Optional[AccidentLocation] = None

    상대종류: Optional[OtherPartyType] = None
    상대도주함: bool = False
    상대방정보제공거부: bool = False
    상대방대인접수거부: bool = False
    상대방음주의심: bool = False

    블랙박스있음: bool = False
    보험처리원함: bool = False

    비상등켬: bool = False
    안전한곳대피함: bool = False
    신고함: bool = False
    블랙박스보존함: bool = False
    상대인적사항확보함: bool = False
    상대차량촬영함: bool = False
    도주차량정보기록함: bool = False
    현장사진촬영함: bool = False
    보험접수함: bool = False
    시동끔: bool = False
    고장표지설치함: bool = False
    도로공사신고함: bool = False
    경찰신고함: bool = False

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
        return self.상대있음 and not self.상대도주함
