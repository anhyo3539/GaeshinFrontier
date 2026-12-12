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
        self.assertEqual(client.get("/legacy").status_code, 404)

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
        r = client.post("/api/initial/item", json={"context": {"화재위험있음": True, "신고함": True},
                                                   "field": "화재위험있음"}).json()
        self.assertTrue(next(a for a in r["해야할것"] if a["field"] == "신고함")["done"])

    def test_summary_no_duplicate_119(self):
        r = client.post("/api/initial/step", json={"context": {"인명피해있음": True, "화재위험있음": True,
                                                               "도로위에차량정차중": True}, "timing": "긴급안내"}).json()
        texts = [a["text"] for a in r["해야할것"]]
        self.assertEqual(sum("119" in t for t in texts), 1)
        self.assertEqual([t["id"] for t in r["위험태그"]], ["fire_risk", "injury", "secondary_risk"])
        self.assertNotIn("move_injured", [w["id"] for w in r["하면안되는것"]])

    def test_hit_and_run_result(self):
        ctx = {"상대종류": "차", "상대도주함": True}
        r = client.post("/api/initial/result", json=ctx).json()
        self.assertIn("hit_and_run", [t["id"] for t in r["위험태그"]])
        missed = [m["field"] for m in r["놓친것"]]
        self.assertIn("도주차량정보기록함", missed)
        self.assertNotIn("상대인적사항확보함", missed)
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
EXPECTED_PATHS = 109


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
        self.assertIn("줄어들", facts["stopped_warning_sign"]["effect"])
        self.assertNotIn("front_sudden_stop", facts)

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
        self.assertEqual(r["status"], "unclassified")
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
        ctx = {"상대종류": "차"}
        for place in ("intersection", "highway"):
            answers = {"place": place, "direction": "opposite"}
            if place == "intersection":
                answers["signal"] = "no"
            r = client.post("/api/advice/type", json={"context": ctx, "answers": answers}).json()
            self.assertEqual(r["status"], "unclassified", place)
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
        self.assertIn("후진", r["fault_guide"]["base"])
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
        with _NoRag():
            r = client.post("/api/advice", json={"situation": "응애", "accident_type": "후방추돌"})
            no_type = client.post("/api/advice", json={"situation": "응애"}).json()
        self.assertEqual(r.status_code, 200)
        data = r.json()
        self.assertEqual(data["search_mode"], "fallback")
        self.assertEqual({c["chart_no"] for c in data["similar_cases"]}, {"505", "차41-1"})
        self.assertTrue(all(c["fault_ratio"] != "-" for c in data["similar_cases"]))
        self.assertNotIn("advice", data)
        self.assertTrue(data["warnings"])
        self.assertEqual(len(no_type["similar_cases"]), 7)

    def test_advice_with_case_summary(self):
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
        self.assertEqual([c["chart_no"] for c in data["similar_cases"]], ["차51-1"])

    def test_settlement_checklist(self):
        with_injury = client.post("/api/advice/settlement-checklist", json={"인명피해있음": True}).json()
        without = client.post("/api/advice/settlement-checklist", json={"인명피해있음": False}).json()
        count = lambda d: sum(len(s["items"]) for s in d["stages"])  # noqa: E731
        self.assertEqual(count(with_injury) - count(without), 3)


