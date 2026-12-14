#!/usr/bin/env bash
# Run only in a disposable Linux CI runner; there are no Oracle credentials.
set -euo pipefail
umask 077
export PATH=/usr/bin:/bin
[[ $# == 3 && -x $1 && -d $2 && -d $3 ]]
tf=$1
tmp=$(mktemp -d)
trap 'rm -rf -- "$tmp"' EXIT
cd "$tmp"
cp "$2/main.tf" .
cp "$2/.terraform.lock.hcl" .
# Reuse the already verified linux-amd64 package; never initialize with network inside the namespace.
export TF_DATA_DIR="$3"
export CHECKPOINT_DISABLE=1 TF_IN_AUTOMATION=1
export OCI_TENANCY_OCID=ocid1.tenancy.oc1..aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa
export OCI_USER_OCID=ocid1.user.oc1..aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa
export OCI_FINGERPRINT=00:00:00:00:00:00:00:00:00:00:00:00:00:00:00:00
export OCI_PRIVATE_KEY_PATH="$tmp/throwaway.key"
openssl genrsa -out "$OCI_PRIVATE_KEY_PATH" 2048 >/dev/null 2>&1
export TF_VAR_compartment_ocid=ocid1.compartment.oc1..aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa
export TF_VAR_availability_domain=scope:EU-FRANKFURT-1-AD-1
export TF_VAR_acknowledge_free_capacity=true
export TF_VAR_acknowledge_pv_attachment_compatibility=true
ssh-keygen -q -t ed25519 -N '' -f "$tmp/test-ssh"
TF_VAR_ssh_authorized_key=$(cat "$tmp/test-ssh.pub")
export TF_VAR_ssh_authorized_key
fp=$(ssh-keygen -lf "$tmp/test-ssh.pub" -E sha256 | awk 'NR == 1 {print $2}')
"$tf" plan -refresh=false -input=false -no-color -out="$tmp/offline.tfplan" >/dev/null
"$tf" show -json "$tmp/offline.tfplan" > "$tmp/offline.json"
python3 "$2/review_plan.py" "$tmp/offline.json" --compartment-ocid "$TF_VAR_compartment_ocid" \
  --availability-domain "$TF_VAR_availability_domain" --ssh-key-fingerprint "$fp"
export TF_VAR_ssh_source_cidr=203.0.113.42/32
"$tf" plan -refresh=false -input=false -no-color -out="$tmp/offline-ssh.tfplan" >/dev/null
"$tf" show -json "$tmp/offline-ssh.tfplan" > "$tmp/offline-ssh.json"
python3 "$2/review_plan.py" "$tmp/offline-ssh.json" --compartment-ocid "$TF_VAR_compartment_ocid" \
  --availability-domain "$TF_VAR_availability_domain" --ssh-key-fingerprint "$fp" --ssh-source "$TF_VAR_ssh_source_cidr"
