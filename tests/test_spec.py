"""
동작 확인 테스트 (명세 반영 2026-10-05, 구형 제거·질문 보강 2026-10-17).  실행: 프로젝트 루트에서  python -m unittest -v

RAG(chromadb, sentence-transformers)가 설치되지 않은 환경에서도 돌도록,
없을 때만 빈 모듈로 대신한다. RAG 호출 자체는 테스트하지 않는다.
"""
import sys
import types
import unittest
from collections import Counter

for _name in ("chromadb", "sentence_transformers"):
    try:
        __import__(_name)
    except ImportError:
        _stub = types.ModuleType(_name)
        _stub.SentenceTransformer = object
        _stub.PersistentClient = object
        sys.modules[_name] = _stub

from fastapi.testclient import TestClient  # noqa: E402

from app.domain.accident_context import AccidentContext  # noqa: E402
from app.main import app  # noqa: E402
from app.services import en_rule_engine  # noqa: E402
from app.services.type_rule_engine import type_engine  # noqa: E402

client = TestClient(app)


class _NoRag:
    """벡터 검색을 일부러 실패시킨다. RAG 패키지·벡터DB가 있는 PC에서도 테스트 결과가 같도록. [2026-10-31]"""
    def __enter__(self):
        from app.services import rag_service as rs
        self.svc = rs.rag_service

        def no_search(*a, **k):
            raise RuntimeError("테스트: 벡터 검색 끔")

        self.svc.search_similar_cases = no_search
        return self

    def __exit__(self, *exc):
        del self.svc.__dict__["search_similar_cases"]


class PageTest(unittest.TestCase):
    def test_pages(self):
        self.assertEqual(client.get("/").status_code, 200)
        self.assertEqual(client.get("/legacy").status_code, 404)   # 기존 화면 제거

    def test_old_endpoints_removed(self):
        self.assertEqual(client.post("/api/initial/required", json={}).status_code, 404)
        self.assertIn(client.post("/api/initial", json={}).status_code, (404, 405))


class FirstResponseTest(unittest.TestCase):
    def test_checklist_has_four_steps_and_banner(self):
        data = client.get("/api/initial/checklist").json()
        self.assertEqual([s["step"] for s in data["steps"]], [1, 2, 3, 4])
        self.assertEqual(len(data["banner"]), 3)

    def test_highway_hides_move_before_photo(self):
        ctx = {"도로위에차량정차중": True, "상대종류": "차"}
        r = client.post("/api/initial/step", json={"context": ctx, "timing": "스텝2시작"}).json()
        self.assertNotIn("move_before_photo", [w["id"] for w in r["하면안되는것"]])
        r = client.post("/api/initial/step", json={"context": {"상대종류": "차"}, "timing": "스텝2시작"}).json()
        self.assertIn("move_before_photo", [w["id"] for w in r["하면안되는것"]])

    def test_step3_warnings_before_meeting(self):
        r = client.post("/api/initial/step", json={"context": {"상대종류": "차"}, "timing": "스텝3시작"}).json()
        self.assertEqual({w["id"] for w in r["하면안되는것"]}, {"admit_fault", "cash_settlement", "sign_on_site"})
        # 상대 없음이면 3스텝 경고 없음
        r = client.post("/api/initial/step", json={"context": {"상대종류": "없음"}, "timing": "스텝3시작"}).json()
        self.assertEqual(r["하면안되는것"], [])

    def test_danger_questions(self):
        items = client.get("/api/initial/checklist").json()["steps"][0]["items"]
        self.assertEqual([i["field"] for i in items], ["인명피해있음", "화재위험있음", "도로위에차량정차중"])
        self.assertEqual([i["category"] for i in items], ["인명피해 확인", "화재 위험 확인", "2차사고 위험 확인"])

    def test_item_guide_only_that_item(self):
        r = client.post("/api/initial/item",
                        json={"context": {"인명피해있음": True}, "field": "인명피해있음"}).json()
        self.assertEqual(r["category"], "인명피해 확인")
        self.assertEqual([w["id"] for w in r["하면안되는것"]], ["move_injured"])
        # 이미 신고했으면 done 으로 표시
        r = client.post("/api/initial/item", json={"context": {"화재위험있음": True, "신고함": True},
                                                   "field": "화재위험있음"}).json()
        self.assertTrue(next(a for a in r["해야할것"] if a["field"] == "신고함")["done"])

    def test_summary_no_duplicate_119(self):
        r = client.post("/api/initial/step", json={"context": {"인명피해있음": True, "화재위험있음": True,
                                                               "도로위에차량정차중": True}, "timing": "긴급안내"}).json()
        texts = [a["text"] for a in r["해야할것"]]
        self.assertEqual(sum("119" in t for t in texts), 1)
        self.assertEqual([t["id"] for t in r["위험태그"]], ["fire_risk", "injury", "secondary_risk"])
        # 화재가 있으면 '부상자 옮기지 마세요'는 숨김
        self.assertNotIn("move_injured", [w["id"] for w in r["하면안되는것"]])

    def test_hit_and_run_result(self):
        ctx = {"상대종류": "차", "상대도주함": True}
        r = client.post("/api/initial/result", json=ctx).json()
        self.assertIn("hit_and_run", [t["id"] for t in r["위험태그"]])
        missed = [m["field"] for m in r["놓친것"]]
        self.assertIn("도주차량정보기록함", missed)
        self.assertNotIn("상대인적사항확보함", missed)       # 도주면 인적사항 대신 차량 정보
        self.assertTrue(any("차량번호" in a for a in r["해야할것"]))
        self.assertFalse(any("인적사항(이름" in a for a in r["해야할것"]))

    def test_missed_high_first(self):
        r = client.post("/api/initial/result", json={"도로위에차량정차중": True, "상대종류": "차"}).json()
        importances = [m["importance"] for m in r["놓친것"]]
        self.assertEqual(importances, sorted(importances, key=lambda i: i != "high"))
        self.assertIn("안전한곳대피함", [m["field"] for m in r["놓친것"]])

    def test_other_party(self):
        self.assertFalse(AccidentContext().상대있음)
        self.assertFalse(AccidentContext(상대종류="없음").상대있음)
        self.assertTrue(AccidentContext(상대종류="이륜차").상대있음)

    def test_danger_first_order(self):
        actions = en_rule_engine.추천행동찾기(AccidentContext(화재위험있음=True, 인명피해있음=True))
        self.assertIn("시동", actions[0])


