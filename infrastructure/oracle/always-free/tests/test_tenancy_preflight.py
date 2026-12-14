from datetime import datetime, timezone
from pathlib import Path
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import tenancy_preflight as p

T = "ocid1.tenancy.oc1..aaaa"
C = "ocid1.compartment.oc1..bbbb"
AD = "test:EU-FRANKFURT-1-AD-1"
NOW = datetime(2026, 12, 14, tzinfo=timezone.utc)


class Inventory(unittest.TestCase):
    def setUp(self):
        self.home = p.REGION
        self.storage = False
        self.old = False
        self.denied = False
        self.amount = 999
        self.items = [{"currency": "EUR", "computed-amount": "0.12"}]
        self.calls = []

    def get(self, *args):
        self.calls.append(args)
        svc, obj, op = args[:3]
        if (svc, obj, op) == ("iam", "region-subscription", "list"):
            return [{"region-name":self.home,"is-home-region":True,"status":"READY"}]
        if (svc, obj, op) == ("iam", "compartment", "list"):
            assert "--all" in args and "ANY" in args
            return [{"id":C,"lifecycle-state":"ACTIVE"}]
        if (svc, obj, op) == ("iam", "availability-domain", "list"):
            return [{"name":AD}]
        if (svc, obj, op) == ("compute", "instance", "list"):
            return [{"shape":"VM.Standard.A1.Flex","lifecycle-state":"STOPPED"}] if self.old and T in args else []
        if svc == "bv" and op == "list":
            if self.denied:
                raise ValueError("Access denied")
            return [{"id":"disk","size-in-gbs":50,"lifecycle-state":"AVAILABLE"}] if self.storage and T in args and obj == "boot-volume" else []
        if (svc,obj,op) == ("limits","resource-availability","get"):
            return {"available": self.amount}
        if (svc,obj,op) == ("usage-api","usage-summary","request-summarized-usages"):
            assert "--filter" not in args and "--tenant-id" in args
            return {"items":self.items}
        raise AssertionError(args)

    def test_root_and_child_included_cost_keeps_currency(self):
        r = p.inventory(self.get,T,C,AD,NOW)
        self.assertEqual(r["frankfurt_compartments_scanned"],2)
        self.assertEqual(r["tenancy_cost_per_currency"],{"EUR":"0.12"})
        self.assertTrue(r["inventory_limits_fit_new_stack_and_reserve"])
        self.assertFalse(r["zero_cost_guaranteed"])
        self.assertFalse(r["apply_authorized"])

    def test_existing_boot_and_stopped_a1_reduce_headroom(self):
        self.storage = self.old = True
        r = p.inventory(self.get,T,C,AD,NOW)
        self.assertEqual(r["storage_left_after_new_stack_gb"],"50")
        self.assertFalse(r["inventory_limits_fit_new_stack_and_reserve"])

    def test_wrong_region_and_denied_access_not_success(self):
        self.home = "eu-paris-1"
        with self.assertRaises(ValueError):
            p.inventory(self.get,T,C,AD,NOW)
        self.home = p.REGION
        self.denied = True
        with self.assertRaises(ValueError):
            p.inventory(self.get,T,C,AD,NOW)

    def test_ad_availability_and_unavailable_billing(self):
        self.amount = 1
        self.items = []
        r = p.inventory(self.get,T,C,AD,NOW)
        self.assertFalse(r["inventory_limits_fit_new_stack_and_reserve"])
        self.assertFalse(r["cost_rows_available"])


if __name__ == "__main__":
    unittest.main()
