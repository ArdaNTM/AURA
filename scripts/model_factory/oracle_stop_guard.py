"""One-instance OCI A10 cost guard; no OCI import, credentials, or action by default."""
from dataclasses import asdict, dataclass
import fcntl
import hashlib
import json
import os
from pathlib import Path
import re
import stat
import tempfile
import time
from uuid import uuid4

BILLING_NOTE = ("Oracle states that stopping A10 VM compute pauses instance billing; "
                "storage and other charges may remain. STOPPED is not a bill audit.")
STATES = {"pending", "sent", "stopped"}


class Refused(ValueError):
    pass


def require(condition, reason):
    if not condition:
        raise Refused(reason)


def wire(value):
    return json.dumps(value, sort_keys=True, separators=(",", ":"), allow_nan=False).encode()


@dataclass(frozen=True)
class Scope:
    tenancy: str
    compartment: str
    instance: str
    shape: str
    tags: tuple
    work_start_utc: int
    max_work_seconds: int
    cleanup_seconds: int
    cap_usd_micros: int
    hourly_usd_micros: int
    defined_tags_json: str = "{}"

    def stop_after(self):
        for kind, ocid in (("tenancy", self.tenancy), ("compartment", self.compartment), ("instance", self.instance)):
            require(type(ocid) is str and re.fullmatch(rf"ocid1\.{kind}\.[a-z0-9-]+\.[a-z0-9-]*\.[a-z0-9]+", ocid),
                    "Exact OCI resource ID required.")
        require(self.shape in ("VM.GPU.A10.1", "VM.GPU.A10.2"), "Only Oracle A10 VM shapes are supported.")
        require(type(self.tags) is tuple and len(self.tags) <= 16 and
                all(type(p) is tuple and len(p) == 2 and
                    all(type(x) is str and 0 < len(x) <= 128 for x in p)
                    for p in self.tags) and tuple(sorted(dict(self.tags).items())) == self.tags and
                dict(self.tags).get("aura-purpose") == "dedicated-training",
                "Exact dedicated-training tag set required.")
        defined = json.loads(self.defined_tags_json)
        require(type(defined) is dict and wire(defined).decode() == self.defined_tags_json and
                len(self.defined_tags_json) <= 8192, "Defined tags must be explicitly pinned as canonical JSON.")
        integers = (self.work_start_utc, self.max_work_seconds, self.cleanup_seconds, self.cap_usd_micros, self.hourly_usd_micros)
        require(all(type(x) is int and x > 0 for x in integers) and
                self.max_work_seconds <= 12 * 3600 and self.cleanup_seconds <= 1800,
                "Invalid finite work or budget limits.")
        seconds = self.cap_usd_micros * 3600 // self.hourly_usd_micros
        require(seconds > self.cleanup_seconds, "Budget does not cover cleanup reserve.")
        return self.work_start_utc + min(self.max_work_seconds, seconds - self.cleanup_seconds)


def plan(scope):
    """Pure dry plan; safe to call without an OCI client."""
    stop = scope.stop_after()
    return {"scope_sha256": hashlib.sha256(wire(asdict(scope))).hexdigest(), "stop_due_utc": stop,
            "reconcile_until_utc": stop + scope.cleanup_seconds, "action": "STOP",
            "requested_usd_micros": scope.cap_usd_micros, "billing": BILLING_NOTE,
            "cloud_mutation_performed": False}


class SDKStopOnly:
    """Adapter for already authenticated OCI clients; never initializes or refreshes credentials.
    Supply clients configured with finite connection/read timeouts and an explicit
    NoneRetryStrategy instance. Scope allows a dedicated compartment directly in tenancy.
    """
    def __init__(self, identity_client, compute_client, no_retry):
        require(type(no_retry).__name__ == "NoneRetryStrategy", "SDK automatic retries must be disabled.")
        self.identity, self.compute, self.no_retry = identity_client, compute_client, no_retry

    def get(self, scope):
        c = self.identity.get_compartment(scope.compartment, retry_strategy=self.no_retry).data
        require(c.id == scope.compartment and c.compartment_id == scope.tenancy and
                c.lifecycle_state == "ACTIVE", "Tenancy/compartment chain does not match.")
        response = self.compute.get_instance(scope.instance, retry_strategy=self.no_retry)
        d = response.data
        return d.id, d.compartment_id, d.shape, d.freeform_tags or {}, d.defined_tags or {}, d.lifecycle_state, response.headers.get("etag")

    def stop(self, scope, etag, retry_token):
        self.compute.instance_action(scope.instance, "STOP", if_match=etag, opc_retry_token=retry_token,
                                     retry_strategy=self.no_retry)


