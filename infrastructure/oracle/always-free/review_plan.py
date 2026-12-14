#!/usr/bin/env python3
"""Read only: review the INITIAL plan JSON produced by terraform show -json."""
import argparse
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


def check(plan, *, ssh=None, https=False):
    if not isinstance(plan.get("format_version"), str) or not plan["format_version"].startswith("1."):
        raise ValueError("Tanınmayan Terraform plan JSON biçimi.")
    if plan.get("errored") or plan.get("complete") is False or plan.get("applyable") is False or plan.get("deferred_changes") or plan.get("resource_drift"):
        raise ValueError("Başarısız, eksik, ertelenmiş veya drift içeren plan.")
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
        if change["actions"] != ["create"] or name not in EXPECTED:
            raise ValueError(f"Beklenmeyen yönetilen kaynak/işlem: {name}")
        rows[name] = change["after"]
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
        "Boot aktarım şifrelemesi": [x["is_pv_encryption_in_transit_enabled"] for x in inst["launch_options"]] == [True],
        "IMDSv1 kapalı": [x["are_legacy_imds_endpoints_disabled"] for x in inst["instance_options"]] == [True],
        "50 GB veri diski + Lower Cost": int(rows["oci_core_volume.data"]["size_in_gbs"]) == 50 and int(rows["oci_core_volume.data"]["vpus_per_gb"]) == 0,
        "Veri diski aktarım şifrelemesi": rows["oci_core_volume_attachment.data"]["is_pv_encryption_in_transit_enabled"] is True,
        "Paravirtualized veri diski": rows["oci_core_volume_attachment.data"]["attachment_type"].lower() == "paravirtualized",
        "Tek VNIC, beklenen public IP": [v["assign_public_ip"] for v in inst["create_vnic_details"]] == [True],
    }
    for label, ok in checked.items():
        if not ok:
            raise ValueError(f"Sınır karşılanmadı: {label}")
    allowed = []
    if ssh:
        net = ipaddress.IPv4Network(ssh)
        if net.prefixlen != 32 or net.network_address.is_unspecified:
            raise ValueError("SSH kaynağı geçerli bir IPv4 /32 olmalı.")
        allowed.append((str(net), 22))
    if https:
        allowed.append(("0.0.0.0/0", 443))
    actual = []
    for rule in rows["oci_core_security_list.aura"].get("ingress_security_rules") or []:
        if rule.get("protocol") != "6" or rule.get("source_type") != "CIDR_BLOCK" or rule.get("stateless") is not False:
            raise ValueError("Beklenmeyen ingress protokolü, kaynak tipi veya oturum ayarı.")
        opt = rule["tcp_options"]
        if len(opt) != 1 or opt[0]["min"] != opt[0]["max"] or opt[0].get("source_port_range"):
            raise ValueError("Geniş ingress port aralığı.")
        actual.append((rule["source"], opt[0]["min"]))
    if sorted(actual) != sorted(allowed):
        raise ValueError("Ingress Owner tarafından beklenen SSH/HTTPS kurallarıyla eşleşmiyor.")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("plan_json", type=Path)
    parser.add_argument("--ssh-source", help="Gerçek plan için Owner'ın beklediği IPv4 /32")
    parser.add_argument("--https", action="store_true", help="Plan için public HTTPS ayrıca onaylandıysa")
    args = parser.parse_args()
    try:
        # Plan metni hassas olabilir; hiçbir alanı veya girdiyi çıktı olarak basma.
        check(json.loads(args.plan_json.read_text()), ssh=args.ssh_source, https=args.https)
    except (OSError, KeyError, TypeError, ValueError, AttributeError) as exc:
        # Only known validation messages; never print raw plan input or bad values.
        if isinstance(exc, ValueError) and str(exc).startswith(("Tanınmayan", "Başarısız", "Veri kaynağında", "Tekrarlanan", "Beklenmeyen", "Plan tam", "Sınır", "SSH kaynağı", "Geniş", "Ingress")):
            msg = str(exc).split(":")[0] if str(exc).startswith(("Tekrarlanan", "Beklenmeyen yönetilen")) else str(exc)
        else:
            msg = "Dosya okunamadı veya beklenen alan eksik/geçersiz."
        print(f"RED: {msg}", file=sys.stderr)
        return 2
    print("GEÇTİ: İlk plan sınırları karşılandı. Bu çıktı fiyat veya Apply onayı değildir.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
