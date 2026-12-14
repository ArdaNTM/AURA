terraform {
  required_version = "~> 1.5.0"
  required_providers {
    oci = {
      source  = "oracle/oci"
      version = "6.35.0"
    }
  }
}

provider "oci" {
  region = "eu-frankfurt-1"
}

variable "compartment_ocid" { type = string }
variable "availability_domain" { type = string }
variable "ubuntu_image_ocid" {
  type        = string
  description = "Frankfurt Canonical Ubuntu 24.04 LTS ARM64 platform image OCID."
  default     = "ocid1.image.oc1.eu-frankfurt-1.aaaaaaaa4yruuzv353vx4cf3tcsimt5xqvls6reilpxccqhxbyfk6rzn57qq"
  validation {
    condition     = var.ubuntu_image_ocid == "ocid1.image.oc1.eu-frankfurt-1.aaaaaaaa4yruuzv353vx4cf3tcsimt5xqvls6reilpxccqhxbyfk6rzn57qq"
    error_message = "Use the reviewed official Frankfurt Ubuntu ARM64 image; update the pin in a reviewed change."
  }
}
variable "ssh_authorized_key" {
  type        = string
  description = "Owner public OpenSSH Ed25519 key. Never enter a private key."
  validation {
    condition     = can(regex("^ssh-ed25519 AAAAC3NzaC1lZDI1NTE5AAAAI[A-Za-z0-9+/]{43}([ \t][^\r\n]*)?$", trimspace(var.ssh_authorized_key)))
    error_message = "Enter one Ed25519 public key."
  }
}
variable "ssh_source_cidr" {
  type        = string
  default     = null
  description = "Optional Owner-approved static egress IPv4 /32 address. Null opens no SSH ingress."
  validation {
    condition = var.ssh_source_cidr == null ? true : (
      can(cidrnetmask(var.ssh_source_cidr)) && endswith(var.ssh_source_cidr, "/32") && var.ssh_source_cidr != "0.0.0.0/32"
    )
    error_message = "SSH source must be a single IPv4 /32, or null."
  }
}
variable "enable_public_https" {
  type        = bool
  default     = false
  description = "Enable only after installing the authenticated, TLS-enabled AURA gateway."
}
variable "acknowledge_free_capacity" {
  type        = bool
  default     = false
  description = "Owner confirms Frankfurt home region and enough remaining Always Free tenancy quota per checklist."
}

resource "oci_core_vcn" "aura" {
  compartment_id = var.compartment_ocid
  cidr_blocks    = ["10.84.0.0/16"]
  display_name   = "aura-central"
}

resource "oci_core_internet_gateway" "aura" {
  compartment_id = var.compartment_ocid
  vcn_id         = oci_core_vcn.aura.id
  enabled        = true
}

resource "oci_core_route_table" "aura" {
  compartment_id = var.compartment_ocid
  vcn_id         = oci_core_vcn.aura.id
  route_rules {
    destination       = "0.0.0.0/0"
    destination_type  = "CIDR_BLOCK"
    network_entity_id = oci_core_internet_gateway.aura.id
  }
}

resource "oci_core_security_list" "aura" {
  compartment_id = var.compartment_ocid
  vcn_id         = oci_core_vcn.aura.id
  display_name   = "aura-central-restricted"

  dynamic "egress_security_rules" {
    for_each = [80, 443]
    content {
      destination      = "0.0.0.0/0"
      destination_type = "CIDR_BLOCK"
      description      = "AURA Ubuntu and TLS dependencies"
      protocol         = "6"
      stateless        = false
      tcp_options {
        min = egress_security_rules.value
        max = egress_security_rules.value
      }
    }
  }

  dynamic "egress_security_rules" {
    for_each = [53, 123]
    content {
      destination      = "169.254.169.254/32"
      destination_type = "CIDR_BLOCK"
      description      = "OCI local DNS and time"
      protocol         = "17"
      stateless        = false
      udp_options {
        min = egress_security_rules.value
        max = egress_security_rules.value
      }
    }
  }

  egress_security_rules {
    destination      = "169.254.169.254/32"
    destination_type = "CIDR_BLOCK"
    description      = "OCI local DNS TCP"
    protocol         = "6"
    stateless        = false
    tcp_options {
      min = 53
      max = 53
    }
  }

  dynamic "ingress_security_rules" {
    for_each = var.ssh_source_cidr == null ? [] : [var.ssh_source_cidr]
    content {
      source      = ingress_security_rules.value
      source_type = "CIDR_BLOCK"
      description = "Owner approved SSH source"
      protocol    = "6"
      stateless   = false
      tcp_options {
        min = 22
        max = 22
      }
    }
  }

  dynamic "ingress_security_rules" {
    for_each = var.enable_public_https ? [443] : []
    content {
      source      = "0.0.0.0/0"
      source_type = "CIDR_BLOCK"
      description = "Separately approved HTTPS"
      protocol    = "6"
      stateless   = false
      tcp_options {
        min = ingress_security_rules.value
        max = ingress_security_rules.value
      }
    }
  }
}

