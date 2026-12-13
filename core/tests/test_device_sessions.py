from __future__ import annotations

import base64
from concurrent.futures import ThreadPoolExecutor
from dataclasses import FrozenInstanceError, asdict
import json
import pickle
import re
from threading import Barrier
import unittest
from unittest.mock import patch

from aura_core.application.device_sessions import (
    ConversationDeviceSessions,
    DeviceSessionError,
)


class DeviceSessionTests(unittest.TestCase):
    def setUp(self):
        self.now = 30.0
        self.store = ConversationDeviceSessions(enabled=True, ttl_seconds=3, capacity=2,
                                                clock=lambda: self.now)

    def test_feature_disabled_by_default_does_not_create_credentials(self):
        with patch("aura_core.application.device_sessions.secrets.token_bytes") as RNG:
            disabled = ConversationDeviceSessions()
            with self.assertRaisesRegex(DeviceSessionError, "kapalı"):
                disabled.issue("subject-1", "client-a")
            self.assertIsNone(disabled.authenticate("aura-ds.v1." + "a" * 43))
            self.assertFalse(disabled.revoke("subject-1", "a" * 32))
            RNG.assert_not_called()

    def test_two_clients_use_independent_conversation_claims_and_logout(self):
        first = self.store.issue("subject-1", "client-a")
        second = self.store.issue("subject-1", "client-b")
        first_claims = self.store.authenticate(first.bearer)
        self.assertEqual(first_claims, first.session)
        self.assertEqual(self.store.authenticate(second.bearer), second.session)
        self.assertEqual(first_claims.scope, "conversation")
        self.assertNotEqual(first.bearer, second.bearer)
        self.assertNotEqual(first.session.session_id, second.session.session_id)
        with self.assertRaises(FrozenInstanceError):
            first_claims.device_id = second.session.device_id
        self.assertTrue(self.store.revoke("subject-1", first.session.session_id))
        self.assertFalse(self.store.revoke("subject-1", first.session.session_id))
        self.assertIsNone(self.store.authenticate(first.bearer))
        self.assertEqual(self.store.authenticate(second.bearer), second.session)

    def test_expiry_is_absolute_and_releases_capacity_at_exact_deadline(self):
        first = self.store.issue("subject-1", "client-a")
        self.now += 1
        second = self.store.issue("subject-1", "client-b")
        self.assertEqual(self.store.authenticate(first.bearer).expires_at_monotonic, 33.0)
        self.now = 33.0
        self.assertIsNone(self.store.authenticate(first.bearer))
        self.assertFalse(self.store.revoke("subject-1", first.session.session_id))
        self.assertEqual(self.store.authenticate(second.bearer), second.session)
        replacement = self.store.issue("subject-1", "client-a")
        self.assertEqual(replacement.session.expires_at_monotonic, 36.0)
        self.assertIsNone(self.store.authenticate(first.bearer))

    def test_late_revocation_does_not_report_expired_record_active(self):
        expired = self.store.issue("subject-1", "client-a")
        self.now += 3
        self.assertFalse(self.store.revoke("subject-1", expired.session.session_id))
        self.assertIsNone(self.store.authenticate(expired.bearer))

    def test_one_subject_cannot_revoke_another_and_ids_are_subject_local(self):
        first = self.store.issue("subject-1", "tablet")
        second = self.store.issue("subject-2", "tablet")
        self.assertFalse(self.store.revoke("subject-2", first.session.session_id))
        self.assertEqual(self.store.authenticate(first.bearer).subject_id, "subject-1")
        self.assertEqual(self.store.authenticate(second.bearer).subject_id, "subject-2")

    def test_capacity_never_evicts_other_client_and_explicit_replacement_is_local(self):
        first = self.store.issue("subject-1", "client-a")
        second = self.store.issue("subject-1", "client-b")
        with self.assertRaisesRegex(DeviceSessionError, "kapasitesi dolu"):
            self.store.issue("subject-2", "client-c", replace_existing=True)
        with self.assertRaisesRegex(DeviceSessionError, "etkin oturumu var"):
            self.store.issue("subject-1", "client-a")
        self.assertEqual(self.store.authenticate(first.bearer), first.session)
        replacement = self.store.issue("subject-1", "client-a", replace_existing=True)
        self.assertIsNone(self.store.authenticate(first.bearer))
        self.assertEqual(self.store.authenticate(replacement.bearer), replacement.session)
        self.assertEqual(self.store.authenticate(second.bearer), second.session)

    def test_failed_rotation_does_not_destroy_active_credentials(self):
        existing = self.store.issue("subject-1", "client-a")
        raw = existing.bearer.split(".")[-1]
        with patch("aura_core.application.device_sessions.secrets.token_urlsafe", return_value=raw) as rng:
            with self.assertRaisesRegex(DeviceSessionError, "Benzersiz"):
                self.store.issue("subject-1", "client-a", replace_existing=True)
            self.assertEqual(rng.call_count, 8)
        self.assertEqual(self.store.authenticate(existing.bearer), existing.session)

    def test_duplicate_concurrent_issuance_creates_only_one_record(self):
        barrier = Barrier(8)

        def activate():
            barrier.wait(timeout=4)
            try:
                return self.store.issue("subject-1", "client-a")
            except DeviceSessionError:
                return None

        with ThreadPoolExecutor(max_workers=8) as pool:
            issued = [item for item in pool.map(lambda _: activate(), range(8)) if item is not None]
        self.assertEqual(len(issued), 1)
        self.assertEqual(self.store.authenticate(issued[0].bearer), issued[0].session)

    def test_only_keyed_digests_are_retained_and_service_key_formats_are_separate(self):
        issued = self.store.issue("subject-1", "client-a")
        raw = issued.bearer.split(".")[-1]
        self.assertEqual(len(base64.urlsafe_b64decode(raw + "=")), 32)
        self.assertNotIn(issued.bearer, repr(issued))
        self.assertNotIn(issued.bearer, json.dumps(issued, default=str))
        self.assertNotIn(issued.bearer, json.dumps(asdict(issued.session)))
        for serialize in (asdict, json.dumps, pickle.dumps):
            with self.subTest(serialize=serialize.__name__), self.assertRaises(TypeError):
                serialize(issued)
        self.assertNotIn(issued.bearer, repr(vars(self.store)))
        self.assertTrue(all(isinstance(key, bytes) and len(key) == 32 for key in self.store._records))
        self.assertIsNone(re.fullmatch(r"[A-Za-z0-9_-]{43,128}", issued.bearer))
        for other in (raw, "aura-chat-" + raw, issued.session.session_id, issued.bearer + "\n",
                      issued.bearer.encode("ascii"), "a" * 10000):
            with self.subTest(other_type=type(other)):
                self.assertIsNone(self.store.authenticate(other))
        fresh = ConversationDeviceSessions(enabled=True, clock=lambda: self.now)
        self.assertIsNone(fresh.authenticate(issued.bearer))

    def test_clock_regression_fails_closed_and_old_credentials_cannot_return(self):
        old = self.store.issue("subject-1", "client-a")
        self.now = 29.0
        self.assertIsNone(self.store.authenticate(old.bearer))
        with self.assertRaisesRegex(DeviceSessionError, "saati doğrulanamadı"):
            self.store.issue("subject-1", "client-a")
        self.now = 30.0
        self.assertIsNone(self.store.authenticate(old.bearer))
        fresh = self.store.issue("subject-1", "client-a")
        self.assertEqual(self.store.authenticate(fresh.bearer), fresh.session)

    def test_configuration_and_identifiers_are_bounded(self):
        for config in ({"enabled": 1}, {"ttl_seconds": 0}, {"ttl_seconds": True},
                       {"ttl_seconds": 3601}, {"capacity": 129}, {"capacity": 0}):
            with self.subTest(config=config), self.assertRaises(ValueError):
                ConversationDeviceSessions(**config)
        for invalid in ("", "user@example.test", "device\n", "ç", "a" * 65, None):
            with self.subTest(invalid=invalid), self.assertRaisesRegex(DeviceSessionError, "tanıtıcısı"):
                self.store.issue("subject-1", invalid)
