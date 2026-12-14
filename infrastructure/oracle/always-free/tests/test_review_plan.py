import copy
import importlib.util
import pathlib
import unittest

spec = importlib.util.spec_from_file_location("review_plan", pathlib.Path(__file__).parents[1] / "review_plan.py")
review = importlib.util.module_from_spec(spec)
spec.loader.exec_module(review)


def plan():
    rows = {
        "oci_core_instance.aura": {
            "shape": "VM.Standard.A1.Flex",
            "shape_config": [{"ocpus": 2, "memory_in_gbs": 12}],
            "source_details": [{"source_type": "image", "source_id": review.IMAGE, "boot_volume_size_in_gbs": "50", "boot_volume_vpus_per_gb": "10"}],
            "launch_options": [{"is_pv_encryption_in_transit_enabled": True}],
            "instance_options": [{"are_legacy_imds_endpoints_disabled": True}],
            "create_vnic_details": [{"assign_public_ip": True}],
        },
        "oci_core_volume.data": {"size_in_gbs": "50", "vpus_per_gb": "0"},
        "oci_core_volume_attachment.data": {"is_pv_encryption_in_transit_enabled": True, "attachment_type": "paravirtualized"},
        "oci_core_security_list.aura": {"ingress_security_rules": []},
    }
    return {
        "format_version": "1.2",
        "resource_changes": [
            {"address": name, "mode": "managed", "change": {"actions": ["create"], "after": rows.get(name, {})}}
            for name in sorted(review.EXPECTED)
        ],
    }


def row(value, name):
    return next(x["change"] for x in value["resource_changes"] if x["address"] == name)


def ingress(source, port):
    return {"protocol": "6", "source_type": "CIDR_BLOCK", "stateless": False, "source": source, "tcp_options": [{"min": port, "max": port}]}


class PlanReview(unittest.TestCase):
    def test_exact_default(self):
        review.check(plan())

    def test_owner_policy(self):
        value = plan()
        row(value, "oci_core_security_list.aura")["after"]["ingress_security_rules"] = [ingress("203.0.113.5/32", 22)]
        review.check(value, ssh="203.0.113.5/32")
        with self.assertRaises(ValueError):
            review.check(value)

    def test_public_ssh_database_and_wide_port_refused(self):
        for source, port in [("0.0.0.0/0", 22), ("0.0.0.0/0", 5432), ("203.0.113.5/32", 8002)]:
            with self.subTest(port=port):
                value = plan()
                row(value, "oci_core_security_list.aura")["after"]["ingress_security_rules"] = [ingress(source, port)]
                with self.assertRaises(ValueError):
                    review.check(value, ssh="203.0.113.5/32")

    def test_https_is_explicit(self):
        value = plan()
        row(value, "oci_core_security_list.aura")["after"]["ingress_security_rules"] = [ingress("0.0.0.0/0", 443)]
        review.check(value, https=True)
        with self.assertRaises(ValueError):
            review.check(value, https=False)

    def test_wider_instance_or_disks_rejected(self):
        for field, update in [("shape", "VM.GPU.A10.1"), ("shape_config", [{"ocpus": 4, "memory_in_gbs": 24}]), ("instance_options", [{"are_legacy_imds_endpoints_disabled": False}])]:
            with self.subTest(field=field):
                value = plan()
                row(value, "oci_core_instance.aura")["after"][field] = update
                with self.assertRaises(ValueError):
                    review.check(value)
        value = plan()
        row(value, "oci_core_volume.data")["after"]["size_in_gbs"] = "150"
        with self.assertRaises(ValueError):
            review.check(value)

    def test_unrelated_or_destructive_changes_rejected(self):
        value = plan()
        disk = row(value, "oci_core_volume.data")
        for actions in (["delete", "create"], ["update"], ["delete"], ["no-op"]):
            disk["actions"] = actions
            with self.assertRaises(ValueError):
                review.check(value)
        value = plan()
        extra = copy.deepcopy(value["resource_changes"][0])
        extra["address"] = "oci_core_nat_gateway.not_allowed"
        value["resource_changes"].append(extra)
        with self.assertRaises(ValueError):
            review.check(value)

    def test_drift_rejected(self):
        value = plan()
        value["resource_drift"] = [{"address": "oci_core_instance.aura"}]
        with self.assertRaises(ValueError):
            review.check(value)


if __name__ == "__main__":
    unittest.main()
