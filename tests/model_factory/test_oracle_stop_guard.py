from dataclasses import replace
from pathlib import Path
import sys
import tempfile
from types import SimpleNamespace
import unittest

sys.path.insert(0,str(Path(__file__).resolve().parents[2]/"scripts"/"model_factory"))
import oracle_stop_guard as g


class NoneRetryStrategy:
    pass


class FakeSDK:
    def __init__(self, scope):
        self.scope = scope
        self.actions = []
        self.reads = 0
        self.state = "RUNNING"
        self.etag = '"fixture"'
        self.parent = scope.tenancy
        self.tags = dict(scope.tags)
        self.defined = {}
        self.timeout = False

    def get_compartment(self, cid, **kw):
        assert type(kw["retry_strategy"]) is NoneRetryStrategy
        self.reads += 1
        return SimpleNamespace(data=SimpleNamespace(id=cid,compartment_id=self.parent,lifecycle_state="ACTIVE"))

    def get_instance(self, iid, **kw):
        assert type(kw["retry_strategy"]) is NoneRetryStrategy
        self.reads += 1
        return SimpleNamespace(data=SimpleNamespace(id=iid,compartment_id=self.scope.compartment,
            shape=self.scope.shape,freeform_tags=self.tags,defined_tags=self.defined,lifecycle_state=self.state),
            headers={"etag":self.etag})

    def instance_action(self, iid, action, **kw):
        assert type(kw["retry_strategy"]) is NoneRetryStrategy
        self.actions.append((iid,action,kw["if_match"],kw["opc_retry_token"]))
        if self.timeout:
            raise TimeoutError("ambiguous request")


class Guard(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.TemporaryDirectory()
        self.addCleanup(self.dir.cleanup)
        self.s = g.Scope("ocid1.tenancy.oc1..demo", "ocid1.compartment.oc1..demo", "ocid1.instance.oc1.eu-frankfurt-1.demo",
                         "VM.GPU.A10.1", (("aura-purpose","dedicated-training"),), 1000, 3600, 120, 500000, 2000000)
        self.fixture = FakeSDK(self.s)
        self.client = g.SDKStopOnly(self.fixture,self.fixture,NoneRetryStrategy())
        self.due = self.s.stop_after()

    def run_step(self, when=None, authorize=lambda plan, now:True):
        return g.reconcile(self.s,self.dir.name,backend=self.client,authorize=authorize,
                           now=lambda:self.due if when is None else when)

    def test_dry_and_missing_authorization_never_read_or_mutate(self):
        self.assertEqual(self.due,1780)
        self.assertFalse(g.plan(self.s)["cloud_mutation_performed"])
        self.assertEqual(self.run_step(authorize=None)["status"],"authorization_required")
        self.assertEqual(self.run_step(self.due-1)["status"],"not_due")
        self.assertEqual(self.run_step(self.due+120)["status"],"expired_manual_reconcile_required")
        self.assertEqual(self.fixture.reads,0)
        self.assertEqual(self.fixture.actions,[])

    def test_mismatch_and_changed_authorization_refuse(self):
        self.fixture.parent = "wrong-tenancy"
        with self.assertRaises(g.Refused):
            self.run_step()
        self.fixture.parent = self.s.tenancy; self.fixture.tags["extra"] = "untagged"
        with self.assertRaises(g.Refused):
            self.run_step()
        self.fixture.tags = dict(self.s.tags); self.fixture.defined = {"unapproved": {"tag":"value"}}
        with self.assertRaises(g.Refused):
            self.run_step()
        self.fixture.defined = {}
        approvals = iter([True,False])
        self.assertEqual(self.run_step(authorize=lambda p,t:next(approvals))["status"],"authorization_expired_no_action")
        self.assertEqual(self.fixture.actions,[])

    def test_ambiguous_request_restart_reuses_exact_request_and_stops_once(self):
        self.fixture.timeout = True
        with self.assertRaises(TimeoutError):
            self.run_step()
        self.fixture.timeout = False
        self.assertTrue(self.run_step()["cloud_mutation_performed"])
        self.assertEqual(self.fixture.actions[0],self.fixture.actions[1])
        self.assertEqual(self.fixture.actions[0][1],"STOP")
        self.assertEqual(self.run_step()["status"],"pending_stop_confirmation")
        self.fixture.state = "STOPPING"
        self.assertEqual(self.run_step()["status"],"pending_stop_confirmation")
        self.fixture.state = "STOPPED"
        stopped = self.run_step()
        self.assertEqual(stopped["status"],"observed_stopped")
        self.assertIn("storage",stopped["billing"])
        self.fixture.state = "RUNNING"
        self.assertEqual(self.run_step()["status"],"previously_observed_stopped")
        self.assertEqual(len(self.fixture.actions),2)

    def test_stale_etag_blocks_retry_and_scope_changes_block_recovery(self):
        self.fixture.timeout = True
        with self.assertRaises(TimeoutError):
            self.run_step()
        self.fixture.etag = '"new"'
        with self.assertRaises(g.Refused):
            self.run_step()
        with self.assertRaisesRegex(g.Refused,"different plan"):
            g.reconcile(replace(self.s,cap_usd_micros=499999),self.dir.name,backend=self.client,
                        authorize=lambda p,t:True,now=lambda:self.due)
        self.assertEqual(len(self.fixture.actions),1)

    def test_bounded_retries_and_bad_journal_permissions(self):
        self.fixture.timeout = True
        for _ in range(3):
            with self.assertRaises(TimeoutError):
                self.run_step()
        with self.assertRaises(g.Refused):
            self.run_step()
        self.assertEqual(len({x[3] for x in self.fixture.actions}),1)
        p=Path(self.dir.name)/"oracle-stop.json";p.chmod(0o644)
        with self.assertRaises(g.Refused):
            self.run_step()

    def test_wrong_shape_and_budget(self):
        for s in (replace(self.s,shape="BM.GPU.A10.4"), replace(self.s,cap_usd_micros=1)):
            with self.assertRaises(g.Refused):
                g.plan(s)
