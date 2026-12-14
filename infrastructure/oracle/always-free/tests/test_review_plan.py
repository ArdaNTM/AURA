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
            "launch_options": [{"is_pv_encryption_in_transit_enabled": True, "network_type": "PARAVIRTUALIZED"}],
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


def recovery(attachment_only=False):
    value = plan()
    raw = {"version": 4, "serial": 7, "lineage": "owner-stack-lineage", "resources": []}
    ids = {addr: f"ocid1.{kind}.oc1.eu-frankfurt-1.aaaaexample" for addr, kind in review.OCI_IDS.items()
           if attachment_only or addr != "oci_core_instance.aura"}
    for addr, ocid in ids.items():
        resource, name = addr.split(".")
        raw["resources"].append({"type": resource, "name": name, "mode": "managed",
                                 "instances": [{"attributes": {"id": ocid}}]})
        change = row(value, addr)
        change["after"]["id"] = ocid
        change["actions"] = ["no-op"]
    if attachment_only:
        inst = row(value, "oci_core_instance.aura")
        inst["after"]["launch_options"][0].update(boot_volume_type="PARAVIRTUALIZED",
                                                  remote_data_volume_type="PARAVIRTUALIZED")
        value["variables"] = {"acknowledge_pv_attachment_compatibility": {"value": True}}
        next(r for r in raw["resources"] if r["type"] == "oci_core_instance")[
            "instances"][0]["attributes"]["launch_options"] = copy.deepcopy(inst["after"]["launch_options"])
    for entry in value["configuration"]["root_module"]["resources"]:
        change = row(value, entry["address"])
        for attr, exp in entry["expressions"].items():
            items = [(attr, exp, change["after"], change["after_unknown"])]
            if isinstance(exp, list):
                items = [(key, edge, change["after"][attr][0], change["after_unknown"][attr][0])
                         for key, edge in exp[0].items()]
            for key, edge, dst, unknown in items:
                refs = [ref[:-3] for ref in edge["references"] if ref.endswith(".id")]
                if refs[0] in ids:
                    dst[key] = [ids[refs[0]]] if key == "security_list_ids" else ids[refs[0]]
                    del unknown[key]
        if entry["address"] in ids:
            change["before"] = copy.deepcopy(change["after"])
            change["after_unknown"] = {}
    return value, raw


def ingress(source, port):
    return {"protocol": "6", "source_type": "CIDR_BLOCK", "stateless": False, "source": source, "tcp_options": [{"min": port, "max": port}]}


