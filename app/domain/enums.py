from enum import Enum


class AccidentLocation(str, Enum):
    주차장 = "주차장"
    일반도로 = "일반도로"
    고속도로 = "고속도로"
    교차로 = "교차로"


class AccidentState(str, Enum):
    사고_발생 = "사고_발생"
    인명피해_확인 = "인명피해_확인"
    차량이동가능_확인 = "차량이동가능_확인"
    현장안전_확보 = "현장안전_확보"
    상대방정보_수집 = "상대방정보_수집"
    증거자료_확보 = "증거자료_확보"
    보험접수_안내 = "보험접수_안내"
    후속조치_안내 = "후속조치_안내"


class OtherPartyType(str, Enum):
    차 = "차"
    사람 = "사람"
    이륜차 = "이륜차"
    없음 = "없음"


class DisplayTiming(str, Enum):
    긴급안내 = "긴급안내"
    스텝2시작 = "스텝2시작"
    스텝3시작 = "스텝3시작"
    응답즉시 = "응답즉시"
    결과 = "결과"