class ChunkTest(unittest.TestCase):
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
            self.assertEqual(kinds.count("example"), len(case.get("examples", [])))
            self.assertEqual(kinds.count("factor"), len(case.get("modification_factors", [])))
            self.assertEqual(kinds.count("precedent"), len(case.get("reference_cases", [])))
            for c in chunks:
                self.assertEqual(c["metadata"]["case_id"], case["id"])
                self.assertEqual(c["metadata"]["accident_type"], case["accident_type"])
                self.assertTrue(c["id"].startswith(case["id"] + "#"))
                self.assertLess(len(c["text"]), 250)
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
            {"chunk_id": "A#factor-0", "score": 0.6, "metadata": meta("A", "factor", "삼각대 없음")},
            {"chunk_id": "B#precedent-0", "score": 0.7, "metadata": meta("B", "precedent", "판례")},
        ]
        g = self.cc.group_by_case(hits)
        self.assertEqual([c["case_id"] for c in g], ["A", "B"])
        self.assertAlmostEqual(g[0]["score"], 0.8 * 0.5 + 0.2 * 0.8)
        self.assertAlmostEqual(g[1]["score"], 0.2 * 0.7)
        self.assertEqual([p["text"] for p in g[0]["points"]], ["삼각대 없음"])

    def test_situation_beats_many_generic_details(self):
        meta = lambda case, kind: {"case_id": case, "chunk_type": kind, "display": kind}  # noqa: E731
        hits = [
            {"chunk_id": "A#example-0", "score": 0.75, "metadata": meta("A", "example")},
            {"chunk_id": "A#factor-0", "score": 0.6, "metadata": meta("A", "factor")},
            {"chunk_id": "B#overview-0", "score": 0.65, "metadata": meta("B", "overview")},
            {"chunk_id": "B#factor-0", "score": 0.8, "metadata": meta("B", "factor")},
            {"chunk_id": "B#factor-1", "score": 0.79, "metadata": meta("B", "factor")},
        ]
        g = self.cc.group_by_case(hits)
        self.assertEqual([c["case_id"] for c in g], ["A", "B"])

    def test_keywords_break_style_ties(self):
        cases = [{"id": "A", "keywords": ["끼어", "깜빡이"]}, {"id": "B", "keywords": ["교차로"]}]
        kw = self.cc.keyword_scores("옆차 깜빡이 없이 끼어듦", cases)
        self.assertEqual(kw["A"]["score"], 1.0)
        self.assertEqual(kw["B"]["score"], 0.0)
        self.assertEqual(self.cc.keyword_scores("옆차가 왔어요", [{"id": "C", "keywords": ["옆 차"]}])["C"]["score"], 0.5)
        self.assertEqual(self.cc.keyword_scores("골목에서 서로", [{"id": "D", "keywords": ["서서"]}])["D"]["score"], 0.0)
        meta = lambda case: {"case_id": case, "chunk_type": "example", "display": ""}  # noqa: E731
        hits = [{"chunk_id": "A#example-0", "score": 0.63, "metadata": meta("A")},
                {"chunk_id": "B#example-0", "score": 0.66, "metadata": meta("B")}]
        self.assertEqual([c["case_id"] for c in self.cc.group_by_case(hits)], ["B", "A"])
        self.assertEqual([c["case_id"] for c in self.cc.group_by_case(hits, keywords=kw)], ["A", "B"])

    def test_every_case_has_keywords(self):
        for case in self.cases:
            self.assertTrue(case.get("keywords"), case["id"])

    def test_points_only_from_specific_sentences_and_close_scores(self):
        meta = lambda kind, key: {"case_id": "A", "chunk_type": kind, "display": key, "key": key}  # noqa: E731
        hits = [
            {"chunk_id": "A#factor-0", "score": 0.9, "part": 0, "metadata": meta("factor", "휴대전화")},
            {"chunk_id": "A#factor-0", "score": 0.3, "part": 2, "metadata": meta("factor", "휴대전화")},
            {"chunk_id": "A#factor-1", "score": 0.7, "part": 2, "metadata": meta("factor", "삼각대")},
            {"chunk_id": "A#precedent-0", "score": 0.65, "part": 3, "metadata": meta("precedent", "2013나96")},
        ]
        g = self.cc.group_by_case(hits, point_parts={2, 3})[0]
        self.assertAlmostEqual(g["score"], 0.2 * 0.9)
        self.assertEqual([p["key"] for p in g["points"]], ["삼각대", "2013나96"])

    def test_card_has_full_case_form(self):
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
        self.assertEqual(d["ai"]["explanation"], "")
        self.assertEqual(d["prefill_answers"], {"place": "highway", "direction": "same", "collision": "rear",
                                                "my_position": "front", "front_was_stopped": "yes"})
        self.assertEqual(d["rule"]["status"], "classified")
        self.assertEqual(d["rule"]["type"]["id"], "highway_rear_end")
        self.assertTrue(d["agree"])
        self.assertEqual([c["chart_no"] for c in d["similar_cases"]], ["505"])
        self.assertIn("도표 505", sent["user"])
        self.assertIn("other_party=차", sent["user"])
        res = d["ai_result"]
        self.assertEqual(res["type"]["id"], "highway_rear_end")
        self.assertEqual(res["decided_by"], "rule")
        self.assertIn("505", res["base_source"])
        self.assertEqual([e["fact"] for e in res["effects"]], ["front_was_stopped"])
        self.assertEqual(res["missing"], [])
        t = client.post("/api/advice/type", json={"context": {"상대종류": "차"}, "answers": d["prefill_answers"]}).json()
        self.assertIn("505", t["fault_guide"]["base_source"])
        self.assertEqual(t["next_fact"]["fact"], "stopped_warning_sign")
        self.assertEqual([q["id"] for q in t["answered_questions"]], ["place", "direction", "collision", "my_position"])

    def test_quotes_guess_and_precedents(self):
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
        self.assertTrue(pre["direction"]["guessed"])
        self.assertTrue(pre["collision"]["guessed"])
        self.assertFalse(pre["front_was_stopped"]["guessed"])
        self.assertIn("J1: 울산지방법원", sent["user"])
        self.assertEqual(len(d["precedents"]), 1)
        j = d["precedents"][0]
        self.assertEqual(j["case_no"], "2013나96")
        self.assertIn("30%", j["result"])
        self.assertEqual(j["similar"], ["야간", "고장표지 미설치"])
        self.assertEqual(j["different"], ["차로 수 모름"])

    def test_missing_base_switch_fact_is_reported(self):
        import json
        self.ac.llm = lambda s, u: json.dumps({"type_id": "highway_rear_end", "confidence": "high", "explanation": "후방충돌",
                                               "answers": {"place": "highway", "direction": "same", "collision": "rear",
                                                           "my_position": "front"}})
        self._fake_search("505", 0.8)
        d = client.post("/api/advice/ai", json={"text": "고속도로에서 뒤차가 받았어요", "context": {"상대종류": "차"}}).json()
        res = d["ai_result"]
        self.assertIn("차41-1", res["base_source"])
        self.assertTrue(any("기본 과실이 달라져요" in m and "서 있었나요" in m for m in res["missing"]))

    def test_ai_type_differs_from_rule(self):
        import json
        self.ac.llm = lambda s, u: json.dumps({"type_id": "highway_rear_end", "confidence": "medium", "explanation": "뒤를 받았어요",
                                               "answers": {"place": "road", "direction": "same", "collision": "rear"}})
        self._fake_search("차41-1", 0.7)
        d = client.post("/api/advice/ai", json={"text": "뒤에서 받았어요", "context": {"상대종류": "차"}}).json()
        self.assertEqual(d["rule"]["type"]["id"], "road_rear_end")
        self.assertFalse(d["agree"])

    def test_ai_missing_questions_are_asked(self):
        import json
        self.ac.llm = lambda s, u: json.dumps({"type_id": "unclear", "confidence": "low", "explanation": "장소를 모르겠어요",
                                               "answers": {"direction": "same", "collision": "rear"}})
        self._fake_search("차41-1", 0.7)
        d = client.post("/api/advice/ai", json={"text": "뒤에서 받혔어요", "context": {"상대종류": "차"}}).json()
        self.assertEqual(d["rule"]["status"], "asking")
        self.assertEqual(d["rule"]["next_question"]["id"], "place")
        self.assertIsNone(d["agree"])
        self.assertIsNone(d["ai_result"]["type"])
        self.assertIn("사고가 난 곳은 어디인가요?", d["ai_result"]["missing"])

    def test_without_key_uses_top_case_hint(self):
        self._fake_search("차41-1", 0.7)
        d = client.post("/api/advice/ai", json={"text": "앞차를 뒤에서 박았어요", "context": {"상대종류": "차"}}).json()
        self.assertEqual(d["mode"], "search_only")
        self.assertEqual(d["prefill_answers"], {"direction": "same", "collision": "rear"})
        self.assertEqual(d["rule"]["next_question"]["id"], "place")
        self.assertTrue(d["warnings"])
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


