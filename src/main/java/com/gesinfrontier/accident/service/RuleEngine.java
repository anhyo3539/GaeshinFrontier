package com.gesinfrontier.accident.service;

import com.gesinfrontier.accident.domain.AccidentContext;
import com.gesinfrontier.accident.domain.InjurySeverity;

import java.util.ArrayList;
import java.util.List;

public class RuleEngine {

    private final List<AccidentRule> 규칙목록 = new ArrayList<>();

    public RuleEngine() {
        규칙등록();
    }

    private void 규칙등록() {
        // 1. 인명 피해 관련
        규칙목록.add(new AccidentRule(
                AccidentContext::is인명피해있음,
                "사람이 다쳤다면 가장 먼저 119에 신고하세요. 부상이 경미해 보여도 나중에 통증이 나타날 수 있으니 병원 진단서를 받아두는 게 향후 보상 처리에 유리합니다."
        ));

        규칙목록.add(new AccidentRule(
                ctx -> ctx.get부상정도() == InjurySeverity.의식없음,
                "의식이 없는 사람이 있다면 함부로 움직이지 말고, 119에 상황을 정확히 설명하고 지시에 따르세요."
        ));

        // 2. 차량 상태 관련
        규칙목록.add(new AccidentRule(
                AccidentContext::is차량이동가능,
                "차량 이동이 가능하다면 다른 차량 통행에 방해되지 않는 안전한 장소로 이동하세요."
        ));

        규칙목록.add(new AccidentRule(
                ctx -> !ctx.is차량이동가능(),
                "차량 이동이 불가능하다면 비상등을 켜고, 후방에 안전삼각대를 설치해 2차 사고를 예방하세요."
        ));

        규칙목록.add(new AccidentRule(
                ctx -> ctx.is도로위에차량정차중() && ctx.is추가사고위험(),
                "도로 위에 차량이 정차해 있고 추가 사고 위험이 크다면, 증거 확보보다 안전 확보(비상등, 대피)를 최우선으로 하세요."
        ));

        // 3. 상대방 관련
        규칙목록.add(new AccidentRule(
                AccidentContext::is상대차량있음,
                "상대방의 인적사항(이름, 연락처, 차량번호, 보험사)을 반드시 확보하세요."
        ));

        규칙목록.add(new AccidentRule(
                AccidentContext::is상대방대인접수거부,
                "상대방이 대인접수를 거부한다면, 대화 내용을 녹음하고 경찰에 신고해 공식 기록을 남기세요."
        ));

        규칙목록.add(new AccidentRule(
                AccidentContext::is상대방중앙선침범,
                "상대방의 중앙선 침범이 의심된다면, 도로 노면 상태와 충돌 위치 사진을 최대한 많이 남겨 과실 판단 근거로 확보하세요."
        ));

        규칙목록.add(new AccidentRule(
                AccidentContext::is상대방신호위반의심,
                "상대방의 신호 위반이 의심된다면, 근처 신호등 및 CCTV 위치를 기록하고 경찰에 확인을 요청하세요."
        ));

        규칙목록.add(new AccidentRule(
                AccidentContext::is렌트카사고여부,
                "렌트카 사고라면 렌트카 업체에도 즉시 사고 사실을 알리고, 별도의 렌트카 보험 처리 절차를 확인하세요."
        ));

        규칙목록.add(new AccidentRule(
                AccidentContext::is상대방음주의심,
                "상대방의 음주 운전이 의심된다면 112에 신고하고, 경찰 도착 전까지 상대방과의 접촉을 최소화하세요."
        ));

        // 4. 증거 관련
        규칙목록.add(new AccidentRule(
                AccidentContext::is블랙박스있음,
                "블랙박스 영상이 삭제되지 않도록 즉시 별도 저장하거나 잠금 설정을 해두세요."
        ));

        규칙목록.add(new AccidentRule(
                ctx -> !ctx.is블랙박스있음() && ctx.is목격자있음(),
                "블랙박스가 없다면 목격자의 연락처를 확보해두세요. 나중에 과실 다툼이 생길 때 중요한 증거가 됩니다."
        ));

        규칙목록.add(new AccidentRule(
                ctx -> !ctx.is블랙박스있음() && ctx.is주변CCTV있는장소(),
                "블랙박스가 없다면 주변 CCTV 위치를 기록해두고, 추후 관리자나 경찰을 통해 영상 확보를 요청하세요."
        ));

        // 5. 사고 장소/상황 관련
        규칙목록.add(new AccidentRule(
                AccidentContext::is야간여부,
                "야간 사고라면 반사 안전조끼를 착용하고, 안전삼각대를 야간에도 잘 보이는 위치에 설치하세요."
        ));

        // 7. 보험/처리 관련
        규칙목록.add(new AccidentRule(
                AccidentContext::is보험처리원함,
                "보험사 사고 접수 센터에 연락해 사고 접수를 진행하세요."
        ));
    }

    public List<String> 추천행동찾기(AccidentContext context) {
        List<String> 결과 = new ArrayList<>();
        for (AccidentRule 규칙 : 규칙목록) {
            if (규칙.적용가능한가(context)) {
                결과.add(규칙.추천행동());
            }
        }
        return 결과;
    }
}