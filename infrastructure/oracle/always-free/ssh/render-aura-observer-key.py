#!/usr/bin/python3 -I
"""Read one OpenSSH Ed25519 public key from stdin; emit one restricted line."""
import base64
import binascii
import re
import sys

PREFIX = b'\x00\x00\x00\x0bssh-ed25519\x00\x00\x00\x20'

def render(raw):
    match = re.fullmatch(rb"ssh-ed25519 ([A-Za-z0-9+/]{68})(?: [ -~]{1,256})?\n?", raw)
    if not match:
        raise ValueError
    key = match.group(1)
    if not base64.b64decode(key, validate=True).startswith(PREFIX):
        raise ValueError
    return b'restrict,command="/usr/local/libexec/aura-ssh-check" ssh-ed25519 ' + key + b' aura-observer\n'

def main():
    try:
        sys.stdout.buffer.write(render(sys.stdin.buffer.read(512)))
    except (ValueError, binascii.Error):
        print("Tek bir Ed25519 SSH açık anahtarı gerekli.", file=sys.stderr)
        return 2
    return 0

if __name__ == "__main__":
    raise SystemExit(main())
