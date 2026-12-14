from pathlib import Path
import sys
import unittest

sys.path.insert(0,str(Path(__file__).resolve().parents[2]/"scripts/model_factory"))
import dataset_manifest
from steady_metrics import SteadySteps
sys.path.pop(0)


class Tests(unittest.TestCase):
    def test_completed_windows_exclude_warmup_and_arbitrary_external_gaps(self):
        class Trace:
            tick=0
            synced=0
            class Event:
                def record(self): self.t=Trace.tick
                def query(self): return True
                def elapsed_time(self, end): return end.t-self.t
                def synchronize(self): Trace.synced+=1
        meter=SteadySteps(Trace.Event)
        meter.begin(2,4096)
        for step,tokens,duration in ((3,4232,30),(4,4492,37),(5,4880,200),(6,5392,300)):
            Trace.tick+=10000  # interval for data prep, validation and checkpoint writes.
            meter.before_step()
            Trace.tick+=duration
            meter.after_step(step,tokens)
        self.assertEqual(meter.finish(),{"warmup_optimizer_steps":2,"measured_optimizer_steps":2,
            "non_padding_tokens":900,"cuda_step_window_seconds":0.5,"non_padding_tokens_per_second":1800.})
        self.assertEqual(Trace.synced,0)

    def test_no_sample_at_short_resume_and_wrong_counter_rejected(self):
        meter=SteadySteps(lambda:self.fail("warmup made event"))
        meter.begin(2,2048)
        meter.before_step()
        meter.after_step(3,3072)
        self.assertIsNone(meter.finish()["non_padding_tokens_per_second"])
        with self.assertRaises(dataset_manifest.ValidationError):
            meter.after_step(5,4096)
        with self.assertRaises(dataset_manifest.ValidationError):
            meter.after_step(4,3072)
