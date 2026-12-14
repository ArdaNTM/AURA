"""Bounded observation of optimizer windows, separate from total elapsed time."""
from collections import deque
import math

import dataset_manifest as gate


class SteadySteps:
    """Measure accepted optimizer windows on one CUDA stream, not load/eval/IO."""
    MAX_PENDING = 32

    def __init__(self, event, *, warmup=2):
        self.event = event
        self.warmup = warmup
        self.pending = deque()
        self.measured = self.tokens = 0
        self.seconds = 0.
        self.accepted = 0
        self.start_event = None
        self.previous_step = self.previous_tokens = None

    def begin(self, step, tokens):
        if type(step) is not int or type(tokens) is not int or step < 0 or tokens < 0:
            raise gate.ValidationError("Eğitim ölçüm başlangıcı geçersiz.")
        self.previous_step, self.previous_tokens = step, tokens

    def before_step(self):
        if self.accepted >= self.warmup:
            self._drain()
            if len(self.pending) >= self.MAX_PENDING:
                self._collect_one()
            self.start_event = self.event()
            self.start_event.record()

    def after_step(self, step, tokens):
        if (self.previous_step is None or step != self.previous_step + 1
                or type(tokens) is not int or tokens <= self.previous_tokens):
            raise gate.ValidationError("Optimizer adımı veya padding dışı token sayacı geçersiz.")
        delta = tokens - self.previous_tokens
        if self.start_event is not None:
            end = self.event()
            end.record()
            self.pending.append((self.start_event, end, delta))
            self.start_event = None
        self.accepted += 1
        self.previous_step, self.previous_tokens = step, tokens

    def _collect_one(self):
        start, end, tokens = self.pending.popleft()
        if not end.query():
            end.synchronize()
        seconds = start.elapsed_time(end) / 1000.
        if not math.isfinite(seconds) or seconds <= 0:
            raise gate.ValidationError("Cihazın optimizer süre ölçümü geçersiz.")
        self.seconds += seconds
        self.tokens += tokens
        self.measured += 1

    def _drain(self):
        while self.pending and self.pending[0][1].query():
            self._collect_one()

    def finish(self):
        while self.pending:
            self._collect_one()
        return {
            "measured_optimizer_steps": self.measured,
            "non_padding_tokens": self.tokens,
            "cuda_step_window_seconds": self.seconds,
            "non_padding_tokens_per_second": self.tokens / self.seconds if self.measured else None,
            "warmup_optimizer_steps": min(self.accepted, self.warmup),
        }


def cuda_meter(torch):
    return SteadySteps(lambda: torch.cuda.Event(enable_timing=True))
