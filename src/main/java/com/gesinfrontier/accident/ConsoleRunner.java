package com.gesinfrontier.accident;

import com.gesinfrontier.accident.domain.AccidentContext;
import com.gesinfrontier.accident.domain.AccidentLocation;
import com.gesinfrontier.accident.domain.AccidentType;
import com.gesinfrontier.accident.domain.DrivingState;
import com.gesinfrontier.accident.domain.ImpactPosition;
import com.gesinfrontier.accident.service.AccidentTypeEstimator;
import com.gesinfrontier.accident.service.RuleEngine;

import java.util.List;

public class ConsoleRunner {

    public static void main(String[] args) {
        AccidentContext context = new AccidentContext();
        context.set인명피해있음(false);
        context.set차량이동가능(true);
        context.set상대차량있음(true);
        context.set블랙박스있음(false);
        context.set목격자있음(true);
        context.set보험처리원함(true);
        context.set사고장소(AccidentLocation.일반도로);
        context.set충돌위치(ImpactPosition.후면);
        context.set본인주행상태(DrivingState.정차중);

        AccidentTypeEstimator estimator = new AccidentTypeEstimator();
        AccidentType 추정유형 = estimator.추정하기(context);

        RuleEngine ruleEngine = new RuleEngine();
        List<String> 추천행동 = ruleEngine.추천행동찾기(context);

        System.out.println("=== 추정된 사고 유형 ===");
        System.out.println(추정유형);
        System.out.println();

        System.out.println("=== 추천 행동 목록 ===");
        for (String 행동 : 추천행동) {
            System.out.println("- " + 행동);
        }
    }
}