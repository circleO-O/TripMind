import os
import sys
import unittest
from datetime import date

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
for k in ("ANTHROPIC_API_KEY", "OPENAI_API_KEY", "GEMINI_API_KEY", "GOOGLE_MAPS_API_KEY", "CWA_API_KEY"):
    os.environ[k] = ""  # 測試一律走離線模式

from tripmind.agents import planner  # noqa: E402
from tripmind.llm import LLM  # noqa: E402
from tripmind.pipeline import plan_trip, revise_trip  # noqa: E402
from tripmind.state import TripState  # noqa: E402
from tripmind.tools.budget import calc_budget  # noqa: E402
from tripmind.tools.places import load_city  # noqa: E402
from tripmind.tools.rules import check_rules  # noqa: E402
from tripmind.tools.travel import get_travel_time  # noqa: E402

SAMPLE = "12 月中想跟朋友去台南兩天一夜，從台北搭高鐵，預算一人 5000，喜歡小吃跟古蹟，不想太趕。"


class Parse(unittest.TestCase):
    def test_sample(self):
        s = TripState()
        planner.parse_requirements(s, SAMPLE, LLM(), today=date(2026, 10, 30))
        r = s.req
        self.assertEqual((r.city, r.origin, r.days, r.people, r.budget_pp, r.pace), ("台南", "台北", 2, 2, 5000, "relaxed"))
        self.assertEqual(r.interests, ["古蹟", "小吃"])
        self.assertEqual(r.start_date, "2026-12-19")  # 12 月中 → 15 日之後第一個週六
        self.assertFalse(s.questions)

    def test_missing_city_asks(self):
        s = TripState()
        planner.parse_requirements(s, "想玩兩天，預算 3000", LLM())
        self.assertTrue(s.questions)

    def test_unsupported_city_asks(self):
        s = TripState()
        planner.parse_requirements(s, "想去花蓮玩三天", LLM())
        self.assertIn("花蓮", s.questions[0])


class Tools(unittest.TestCase):
    def test_budget(self):
        b = calc_budget([{"category": "a", "label": "x", "amount_pp": 3000}, {"category": "b", "label": "y", "amount_pp": 2500}], 5000, 2)
        self.assertEqual((b["total_pp"], b["over_by"], b["within_budget"], b["total_all"]), (5500, 500, False, 11000))

    def test_travel(self):
        a, b = {"lat": 22.9972, "lon": 120.2026}, {"lat": 23.0010, "lon": 120.1605}
        self.assertEqual(get_travel_time(a, a)["mode"], "walk")
        self.assertEqual(get_travel_time(a, b)["mode"], "drive")


