package com.gesinfrontier.accident.domain;

public class AccidentContext {

    // 1. 인명 피해 관련
    private boolean 인명피해있음;
    private boolean 본인부상여부;
    private boolean 상대방부상여부;
    private InjurySeverity 부상정도;

    // 2. 차량 상태 관련
    private boolean 차량이동가능;
    private VehicleDamageLevel 차량파손정도;

    // 3. 상대방 관련
    private boolean 상대차량있음;
    private boolean 상대방대인접수거부;
    private boolean 상대방중앙선침범;
    private boolean 렌트카사고여부;
    private boolean 상대방음주의심;
    private boolean 본인음주의심;
    private boolean 상대방신호위반의심;
    private boolean 본인법규위반의심;

    // 4. 증거 관련
    private boolean 블랙박스있음;
    private boolean 목격자있음;
    private boolean 주변CCTV있는장소;

    // 5. 사고 장소/상황 관련
    private AccidentLocation 사고장소;
    private boolean 야간여부;
    private ImpactPosition 충돌위치;
    private DrivingState 본인주행상태;

    // 6. 사고 후 차량 위치 관련
    private boolean 도로위에차량정차중;
    private boolean 추가사고위험;

    // 7. 보험/처리 관련
    private boolean 보험처리원함;

    // ===== 1. 인명 피해 관련 =====
    public boolean is인명피해있음() { return 인명피해있음; }
    public void set인명피해있음(boolean 값) { this.인명피해있음 = 값; }

    public boolean is본인부상여부() { return 본인부상여부; }
    public void set본인부상여부(boolean 값) { this.본인부상여부 = 값; }

    public boolean is상대방부상여부() { return 상대방부상여부; }
    public void set상대방부상여부(boolean 값) { this.상대방부상여부 = 값; }

    public InjurySeverity get부상정도() { return 부상정도; }
    public void set부상정도(InjurySeverity 값) { this.부상정도 = 값; }

    // ===== 2. 차량 상태 관련 =====
    public boolean is차량이동가능() { return 차량이동가능; }
    public void set차량이동가능(boolean 값) { this.차량이동가능 = 값; }

    public VehicleDamageLevel get차량파손정도() { return 차량파손정도; }
    public void set차량파손정도(VehicleDamageLevel 값) { this.차량파손정도 = 값; }

    // ===== 3. 상대방 관련 =====
    public boolean is상대차량있음() { return 상대차량있음; }
    public void set상대차량있음(boolean 값) { this.상대차량있음 = 값; }

    public boolean is상대방대인접수거부() { return 상대방대인접수거부; }
    public void set상대방대인접수거부(boolean 값) { this.상대방대인접수거부 = 값; }

    public boolean is상대방중앙선침범() { return 상대방중앙선침범; }
    public void set상대방중앙선침범(boolean 값) { this.상대방중앙선침범 = 값; }

    public boolean is렌트카사고여부() { return 렌트카사고여부; }
    public void set렌트카사고여부(boolean 값) { this.렌트카사고여부 = 값; }

    public boolean is상대방음주의심() { return 상대방음주의심; }
    public void set상대방음주의심(boolean 값) { this.상대방음주의심 = 값; }

    public boolean is본인음주의심() { return 본인음주의심; }
    public void set본인음주의심(boolean 값) { this.본인음주의심 = 값; }

    public boolean is상대방신호위반의심() { return 상대방신호위반의심; }
    public void set상대방신호위반의심(boolean 값) { this.상대방신호위반의심 = 값; }

    public boolean is본인법규위반의심() { return 본인법규위반의심; }
    public void set본인법규위반의심(boolean 값) { this.본인법규위반의심 = 값; }

    // ===== 4. 증거 관련 =====
    public boolean is블랙박스있음() { return 블랙박스있음; }
    public void set블랙박스있음(boolean 값) { this.블랙박스있음 = 값; }

    public boolean is목격자있음() { return 목격자있음; }
    public void set목격자있음(boolean 값) { this.목격자있음 = 값; }

    public boolean is주변CCTV있는장소() { return 주변CCTV있는장소; }
    public void set주변CCTV있는장소(boolean 값) { this.주변CCTV있는장소 = 값; }

    // ===== 5. 사고 장소/상황 관련 =====
    public AccidentLocation get사고장소() { return 사고장소; }
    public void set사고장소(AccidentLocation 값) { this.사고장소 = 값; }

    public boolean is야간여부() { return 야간여부; }
    public void set야간여부(boolean 값) { this.야간여부 = 값; }

    public ImpactPosition get충돌위치() { return 충돌위치; }
    public void set충돌위치(ImpactPosition 값) { this.충돌위치 = 값; }

    public DrivingState get본인주행상태() { return 본인주행상태; }
    public void set본인주행상태(DrivingState 값) { this.본인주행상태 = 값; }

    // ===== 6. 사고 후 차량 위치 관련 =====
    public boolean is도로위에차량정차중() { return 도로위에차량정차중; }
    public void set도로위에차량정차중(boolean 값) { this.도로위에차량정차중 = 값; }

    public boolean is추가사고위험() { return 추가사고위험; }
    public void set추가사고위험(boolean 값) { this.추가사고위험 = 값; }

    // ===== 7. 보험/처리 관련 =====
    public boolean is보험처리원함() { return 보험처리원함; }
    public void set보험처리원함(boolean 값) { this.보험처리원함 = 값; }
}