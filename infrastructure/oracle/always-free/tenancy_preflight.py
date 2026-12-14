#!/usr/bin/env python3
"""Owner-operated OCI inventory and billing query. Performs no resource writes."""
import argparse
from datetime import datetime, timezone
from decimal import Decimal
import json
import re
import shutil
import subprocess
import sys

REGION = "eu-frankfurt-1"
OCID = re.compile(r"ocid1\.(?:tenancy|compartment)\.oc1\.\.[a-z0-9]+")
AD = re.compile(r"[A-Za-z0-9]+:EU-FRANKFURT-1-AD-[1-3]")
FAMILY = (
    ("compute", "standard-a1-core-count", 2),
    ("compute", "standard-a1-memory-count", 12),
    ("block-storage", "total-storage-gb", 100),
)


def ensure(ok, text):
    if not ok:
        raise ValueError(text)


def decimal(value):
    ensure(type(value) in {int, float, str, Decimal}, "OCI sayısal kanıtı eksik.")
    result = Decimal(str(value))
    ensure(result.is_finite(), "OCI sayısal kanıtı geçersiz.")
    return result


def cli(profile):
    executable = shutil.which("oci")
    ensure(executable, "Owner tarafından kurulmuş OCI CLI bulunamadı.")
    ensure(re.fullmatch(r"[A-Za-z0-9_.-]{1,64}", profile), "Geçersiz OCI profil adı.")

    def get(*args, envelope=False):
        invocation = subprocess.run(
            [executable, *args, "--profile", profile, "--region", REGION, "--output", "json",
             "--connection-timeout", "6", "--read-timeout", "16", "--no-retry"],
            capture_output=True, timeout=30, check=False,
        )
        ensure(invocation.returncode == 0, "OCI okuması başarısız: " + " ".join(args[:3]))
        doc = json.loads(invocation.stdout, parse_float=Decimal)
        ensure(not any(doc.get(x) for x in ("opc-next-page", "next-page")), "Sayfalanmış kanıt eksik; duruldu.")
        return doc if envelope else doc["data"]

    return get


