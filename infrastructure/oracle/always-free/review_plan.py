#!/usr/bin/env python3
"""Read only: review initial or partial recovery plan JSON produced by terraform show -json."""
import argparse
import base64
import copy
import hashlib
import re
import ipaddress
import json
import sys
from pathlib import Path

EXPECTED = {
    "oci_core_vcn.aura", "oci_core_internet_gateway.aura",
    "oci_core_route_table.aura", "oci_core_security_list.aura",
    "oci_core_subnet.aura", "oci_core_instance.aura", "oci_core_volume.data",
    "oci_core_volume_attachment.data",
}
IMAGE = "ocid1.image.oc1.eu-frankfurt-1.aaaaaaaa4yruuzv353vx4cf3tcsimt5xqvls6reilpxccqhxbyfk6rzn57qq"


def fingerprint(public_key):
    if not isinstance(public_key, str):
        raise ValueError("one Ed25519 public key required")
    parts = public_key.split()
    if len(parts) < 2 or parts[0] != "ssh-ed25519" or len(public_key.splitlines()) != 1:
        raise ValueError("one Ed25519 public key required")
    blob = base64.b64decode(parts[1], validate=True)
    if len(blob) != 51 or blob[:19] != b"\x00\x00\x00\x0bssh-ed25519\x00\x00\x00\x20":
        raise ValueError("invalid Ed25519 SSH wire format")
    return "SHA256:" + base64.b64encode(hashlib.sha256(blob).digest()).decode().rstrip("=")