resource "oci_core_subnet" "aura" {
  compartment_id    = var.compartment_ocid
  vcn_id            = oci_core_vcn.aura.id
  cidr_block        = "10.84.1.0/24"
  route_table_id    = oci_core_route_table.aura.id
  security_list_ids = [oci_core_security_list.aura.id]
}

resource "oci_core_instance" "aura" {
  compartment_id      = var.compartment_ocid
  availability_domain = var.availability_domain
  display_name        = "aura-central"
  shape               = "VM.Standard.A1.Flex"

  shape_config {
    ocpus         = 2
    memory_in_gbs = 12
  }

  source_details {
    source_type             = "image"
    source_id               = var.ubuntu_image_ocid
    boot_volume_size_in_gbs = 50
    boot_volume_vpus_per_gb = 10
  }

  launch_options {
    network_type                        = "PARAVIRTUALIZED"
    is_pv_encryption_in_transit_enabled = true
  }

  create_vnic_details {
    subnet_id        = oci_core_subnet.aura.id
    assign_public_ip = true
  }

  instance_options {
    are_legacy_imds_endpoints_disabled = true
  }

  metadata = {
    ssh_authorized_keys = trimspace(var.ssh_authorized_key)
  }

  lifecycle {
    prevent_destroy = true

    precondition {
      condition     = var.acknowledge_free_capacity
      error_message = "Review Always Free tenancy capacity and billing checklist before planning."
    }
  }
}

resource "oci_core_volume" "data" {
  compartment_id      = var.compartment_ocid
  availability_domain = var.availability_domain
  display_name        = "aura-central-data"
  size_in_gbs         = 50
  vpus_per_gb         = 0

  lifecycle {
    prevent_destroy = true
  }
}

variable "acknowledge_pv_attachment_compatibility" {
  type        = bool
  default     = false
  description = "Owner has reviewed live A1, boot and device capability evidence; false blocks attachment."
}

resource "oci_core_volume_attachment" "data" {
  attachment_type                     = "paravirtualized"
  instance_id                         = oci_core_instance.aura.id
  volume_id                           = oci_core_volume.data.id
  is_pv_encryption_in_transit_enabled = true
  device                              = "/dev/oracleoci/oraclevdb"

  lifecycle {
    precondition {
      condition     = var.acknowledge_pv_attachment_compatibility
      error_message = "Attachment blocked: Owner must review the live encrypted PV compatibility preflight."
    }
    precondition {
      condition = try(
        oci_core_instance.aura.launch_options[0].is_pv_encryption_in_transit_enabled == true &&
        oci_core_instance.aura.launch_options[0].boot_volume_type == "PARAVIRTUALIZED" &&
        oci_core_instance.aura.launch_options[0].remote_data_volume_type == "PARAVIRTUALIZED" &&
        oci_core_instance.aura.launch_options[0].network_type == "PARAVIRTUALIZED",
        false
      )
      error_message = "Attachment blocked: instance PV encryption or paravirtualized boot/network not proven."
    }
  }
}

output "aura_public_ip" { value = oci_core_instance.aura.public_ip }
output "aura_instance_ocid" { value = oci_core_instance.aura.id }
output "aura_data_volume_ocid" { value = oci_core_volume.data.id }
output "aura_data_device" { value = "/dev/oracleoci/oraclevdb" }