def all_paths():
    """2단계 판정 질문(T1~T12)의 모든 답 조합 (1단계 이어받는 값: 상대=차, 사고 장소는 T1에서 물음)."""
    def walk(answers):
        pending = type_engine.next_questions(answers)
        if not pending:
            yield dict(answers)
            return
        q = pending[0]
        for opt in q["options"]:
            yield from walk(answers | {q["id"]: opt["value"]})
    yield from walk({"other_party": "차"})


PATHS = list(all_paths())
EXPECTED_PATHS = 109  # 질문을 바꾸면 이 숫자와 CHANGES.md 를 같이 고친다


class TypeEngineTest(unittest.TestCase):
    def test_no_path_matches_two_types(self):
        for answers in PATHS:
            self.assertLessEqual(len(type_engine.matching_types(answers)), 1, answers)

    def test_every_type_reachable(self):
        reached = Counter((type_engine.accident_type(a) or {"id": "unclassified"})["id"] for a in PATHS)
        for t in type_engine.rules["accident_types"]:
            self.assertGreater(reached[t["id"]], 0, t["id"])

    def test_highway_flow(self):
        ctx = {"상대종류": "차"}
        asked = []
        answers = {}
        for value in ("highway", "same", "rear", "front"):
            r = client.post("/api/advice/type", json={"context": ctx, "answers": answers}).json()
            asked.append(r["next_question"]["code"])
            answers[r["next_question"]["id"]] = value
        self.assertEqual(asked, ["T1", "T3", "T4", "T5"])
        r = client.post("/api/advice/type", json={"context": ctx, "answers": answers}).json()
        self.assertEqual(r["accident_type"]["id"], "highway_rear_end")
        self.assertEqual(r["next_fact"]["fact"], "front_was_stopped")
        self.assertIn("병원", r["position_advice"][0])
        # 기존 사고장소 값이 오면 T1은 묻지 않는다
        r = client.post("/api/advice/type", json={"context": {"상대종류": "차", "사고장소": "고속도로"}}).json()
        self.assertEqual(r["next_question"]["code"], "T3")

    def test_highway_stopped_car_uses_chart_505(self):
        ctx = {"상대종류": "차"}
        answers = {"place": "highway", "direction": "same", "collision": "rear", "my_position": "back",
                   "front_was_stopped": "yes", "stopped_warning_sign": "yes"}
        r = client.post("/api/advice/type", json={"context": ctx, "answers": answers}).json()
        guide = r["fault_guide"]
        self.assertIn("60", guide["base"])
        self.assertIn("505", guide["base_source"])
        facts = {f["fact"]: f for f in guide["facts"]}
        self.assertEqual(facts["stopped_warning_sign"]["status"], "applies")
        self.assertIn("줄어들", facts["stopped_warning_sign"]["effect"])   # 원문: 고장표지 설치 시 앞차 -20
        self.assertNotIn("front_sudden_stop", facts)   # 서 있던 차면 급정지 질문은 숨김

    def test_intersection_entry_order(self):
        ctx = {"상대종류": "차"}
        answers = {"place": "intersection", "signal": "no", "direction": "crossing", "both_straight": "yes",
                   "other_from_right": "no", "entry_order": "left_first"}
        r = client.post("/api/advice/type", json={"context": ctx, "answers": answers}).json()
        facts = {f["fact"]: f for f in r["fault_guide"]["facts"]}
        self.assertIn("70", facts["entry_order"]["effect"])
        self.assertIn("내 차", facts["other_from_right"]["effect"])

    def test_path_count(self):
        reached = Counter((type_engine.accident_type(a) or {"id": "unclassified"})["id"] for a in PATHS)
        self.assertEqual(len(PATHS), EXPECTED_PATHS, dict(reached))

    def test_intersection_needs_both_straight(self):
        base = {"place": "intersection", "signal": "no", "direction": "crossing"}
        r = client.post("/api/advice/type", json={"context": {"상대종류": "차"}, "answers": base}).json()
        self.assertEqual(r["next_question"]["code"], "T9")
        r = client.post("/api/advice/type",
                        json={"context": {"상대종류": "차"}, "answers": base | {"both_straight": "no"}}).json()
        self.assertEqual(r["status"], "unclassified")   # 좌·우회전은 이 유형이 아님
        r = client.post("/api/advice/type", json={"context": {"상대종류": "차"},
                        "answers": base | {"both_straight": "yes", "road_width": "other"}}).json()
        facts = {f["fact"]: f for f in r["fault_guide"]["facts"]}
        self.assertEqual(facts["road_width"]["status"], "applies")
        self.assertEqual(facts["stop_sign"]["status"], "unanswered")

    def test_lane_change_ahead_and_position(self):
        base = {"place": "road", "direction": "same", "collision": "lane_change", "lane_changer": "other"}
        r = client.post("/api/advice/type", json={"context": {"상대종류": "차"}, "answers": base}).json()
        self.assertEqual(r["next_question"]["code"], "T12")
        r = client.post("/api/advice/type", json={"context": {"상대종류": "차"},
                        "answers": base | {"changer_was_ahead": "yes", "changer_in_intersection": "yes"}}).json()
        self.assertIn("70", r["fault_guide"]["base"])
        self.assertIn("방향지시등", r["position_advice"][0])
        facts = {f["fact"]: f for f in r["fault_guide"]["facts"]}
        self.assertIn("10%", facts["changer_in_intersection"]["effect"])
        self.assertIn("changer_dedicated_lane", facts)
        r = client.post("/api/advice/type", json={"context": {"상대종류": "차"},
                        "answers": base | {"changer_was_ahead": "no"}}).json()
        self.assertIn("준용", r["fault_guide"]["base"])
        self.assertIn("차43-2", r["fault_guide"]["base_source"])

    def test_no_centerline_crossed_center(self):
        answers = {"place": "road", "direction": "opposite", "center_line": "no", "crossed_center": "other"}
        r = client.post("/api/advice/type", json={"context": {"상대종류": "차"}, "answers": answers}).json()
        facts = {f["fact"]: f for f in r["fault_guide"]["facts"]}
        self.assertIn("상대 차 과실이 20%", facts["crossed_center"]["effect"])

    def test_opposite_only_on_road(self):
        """중앙선 없는 도로 유형은 일반 도로(또는 장소 모름)에서만. 교차로·고속도로에서 마주 오던 차는 T7 없이 판정 어려움."""
        ctx = {"상대종류": "차"}
        for place in ("intersection", "highway"):
            answers = {"place": place, "direction": "opposite"}
            if place == "intersection":
                answers["signal"] = "no"
            r = client.post("/api/advice/type", json={"context": ctx, "answers": answers}).json()
            self.assertEqual(r["status"], "unclassified", place)
            # 예전처럼 중앙선 답을 보내도 이 유형으로 판정되지 않는다
            r = client.post("/api/advice/type", json={"context": ctx, "answers": answers | {"center_line": "no"}}).json()
            self.assertEqual(r["status"], "unclassified", place)
        for place in ("road", "unknown"):
            r = client.post("/api/advice/type", json={"context": ctx, "answers": {"place": place, "direction": "opposite"}}).json()
            self.assertEqual(r["next_question"]["code"], "T7", place)

    def test_parking_flow(self):
        ctx = {"상대종류": "차"}
        asked, answers = [], {}
        for value in ("parking_lot", "exit_vs_aisle", "aisle", "backward"):
            r = client.post("/api/advice/type", json={"context": ctx, "answers": answers}).json()
            asked.append(r["next_question"]["code"])
            answers[r["next_question"]["id"]] = value
        self.assertEqual(asked, ["T1", "T8", "T10", "T11"])
        r = client.post("/api/advice/type", json={"context": ctx, "answers": answers}).json()
        self.assertEqual(r["accident_type"]["id"], "parking_exit_vs_aisle")
        self.assertIn("블랙박스", r["position_advice"][1])
        self.assertEqual(r["next_fact"]["fact"], "aisle_not_slow")
        self.assertIn("30", r["fault_guide"]["base"])
        self.assertIn("후진", r["fault_guide"]["base"])        # T11 후진 출차 → 기본 안내 바뀜
        self.assertIn("차51-1", r["fault_guide"]["base_source"])

    def test_rear_end_chart_41_1_numbers(self):
        answers = {"place": "road", "direction": "same", "collision": "rear", "my_position": "front",
                   "front_sudden_stop": "yes", "front_brake_light_off": "yes"}
        r = client.post("/api/advice/type", json={"context": {"상대종류": "차"}, "answers": answers}).json()
        facts = {f["fact"]: f for f in r["fault_guide"]["facts"]}
        self.assertIn("30%", facts["front_sudden_stop"]["effect"])
        self.assertIn("20%", facts["front_brake_light_off"]["effect"])
        self.assertIn("차41-1", r["fault_guide"]["base_source"])

    def test_every_type_has_precedent(self):
        """RAG 유형 필터(rag_category)마다 판례가 최소 1건 있고, 판례의 type_ids 가 실제 유형 id 인지."""
        import json
        from pathlib import Path
        data = json.loads((Path(__file__).resolve().parent.parent / "data" / "precedent_cases.json").read_text(encoding="utf-8"))
        categories = {c["accident_type"] for c in data["cases"]}
        type_ids = {t["id"] for t in type_engine.rules["accident_types"]}
        for t in type_engine.rules["accident_types"]:
            self.assertIn(t["rag_category"], categories, t["id"])
        for c in data["cases"]:
            self.assertTrue(set(c["type_ids"]) <= type_ids, c["id"])

    def test_out_of_scope_and_unknown(self):
        r = client.post("/api/advice/type", json={"context": {"상대종류": "사람"}}).json()
        self.assertEqual(r["status"], "out_of_scope")
        r = client.post("/api/advice/type",
                        json={"context": {"상대종류": "차"}, "answers": {"place": "road", "direction": "unknown"}}).json()
        self.assertEqual(r["status"], "unclassified")

    def test_advice_survives_rag_failure(self):
        """벡터 검색이 안 되는 환경에서도 아무 글이나 넣으면 판례와 과실비율이 나온다."""
        with _NoRag():
            r = client.post("/api/advice", json={"situation": "응애", "accident_type": "후방추돌"})
            no_type = client.post("/api/advice", json={"situation": "응애"}).json()
        self.assertEqual(r.status_code, 200)
        data = r.json()
        self.assertEqual(data["search_mode"], "fallback")
        self.assertEqual({c["chart_no"] for c in data["similar_cases"]}, {"505", "차41-1"})
        self.assertTrue(all(c["fault_ratio"] != "-" for c in data["similar_cases"]))
        self.assertNotIn("advice", data)   # AI 설명 생성은 제거됨 [2026-10-31]
        self.assertTrue(data["warnings"])
        # 유형 없이(메인에서 바로) 물어보면 판례 전체
        self.assertEqual(len(no_type["similar_cases"]), 7)

    def test_advice_with_case_summary(self):
        """판정 답(answers)을 보내면 질문을 비워도 '내 사고 요약'을 만들어 그 유형 판례를 찾는다. [2026-10-31]"""
        answers = {"place": "parking_lot", "parking_situation": "exit_vs_aisle", "parking_role": "aisle",
                   "exit_direction": "backward", "aisle_not_slow": "no", "exit_no_check": "yes"}
        with _NoRag():
            r = client.post("/api/advice", json={"situation": "", "context": {"상대종류": "차"}, "answers": answers})
        self.assertEqual(r.status_code, 200)
        data = r.json()
        cs = data["case_summary"]
        self.assertEqual(cs["type"], "주차장 사고 (출차 vs 통로 주행)")
        self.assertIn("후진", cs["base"])
        self.assertTrue(any("주차장" in line for line in cs["lines"]))
        self.assertEqual([f["answer"] for f in cs["facts"]], ["아니오", "예"])
        self.assertEqual([c["chart_no"] for c in data["similar_cases"]], ["차51-1"])   # accident_type 을 안 보내도 요약의 유형으로 거른다

    def test_settlement_checklist(self):
        with_injury = client.post("/api/advice/settlement-checklist", json={"인명피해있음": True}).json()
        without = client.post("/api/advice/settlement-checklist", json={"인명피해있음": False}).json()
        count = lambda d: sum(len(s["items"]) for s in d["stages"])  # noqa: E731
        self.assertEqual(count(with_injury) - count(without), 3)