def harden(plan, expected_compartment, expected_ad, expected_fingerprint, ssh_source=None, https=False):
    """Raise for any mismatched or unreviewable first-create security input."""
    if not re.fullmatch(r"SHA256:[A-Za-z0-9+/]{43}", expected_fingerprint):
        raise ValueError("invalid Owner fingerprint")
    if not isinstance(expected_compartment, str) or not re.fullmatch(r"ocid1\.(compartment|tenancy)\.oc1\.\.[a-z0-9]+", expected_compartment):
        raise ValueError("invalid Owner compartment OCID")
    if not isinstance(expected_ad, str) or not re.fullmatch(r"[A-Za-z0-9]+:EU-FRANKFURT-1-AD-[1-3]", expected_ad):
        raise ValueError("missing Owner availability domain")
    if ssh_source is not None and (ipaddress.ip_network(ssh_source).version != 4 or
                                   ipaddress.ip_network(ssh_source).prefixlen != 32 or
                                   ipaddress.ip_network(ssh_source).network_address.is_unspecified):
        raise ValueError("SSH must be a single IPv4 /32")

    cfg_root = plan["configuration"]["root_module"]
    configs = {item["address"]: item["expressions"] for item in cfg_root["resources"]}
    changes = {item["address"]: item["change"] for item in plan["resource_changes"]}
    values = {a: c["after"] for a, c in changes.items()}
    unknowns = {a: c["after_unknown"] for a, c in changes.items()}

    def check(pred, field):
        if not pred:
            raise ValueError("security check failed: " + field)

    def no_unknown(obj):
        if isinstance(obj, dict):
            return all(no_unknown(v) for v in obj.values())
        if isinstance(obj, list):
            return all(no_unknown(v) for v in obj)
        return obj is not True

    def known(address, field):
        check(no_unknown(unknowns[address].get(field, False)), address + "." + field)
        return values[address].get(field)

    instance = "oci_core_instance.aura"
    volume = "oci_core_volume.data"
    vcn = "oci_core_vcn.aura"
    sec = "oci_core_security_list.aura"
    subnet = "oci_core_subnet.aura"
    route = "oci_core_route_table.aura"
    igw = "oci_core_internet_gateway.aura"
    attachment = "oci_core_volume_attachment.data"

    for address in (instance, volume, vcn, sec, subnet, route, igw):
        check(known(address, "compartment_id") == expected_compartment, address + ".compartment_id")
    for address in (instance, volume):
        check(known(address, "availability_domain") == expected_ad, address + ".availability_domain")

    launch_unknown = unknowns[instance].get("launch_options", [])
    check(isinstance(launch_unknown, list) and len(launch_unknown) <= 1, "instance.launch_options")
    if launch_unknown:
        check(all(no_unknown(launch_unknown[0].get(field, False)) for field in
                  ("network_type", "is_pv_encryption_in_transit_enabled")), "instance launch safety inputs")

    metadata = known(instance, "metadata")
    check(isinstance(metadata, dict) and set(metadata) == {"ssh_authorized_keys"}, "instance.metadata")
    check(fingerprint(metadata["ssh_authorized_keys"]) == expected_fingerprint, "instance SSH key fingerprint")
    # OCI marks absent computed metadata unknown in a first-create plan.
    # Require the key to be unconfigured, and reject any actual populated value.
    check("extended_metadata" not in configs[instance] and
          values[instance].get("extended_metadata") in (None, {}), "instance.extended_metadata")
    for field in ("agent_config", "instance_configuration_id", "launch_volume_attachments"):
        check(field not in configs[instance], "instance config " + field)

    def reference(address, field, target, nested=None, collection=False):
        expr, obj, unknown = configs[address], values[address], unknowns[address]
        label = f"{address}.{field}"
        if nested is not None:
            check(len(expr[nested]) == len(obj[nested]) == 1, address + "." + nested)
            expr, obj, unknown = expr[nested][0], obj[nested][0], (unknown.get(nested) or [{}])[0]
        edge = expr[field]
        check(set(edge) == {"references"} and set(edge["references"]) in (
            {target + ".id"}, {target + ".id", target}), label + " reference")
        attribute = obj.get(field)
        expected = values[target].get("id")
        pending = unknown.get(field, False)
        if expected is not None:
            check(no_unknown(pending) and attribute == ([expected] if collection else expected), label + " value")
        else:
            check(unknowns[target].get("id") is True, target + ".id")
            if collection:
                check((pending is True and attribute is None) or
                      (pending == [True] and attribute in (None, [None])), label + " pending")
            else:
                check(pending is True and attribute is None, label + " pending")

    for address in (igw, route, sec, subnet):
        reference(address, "vcn_id", vcn)
    reference(subnet, "route_table_id", route)
    reference(subnet, "security_list_ids", sec, collection=True)
    reference(instance, "subnet_id", subnet, nested="create_vnic_details")
    reference(route, "network_entity_id", igw, nested="route_rules")
    reference(attachment, "instance_id", instance)
    reference(attachment, "volume_id", volume)
    check("nsg_ids" not in configs[instance]["create_vnic_details"][0] and
          values[instance]["create_vnic_details"][0].get("nsg_ids") in (None, []),
          "unexpected network security groups")
    check(values[route]["route_rules"][0].get("destination") == "0.0.0.0/0" and
          values[route]["route_rules"][0].get("destination_type") == "CIDR_BLOCK", "route destination")
    check(known(attachment, "device") == "/dev/oracleoci/oraclevdb", "attachment device")

    def rule_set(rules, direction):
        result = set()
        for rule in rules or []:
            kind = "source" if direction == "ingress" else "destination"
            check(rule.get(kind + "_type") == "CIDR_BLOCK" and rule.get("stateless") is False,
                  direction + " type/state")
            protocol = rule.get("protocol")
            check(protocol in ("6", "17") and not rule.get("icmp_options"), direction + " protocol")
            options = "tcp_options" if protocol == "6" else "udp_options"
            other = "udp_options" if protocol == "6" else "tcp_options"
            check(not rule.get(other) and len(rule.get(options) or []) == 1, direction + " options")
            ports = rule[options][0]
            check(not ports.get("source_port_range") and ports.get("min") == ports.get("max"),
                  direction + " exact port")
            row = (rule.get(kind), protocol, ports.get("min"))
            check(row not in result, direction + " duplicate")
            result.add(row)
        return result

    intended = set()
    if ssh_source:
        intended.add((ssh_source, "6", 22))
    if https:
        intended.add(("0.0.0.0/0", "6", 443))
    check(rule_set(known(sec, "ingress_security_rules"), "ingress") == intended, "ingress")
    check(rule_set(known(sec, "egress_security_rules"), "egress") == {
        ("0.0.0.0/0", "6", 80), ("0.0.0.0/0", "6", 443),
        ("169.254.169.254/32", "17", 53), ("169.254.169.254/32", "17", 123),
        ("169.254.169.254/32", "6", 53),
    }, "egress")