def inventory(get, tenancy, compartment, ad, now):
    ensure(OCID.fullmatch(tenancy) and tenancy.startswith("ocid1.tenancy.") and OCID.fullmatch(compartment)
           and AD.fullmatch(ad), "Tenancy, compartment veya Frankfurt AD geçersiz.")
    regions = get("iam", "region-subscription", "list", "--tenancy-id", tenancy)
    home = [x["region-name"] for x in regions if x["is-home-region"] is True and x["status"] == "READY"]
    ensure(home == [REGION], "Etkin ana bölge Frankfurt değil.")
    listing = get("iam", "compartment", "list", "--compartment-id", tenancy,
                  "--compartment-id-in-subtree", "true", "--access-level", "ANY", "--all")
    # Include inactive compartments unless already deleted; disks can outlive workloads.
    ids = {x["id"] for x in listing if x["lifecycle-state"] != "DELETED"} | {tenancy}
    ensure(compartment in ids and len(ids) <= 80 and all(OCID.fullmatch(x) for x in ids),
           "Compartment listesi eksik veya güvenli tarama sınırının dışında.")
    domains = {x["name"] for x in get("iam", "availability-domain", "list", "--compartment-id", tenancy, "--all")}
    ensure(ad in domains and all(AD.fullmatch(x) for x in domains), "AD listesi doğrulanamadı.")
    count = 0
    disk = Decimal(0)
    seen = set()
    for c in sorted(ids):
        instances = get("compute", "instance", "list", "--compartment-id", c, "--all")
        count += sum(row["shape"] in {"VM.Standard.A1.Flex", "BM.Standard.A1.160"} and row["lifecycle-state"] != "TERMINATED"
                     for row in instances)
        for domain in sorted(domains):
            for kind in ("volume", "boot-volume"):
                for row in get("bv", kind, "list", "--compartment-id", c, "--availability-domain", domain, "--all"):
                    if row["lifecycle-state"] == "TERMINATED":
                        continue
                    size = decimal(row["size-in-gbs"])
                    ensure(row["id"] not in seen and size > 0, "Disk listesi tutarsız.")
                    seen.add(row["id"])
                    disk += size
    remaining = {}
    for family, name, need in FAMILY:
        row = get("limits", "resource-availability", "get", "--service-name", family,
                  "--limit-name", name, "--compartment-id", compartment, "--availability-domain", ad)
        amount = decimal(row.get("available"))
        remaining[name] = {"available": str(amount), "required": need, "fits": amount >= need}
    # The tenancy-wide query is intentionally aggregate-only, unfiltered, and
    # limited to a completed UTC-day window. Not an invoice or a free-tier credit receipt.
    end = now.astimezone(timezone.utc).replace(hour=0, minute=0, second=0, microsecond=0)
    start = end.replace(day=1)
    if start == end:
        from datetime import timedelta
        start = (end - timedelta(days=1)).replace(day=1)
    cost = get("usage-api", "usage-summary", "request-summarized-usages", "--query-type", "COST",
               "--granularity", "DAILY", "--is-aggregate-by-time", "true", "--tenant-id", tenancy,
               "--time-usage-started", start.isoformat(), "--time-usage-ended", end.isoformat(), "--limit", "25")
    items = cost["items"]
    ensure(len(items) < 25 and len(items) <= 5, "Maliyet cevabı beklenen toplu biçimde değil.")
    amounts = {}
    for row in items:
        currency = row["currency"]
        ensure(re.fullmatch(r"[A-Z]{3}", currency), "Maliyet para birimi eksik.")
        amounts[currency] = amounts.get(currency, Decimal(0)) + decimal(row.get("computed-amount"))
    projected = {
        "frankfurt_a1_existing_nonterminated": count,
        "frankfurt_existing_storage_gb": str(disk),
        "storage_left_after_new_stack_gb": str(Decimal(100) - disk),
        "100gb_gpu_storage_reserve_fits": disk == 0,
        "monthly_ocpu_hours_new_at_31d": 1488, "monthly_memory_gb_hours_new_at_31d": 8928,
        "frankfurt_compartments_scanned": len(ids),
        "frankfurt_ads_scanned": len(domains),
        "selected_compartment_ad_limits": remaining,
        "tenancy_cost_per_currency": {k:str(v) for k,v in sorted(amounts.items())},
        "cost_window_utc": [start.isoformat(), end.isoformat()],
        "cost_rows_available": bool(items),
        "historical_cost_is_not_forecast": True,
        "owner_must_confirm": ["tenancy-wide read permissions", "A1 consumption earlier in month and services outside inventory",
                              "regional capacity", "network egress and backup allowances", "forecast and final billing"],
        "apply_authorized": False, "zero_cost_guaranteed": False,
    }
    projected["inventory_limits_fit_new_stack_and_reserve"] = (count == 0 and disk == 0
                                                               and all(x["fits"] for x in remaining.values()))
    return projected


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--tenancy-ocid", required=True)
    parser.add_argument("--compartment-ocid", required=True)
    parser.add_argument("--availability-domain", required=True)
    parser.add_argument("--profile", default="DEFAULT")
    args = parser.parse_args()
    try:
        result = inventory(cli(args.profile), args.tenancy_ocid, args.compartment_ocid,
                           args.availability_domain, datetime.now(timezone.utc))
    except (ValueError, KeyError, TypeError, ArithmeticError, subprocess.SubprocessError, OSError):
        print("DUR: OCI okuması veya cevap doğrulaması başarısız. Ana bölge, AD, profil ve salt okunur yetkileri kontrol et.", file=sys.stderr)
        return 2
    print(json.dumps(result, indent=2, sort_keys=True))
    return 0 if result["inventory_limits_fit_new_stack_and_reserve"] and result["cost_rows_available"] else 3


if __name__ == "__main__":
    raise SystemExit(main())