class ChunkTest(unittest.TestCase):
    """[2026-11-17] 판례를 조각으로 나누기 · 질문 나누기 · 조각 결과를 판례로 묶기 (모델·DB 없이)."""

    def setUp(self):
        import json
        from pathlib import Path
        from app.services import case_chunks
        self.cc = case_chunks
        path = Path(__file__).resolve().parent.parent / "data" / "precedent_cases.json"
        self.cases = json.loads(path.read_text(encoding="utf-8"))["cases"]

    def test_every_part_becomes_a_chunk_with_tags(self):
        for case in self.cases:
            chunks = self.cc.case_to_chunks(case)
            kinds = [c["metadata"]["chunk_type"] for c in chunks]
            self.assertEqual(kinds.count("overview"), 1)
            self.assertEqual(kinds.count("factor"), len(case.get("modification_factors", [])))
            self.assertEqual(kinds.count("precedent"), len(case.get("reference_cases", [])))
            for c in chunks:
                self.assertEqual(c["metadata"]["case_id"], case["id"])
                self.assertEqual(c["metadata"]["accident_type"], case["accident_type"])
                self.assertTrue(c["id"].startswith(case["id"] + "#"))
                self.assertLess(len(c["text"]), 250)   # 조각이 다시 길어지지 않게 (대략 128토큰 안쪽)
        all_ids = [c["id"] for case in self.cases for c in self.cc.case_to_chunks(case)]
        self.assertEqual(len(all_ids), len(set(all_ids)))

    def test_query_parts(self):
        parts = self.cc.query_parts(["사고 유형: 고속도로 후방충돌", "뒤차"],
                                    "앞차가 서 있었어요. 삼각대가 없었어요!\n밤이었어요")
        self.assertEqual(parts, ["사고 유형: 고속도로 후방충돌", "뒤차", "앞차가 서 있었어요.",
                                 "삼각대가 없었어요!", "밤이었어요"])
        self.assertEqual(self.cc.query_parts(["a", "a"], ""), ["a"])

    def test_group_by_case(self):
        meta = lambda case, kind, disp="": {"case_id": case, "chunk_type": kind, "display": disp}  # noqa: E731
        hits = [
            {"chunk_id": "A#overview-0", "score": 0.5, "metadata": meta("A", "overview")},
            {"chunk_id": "A#factor-0", "score": 0.8, "metadata": meta("A", "factor", "삼각대 없음")},
            {"chunk_id": "A#factor-0", "score": 0.6, "metadata": meta("A", "factor", "삼각대 없음")},  # 같은 조각 다른 질문
            {"chunk_id": "B#precedent-0", "score": 0.7, "metadata": meta("B", "precedent", "판례")},
        ]
        g = self.cc.group_by_case(hits)
        self.assertEqual([c["case_id"] for c in g], ["A", "B"])
        self.assertEqual(g[0]["score"], 0.8)
        self.assertEqual([p["text"] for p in g[0]["points"]], ["삼각대 없음"])   # 개요 조각은 points 에서 제외

    def test_points_only_from_specific_sentences_and_close_scores(self):
        """[2026-11-18] 일반 문장(0번)이 끌어온 요소, 최고점보다 많이 낮은 요소는 '가까운 부분'에서 뺀다."""
        meta = lambda kind, key: {"case_id": "A", "chunk_type": kind, "display": key, "key": key}  # noqa: E731
        hits = [
            {"chunk_id": "A#factor-0", "score": 0.9, "part": 0, "metadata": meta("factor", "휴대전화")},   # 일반 문장
            {"chunk_id": "A#factor-0", "score": 0.3, "part": 2, "metadata": meta("factor", "휴대전화")},
            {"chunk_id": "A#factor-1", "score": 0.7, "part": 2, "metadata": meta("factor", "삼각대")},
            {"chunk_id": "A#precedent-0", "score": 0.65, "part": 3, "metadata": meta("precedent", "2013나96")},
        ]
        g = self.cc.group_by_case(hits, point_parts={2, 3})[0]
        self.assertEqual(g["score"], 0.9)                                   # 판례 점수는 모든 문장 기준
        self.assertEqual([p["key"] for p in g["points"]], ["삼각대", "2013나96"])   # 휴대전화(0.3)는 0.7-0.1 미만이라 빠짐

    def test_card_has_full_case_form(self):
        """[2026-11-18] 판례 카드는 원본 판례 전체 형태 (상황별 비율, 참고 판례 전체, 법규)."""
        with _NoRag():
            r = client.post("/api/advice", json={"situation": "교차로", "accident_type": "신호없는교차로"}).json()
        c = r["similar_cases"][0]
        self.assertEqual(c["chart_no"], "차12-1")
        self.assertEqual(len(c["base_variants"]), 2)
        self.assertTrue(c["reference_cases"])
        for key in ("title", "related_laws", "matched_points", "modification_factors"):
            self.assertIn(key, c)