def lock_file(path):
    fd = os.open(path, os.O_CREAT | os.O_RDWR | os.O_NOFOLLOW | os.O_NONBLOCK, 0o600)
    stream = os.fdopen(fd, "rb")
    try:
        private_file(stream)
        fcntl.flock(stream, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except BaseException:
        stream.close()
        raise
    return stream


def private_file(f):
    s = os.fstat(f.fileno())
    require(stat.S_ISREG(s.st_mode) and s.st_uid == os.getuid() and stat.S_IMODE(s.st_mode) == 0o600
            and s.st_nlink == 1, "Local journal must be a private normal file.")


def read_journal(path):
    try:
        with os.fdopen(os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK), "rb") as f:
            private_file(f)
            data = f.read(8193)
    except FileNotFoundError:
        return None
    require(len(data) <= 8192, "Journal too large.")
    j = json.loads(data)
    require(type(j) is dict and set(j) == {"scope", "retry", "etag", "state", "attempts"}
            and isinstance(j["scope"], str) and isinstance(j["retry"], str)
            and re.fullmatch(r"[a-f0-9]{32}", j["retry"]) and isinstance(j["etag"], str)
            and j["state"] in STATES and type(j["attempts"]) is int and 0 <= j["attempts"] <= 3,
            "Journal record invalid.")
    return j


def save(path, j):
    with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as out:
        stage = Path(out.name)
        try:
            out.write(wire(j))
            out.flush()
            os.fsync(out.fileno())
            os.replace(stage, path)
            fd = os.open(path.parent, os.O_RDONLY | os.O_DIRECTORY)
            try:
                os.fsync(fd)
            finally:
                os.close(fd)
        finally:
            stage.unlink(missing_ok=True)


def reconcile(scope, directory, *, backend=None, authorize=None, now=lambda: int(time.time())):
    """One bounded reconciliation, scheduler optional. No call without external authorization.
    Authorizer is application-owned; this module does not grant, store or manufacture approval.
    Authorizer sees the exact plan including scope hash, action and validity window and current time.
    """
    result = plan(scope)
    current = now()
    require(type(current) is int, "UTC clock invalid.")
    deadline = result["reconcile_until_utc"]
    if current < result["stop_due_utc"]:
        return {**result, "status": "not_due"}
    if current >= deadline:
        return {**result, "status": "expired_manual_reconcile_required"}
    if backend is None or authorize is None or authorize(result.copy(), current) is not True:
        return {**result, "status": "authorization_required"}
    root = Path(directory).absolute()
    info = root.lstat()
    require(root.resolve() == root and stat.S_ISDIR(info.st_mode) and info.st_uid == os.getuid() and
            stat.S_IMODE(info.st_mode) == 0o700, "Journal must use a private, non-aliased directory.")
    path = root / "oracle-stop.json"
    with lock_file(root / ".oracle-stop.lock"):
        j = read_journal(path)
        key = result["scope_sha256"]
        require(j is None or j["scope"] == key, "Journal belongs to a different plan.")
        if j is not None and j["state"] == "stopped":
            return {**result, "status": "previously_observed_stopped"}
        iid, cid, shape, tags, defined, state, etag = backend.get(scope)
        require((iid, cid, shape, tags, wire(defined).decode()) ==
                (scope.instance, scope.compartment, scope.shape, dict(scope.tags), scope.defined_tags_json),
                "Live resource differs from dedicated instance pin.")
        if state == "STOPPED":
            save(path, {"scope": key, "retry": j["retry"] if j else uuid4().hex,
                        "etag": j["etag"] if j else "", "state": "stopped", "attempts": j["attempts"] if j else 0})
            return {**result, "status": "observed_stopped"}
        if state == "STOPPING" or (j is not None and j["state"] == "sent"):
            return {**result, "status": "pending_stop_confirmation"}
        require(state == "RUNNING" and isinstance(etag, str) and 0 < len(etag) <= 512,
                "Unexpected instance state or absent ETag.")
        if j is None:
            j = {"scope": key, "retry": uuid4().hex, "etag": etag, "state": "pending", "attempts": 0}
        require(j["etag"] == etag and j["attempts"] < 3, "Retry no longer safe; manual reconciliation required.")
        checked = now()
        if not current <= checked < deadline or authorize(result.copy(), checked) is not True:
            return {**result, "status": "authorization_expired_no_action"}
        j["attempts"] += 1
        save(path, j)  # Write intent before sending, preserving token after ambiguous transport error.
        checked = now()
        if not current <= checked < deadline or authorize(result.copy(), checked) is not True:
            return {**result, "status": "authorization_expired_no_action"}
        backend.stop(scope, j["etag"], j["retry"])
        j["state"] = "sent"
        save(path, j)
        return {**result, "status": "pending_stop_confirmation", "cloud_mutation_performed": True}
