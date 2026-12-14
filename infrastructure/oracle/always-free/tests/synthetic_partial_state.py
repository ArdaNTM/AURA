"""Generate disposable fake Terraform state from a first-create plan. Never writes OCI."""
import json
import sys
from pathlib import Path

TYPES = {
    "oci_core_vcn.aura": "vcn",
    "oci_core_internet_gateway.aura": "internetgateway",
    "oci_core_route_table.aura": "routetable",
    "oci_core_security_list.aura": "securitylist",
    "oci_core_subnet.aura": "subnet",
    "oci_core_volume.data": "volume",
}


def main():
    first = json.loads(Path(sys.argv[1]).read_text())
    schemas = json.loads(Path(sys.argv[2]).read_text())["provider_schemas"]
    provider = "registry.terraform.io/oracle/oci"
    ids = {addr: f"ocid1.{kind}.oc1.eu-frankfurt-1.{'a' * 58}" for addr, kind in TYPES.items()}
    result = []
    for r in first["resource_changes"]:
        addr = r["address"]
        if addr not in TYPES:
            continue
        assert r["change"]["actions"] == ["create"]
        after = r["change"]["after"]
        after["id"] = ids[addr]
        if "vcn_id" in after:
            after["vcn_id"] = ids["oci_core_vcn.aura"]
        if addr == "oci_core_route_table.aura":
            after["route_rules"][0]["network_entity_id"] = ids["oci_core_internet_gateway.aura"]
        if addr == "oci_core_subnet.aura":
            after["route_table_id"] = ids["oci_core_route_table.aura"]
            after["security_list_ids"] = [ids["oci_core_security_list.aura"]]
        result.append(dict(mode="managed", type=r["type"], name=r["name"],
                           provider=f'provider["{provider}"]', instances=[{
                               "schema_version": schemas[provider]["resource_schemas"][r["type"]]["version"],
                               "attributes": after, "sensitive_attributes": []
                           }]))
    assert len(result) == 6
    Path(sys.argv[3]).write_text(json.dumps(dict(version=4, terraform_version=first["terraform_version"],
                                                serial=1, lineage="8c46bff8-01cb-4de3-a880-6c0864b8af53",
                                                outputs={}, resources=result)))


if __name__ == "__main__":
    main()