if __name__ == "__main__":
    unittest.main()


class AiAskTest(unittest.TestCase):
    """[2026-11-28] AI에게 물어보기: 적은 글 → 유형 + 판정 질문 답 미리 채우기. 실제 API는 부르지 않는다."""

    def setUp(self):
        import os
        from app.services import ai_classifier as ac
        from app.services import rag_service as rs
        self.ac, self.rs = ac.ai_classifier, rs.rag_service
        self._key = os.environ.pop("ANTHROPIC_API_KEY", None)

    def tearDown(self):
        import os
        self.ac.llm = None
        self.rs.__dict__.pop("search_similar_cases", None)
        if self._key is not None:
            os.environ["ANTHROPIC_API_KEY"] = self._key

    def _fake_search(self, chart_no, score):
        from app.services.rag_service import _case_from_json, _load_cases
        src = next(c for c in _load_cases().values() if c["chart_no"] == chart_no)

        def search(parts, accident_type=None):
            card = _case_from_json(src)
            card["score"] = score
            return [card]
        self.rs.search_similar_cases = search

    def test_ai_prefill_and_rule_judges(self):
        """AI가 준 답 중 잘못된 것은 버리고, 규칙 엔진이 다시 판정한다. 비율 숫자가 든 설명은 지운다."""
        import json
        sent = {}

        def fake_llm(system, user):
            sent["user"] = user
            return "```json\n" + json.dumps({
                "type_id": "highway_rear_end", "confidence": "high",
                "explanation": "고속도로에서 서 있던 차를 받았다고 해서 60:40 이에요.",
                "answers": {"place": "highway", "direction": "same", "collision": "rear", "my_position": "front",
                            "front_was_stopped": "yes", "stopped_low_visibility": "unknown",
                            "other_party": "사람", "made_up": "yes", "direction_bad": "x", "stopped_warning_sign": "maybe"},
            }, ensure_ascii=False) + "\n```"
        self.ac.llm = fake_llm
        self._fake_search("505", 0.8)
        r = client.post("/api/advice/ai", json={"text": "고속도로에서 고장 나서 서 있는데 뒤차가 받았어요",
                                                "context": {"상대종류": "차"}})
        self.assertEqual(r.status_code, 200)
        d = r.json()
        self.assertEqual(d["mode"], "ai")
        self.assertEqual(d["ai"]["type_label"], "고속도로 후방충돌")
        self.assertEqual(d["ai"]["explanation"], "")                     # 비율 숫자 → 설명 안 씀
        self.assertEqual(d["prefill_answers"], {"place": "highway", "direction": "same", "collision": "rear",
                                                "my_position": "front", "front_was_stopped": "yes"})
        self.assertEqual(d["rule"]["status"], "classified")                # 규칙 판정
        self.assertEqual(d["rule"]["type"]["id"], "highway_rear_end")
        self.assertTrue(d["agree"])
        self.assertEqual([c["chart_no"] for c in d["similar_cases"]], ["505"])
        self.assertIn("도표 505", sent["user"])                            # 검색된 판례가 프롬프트에 들어감 (RAG)
        self.assertIn("other_party=차", sent["user"])
        # AI 결과 (손 결과와 따로): 유형·기본 과실·해당 가감 요소
        res = d["ai_result"]
        self.assertEqual(res["type"]["id"], "highway_rear_end")
        self.assertEqual(res["decided_by"], "rule")
        self.assertIn("505", res["base_source"])
        self.assertEqual([e["fact"] for e in res["effects"]], ["front_was_stopped"])
        self.assertEqual(res["missing"], [])
        # 같은 답을 손으로 넣으면 규칙 화면도 같은 기준 (판정에 쓴 답 목록 포함)
        t = client.post("/api/advice/type", json={"context": {"상대종류": "차"}, "answers": d["prefill_answers"]}).json()
        self.assertIn("505", t["fault_guide"]["base_source"])
        self.assertEqual(t["next_fact"]["fact"], "stopped_warning_sign")
        self.assertEqual([q["id"] for q in t["answered_questions"]], ["place", "direction", "collision", "my_position"])

    def test_quotes_guess_and_precedents(self):
        """답마다 근거 문구가 글에 있으면 근거, 없으면 'AI 추측'. 판결은 판례 데이터 그대로, AI가 쓴 비율 문구는 버림."""
        import json
        sent = {}

        def fake_llm(system, user):
            sent["user"] = user
            return json.dumps({
                "type_id": "highway_rear_end", "confidence": "medium", "explanation": "고속도로에서 서 있던 차를 받았어요",
                "answers": {"place": {"value": "highway", "quote": "고속도로 2차로"},
                            "direction": {"value": "same", "quote": ""},
                            "collision": {"value": "rear", "quote": "글에없는문구"},
                            "front_was_stopped": {"value": "yes", "quote": "고장 나서 서 있었는데"}},
                "precedents": [{"id": "J1", "similar": ["야간", "고장표지 미설치", "B 과실 30%"], "different": ["차로 수 모름"]},
                               {"id": "J99", "similar": ["없는 판결"]},
                               {"id": "J1", "similar": ["중복"]}],
            }, ensure_ascii=False)
        self.ac.llm = fake_llm
        self._fake_search("505", 0.8)
        d = client.post("/api/advice/ai", json={"text": "고속도로 2차로에서 고장 나서 서 있었는데 밤에 뒤차가 받았어요",
                                                "context": {"상대종류": "차"}}).json()
        pre = {p["id"]: p for p in d["prefill"]}
        self.assertEqual(pre["place"]["quote"], "고속도로 2차로")
        self.assertFalse(pre["place"]["guessed"])
        self.assertTrue(pre["direction"]["guessed"])          # 근거 없음
        self.assertTrue(pre["collision"]["guessed"])          # 근거가 글에 없음
        self.assertFalse(pre["front_was_stopped"]["guessed"])  # 띄어쓰기 달라도 글에 있음
        self.assertIn("J1: 울산지방법원", sent["user"])         # 실제 판결 후보가 프롬프트에 (RAG)
        self.assertEqual(len(d["precedents"]), 1)               # 없는 id·중복 버림
        j = d["precedents"][0]
        self.assertEqual(j["case_no"], "2013나96")
        self.assertIn("30%", j["result"])                       # 비율은 데이터 그대로
        self.assertEqual(j["similar"], ["야간", "고장표지 미설치"])  # AI가 쓴 비율 문구는 버림
        self.assertEqual(j["different"], ["차로 수 모름"])

    def test_ai_type_differs_from_rule(self):
        """AI가 말한 유형과 미리 채운 답으로 규칙이 판정한 유형이 다르면 agree=False."""
        import json
        self.ac.llm = lambda s, u: json.dumps({"type_id": "highway_rear_end", "confidence": "medium", "explanation": "뒤를 받았어요",
                                               "answers": {"place": "road", "direction": "same", "collision": "rear"}})
        self._fake_search("차41-1", 0.7)
        d = client.post("/api/advice/ai", json={"text": "뒤에서 받았어요", "context": {"상대종류": "차"}}).json()
        self.assertEqual(d["rule"]["type"]["id"], "road_rear_end")
        self.assertFalse(d["agree"])

    def test_ai_missing_questions_are_asked(self):
        """글로 알 수 없는 질문은 비워서 규칙 화면이 그 질문만 묻는다."""
        import json
        self.ac.llm = lambda s, u: json.dumps({"type_id": "unclear", "confidence": "low", "explanation": "장소를 모르겠어요",
                                               "answers": {"direction": "same", "collision": "rear"}})
        self._fake_search("차41-1", 0.7)
        d = client.post("/api/advice/ai", json={"text": "뒤에서 받혔어요", "context": {"상대종류": "차"}}).json()
        self.assertEqual(d["rule"]["status"], "asking")
        self.assertEqual(d["rule"]["next_question"]["id"], "place")
        self.assertIsNone(d["agree"])
        # 장소를 몰라 규칙으로 유형을 못 정하고 AI도 'unclear' → AI 결과 유형 없음, 모르는 질문 목록
        self.assertIsNone(d["ai_result"]["type"])
        self.assertIn("사고가 난 곳은 어디인가요?", d["ai_result"]["missing"])

    def test_without_key_uses_top_case_hint(self):
        """키가 없으면 1번 판례의 유형 공통 조건만 채운다. 차41-1 은 두 유형이라 장소는 비운다."""
        self._fake_search("차41-1", 0.7)
        d = client.post("/api/advice/ai", json={"text": "앞차를 뒤에서 박았어요", "context": {"상대종류": "차"}}).json()
        self.assertEqual(d["mode"], "search_only")
        self.assertEqual(d["prefill_answers"], {"direction": "same", "collision": "rear"})
        self.assertEqual(d["rule"]["next_question"]["id"], "place")
        self.assertTrue(d["warnings"])
        # 비슷한 정도가 낮으면 힌트 없음
        self._fake_search("차41-1", 0.1)
        d = client.post("/api/advice/ai", json={"text": "점심 뭐 먹지", "context": {"상대종류": "차"}}).json()
        self.assertIsNone(d["ai"])
        self.assertEqual(d["prefill_answers"], {})

    def test_ai_failure_and_empty_text(self):
        def broken(system, user):
            raise TimeoutError("응답 없음")
        self.ac.llm = broken
        self._fake_search("차51-1", 0.9)
        d = client.post("/api/advice/ai", json={"text": "주차장에서 후진으로 나오다 부딪혔어요"}).json()
        self.assertEqual(d["mode"], "search_only")
        self.assertEqual(d["prefill_answers"], {"place": "parking_lot", "parking_situation": "exit_vs_aisle"})
        self.assertTrue(any("TimeoutError" in w for w in d["warnings"]))
        self.assertEqual(client.post("/api/advice/ai", json={"text": "  "}).status_code, 400)

    def test_not_accident(self):
        import json
        self.ac.llm = lambda s, u: json.dumps({"type_id": "not_accident", "confidence": "high", "explanation": "사고 이야기가 아니에요",
                                               "answers": {"place": "road"}})
        self._fake_search("차41-1", 0.2)
        d = client.post("/api/advice/ai", json={"text": "점심 뭐 먹지"}).json()
        self.assertEqual(d["ai"]["type_id"], "not_accident")
        self.assertEqual(d["prefill_answers"], {})