class Pipeline(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.state = plan_trip(SAMPLE, LLM())

    def test_passes_review_within_budget(self):
        s = self.state
        self.assertTrue(s.review["passed"])
        self.assertLessEqual(s.budget["total_pp"], 5000)
        self.assertLessEqual(len(s.history), 4)

    def test_budget_feedback_loop_ran(self):
        self.assertFalse(self.state.history[0]["passed"])  # 初稿 comfort 住宿必超支 → 被退回
        self.assertNotEqual(self.state.constraints["lodging_tier"], "comfort")

    def test_only_real_places_and_open_hours(self):
        places = {p["id"]: p for p in load_city("台南")["places"]}
        from tripmind.tools.weather import weekday
        for d in self.state.itinerary["days"]:
            for st in d["stops"]:
                if st["kind"] in ("place", "food"):
                    self.assertIn(st["id"], places)
                    h = places[st["id"]]["hours"][weekday(d["date"])]
                    self.assertTrue(h and h[0] <= st["start"] and st["end"] <= h[1], st["name"])

    def test_no_duplicate_places(self):
        ids = [s["id"] for d in self.state.itinerary["days"] for s in d["stops"] if s["kind"] in ("place", "food")]
        self.assertEqual(len(ids), len(set(ids)))

    def test_critic_detects_problems(self):
        import copy
        s = self.state
        bad = copy.deepcopy(s.itinerary)
        first = next(x for x in bad["days"][0]["stops"] if x["kind"] == "place")
        first["start"], first["end"] = 2 * 60, 3 * 60  # 凌晨 2 點逛景點
        issues = check_rules(bad, s.req, s.weather, s.budget, {p["id"]: p for p in s.candidates})
        self.assertIn("CLOSED", {i["code"] for i in issues})

    def test_revision_only_changes_target_day(self):
        s = plan_trip(SAMPLE, LLM())
        day1 = [x["id"] for x in s.itinerary["days"][0]["stops"]]
        msg = revise_trip(s, "第二天下午想換成咖啡廳", LLM())
        self.assertIn("第 2 天", msg)
        self.assertEqual(day1, [x["id"] for x in s.itinerary["days"][0]["stops"]])
        pm = [x for x in s.itinerary["days"][1]["stops"] if 12 * 60 <= x["start"] < 17 * 60]
        cafes = {p["id"] for p in s.candidates if "咖啡" in p["tags"]}
        self.assertTrue(any(x["id"] in cafes for x in pm))

    def test_bad_revision_is_rejected(self):
        s = plan_trip(SAMPLE, LLM())
        self.assertIn("哪一天", revise_trip(s, "隨便改一下", LLM()))


if __name__ == "__main__":
    unittest.main()


class AnyCityViaGoogle(unittest.TestCase):
    """用假的 Google 回應測試「沒有內建資料的城市」整條路徑（不打任何真實 API）。"""

    @staticmethod
    def fake_google(query, area, category=None, n=20, center=None):
        base = {"hours": {wd: (8 * 60, 21 * 60) for wd in range(7)}, "indoor": False, "rating": 4.3}
        if "高鐵" in query:
            return []                                        # 花蓮沒有高鐵
        if "火車站" in query:
            return [{**base, "id": "g_st", "name": f"{area}火車站", "category": "attraction", "tags": [], "meals": [],
                     "lat": 23.9937, "lon": 121.6010, "duration": 1, "cost": 0, "desc": ""}]
        if category == "food":
            meals = ["snack"] if "咖啡" in query else (["breakfast", "lunch"] if "早餐" in query else ["lunch", "dinner"])
            return [{**base, "id": f"g_f{k}_{meals[0]}", "name": f"餐飲{k}{meals[0]}", "category": "food", "tags": ["小吃"], "meals": meals,
                     "lat": 23.99 + k * 0.004, "lon": 121.60 + k * 0.003, "duration": 60, "cost": 150 + 20 * k, "desc": "x"}
                    for k in range(4)]
        return [{**base, "id": f"g_a{k}", "name": f"景點{k}", "category": "attraction", "tags": ["古蹟"], "meals": [],
                 "lat": 23.98 + k * 0.01, "lon": 121.59 + k * 0.006, "duration": 60, "cost": 0 if k else 100,
                 "indoor": k == 2, "desc": "x"} for k in range(6)]

    def test_hualien_plans_without_local_data(self):
        from unittest import mock
        with mock.patch.dict(os.environ, {"GOOGLE_MAPS_API_KEY": "test"}), \
                mock.patch("tripmind.tools.places._google", self.fake_google), \
                mock.patch("tripmind.tools.travel.http_json", side_effect=RuntimeError("no network")):
            s = plan_trip("下個月想去花蓮兩天一夜，從台北搭火車，預算一人 6000，喜歡古蹟", LLM())
        self.assertFalse(s.questions, s.questions)
        self.assertEqual(s.city_data["return_transfer_min"], 15)       # 沒有高鐵 → 用火車站、轉乘較短
        self.assertTrue(s.review["passed"] or s.history)
        names = [x["name"] for d in s.itinerary["days"] for x in d["stops"]]
        self.assertTrue(any(n.startswith("景點") for n in names))
        self.assertTrue(any(n.startswith("餐飲") for n in names))

    def test_unknown_city_without_key_still_asks(self):
        s = plan_trip("想去花蓮玩兩天", LLM())
        self.assertTrue(s.questions)


class GoogleParser(unittest.TestCase):
    RAW = {"places": [
        {"id": "A1", "displayName": {"text": "某某老街咖啡"}, "location": {"latitude": 24.0, "longitude": 121.6}, "rating": 4.5,
         "userRatingCount": 300, "priceLevel": "PRICE_LEVEL_MODERATE", "types": ["cafe", "food", "point_of_interest"],
         "businessStatus": "OPERATIONAL", "formattedAddress": "花蓮縣某路 1 號",
         "regularOpeningHours": {"periods": [{"open": {"day": d, "hour": 10, "minute": 0}, "close": {"day": d, "hour": 18, "minute": 30}} for d in range(7)]}},
        {"id": "B2", "displayName": {"text": "已歇業餐廳"}, "location": {"latitude": 24.0, "longitude": 121.6}, "types": ["restaurant"],
         "businessStatus": "CLOSED_PERMANENTLY", "userRatingCount": 500},
        {"id": "C3", "displayName": {"text": "某飯店"}, "location": {"latitude": 24.0, "longitude": 121.6}, "types": ["lodging"],
         "businessStatus": "OPERATIONAL", "userRatingCount": 500},
        {"id": "D4", "displayName": {"text": "冷門小店"}, "location": {"latitude": 24.0, "longitude": 121.6}, "types": ["cafe"],
         "businessStatus": "OPERATIONAL", "userRatingCount": 3},
        {"id": "E5", "displayName": {"text": "某博物館"}, "location": {"latitude": 24.1, "longitude": 121.5}, "types": ["museum", "tourist_attraction"],
         "businessStatus": "OPERATIONAL", "userRatingCount": 900, "rating": 4.6,
         "regularOpeningHours": {"periods": [{"open": {"day": 2, "hour": 9, "minute": 0}, "close": {"day": 2, "hour": 17, "minute": 0}}]}},
    ]}

    def test_parse(self):
        from unittest import mock
        from tripmind.tools import places
        with mock.patch.dict(os.environ, {"GOOGLE_MAPS_API_KEY": "test"}), mock.patch.object(places, "http_json", return_value=self.RAW):
            food = places._google("咖啡 甜點", "花蓮", "food")
            attr = places._google("古蹟 景點", "花蓮", "attraction")
        self.assertEqual([p["name"] for p in food], ["某某老街咖啡"])          # 歇業 / 住宿 / 評論過少 / 類別不符皆被濾掉
        c = food[0]
        self.assertEqual((c["meals"], c["cost"], c["indoor"], c["hours"][0]), (["snack"], 300, True, (600, 1110)))
        self.assertIn("咖啡", c["tags"])
        m = attr[0]
        self.assertEqual((m["name"], m["indoor"], m["hours"][1], m["hours"][0]), ("某博物館", True, (540, 1020), None))  # Google 週二(day=2) → 內部 weekday 1；其餘公休


class AnchorRegression(unittest.TestCase):
    def test_far_hsr_is_rejected(self):
        """回歸：搜尋「花蓮 高鐵站」曾回傳台北南港站，導致車程 416 分鐘、第 2 天被排空。"""
        from unittest import mock
        from tripmind.tools import places

        def fake(query, area, category=None, n=20, center=None):
            if "高鐵" in query:
                return [{"name": "高鐵南港站", "lat": 25.0525, "lon": 121.6070}]
            return [{"name": f"{area}火車站", "lat": 23.9937, "lon": 121.6010}]

        with mock.patch.dict(os.environ, {"GOOGLE_MAPS_API_KEY": "test"}), mock.patch.object(places, "_google", fake):
            cd = places.build_city("花蓮", "台北")
        self.assertEqual(cd["hsr"]["name"], "花蓮火車站")  # 找不到近處的高鐵站 → 錨點退回火車站
        self.assertEqual(cd["return_transfer_min"], 15)


class CwaParser(unittest.TestCase):
    """欄位名稱與結構取自氣象署 F-D0047-079 的真實回應（2026-12 實測）。"""

    @staticmethod
    def _el(name, key, vals):
        return {"ElementName": name, "Time": [{"StartTime": s, "EndTime": s, "ElementValue": [{key: v}]} for s, v in vals]}

    def test_parse_real_shape(self):
        from unittest import mock
        from tripmind.tools import weather
        W = lambda c: {"Weather": c, "WeatherCode": "10"}
        loc = {"LocationName": "中西區", "WeatherElement": [
            self._el("12小時降雨機率", "ProbabilityOfPrecipitation", [("2026-12-20T06:00:00+08:00", "40"), ("2026-12-20T18:00:00+08:00", "-")]),
            self._el("最高溫度", "MaxTemperature", [("2026-12-20T06:00:00+08:00", "20"), ("2026-12-20T18:00:00+08:00", "18")]),
            self._el("最低溫度", "MinTemperature", [("2026-12-20T06:00:00+08:00", "17"), ("2026-12-20T18:00:00+08:00", "14")]),
            {"ElementName": "天氣現象", "Time": [{"StartTime": "2026-12-20T18:00:00+08:00", "ElementValue": [W("晚上多雲")]},
                                               {"StartTime": "2026-12-20T06:00:00+08:00", "ElementValue": [W("陰短暫陣雨")]}]},
        ]}
        with mock.patch.object(weather, "_fetch", return_value=[loc]):
            r = weather._live("F-D0047-079", "中西區", "2026-12-20")
            self.assertIsNone(weather._live("F-D0047-079", "中西區", "2026-12-25"))   # 不在預報範圍
        self.assertEqual((r["pop"], r["tmin"], r["tmax"], r["condition"]), (40, 14, 20, "陰短暫陣雨"))  # "-" 被略過；取白天天氣


class TransportAndTickets(unittest.TestCase):
    def test_missing_transport_asks(self):
        s = plan_trip("想去台南玩兩天，預算一人 5000", LLM())
        self.assertTrue(any("怎麼去" in q for q in s.questions), s.questions)
        self.assertFalse(s.itinerary)

    def test_public_transport_needs_origin(self):
        s = plan_trip("想搭高鐵去台南玩兩天，預算一人 5000", LLM())
        self.assertTrue(any("哪個城市出發" in q for q in s.questions), s.questions)

    def test_car_has_no_intercity_or_taxi_cost(self):
        s = plan_trip("想跟朋友開車去台南玩兩天一夜，預算一人 5000，喜歡小吃", LLM())
        self.assertEqual(s.req.transport, "car")
        self.assertNotIn("城際交通", s.budget["by_category"])
        self.assertNotIn("市區交通", s.budget["by_category"])
        self.assertTrue(any("油資" in n for n in s.budget["notes"]))
        self.assertNotEqual(s.itinerary["days"][-1]["stops"][-1]["name"].find("返程"), -1)  # 自行返程，不是去高鐵站

    def test_local_has_no_lodging_or_intercity(self):
        s = plan_trip("我住台南，想排兩天的小吃行程，預算一人 2000", LLM())
        self.assertEqual(s.req.transport, "local")
        self.assertNotIn("住宿", s.budget["by_category"])
        self.assertNotIn("城際交通", s.budget["by_category"])

    def test_train_costs_less_than_hsr(self):
        h = plan_trip("從台北搭高鐵去台南玩兩天一夜，預算一人 9000", LLM()).budget["by_category"]["城際交通"]
        t = plan_trip("從台北搭火車去台南玩兩天一夜，預算一人 9000", LLM()).budget["by_category"]["城際交通"]
        self.assertLess(t, h)

    def test_unknown_ticket_is_estimated_by_llm_and_never_silently_zero(self):
        from tripmind.agents import budget_agent
        s = plan_trip(SAMPLE, LLM())
        place = next(p for p in s.candidates if p["category"] == "attraction" and any(x["id"] == p["id"] for d in s.itinerary["days"] for x in d["stops"]))
        place["cost"], place["cost_src"], place.pop("cost_tried", None)
        place["cost"] = None

        class FakeLLM:
            available = True
            def json(self, system, user):
                return {"estimates": [{"n": "1.", "ticket_twd": 80}]}   # 模型回 "1." 也要能對上

        budget_agent.run(s, FakeLLM())
        self.assertEqual((place["cost"], place["cost_src"]), (80, "Gemini 估"))
        self.assertTrue(any(i["category"] == "門票" and i["amount_pp"] == 80 for i in s.budget["items"]))
        # LLM 回 null / 沒有 LLM：標為未知並在備註說明，不計成 0
        place["cost"], place["cost_src"] = None, ""
        place.pop("cost_tried", None)
        budget_agent.run(s, None)
        self.assertIn(place["name"], s.budget["unknown_tickets"])
        self.assertTrue(any("查不到票價" in n for n in s.budget["notes"]))


class SparseDays(unittest.TestCase):
    def test_five_days_on_tiny_offline_data_is_flagged_not_silently_empty(self):
        from datetime import timedelta
        from tripmind.state import Requirements
        d0 = date.today() + timedelta(days=7)
        r = Requirements(city="台南", transport="car", start_date=d0.isoformat(), days=5, people=2, budget_pp=20000, interests=["小吃"])
        s = plan_trip("t", LLM(), req=r)
        self.assertFalse(s.review["passed"])
        self.assertIn("SPARSE", {i["code"] for i in s.review["issues"]})
        self.assertIn("候選地點不足", " ".join(i["msg"] for i in s.review["issues"]))


class ConversationalRevision(unittest.TestCase):
    STEAK = {"id": "g_steak", "name": "老城牛排館", "category": "food", "tags": [], "meals": ["lunch", "dinner"], "lat": 22.993, "lon": 120.203,
             "hours": {wd: (11 * 60, 22 * 60) for wd in range(7)}, "duration": 70, "cost": 600, "indoor": True, "rating": 4.6,
             "desc": "牛排", "cost_src": ""}

    class FakeLLM:
        available = True
        def __init__(self, out): self.out, self.seen = out, None
        def json(self, system, user):
            self.seen = user
            return self.out

    def setUp(self):
        self.s = plan_trip(SAMPLE, LLM())

    def _dinner(self, s, day):
        return next(x for x in s.itinerary["days"][day]["stops"] if x.get("meal") == "晚餐")

    def test_heuristic_parses_free_keyword_and_meal(self):
        r = planner.parse_revision("第一天晚餐想吃牛排", self.s, LLM())
        self.assertEqual((r["day"], r["meal"], r["kind"], r["want"]), (0, "dinner", "food", "牛排"))

    def test_llm_sees_current_itinerary_and_edits_only_that_day(self):
        from unittest import mock
        day2 = [x["id"] for x in self.s.itinerary["days"][1]["stops"]]
        fake = self.FakeLLM({"reply": "好的", "edits": [{"day": 1, "meal": "dinner", "period": None, "kind": "food", "want": "牛排"}]})
        with mock.patch("tripmind.pipeline.search_places", return_value=[dict(self.STEAK)]):
            msg = revise_trip(self.s, "晚上我想吃點肉，牛排之類的", fake, history=[("user", "hi")])
        self.assertIn("第 1 天晚餐已換成「老城牛排館」", msg)
        self.assertEqual(self._dinner(self.s, 0)["name"], "老城牛排館")
        self.assertEqual(day2, [x["id"] for x in self.s.itinerary["days"][1]["stops"]])      # 第 2 天沒動
        self.assertIn("目前行程", fake.seen)                                                   # 行程確實有傳給 LLM
        self.assertIn(next(x for x in self.s.itinerary["days"][1]["stops"] if x["kind"] == "food")["name"], fake.seen)

    def test_question_is_answered_without_touching_itinerary(self):
        before = repr(self.s.itinerary)
        fake = self.FakeLLM({"reply": "第二天 08:30 吃早餐。", "edits": []})
        self.assertEqual(revise_trip(self.s, "第二天幾點開始？", fake), "第二天 08:30 吃早餐。")
        self.assertEqual(before, repr(self.s.itinerary))

    def test_llm_garbage_edits_are_ignored_and_falls_back(self):
        fake = self.FakeLLM({"reply": "ok", "edits": [{"day": 99, "kind": "food", "want": "牛排"}, {"day": 1, "kind": "???", "want": "x"}]})
        self.assertEqual(revise_trip(self.s, "隨便", fake), "ok")   # 無效修改全被丟掉 → 視為只是回覆，行程不變

    def test_search_finds_nothing_is_reported_honestly(self):
        msg = revise_trip(self.s, "第一天晚餐想吃牛排", LLM())     # 離線資料沒有牛排
        self.assertIn("找不到", msg)

    def test_no_llm_fallback_still_works_with_search(self):
        from unittest import mock
        with mock.patch("tripmind.pipeline.search_places", return_value=[dict(self.STEAK)]):
            msg = revise_trip(self.s, "第一天晚餐想吃牛排", LLM())
        self.assertEqual(self._dinner(self.s, 0)["name"], "老城牛排館", msg)


class FreeTextPreferences(unittest.TestCase):
    def test_parse_preferences(self):
        likes, avoids = planner.parse_preferences("喜歡海鮮、老街 夕陽，美食和咖啡，不吃辣、避開人多")
        self.assertEqual(likes, ["海鮮", "老街", "夕陽", "小吃", "咖啡"])      # 「美食」併入「小吃」
        self.assertEqual(avoids, ["辣", "人多"])
        self.assertEqual(planner.parse_preferences(""), ([], []))
        self.assertEqual(planner.parse_preferences("這是一段超過十二個字的很長很長的描述不會被當成關鍵字")[0], [])

    def _plan(self, **kw):
        from datetime import timedelta
        from tripmind.state import Requirements
        d0 = date.today() + timedelta(days=7)
        r = Requirements(city="台南", transport="car", start_date=d0.isoformat(), days=1, people=2, budget_pp=9000, **kw)
        return plan_trip("t", LLM(), req=r)

    @staticmethod
    def _stops(s, kind=None):
        return [x for d in s.itinerary["days"] for x in d["stops"] if x["kind"] in ((kind,) if kind else ("place", "food"))]

    def test_rare_preference_does_not_starve_meals(self):
        """回歸：偏好「牛肉」曾讓候選池只剩一間牛肉湯，午餐與其他餐全部消失。"""
        s = self._plan(interests=["牛肉"])
        meals = {x["meal"] for x in self._stops(s, "food")}
        self.assertTrue({"午餐", "晚餐"} & meals, meals)

    def test_free_keyword_matches_name_not_only_tags(self):
        s = self._plan(interests=["百貨"])      # 「百貨」不是預設標籤，只出現在「林百貨」的名稱裡
        self.assertEqual(self._stops(s, "place")[0]["name"], "林百貨")

    def test_avoid_excludes_a_place_that_would_otherwise_be_chosen(self):
        base = self._plan()
        victim = self._stops(base, "place")[0]["name"]      # 基準版一定會排的景點
        s = self._plan(avoid=[victim[:3]])
        self.assertIn(victim, [x["name"] for x in self._stops(base)])
        self.assertNotIn(victim, [x["name"] for x in self._stops(s)])


class InterpretPreferences(unittest.TestCase):
    class Fake:
        available = True
        def __init__(self, out): self.out = out
        def json(self, system, user): return self.out

    def test_llm_extracts_from_whole_sentence(self):
        out = {"likes": ["海鮮", "美食"], "avoid": ["辣"]}
        self.assertEqual(planner.interpret_preferences("我喜歡海鮮，但不太能吃辣", self.Fake(out)), (["海鮮", "小吃"], ["辣"]))

    def test_bad_llm_output_falls_back_to_heuristic(self):
        self.assertEqual(planner.interpret_preferences("海鮮、不吃辣", self.Fake({"oops": 1})), (["海鮮"], ["辣"]))

    def test_no_llm_and_empty(self):
        self.assertEqual(planner.interpret_preferences("海鮮、不吃辣", LLM()), (["海鮮"], ["辣"]))
        self.assertEqual(planner.interpret_preferences("  ", self.Fake({})), ([], []))


class HotelAgent(unittest.TestCase):
    HOTELS = [{"id": f"g_h{i}", "name": n, "lat": 22.99 + i / 1000, "lon": 120.2, "rating": r, "reviews": 300, "desc": "台南市"}
              for i, (n, r) in enumerate([("海景大飯店", 4.6), ("中庸旅店", 4.3), ("背包客棧", 4.0)], 1)]

    class Fake:
        available = True
        def __init__(self, out): self.out = out
        def json(self, system, user): return self.out

    def _trip(self, llm, hotels=None):
        from unittest import mock
        from tripmind.agents import hotel_agent
        s = plan_trip(SAMPLE, LLM())
        with mock.patch.object(hotel_agent, "search_hotels", return_value=[dict(h) for h in (hotels or self.HOTELS)]):
            hotel_agent.run(s, llm)
        return s

    def test_llm_picks_real_hotel_and_price_flows_to_budget(self):
        s = self._trip(self.Fake({"estimates": [{"n": 1, "room_twd": 3600}, {"n": 2, "room_twd": 2200}, {"n": 3, "room_twd": 1100}], "pick": 1}))
        h = s.city_data["hotels"]
        self.assertEqual((h["comfort"]["name"], h["comfort"]["price_room"]), ("海景大飯店", 3600))
        self.assertLess(h["budget"]["price_room"], h["comfort"]["price_room"])
        self.assertTrue(s.city_data["hotels_real"])

    def test_invalid_pick_falls_back_to_best_priced_hotel_within_budget(self):
        s = self._trip(self.Fake({"estimates": [{"n": 1, "room_twd": 9000}, {"n": 2, "room_twd": 2200}, {"n": 3, "room_twd": None}], "pick": 99}))
        self.assertEqual(s.city_data["hotels"]["comfort"]["name"], "中庸旅店")

    def test_picked_hotel_without_price_gets_its_own_estimate(self):
        class Seq(self.Fake):
            def json(self, system, user):
                return {"room_twd": 3000} if "不可回 null" in system else self.out
        s = self._trip(Seq({"estimates": [{"n": 1, "room_twd": None}, {"n": 2, "room_twd": 2200}], "pick": 1}))
        h = s.city_data["hotels"]["comfort"]
        self.assertEqual((h["name"], h["price_room"]), ("海景大飯店", 3000))     # 仍是原本挑的那間，只是補上估價

    def test_no_prices_keeps_generic_tiers(self):
        s = self._trip(self.Fake({"estimates": [{"n": 1, "room_twd": None}], "pick": 1}))
        self.assertNotIn("hotels_real", s.city_data)

    def test_no_llm_keeps_generic_tiers(self):
        s = self._trip(LLM())
        self.assertNotIn("hotels_real", s.city_data)

    def test_end_to_end_hotel_stop_and_budget_show_chosen_hotel(self):
        from unittest import mock
        from tripmind.agents import hotel_agent
        fake = self.Fake({"estimates": [{"n": 1, "room_twd": 3600}], "pick": 1})
        with mock.patch.object(hotel_agent, "search_hotels", return_value=[dict(self.HOTELS[0])]):
            s = plan_trip(SAMPLE, fake)
        stops = [x["name"] for d in s.itinerary["days"] for x in d["stops"] if x["kind"] == "hotel"]
        self.assertTrue(any("海景大飯店" in n and "3,600" in n for n in stops), stops)
        self.assertTrue(any("海景大飯店" in i["label"] for i in s.budget["items"]))


class PdfExport(unittest.TestCase):
    def test_full_and_per_day_pdfs_with_embedded_chinese_font(self):
        from tripmind.pdf import all_pdfs
        s = plan_trip(SAMPLE, LLM())
        pdfs = all_pdfs(s)
        self.assertEqual(len(pdfs), 1 + s.req.days)
        self.assertTrue(all(b.startswith(b"%PDF-") for b in pdfs.values()))
        self.assertTrue(all(b"NotoSansTC" in b or b"NotoTC" in b for b in pdfs.values()))   # 字型已嵌入，不依賴閱讀器的系統字型
        full = next(b for n, b in pdfs.items() if "完整" in n)
        self.assertGreater(len(full), max(len(b) for n, b in pdfs.items() if "完整" not in n))
