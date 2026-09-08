package com.gesinfrontier.accident.service;

import com.gesinfrontier.accident.domain.AccidentContext;

import java.util.function.Predicate;

public class AccidentRule {

    private final Predicate<AccidentContext> 조건;
    private final String 추천행동;

    public AccidentRule(Predicate<AccidentContext> 조건, String 추천행동) {
        this.조건 = 조건;
        this.추천행동 = 추천행동;
    }

    public boolean 적용가능한가(AccidentContext context) {
        return 조건.test(context);
    }

    public String 추천행동() {
        return 추천행동;
    }
}