class AiEvalTest(unittest.TestCase):
    """[2026-11-28] 정확도 평가: 판례 검색만(A) vs 판례 검색 + AI(B). 가짜 검색·가짜 AI로 세는 방식만 확인한다."""

    def setUp(self):
        import json
        import os
        import tempfile
        from pathlib import Path
        from app.services import ai_classifier as ac, ai_eval
        from app.services import rag_service as rs
        from app.services.rag_service import _case_from_json, _load_cases
        self.ac, self.ev, self.rs = ac.ai_classifier, ai_eval, rs.rag_service
        self._key = os.environ.pop("ANTHROPIC_API_KEY", None)
        cases = {c["text"]: c for c in ai_eval.load_cases()}
        by_chart = {c["chart_no"]: c for c in _load_cases().values()}
        self.cases = cases

        def search(parts, accident_type=None):
            text = " ".join(parts)
            c = next((v for k, v in cases.items() if k in text or text in k), None)
            chart = (c or {}).get("expected_chart") or "차41-1"
            if c and c["no"] in (2, 6):          # 일부러 틀리게: 2번 → 차41-1, 6번 → 505
                chart = {2: "차41-1", 6: "505"}[c["no"]]
            card = _case_from_json(by_chart[chart])
            card["score"] = 0.2 if c and c["expected_type"] is None else 0.8
            return [card]
        self.rs.search_similar_cases = search

        def llm(system, user):
            text = user.split("[사용자가 적은 사고 상황]\n", 1)[1].split("\n", 1)[0]
            c = cases[text]
            t = c["expected_type"] or "not_accident"
            if c["no"] == 9:
                t = "road_rear_end"                 # 일부러 틀리게
            ans = dict(c["manual_answers"])
            if c["no"] == 1:
                ans["my_position"] = "back"          # 일부러 틀린 답 하나
            return json.dumps({"type_id": t, "confidence": "high", "explanation": "테스트", "answers": ans})
        self.ac.llm = llm
        self.tmp = Path(tempfile.mkdtemp()) / "eval_result.json"

    def tearDown(self):
        import os
        self.ac.llm = None
        self.rs.__dict__.pop("search_similar_cases", None)
        if self._key is not None:
            os.environ["ANTHROPIC_API_KEY"] = self._key

    def test_counts(self):
        s = self.ev.run_eval(use_ai=True)
        self.assertEqual(s["accident_cases"], 18)
        self.assertEqual(s["ai_used"], 20)
        self.assertEqual(s["filter_ok"], 2)
        # 가짜 AI는 손 답을 그대로 돌려주되 9번 유형, 1번 my_position 만 틀림
        self.assertEqual(s["ai_type_ok"], 17)
        self.assertEqual(s["wrong_answers"], 1)
        row1 = next(r for r in s["rows"] if r["no"] == 1)
        self.assertEqual(row1["wrong_answers"], {"my_position": {"ai": "back", "hand": "front"}})
        self.assertTrue(row1["type_ok"] and row1["base_ok"] and row1["effects_ok"])   # 위치는 과실 기준에 영향 없음
        row9 = next(r for r in s["rows"] if r["no"] == 9)
        self.assertTrue(row9["type_ok"])          # AI 의견은 틀려도 뽑은 답으로 규칙이 정하면 맞음
        self.assertFalse(row9["ai_type_ok"])
        self.assertEqual(s["type_ok"], 18)
        self.assertEqual(s["effects_ok"], 18)
        self.ev.save(s, self.tmp)
        loaded = self.ev.load_summary(self.tmp)
        self.assertNotIn("rows", loaded)
        self.assertEqual(loaded["type_ok"], 18)

    def test_wrong_answer_changes_fault(self):
        """AI가 사실 답을 틀리게 뽑으면 기본 과실·가감 요소가 손 결과와 달라진다."""
        import json
        base = self.ac.llm

        def llm(system, user):
            d = json.loads(base(system, user))
            if d["answers"].get("front_was_stopped") == "yes" and d["answers"].get("stopped_warning_sign") == "no":
                d["answers"]["front_was_stopped"] = "no"      # 1번: 서 있던 차를 못 알아봄 → 505 대신 차41-1
            return json.dumps(d)
        self.ac.llm = llm
        s = self.ev.run_eval(use_ai=True)
        row1 = next(r for r in s["rows"] if r["no"] == 1)
        self.assertTrue(row1["type_ok"])
        self.assertFalse(row1["base_ok"])
        self.assertIn("505", row1["truth"]["base"])
        self.assertIn("차41-1", row1["got"]["base"])

    def test_search_only_mode_and_api(self):
        s = self.ev.run_eval(use_ai=False)
        self.assertEqual(s["ai_used"], 0)
        self.assertEqual(s["method"], "판례 검색 힌트(AI 없이)")
        self.assertIsNotNone(self.ac.llm)                 # 평가 뒤 원래 함수로 돌려놓음
        r = client.get("/api/advice/ai/eval")
        self.assertEqual(r.status_code, 200)
        self.assertIn("available", r.json())
