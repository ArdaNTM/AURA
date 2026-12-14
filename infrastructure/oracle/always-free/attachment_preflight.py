#!/usr/bin/env python3
"""Read-only, Owner-run Frankfurt attachment preflight. No Oracle mutations."""
import argparse
import json
import re
import subprocess
import sys
from urllib.parse import urlencode

from review_plan import IMAGE
from tenancy_preflight import AD, OCID, cli, ensure

DEVICE = "/dev/oracleoci/oraclevdb"
SHAPE = "VM.Standard.A1.Flex"
PV = "PARAVIRTUALIZED"
ATTACHMENTS_URI = "https://iaas.eu-frankfurt-1.oraclecloud.com/20160918/volumeAttachments"


def list_attachment_rows(get, compartment, volume_id):
    # Signed OCI SDK raw GET. No AD or instance filter can hide an attachment.
    uri = ATTACHMENTS_URI + "?" + urlencode({"compartmentId": compartment, "volumeId": volume_id})
    result = get("raw-request", "--http-method", "GET", "--target-uri", uri, envelope=True)
    ensure(isinstance(result, dict) and result.get("status") == "200 OK", "Attachment REST response not HTTP 200")
    headers = result.get("headers")
    ensure(isinstance(headers, dict) and all(isinstance(k, str) for k in headers)
           and not any(k.lower() in {"opc-next-page", "next-page", "link"} for k in headers),
           "Attachment REST response headers missing or paginated")
    rows = result.get("data")
    ensure(isinstance(rows, list) and all(isinstance(r, dict)
           and r.get("volumeId") == volume_id and isinstance(r.get("lifecycleState"), str) for r in rows),
           "Attachment REST payload is not the expected array")
    return rows


def resource_id(value, kind):
    return isinstance(value, str) and bool(re.fullmatch(
        rf"ocid1\.{kind}\.oc1\.eu-frankfurt-1\.[a-z0-9]+", value))


def inspect(get, instance_id, volume_id, compartment, ad):
    ensure(resource_id(instance_id, "instance") and resource_id(volume_id, "volume")
           and OCID.fullmatch(compartment) and AD.fullmatch(ad), "Resource scope mismatch")
    vm = get("compute", "instance", "get", "--instance-id", instance_id)
    image = get("compute", "image", "get", "--image-id", IMAGE)
    disk = get("bv", "volume", "get", "--volume-id", volume_id)
    compat = get("compute", "image-shape-compatibility-entry", "get", "--image-id", IMAGE, "--shape-name", SHAPE)
    scope = ["--compartment-id", compartment, "--availability-domain", ad]
    boot = get("compute", "boot-volume-attachment", "list", *scope, "--instance-id", instance_id, "--all")
    links = list_attachment_rows(get, compartment, volume_id)
    devices = get("compute", "device", "list-instance", "--instance-id", instance_id,
                  "--is-available", "true", "--all")
    for result in (boot, links, devices):
        ensure(isinstance(result, list), "Unexpected OCI result shape")
    launch = vm.get("launch-options") or {}
    im_launch = image.get("launch-options") or {}
    shape_config = vm.get("shape-config") or {}
    vm_image = (vm.get("source-details") or {}).get("image-id") or vm.get("image-id")
    active_boot = [item for item in boot if item["lifecycle-state"] != "DETACHED"]
    valid_boot = (len(active_boot) == 1 and active_boot[0].get("instance-id") == instance_id
                  and active_boot[0].get("lifecycle-state") == "ATTACHED"
                  and resource_id(active_boot[0].get("boot-volume-id"), "bootvolume"))
    if valid_boot:
        system_disk = get("bv", "boot-volume", "get", "--boot-volume-id", active_boot[0]["boot-volume-id"])
        valid_boot = (
            system_disk.get("id") == active_boot[0]["boot-volume-id"]
            and system_disk.get("compartment-id") == compartment
            and system_disk.get("availability-domain") == ad
            and str(system_disk.get("size-in-gbs")) == "50"
            and str(system_disk.get("vpus-per-gb")) == "10"
            and system_disk.get("lifecycle-state") == "AVAILABLE"
        )
    checks = {
        "exact_running_instance_and_shape": (
            vm.get("id") == instance_id and vm.get("shape") == SHAPE and vm_image == IMAGE
            and vm.get("compartment-id") == compartment and vm.get("availability-domain") == ad
            and vm.get("lifecycle-state") == "RUNNING"
            and shape_config.get("ocpus") == 2 and shape_config.get("memory-in-gbs") == 12),
        "exact_platform_image_shape_compatible": image.get("id") == IMAGE and compat.get("image-id") == IMAGE and compat.get("shape") == SHAPE,
        "image_reports_pv_transit_support": im_launch.get("is-pv-encryption-in-transit-enabled") is True,
        "instance_launch_modes_and_transit": (
            all(launch.get(key) == PV for key in ("network-type", "boot-volume-type", "remote-data-volume-type"))
            and launch.get("is-pv-encryption-in-transit-enabled") is True),
        "exact_available_existing_50gb_data": (
            disk.get("id") == volume_id and disk.get("compartment-id") == compartment
            and disk.get("availability-domain") == ad and disk.get("lifecycle-state") == "AVAILABLE"
            and str(disk.get("size-in-gbs")) == "50" and str(disk.get("vpus-per-gb")) == "0"),
        "exact_50gb_boot_present": valid_boot,
        "no_existing_data_attachment": all(row.get("lifecycleState") == "DETACHED" for row in links),
        "device_path_available": sum(row.get("name") == DEVICE and row.get("is-available") is True
                                     for row in devices) == 1,
    }
    return {
        "checks": checks, "observable_prerequisites_met": all(checks.values()),
        "previous_api_rejection_still_requires_oracle_confirmation": True,
        "apply_authorized": False,
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--profile", default="DEFAULT")
    parser.add_argument("--instance-ocid", required=True)
    parser.add_argument("--volume-ocid", required=True)
    parser.add_argument("--compartment-ocid", required=True)
    parser.add_argument("--availability-domain", required=True)
    args = parser.parse_args()
    try:
        report = inspect(cli(args.profile), args.instance_ocid, args.volume_ocid,
                         args.compartment_ocid, args.availability_domain)
    except (ValueError, KeyError, TypeError, AttributeError, OSError, subprocess.SubprocessError):
        print("DUR: OCI salt okunur kanıtı eksik veya doğrulanamadı.", file=sys.stderr)
        return 2
    print(json.dumps(report, sort_keys=True, indent=2))
    return 0 if report["observable_prerequisites_met"] else 3


if __name__ == "__main__":
    raise SystemExit(main())
