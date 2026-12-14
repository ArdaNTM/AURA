import base64
import copy
import importlib.util
import pathlib
import unittest

spec = importlib.util.spec_from_file_location("review_plan", pathlib.Path(__file__).parents[1] / "review_plan.py")
review = importlib.util.module_from_spec(spec)
spec.loader.exec_module(review)


COMP = "ocid1.compartment.oc1..aaaaexample"
AD = "EXAMPLE:EU-FRANKFURT-1-AD-1"
KEY = "ssh-ed25519 " + base64.b64encode(b"\x00\x00\x00\x0bssh-ed25519\x00\x00\x00\x20" + bytes(range(32))).decode()
FP = review.fingerprint(KEY)
KW = dict(compartment=COMP, ad=AD, ssh_key_fingerprint=FP)


def egress(dest, proto, port):
    return {"protocol": proto, "destination_type": "CIDR_BLOCK", "stateless": False, "destination": dest,
            ("tcp_options" if proto == "6" else "udp_options"): [{"min": port, "max": port}]}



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
    instance, volume = "oci_core_instance.aura", "oci_core_volume.data"
    vcn, sec = "oci_core_vcn.aura", "oci_core_security_list.aura"
    subnet, route = "oci_core_subnet.aura", "oci_core_route_table.aura"
    igw, attachment = "oci_core_internet_gateway.aura", "oci_core_volume_attachment.data"
    for a in review.EXPECTED:
        rows.setdefault(a, {})
        if a != attachment:
            rows[a]["compartment_id"] = COMP
    for a in (instance, volume):
        rows[a]["availability_domain"] = AD
    rows[instance]["metadata"] = {"ssh_authorized_keys": KEY}
    rows[attachment]["device"] = "/dev/oracleoci/oraclevdb"
    rows[route]["route_rules"] = [{"destination": "0.0.0.0/0", "destination_type": "CIDR_BLOCK"}]
    rows[sec]["egress_security_rules"] = [
        egress("0.0.0.0/0", "6", p) for p in (80, 443)
    ] + [egress("169.254.169.254/32", proto, p) for proto, p in (("6", 53), ("17", 53), ("17", 123))]
    expr = {a: {} for a in review.EXPECTED}
    unknown = {a: {"id": True} for a in review.EXPECTED}

    def ref(a, field, target, nested=None, collection=False):
        exp, unk = expr[a], unknown[a]
        if nested:
            exp, unk = {}, {}
            expr[a][nested], unknown[a][nested] = [exp], [unk]
        exp[field] = {"references": [target + ".id", target]}
        unk[field] = [True] if collection else True

    for a in (igw, route, sec, subnet):
        ref(a, "vcn_id", vcn)
    ref(subnet, "route_table_id", route)
    ref(subnet, "security_list_ids", sec, collection=True)
    ref(instance, "subnet_id", subnet, nested="create_vnic_details")
    ref(route, "network_entity_id", igw, nested="route_rules")
    ref(attachment, "instance_id", instance)
    ref(attachment, "volume_id", volume)
    return {
        "format_version": "1.2",
        "configuration": {"root_module": {"resources": [
            {"address": a, "expressions": expr[a]} for a in review.EXPECTED
        ]}},
        "resource_changes": [
            {"address": name, "mode": "managed", "change": {"actions": ["create"], "after": rows.get(name, {}), "after_unknown": unknown[name]}}
            for name in sorted(review.EXPECTED)
        ],
    }


def row(value, name):
    return next(x["change"] for x in value["resource_changes"] if x["address"] == name)


def ingress(source, port):
    return {"protocol": "6", "source_type": "CIDR_BLOCK", "stateless": False, "source": source, "tcp_options": [{"min": port, "max": port}]}