class VoteTest(unittest.TestCase):
    def setUp(self):
        from app.services import ai_classifier as ac
        self.m = ac

    def run_(self, t, answers, quotes=None, precedents=None):
        return {"type_id": t, "confidence": "high", "explanation": t, "answers": answers,
                "quotes": quotes or {}, "precedents": precedents or []}

    def test_majority_per_field(self):
        p1 = {"case_no": "2013나1", "result": "r1"}
        p2 = {"case_no": "2013나2", "result": "r2"}
        runs = [
            self.run_("highway_rear_end", {"place": "highway", "front_was_stopped": "yes"},
                      {"front_was_stopped": "서 있었는데"}, [p1, p2]),
            self.run_("highway_rear_end", {"place": "highway", "front_was_stopped": "yes"}, {}, [p1]),
            self.run_("road_rear_end", {"place": "highway"}, {}, [p2, p1]),
        ]
        v = self.m.vote_runs(runs)
        self.assertEqual(v["type_id"], "highway_rear_end")
        self.assertEqual(v["type_votes"], 2)
        self.assertEqual(v["answers"], {"place": "highway", "front_was_stopped": "yes"})
        self.assertEqual(v["answer_votes"], {"place": 3, "front_was_stopped": 2})
        self.assertEqual(v["quotes"], {"front_was_stopped": "서 있었는데"})
        self.assertEqual(v["split"], ["front_was_stopped"])
        self.assertEqual(v["confidence"], "low")
        self.assertEqual([p["case_no"] for p in v["precedents"]], ["2013나1", "2013나2"])

    def test_no_majority_leaves_blank(self):
        runs = [self.run_("highway_rear_end", {"my_position": "front"}),
                self.run_("road_rear_end", {"my_position": "back"}),
                self.run_("lane_change", {})]
        v = self.m.vote_runs(runs)
        self.assertEqual(v["type_id"], "unclear")
        self.assertEqual(v["answers"], {})
        self.assertEqual(v["split"], ["my_position"])

    def test_omission_counts_as_a_vote(self):
        runs = [self.run_("road_rear_end", {"front_sudden_stop": "yes"}),
                self.run_("road_rear_end", {}), self.run_("road_rear_end", {})]
        v = self.m.vote_runs(runs)
        self.assertEqual(v["answers"], {})
        self.assertEqual(v["confidence"], "medium")

    def test_unanimous_is_high(self):
        runs = [self.run_("lane_change", {"place": "road"}) for _ in range(3)]
        self.assertEqual(self.m.vote_runs(runs)["confidence"], "high")

    def test_classifier_asks_n_times(self):
        import json
        import os
        from app.services.ai_classifier import ai_classifier
        calls = []

        def llm(system, user):
            calls.append(1)
            return json.dumps({"type_id": "highway_rear_end", "confidence": "high", "explanation": "x",
                               "answers": {"place": "highway"}})
        old_env = os.environ.pop("AI_SAMPLES", None)
        ai_classifier.llm = llm
        try:
            self.assertEqual(ai_classifier.sample_count(), 1)
            ai_classifier.samples = 2
            raws, errors = ai_classifier._ask_many("s", "u", ai_classifier.sample_count())
            self.assertEqual((len(raws), len(errors), len(calls)), (2, 0, 2))
            ai_classifier.samples = 99
            self.assertEqual(ai_classifier.sample_count(), 5)
        finally:
            ai_classifier.llm = None
            ai_classifier.samples = None
            if old_env is not None:
                os.environ["AI_SAMPLES"] = old_env


