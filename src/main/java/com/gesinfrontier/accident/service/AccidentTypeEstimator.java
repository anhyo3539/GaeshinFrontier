package com.gesinfrontier.accident.service;

import com.gesinfrontier.accident.domain.AccidentContext;
import com.gesinfrontier.accident.domain.AccidentLocation;
import com.gesinfrontier.accident.domain.AccidentType;
import com.gesinfrontier.accident.domain.DrivingState;
import com.gesinfrontier.accident.domain.ImpactPosition;

public class AccidentTypeEstimator {

    public AccidentType 추정하기(AccidentContext context) {
        if (!context.is상대차량있음()) {
            return AccidentType.단독사고;
        }

        if (context.get사고장소() == AccidentLocation.주차장) {
            return AccidentType.주차중접촉;
        }

        if (context.get본인주행상태() == DrivingState.차선변경중) {
            return AccidentType.차선변경중충돌;
        }

        if (context.get충돌위치() == ImpactPosition.후면) {
            return AccidentType.후방추돌;
        }

        if (context.get사고장소() == AccidentLocation.교차로) {
            return AccidentType.교차로충돌;
        }

        if (context.get충돌위치() == ImpactPosition.전면) {
            return AccidentType.정면충돌;
        }

        if (context.get충돌위치() == ImpactPosition.좌측면
                || context.get충돌위치() == ImpactPosition.우측면) {
            return AccidentType.측면충돌;
        }

        return AccidentType.판단어려움;
    }
}