class PlanReview(unittest.TestCase):
    def test_recovery_exact_six_unchanged_two_create(self):
        value, raw = recovery()
        review.check(value, **KW, recovery_state=raw)
        with self.assertRaises(ValueError):
            review.check(value, **KW)
        with self.assertRaises(ValueError):
            review.check(plan(), **KW, recovery_state=raw)

    def test_recovery_rejects_replaced_drifted_or_wrong_state(self):
        for kind in ("replace", "delete", "update", "drift", "wrong_id", "wrong_volume_ref",
                     "wrong_subnet_ref", "wrong_before", "import", "extra_state", "tainted"):
            with self.subTest(kind=kind):
                value, raw = recovery()
                volume = row(value, "oci_core_volume.data")
                if kind in {"replace", "delete", "update"}:
                    volume["actions"] = ["delete", "create"] if kind == "replace" else [kind]
                elif kind == "drift":
                    value["resource_drift"] = [{"address": "oci_core_volume.data"}]
                elif kind == "wrong_id":
                    raw["resources"][0]["instances"][0]["attributes"]["id"] += "wrong"
                elif kind == "wrong_volume_ref":
                    row(value, "oci_core_volume_attachment.data")["after"]["volume_id"] += "wrong"
                elif kind == "wrong_subnet_ref":
                    row(value, "oci_core_instance.aura")["after"]["create_vnic_details"][0]["subnet_id"] += "wrong"
                elif kind == "wrong_before":
                    volume["before"]["size_in_gbs"] = "51"
                elif kind == "import":
                    volume["importing"] = {"id": volume["after"]["id"]}
                elif kind == "extra_state":
                    raw["resources"].append(copy.deepcopy(raw["resources"][0]))
                elif kind == "tainted":
                    raw["resources"][0]["instances"][0]["status"] = "tainted"
                with self.assertRaises(ValueError):
                    review.check(value, **KW, recovery_state=raw)

    def test_launch_network_mandatory_and_encryption_intact(self):
        for network, enabled in ((None, True), ("VFIO", True), ("PARAVIRTUALIZED", False)):
            with self.subTest(network=network, enabled=enabled):
                value = plan()
                launch = row(value, "oci_core_instance.aura")["after"]["launch_options"][0]
                if network is None:
                    launch.pop("network_type")
                else:
                    launch["network_type"] = network
                launch["is_pv_encryption_in_transit_enabled"] = enabled
                with self.assertRaises(ValueError):
                    review.check(value, **KW)

    def test_attachment_only_keeps_seven(self):
        value, raw = recovery(attachment_only=True)
        review.check(value, **KW, recovery_state=raw, attachment_only=True)
        with self.assertRaises(ValueError):
            review.check(value, **KW, recovery_state=raw)
        with self.assertRaises(ValueError):
            review.check(value, **KW, attachment_only=True)

    def test_attachment_only_refuses_unproven_or_mutated(self):
        for kind in ("mutate_vm", "wrong_id", "unproven", "iscsi", "no_caller_evidence", "extra_volume", "unencrypted"):
            with self.subTest(kind=kind):
                value, raw = recovery(attachment_only=True)
                vm = row(value, "oci_core_instance.aura")
                attachment = row(value, "oci_core_volume_attachment.data")
                if kind == "mutate_vm":
                    vm["actions"] = ["update"]
                elif kind == "wrong_id":
                    attachment["after"]["instance_id"] += "wrong"
                elif kind in ("iscsi", "unproven"):
                    vm["after"]["launch_options"][0]["boot_volume_type"] = "ISCSI" if kind == "iscsi" else None
                    vm["before"] = copy.deepcopy(vm["after"])
                elif kind == "no_caller_evidence":
                    value["variables"]["acknowledge_pv_attachment_compatibility"]["value"] = False
                elif kind == "extra_volume":
                    value["resource_changes"].append({"address": "oci_core_volume.unexpected",
                                                      "mode": "managed", "change": {"actions": ["create"]}})
                else:
                    attachment["after"]["is_pv_encryption_in_transit_enabled"] = False
                with self.assertRaises(ValueError):
                    review.check(value, **KW, recovery_state=raw, attachment_only=True)

    def test_attachment_refresh_accepts_only_observing_the_console_toggle(self):
        for kind in ("valid", "other-drift", "reversed", "wrong-id", "unknown", "changed-vm", "stale-no-refresh", "extra-reboot-field"):
            with self.subTest(kind=kind):
                value, raw = recovery(attachment_only=True)
                vm = row(value, "oci_core_instance.aura")
                state_vm = next(r for r in raw["resources"] if r["type"] == "oci_core_instance")
                state_vm["instances"][0]["attributes"]["launch_options"][0][review.PV_FLAG] = False
                after = copy.deepcopy(vm["after"])
                before = copy.deepcopy(after)
                before["launch_options"][0][review.PV_FLAG] = False
                drift_change = {"actions": ["update"], "before": before, "after": after, "after_unknown": {}}
                entry = {"mode": "managed", "type": "oci_core_instance", "name": "aura",
                         "address": "oci_core_instance.aura", "change": drift_change}
                value["resource_drift"] = [entry]
                if kind == "valid":
                    review.check(value, **KW, recovery_state=raw, attachment_only=True)
                    continue
                if kind == "other-drift":
                    value["resource_drift"].append(copy.deepcopy(entry))
                elif kind == "reversed":
                    drift_change["before"], drift_change["after"] = after, before
                elif kind == "wrong-id":
                    before["id"] += "wrong"
                elif kind == "unknown":
                    drift_change["after_unknown"] = {"launch_options": True}
                elif kind == "changed-vm":
                    vm["actions"] = ["update"]
                elif kind == "stale-no-refresh":
                    value["resource_drift"] = []
                else:
                    before["display_name"] = "unreviewed"
                with self.assertRaises(ValueError):
                    review.check(value, **KW, recovery_state=raw, attachment_only=True)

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