RECOVERY_CREATES = {"oci_core_instance.aura", "oci_core_volume_attachment.data"}
PRESERVED = EXPECTED - RECOVERY_CREATES
OCI_IDS = {
    "oci_core_instance.aura": "instance",
    "oci_core_vcn.aura": "vcn",
    "oci_core_internet_gateway.aura": "internetgateway",
    "oci_core_route_table.aura": "routetable",
    "oci_core_security_list.aura": "securitylist",
    "oci_core_subnet.aura": "subnet",
    "oci_core_volume.data": "volume",
}


def recovery_ids(state, attachment_only=False):
    """Pin each retained resource to its reconciled state identity, not to the plan itself."""
    if state.get("version") != 4 or not isinstance(state.get("serial"), int) or not state.get("lineage"):
        raise ValueError("Kurtarma state biçimi geçersiz.")
    retained = PRESERVED | ({"oci_core_instance.aura"} if attachment_only else set())
    found = {}
    for item in state["resources"]:
        address = item["type"] + "." + item["name"]
        instances = item["instances"]
        if (item.get("module") or item.get("mode") != "managed" or address not in retained
                or address in found or len(instances) != 1):
            raise ValueError("Kurtarma state beklenen tekil kaynakları içermiyor.")
        inst = instances[0]
        if inst.get("status") or "index_key" in inst or "deposed" in inst:
            raise ValueError("Kurtarma state tainted, indeksli veya deposed kaynak içeriyor.")
        identifier = inst["attributes"]["id"]
        pattern = rf"ocid1\.{OCI_IDS[address]}\.oc1\.eu-frankfurt-1\.[a-z0-9]+"
        if not isinstance(identifier, str) or not re.fullmatch(pattern, identifier):
            raise ValueError("Kurtarma state kaynak kimliği geçersiz.")
        found[address] = identifier
    if set(found) != retained:
        raise ValueError("Kurtarma state beklenen tekil kaynakları içermiyor.")
    return found


INSTANCE = "oci_core_instance.aura"
PV_FLAG = "is_pv_encryption_in_transit_enabled"


def check_attachment_refresh(plan, state, current):
    """Permit observing exactly one previously authorized console toggle, never applying it."""
    vm = next(r for r in state["resources"] if r["type"] + "." + r["name"] == INSTANCE)
    state_launch = vm["instances"][0]["attributes"]["launch_options"]
    if len(state_launch) != 1 or any(state_launch[0].get(k) != "PARAVIRTUALIZED" for k in (
            "network_type", "boot_volume_type", "remote_data_volume_type")):
        raise ValueError("Kurtarma state VM başlatma bilgisi eksik veya PV modları değişmiş.")
    old_flag = state_launch[0].get(PV_FLAG)
    drift = plan.get("resource_drift", [])
    if not drift and old_flag is True:
        return
    if old_flag is not False or len(drift) != 1:
        raise ValueError("Kurtarma state ve yenilenen şifreleme durumu uyuşmuyor.")
    entry = drift[0]
    change = entry["change"]
    before = change.get("before")
    after = change.get("after")
    if (entry.get("address") != INSTANCE or entry.get("mode") != "managed"
            or entry.get("type") != "oci_core_instance" or entry.get("name") != "aura"
            or entry.get("deposed") or entry.get("previous_address")
            or change.get("actions") != ["update"] or change.get("importing")
            or change.get("generated_config") or change.get("replace_paths")
            or change.get("after_unknown") or not isinstance(before, dict) or after != current):
        raise ValueError("Kurtarma için beklenmeyen veya bilinmeyen değişiklik.")
    previous = copy.deepcopy(current)
    previous["launch_options"][0][PV_FLAG] = False
    if before != previous or len(current["launch_options"]) != 1 or current["launch_options"][0].get(PV_FLAG) is not True:
        raise ValueError("Kurtarma için yalnız önceden onaylanmış PV şifreleme yenilemesi kabul edilir.")