class PlanReview(unittest.TestCase):
    def test_exact_default(self):
        review.check(plan(), **KW)

    def test_owner_policy(self):
        value = plan()
        row(value, "oci_core_security_list.aura")["after"]["ingress_security_rules"] = [ingress("203.0.113.5/32", 22)]
        review.check(value, **KW, ssh="203.0.113.5/32")
        with self.assertRaises(ValueError):
            review.check(value, **KW)

    def test_public_ssh_database_and_wide_port_refused(self):
        for source, port in [("0.0.0.0/0", 22), ("0.0.0.0/0", 5432), ("203.0.113.5/32", 8002)]:
            with self.subTest(port=port):
                value = plan()
                row(value, "oci_core_security_list.aura")["after"]["ingress_security_rules"] = [ingress(source, port)]
                with self.assertRaises(ValueError):
                    review.check(value, **KW, ssh="203.0.113.5/32")

    def test_https_is_explicit(self):
        value = plan()
        row(value, "oci_core_security_list.aura")["after"]["ingress_security_rules"] = [ingress("0.0.0.0/0", 443)]
        review.check(value, **KW, https=True)
        with self.assertRaises(ValueError):
            review.check(value, **KW, https=False)

    def test_wider_instance_or_disks_rejected(self):
        for field, update in [("shape", "VM.GPU.A10.1"), ("shape_config", [{"ocpus": 4, "memory_in_gbs": 24}]), ("instance_options", [{"are_legacy_imds_endpoints_disabled": False}])]:
            with self.subTest(field=field):
                value = plan()
                row(value, "oci_core_instance.aura")["after"][field] = update
                with self.assertRaises(ValueError):
                    review.check(value, **KW)
        value = plan()
        row(value, "oci_core_volume.data")["after"]["size_in_gbs"] = "150"
        with self.assertRaises(ValueError):
            review.check(value, **KW)

    def test_unrelated_or_destructive_changes_rejected(self):
        value = plan()
        disk = row(value, "oci_core_volume.data")
        for actions in (["delete", "create"], ["update"], ["delete"], ["no-op"]):
            disk["actions"] = actions
            with self.assertRaises(ValueError):
                review.check(value, **KW)
        value = plan()
        extra = copy.deepcopy(value["resource_changes"][0])
        extra["address"] = "oci_core_nat_gateway.not_allowed"
        value["resource_changes"].append(extra)
        with self.assertRaises(ValueError):
            review.check(value, **KW)

    def test_drift_rejected(self):
        value = plan()
        value["resource_drift"] = [{"address": "oci_core_instance.aura"}]
        with self.assertRaises(ValueError):
            review.check(value, **KW)

    def test_defensive_negative_inputs(self):
        for name, changes in [
            ("oci_core_security_list.aura", {"egress_security_rules": [egress("0.0.0.0/0", "6", 22)]}),
            ("oci_core_instance.aura", {"metadata": {"ssh_authorized_keys": KEY, "user_data": "example"}}),
            ("oci_core_instance.aura", {"metadata": {"ssh_authorized_keys": KEY + "\n" + KEY}}),
            ("oci_core_instance.aura", {"extended_metadata": {"unexpected": True}}),
            ("oci_core_instance.aura", {"availability_domain": "UNEXPECTED"}),
            ("oci_core_instance.aura", {"create_vnic_details": [{"assign_public_ip": True, "nsg_ids": ["unknown"]}]}),
            ("oci_core_volume.data", {"compartment_id": "ocid1.compartment.oc1..wrong"}),
            ("oci_core_subnet.aura", {"security_list_ids": ["unexpected"]}),
            ("oci_core_volume_attachment.data", {"volume_id": "unexpected"}),
        ]:
            with self.subTest(name=name, fields=list(changes)):
                value = plan()
                row(value, name)["after"].update(changes)
                with self.assertRaises(ValueError):
                    review.check(value, **KW)

    def test_provider_computed_only_extensions(self):
        value = plan()
        inst = row(value, "oci_core_instance.aura")
        inst["after_unknown"]["extended_metadata"] = True
        inst["after_unknown"]["create_vnic_details"][0]["nsg_ids"] = True
        review.check(value, **KW)
        cfg = next(x["expressions"] for x in value["configuration"]["root_module"]["resources"]
                   if x["address"] == "oci_core_instance.aura")
        cfg["extended_metadata"] = {"references": ["var.unreviewed"]}
        with self.assertRaises(ValueError):
            review.check(value, **KW)
        del cfg["extended_metadata"]
        cfg["create_vnic_details"][0]["nsg_ids"] = {"references": ["var.unreviewed"]}
        with self.assertRaises(ValueError):
            review.check(value, **KW)

    def test_wrong_owner_fingerprint_rejected(self):
        with self.assertRaises(ValueError):
            review.check(plan(), **(KW | {"ssh_key_fingerprint": "SHA256:" + "A" * 43}))

    def test_unknown_sensitive_fields_and_reference_mismatch_rejected(self):
        value = plan()
        row(value, "oci_core_instance.aura")["after_unknown"]["metadata"] = True
        with self.assertRaises(ValueError):
            review.check(value, **KW)
        value = plan()
        cfg = next(x for x in value["configuration"]["root_module"]["resources"]
                   if x["address"] == "oci_core_subnet.aura")
        cfg["expressions"]["security_list_ids"] = {"constant_value": ["unexpected"]}
        with self.assertRaises(ValueError):
            review.check(value, **KW)


if __name__ == "__main__":
    unittest.main()
