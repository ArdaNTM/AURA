import copy
import pathlib
import sys
import unittest

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1]))
from a1_monthly_budget import assess, utc


class MonthlyBudget(unittest.TestCase):
    def setUp(self):
        self.now = utc("2026-12-03T12:00:00Z")
        self.start = utc("2026-12-01T00:00:00Z")
        self.end = utc("2026-12-01T00:00:00Z").replace(day=2)
        self.now = self.now.replace(day=4)
        self.launch = self.now
        self.doc = {"data": {"items": [
            {"sku-part-number": sku, "unit": unit, "computed-quantity": value,
             "time-usage-started": self.start.isoformat(), "time-usage-ended": self.end.isoformat()}
            for sku, unit, value in [("B93297", "OCPU per hour", 48), ("B93298", "Gigabyte per hour", 288)]
        ]}}

    def run_review(self, *bounds):
        return assess(self.doc, self.now, self.start, self.end, self.launch, *(bounds or (0, 0)))

    def test_exact_month_projection_with_prior_usage(self):
        result = self.run_review(120, 720)
        self.assertEqual(result["remaining_utc_month_hours"], 660)
        self.assertEqual(result["meters"]["ocpu_hours"]["headroom"], "12")
        self.assertEqual(result["meters"]["memory_gb_hours"]["headroom"], "72")
        self.assertTrue(result["estimated_a1_meters_fit"])
        self.assertFalse(result["apply_authorized"])
        self.assertFalse(result["zero_cost_guaranteed"])

    def test_prior_terminated_capacity_is_not_erased(self):
        self.doc["data"]["items"][0]["computed-quantity"] = 61
        self.assertFalse(self.run_review(120, 720)["estimated_a1_meters_fit"])

    def test_ceiling_of_fractional_remaining_hour(self):
        self.launch = self.launch.replace(minute=59)
        self.assertEqual(self.run_review()["remaining_utc_month_hours"], 660)

    def test_invalid_export_shapes_fail_closed(self):
        initial = self.doc
        for wrong in (
            lambda d: d["data"]["items"].pop(),
            lambda d: d["data"]["items"][0].update({"unit": "OCPU seconds"}),
            lambda d: d["data"]["items"][0].update({"sku-part-number": "B93298"}),
            lambda d: d["data"]["items"][0].update({"computed-quantity": "NaN"}),
            lambda d: d["data"]["items"][0].update({"time-usage-ended": "2026-12-03T00:00:00Z"}),
            lambda d: d.update({"opc-next-page": "page"}),
        ):
            with self.subTest(wrong=wrong):
                self.doc = copy.deepcopy(initial)
                wrong(self.doc)
                with self.assertRaises((ValueError, KeyError)):
                    self.run_review()

    def test_no_first_two_days_or_unsettled_as_zero(self):
        self.now = self.now.replace(day=3)
        self.launch = self.now
        with self.assertRaises(ValueError):
            self.run_review()

    def test_future_or_invalid_bound_rejected(self):
        with self.assertRaises(ValueError):
            self.run_review(-1, 0)
        self.launch = self.launch.replace(month=11)
        with self.assertRaises(ValueError):
            self.run_review()


if __name__ == "__main__":
    unittest.main()
