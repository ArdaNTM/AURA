"""Local administrator tooling. Only a scoped bearer is written to a new private file."""
import argparse
import os
from pathlib import Path
from uuid import uuid4

from aura_core.security.device_recovery import restore_device_history
from aura_core.security.device_sessions import DeviceSessionStore, initialize_device_store, prepare_device_history, require_private_device_directory


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--db", required=True, type=Path)
    sub = parser.add_subparsers(dest="action", required=True)
    sub.add_parser("initialize")
    sub.add_parser("prepare-history")
    restore = sub.add_parser("restore-history")
    restore.add_argument("--snapshot", required=True, type=Path)
    restore.add_argument("--confirm-no-sessions", required=True, action="store_true")
    issue = sub.add_parser("issue")
    issue.add_argument("--device")
    issue.add_argument("--ttl", default=3600, type=int)
    issue.add_argument("--output", required=True, type=Path)
    revoke = sub.add_parser("revoke")
    revoke.add_argument("--device", required=True)
    args = parser.parse_args()
    if args.action == "initialize":
        initialize_device_store(args.db)
        return
    if args.action == "prepare-history":
        prepare_device_history(args.db)
        return
    owner = os.environ.get("AURA_API_PRINCIPAL_ID", "local_owner")
    if args.action == "restore-history":
        count = restore_device_history(snapshot=args.snapshot, destination=args.db, owner_id=owner)
        print(f"conversations_restored={count} sessions_restored=0")
        return
    store = DeviceSessionStore(args.db)
    if args.action == "revoke":
        store.revoke(owner_id=owner, device_id=args.device)
        return
    output = args.output
    if (not output.is_absolute() or output.parent != args.db.parent or
            output.parent.resolve(strict=True) != output.parent or output == args.db):
        raise ValueError("Output must be a new file in the provisioned private directory")
    require_private_device_directory(output.parent)
    fd = os.open(output, os.O_CREAT | os.O_EXCL | os.O_WRONLY | os.O_NOFOLLOW, 0o600)
    with os.fdopen(fd, "w", encoding="ascii") as handle:
        issued = store.issue(owner_id=owner, device_id=args.device or str(uuid4()), ttl_seconds=args.ttl)
        handle.write(issued.token + "\n")
        handle.flush()
        os.fsync(handle.fileno())
    print(f"device={issued.session.device_id} expires_at={issued.session.expires_at}")


if __name__ == "__main__":
    main()
