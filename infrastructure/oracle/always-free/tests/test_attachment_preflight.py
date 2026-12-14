import copy
import unittest

import attachment_preflight as check

COMP = "ocid1.compartment.oc1..scope"
AD = "scope:EU-FRANKFURT-1-AD-1"
VM = "ocid1.instance.oc1.eu-frankfurt-1.aaa"
VOL = "ocid1.volume.oc1.eu-frankfurt-1.bbb"
BOOT = "ocid1.bootvolume.oc1.eu-frankfurt-1.ccc"


class AttachmentPreflight(unittest.TestCase):
    def setUp(self):
        scope = {"compartment-id": COMP, "availability-domain": AD}
        self.fixtures = {
            ("compute", "instance", "get"): {
                **scope, "id": VM, "shape": check.SHAPE, "image-id": check.IMAGE, "lifecycle-state": "RUNNING",
                "shape-config": {"ocpus": 2, "memory-in-gbs": 12}, "launch-options": {
                    "network-type": check.PV, "boot-volume-type": check.PV, "remote-data-volume-type": check.PV,
                    "is-pv-encryption-in-transit-enabled": True}},
            ("compute", "image", "get"): {"id": check.IMAGE,
                                         "launch-options": {"is-pv-encryption-in-transit-enabled": True}},
            ("bv", "volume", "get"): {**scope, "id": VOL, "lifecycle-state": "AVAILABLE",
                                     "size-in-gbs": 50, "vpus-per-gb": 0},
            ("compute", "image-shape-compatibility-entry", "get"): {"shape": check.SHAPE, "image-id": check.IMAGE},
            ("compute", "boot-volume-attachment", "list"): [
                {"lifecycle-state": "ATTACHED", "instance-id": VM, "boot-volume-id": BOOT}],
            ("bv", "boot-volume", "get"): {**scope, "id": BOOT, "lifecycle-state": "AVAILABLE",
                                          "size-in-gbs": 50, "vpus-per-gb": 10},
            ("compute", "volume-attachment", "list"): [],
            ("compute", "device", "list-instance"): [{"name": check.DEVICE, "is-available": True}],
        }
        self.calls = []

    def inspect(self):
        def get(*command):
            self.calls.append(command)
            return self.fixtures[command[:3]]
        return check.inspect(get, VM, VOL, COMP, AD)

    def test_exact_shape_volume_boot_device_with_no_writes(self):
        report = self.inspect()
        self.assertTrue(report["observable_prerequisites_met"])
        self.assertTrue(report["previous_api_rejection_still_requires_oracle_confirmation"])
        self.assertFalse(report["apply_authorized"])
        self.assertEqual(len(self.calls), 8)
        self.assertIn("--shape-name", self.calls[3])
        self.assertFalse(any(c in str(report) for c in (VM, VOL, BOOT)))
        self.assertIn("--all", self.calls[-2])

    def test_configured_true_does_not_override_null_image_capability(self):
        self.fixtures["compute", "image", "get"]["launch-options"]["is-pv-encryption-in-transit-enabled"] = None
        report = self.inspect()
        self.assertFalse(report["observable_prerequisites_met"])
        self.assertFalse(report["checks"]["image_reports_pv_transit_support"])

    def test_rejects_mismatch_and_existing_attachment(self):
        original = copy.deepcopy(self.fixtures)
        for key, update in (
            (("bv", "volume", "get"), {"availability-domain": "scope:EU-FRANKFURT-1-AD-2"}),
            (("bv", "volume", "get"), {"size-in-gbs": 51}),
            (("bv", "boot-volume", "get"), {"vpus-per-gb": 20}),
            (("compute", "image-shape-compatibility-entry", "get"), {"shape": "VM.Standard.A2.Flex"}),
        ):
            with self.subTest(key=key, update=update):
                self.fixtures = copy.deepcopy(original)
                self.fixtures[key].update(update)
                self.assertFalse(self.inspect()["observable_prerequisites_met"])
        self.fixtures = original
        self.fixtures["compute", "volume-attachment", "list"] = [{"lifecycle-state": "ATTACHING"}]
        self.assertFalse(self.inspect()["observable_prerequisites_met"])
        self.fixtures["compute", "volume-attachment", "list"] = []
        self.fixtures["compute", "device", "list-instance"] = []
        self.assertFalse(self.inspect()["observable_prerequisites_met"])


if __name__ == "__main__":
    unittest.main()