class AiEvalTest(unittest.TestCase):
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
            if c and c["no"] in (2, 6):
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
                t = "road_rear_end"
            ans = dict(c["manual_answers"])
            if c["no"] == 1:
                ans["my_position"] = "back"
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
        self.assertEqual(s["ai_type_ok"], 17)
        self.assertEqual(s["wrong_answers"], 1)
        row1 = next(r for r in s["rows"] if r["no"] == 1)
        self.assertEqual(row1["wrong_answers"], {"my_position": {"ai": "back", "hand": "front"}})
        self.assertTrue(row1["type_ok"] and row1["base_ok"] and row1["effects_ok"])
        row9 = next(r for r in s["rows"] if r["no"] == 9)
        self.assertTrue(row9["type_ok"])
        self.assertFalse(row9["ai_type_ok"])
        self.assertEqual(s["type_ok"], 18)
        self.assertEqual(s["effects_ok"], 18)
        self.ev.save(s, self.tmp)
        loaded = self.ev.load_summary(self.tmp)
        self.assertNotIn("rows", loaded)
        self.assertEqual(loaded["type_ok"], 18)

    def test_wrong_answer_changes_fault(self):
        import json
        base = self.ac.llm

        def llm(system, user):
            d = json.loads(base(system, user))
            if d["answers"].get("front_was_stopped") == "yes" and d["answers"].get("stopped_warning_sign") == "no":
                d["answers"]["front_was_stopped"] = "no"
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
        self.assertIsNotNone(self.ac.llm)
        r = client.get("/api/advice/ai/eval")
        self.assertEqual(r.status_code, 200)
        self.assertIn("available", r.json())
