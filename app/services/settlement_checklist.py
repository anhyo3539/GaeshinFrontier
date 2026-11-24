"""
2단계 합의 체크리스트 (명세 4.9 / F-10).  [명세 반영 2026-10-05, 신규 파일]

체크 상태 저장은 프론트엔드(브라우저)가 맡는다. 서버는 항목만 돌려준다.
"""
from typing import Any, Dict, List


_단계: List[Dict[str, Any]] = [
    {
        "title": "사고 당일 ~ 3일",
        "items": [
            {"id": "see_doctor", "text": "증상이 없어도 병원 진료를 받는다",
             "why": "사고와 통증의 연관성을 입증하려면 초기 진료 기록이 필요해요.", "injury_only": True},
            {"id": "claim_number", "text": "보험사 사고 접수 번호를 받아 둔다",
             "why": "이후 모든 문의와 이의 제기에 접수 번호가 필요해요."},
            {"id": "backup_blackbox", "text": "블랙박스 영상을 휴대폰·PC에 따로 백업한다",
             "why": "메모리카드는 덮어쓰기로 영상이 사라질 수 있어요."},
        ],
    },
    {
        "title": "과실비율 통보를 받았을 때",
        "items": [
            {"id": "ask_chart_no", "text": "적용한 인정기준 도표 번호와 가감 요소를 요청한다",
             "why": "근거를 알아야 내 상황과 맞는지 비교할 수 있어요."},
            {"id": "compare_guide", "text": "앱의 과실 참고 결과와 비교한다",
             "why": "빠진 가감 요소가 있으면 그 부분을 증거와 함께 다시 주장할 수 있어요."},
            {"id": "dispute_review", "text": "이의가 있으면 과실비율 분쟁심의 신청이 가능한지 확인한다",
             "why": "보험사끼리 합의가 안 되면 분쟁심의위원회 심의를 받을 수 있어요.", "expert": True},
        ],
    },
    {
        "title": "합의서에 서명하기 전",
        "items": [
            {"id": "treatment_done", "text": "치료가 끝났는지 확인한다",
             "why": "합의 후에 생긴 치료비는 청구하기 어려워요.", "injury_only": True},
            {"id": "future_cost", "text": "향후 치료비가 합의금에 포함됐는지 확인한다",
             "why": "포함 여부를 확인하지 않으면 추가 치료비를 따로 받기 어려울 수 있어요.",
             "injury_only": True, "expert": True},
            {"id": "settlement_detail", "text": "합의 금액 산정 내역을 서면으로 받는다",
             "why": "항목별 금액을 알아야 빠진 부분을 확인할 수 있어요."},
        ],
    },
]


def 합의체크리스트(인명피해있음: bool) -> Dict[str, Any]:
    stages = []
    for stage in _단계:
        items = [i for i in stage["items"] if 인명피해있음 or not i.get("injury_only")]
        stages.append({"title": stage["title"], "items": items})
    return {
        "stages": stages,
        "expert_note": "'전문가 상담 권장' 표시가 있는 항목은 법률 판단이 필요할 수 있어요.",
        "disclaimer": "법률 자문이 아닌 참고 정보입니다.",
    }
