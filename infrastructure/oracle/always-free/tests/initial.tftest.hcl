mock_provider "oci" {}

variables {
  compartment_ocid          = "ocid1.compartment.oc1..aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa"
  availability_domain       = "test:EU-FRANKFURT-1-AD-1"
  ssh_authorized_key        = "ssh-ed25519 AAAAC3NzaC1lZDI1NTE5AAAAIAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAA mock-only"
  acknowledge_free_capacity = true
  acknowledge_pv_attachment_compatibility = true
}

run "default_closed" {
  command = plan

  assert {
    condition     = length(oci_core_security_list.aura.ingress_security_rules) == 0
    error_message = "Public ingress must be empty by default."
  }
  assert {
    condition = (
      oci_core_instance.aura.shape == "VM.Standard.A1.Flex" &&
      one(oci_core_instance.aura.shape_config).ocpus == 2 &&
      one(oci_core_instance.aura.shape_config).memory_in_gbs == 12 &&
      tonumber(one(oci_core_instance.aura.source_details).boot_volume_size_in_gbs) == 50 &&
      tonumber(one(oci_core_instance.aura.source_details).boot_volume_vpus_per_gb) == 10 &&
      tonumber(oci_core_volume.data.size_in_gbs) == 50 &&
      tonumber(oci_core_volume.data.vpus_per_gb) == 0
    )
    error_message = "Initial compute and storage footprint changed."
  }
  assert {
    condition = (
      one(oci_core_instance.aura.instance_options).are_legacy_imds_endpoints_disabled &&
      one(oci_core_instance.aura.launch_options).network_type == "PARAVIRTUALIZED" &&
      one(oci_core_instance.aura.launch_options).is_pv_encryption_in_transit_enabled &&
      oci_core_volume_attachment.data.is_pv_encryption_in_transit_enabled
    )
    error_message = "Network type, encryption or IMDS hardening is missing."
  }
}

run "only_explicit_owner_ssh" {
  command = plan
  variables {
    ssh_source_cidr = "203.0.113.42/32"
  }
  assert {
    condition = (
      length(oci_core_security_list.aura.ingress_security_rules) == 1 &&
      one(oci_core_security_list.aura.ingress_security_rules).source == "203.0.113.42/32" &&
      one(one(oci_core_security_list.aura.ingress_security_rules).tcp_options).min == 22 &&
      one(one(oci_core_security_list.aura.ingress_security_rules).tcp_options).max == 22
    )
    error_message = "SSH not limited to the approved source."
  }
}

run "refuse_public_ssh" {
  command = plan
  variables {
    ssh_source_cidr = "0.0.0.0/0"
  }
  expect_failures = [var.ssh_source_cidr]
}

run "refuse_without_quota_confirmation" {
  command = plan
  variables {
    acknowledge_free_capacity = false
  }
  expect_failures = [oci_core_instance.aura]
}

run "refuse_encrypted_attach_without_evidence_ack" {
  command = plan
  variables {
    acknowledge_pv_attachment_compatibility = false
  }
  expect_failures = [oci_core_volume_attachment.data]
}