def check(plan, *, compartment, ad, ssh_key_fingerprint, ssh=None, https=False, recovery_state=None, attachment_only=False):
    if not isinstance(plan.get("format_version"), str) or not plan["format_version"].startswith("1."):
        raise ValueError("Tanınmayan Terraform plan JSON biçimi.")
    if plan.get("errored") or plan.get("complete") is False or plan.get("applyable") is False or plan.get("deferred_changes") or (plan.get("resource_drift") and not attachment_only):
        raise ValueError("Başarısız, eksik, ertelenmiş veya drift içeren plan.")
    if plan.get("target_addrs") or plan.get("deferred_changes") or plan.get("action_invocations"):
        raise ValueError("Beklenmeyen hedef veya ek plan işlemi.")
    if attachment_only and recovery_state is None:
        raise ValueError("Kurtarma için aynı stack’in güncel state dosyası gerekli.")
    keep = recovery_ids(recovery_state, attachment_only) if recovery_state is not None else {}
    cfg = plan["configuration"]["root_module"]
    addresses = [item["address"] for item in cfg["resources"]]
    if cfg.get("module_calls") or len(addresses) != len(EXPECTED) or set(addresses) != EXPECTED:
        raise ValueError("Beklenmeyen Terraform yapılandırma adresi.")
    rows = {}
    seen = set()
    for entry in plan["resource_changes"]:
        if entry.get("mode") == "data":
            if entry["change"]["actions"] not in (["read"], ["no-op"]):
                raise ValueError("Veri kaynağında değiştirme işlemi bulundu.")
            continue
        name = entry["address"]
        if name in seen:
            raise ValueError(f"Tekrarlanan adres: {name}")
        seen.add(name)
        change = entry["change"]
        expected = ["no-op"] if name in keep else ["create"]
        if (change["actions"] != expected or name not in EXPECTED or
                entry.get("deposed") or entry.get("previous_address") or change.get("importing")
                or change.get("generated_config") or change.get("replace_paths")):
            raise ValueError(f"Beklenmeyen yönetilen kaynak/işlem: {name}")
        after = change["after"]
        if name in keep:
            if (change.get("before") != after or after.get("id") != keep[name]
                    or change["after_unknown"].get("id")):
                raise ValueError("Kurtarma planındaki mevcut kaynak state ile eşleşmiyor.")
        elif change.get("before") is not None or after.get("id") is not None:
            raise ValueError("Beklenmeyen mevcut kimlik/yeni kaynak durumu.")
        rows[name] = after
    if any(entry.get("mode") != "managed" for entry in plan["resource_changes"]):
        raise ValueError("Unexpected data source or resource mode.")
    if set(rows) != EXPECTED:
        raise ValueError("Plan tam sekiz beklenen kaynağı içermiyor.")
    inst = rows["oci_core_instance.aura"]
    checked = {
        "A1 şekli": inst["shape"] == "VM.Standard.A1.Flex",
        "2 OCPU / 12 GB": [(s["ocpus"], s["memory_in_gbs"]) for s in inst["shape_config"]] == [(2, 12)],
        "Canonical ARM64 + 50 GB + balanced": [
            (s["source_type"], s["source_id"], int(s["boot_volume_size_in_gbs"]), int(s["boot_volume_vpus_per_gb"]))
            for s in inst["source_details"]
        ] == [("image", IMAGE, 50, 10)],
        "Paravirtualized ağ ve boot aktarım şifrelemesi": [
            (x.get("network_type"), x["is_pv_encryption_in_transit_enabled"]) for x in inst["launch_options"]
        ] == [("PARAVIRTUALIZED", True)],
        "IMDSv1 kapalı": [x["are_legacy_imds_endpoints_disabled"] for x in inst["instance_options"]] == [True],
        "50 GB veri diski + Lower Cost": int(rows["oci_core_volume.data"]["size_in_gbs"]) == 50 and int(rows["oci_core_volume.data"]["vpus_per_gb"]) == 0,
        "Veri diski aktarım şifrelemesi": rows["oci_core_volume_attachment.data"]["is_pv_encryption_in_transit_enabled"] is True,
        "Paravirtualized veri diski": rows["oci_core_volume_attachment.data"]["attachment_type"].lower() == "paravirtualized",
        "Tek VNIC, beklenen public IP": len(inst["create_vnic_details"]) == 1 and (inst["create_vnic_details"][0]["assign_public_ip"] is True or inst["create_vnic_details"][0]["assign_public_ip"] == "true"),
    }
    if attachment_only:
        check_attachment_refresh(plan, recovery_state, inst)
        launch = inst["launch_options"][0]
        if (launch.get("boot_volume_type") != "PARAVIRTUALIZED"
                or launch.get("remote_data_volume_type") != "PARAVIRTUALIZED"
                or plan.get("variables", {}).get("acknowledge_pv_attachment_compatibility", {}).get("value") is not True):
            raise ValueError("Kurtarma için VM PV şifreleme ve uyumluluk kanıtı gerekli.")
        change = next(entry["change"] for entry in plan["resource_changes"] if entry["address"] == "oci_core_instance.aura")
        if change["after_unknown"]:
            raise ValueError("Kurtarma planındaki mevcut VM durumu tam bilinmiyor.")
    for label, ok in checked.items():
        if not ok:
            raise ValueError(f"Sınır karşılanmadı: {label}")
    harden(plan, compartment, ad, ssh_key_fingerprint, ssh, https)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("plan_json", type=Path)
    parser.add_argument("--recovery-state", type=Path, help="Aynı stack’in uzlaştırılmış ve dışa aktarılmış ham Terraform state dosyası")
    parser.add_argument("--ssh-source", help="Gerçek plan için Owner'ın beklediği IPv4 /32")
    parser.add_argument("--https", action="store_true", help="Plan için public HTTPS ayrıca onaylandıysa")
    parser.add_argument("--compartment-ocid", required=True)
    parser.add_argument("--availability-domain", required=True)
    parser.add_argument("--ssh-key-fingerprint", required=True)
    parser.add_argument("--attachment-only", action="store_true", help="Yedi mevcut kaynak; yalnız şifreli disk bağlantısı eklenebilir.")
    args = parser.parse_args()
    try:
        # Plan metni hassas olabilir; hiçbir alanı veya girdiyi çıktı olarak basma.
        check(json.loads(args.plan_json.read_text()), compartment=args.compartment_ocid, ad=args.availability_domain,
              ssh_key_fingerprint=args.ssh_key_fingerprint, ssh=args.ssh_source, https=args.https,
              recovery_state=json.loads(args.recovery_state.read_text()) if args.recovery_state is not None else None,
              attachment_only=args.attachment_only)
    except (OSError, KeyError, TypeError, ValueError, AttributeError, IndexError) as exc:
        # Only known validation messages; never print raw plan input or bad values.
        if isinstance(exc, ValueError) and str(exc).startswith(("security check failed: ", "Tanınmayan", "Başarısız", "Veri kaynağında", "Tekrarlanan", "Beklenmeyen", "Plan tam", "Sınır", "SSH kaynağı", "Geniş", "Ingress", "Kurtarma")):
            msg = str(exc).split(":")[0] if str(exc).startswith(("Tekrarlanan", "Beklenmeyen yönetilen")) else str(exc)
        else:
            msg = "Dosya okunamadı veya beklenen alan eksik/geçersiz."
        print(f"RED: {msg}", file=sys.stderr)
        return 2
    scope = "Kurtarma: 2 ekleme, 0 değişiklik, 0 silme; 6 kaynak aynı." if args.recovery_state else "İlk plan sınırları karşılandı."
    if args.attachment_only:
        scope = "Kurtarma: 1 ekleme, 0 değişiklik, 0 silme; 7 kaynak aynı."
    print(f"GEÇTİ: {scope} Bu çıktı fiyat veya Apply onayı değildir.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
