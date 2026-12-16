#!/usr/bin/env python3
"""Additional tests for services/mdns_advertiser.py (id persistence, failures)."""

import os
import signal
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from fpbinject.services import mdns_advertiser as mdns  # noqa: E402

MOD = "fpbinject.services.mdns_advertiser"


class FakeIdFile:
    """Path stand-in whose read/write behaviour is scripted per test."""

    def __init__(self, exists=True, text="", read_error=None, write_error=None):
        self._exists = exists
        self._text = text
        self._read_error = read_error
        self._write_error = write_error
        self.written = []

    def exists(self):
        return self._exists

    def read_text(self):
        if self._read_error:
            raise self._read_error
        return self._text

    def write_text(self, data):
        if self._write_error:
            raise self._write_error
        self.written.append(data)


class TestServerIdPersistence(unittest.TestCase):
    def _load(self, fake):
        with patch.object(mdns, "_SERVER_ID_FILE", fake):
            return mdns._load_or_create_server_id()

    def test_existing_id_is_reused(self):
        fake = FakeIdFile(text="fpb:abc\n")
        self.assertEqual(self._load(fake), "fpb:abc")
        self.assertEqual(fake.written, [])

    def test_blank_file_gets_a_new_persisted_id(self):
        fake = FakeIdFile(text="  \n")
        new_id = self._load(fake)
        self.assertTrue(new_id.startswith("fpb:"))
        self.assertEqual(fake.written, [new_id + "\n"])

    def test_missing_file_creates_id(self):
        fake = FakeIdFile(exists=False)
        new_id = self._load(fake)
        self.assertEqual(fake.written, [new_id + "\n"])

    def test_unreadable_file_still_yields_an_id(self):
        fake = FakeIdFile(read_error=OSError("permission denied"))
        new_id = self._load(fake)
        self.assertTrue(new_id.startswith("fpb:"))
        self.assertEqual(fake.written, [new_id + "\n"])

    def test_unwritable_location_returns_volatile_id_and_warns(self):
        fake = FakeIdFile(exists=False, write_error=OSError("read-only fs"))
        with self.assertLogs(MOD, level="WARNING") as logs:
            new_id = self._load(fake)
        self.assertTrue(new_id.startswith("fpb:"))
        self.assertTrue(any("volatile id" in m for m in logs.output))

    def test_real_file_round_trip_is_stable(self):
        with tempfile.TemporaryDirectory() as d:
            path = Path(d) / "server_id"
            with patch.object(mdns, "_SERVER_ID_FILE", path):
                first = mdns._load_or_create_server_id()
                second = mdns._load_or_create_server_id()
        self.assertEqual(first, second)
        self.assertEqual(path.name, "server_id")


class AdvertiserCase(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        for p in (
            patch.object(mdns, "_SERVER_ID_FILE", Path(tmp.name) / "server_id"),
            patch(f"{MOD}.atexit.register"),
        ):
            p.start()
            self.addCleanup(p.stop)

    def make(self, **kw):
        args = dict(
            port=5500, version="1.0", auth_mode="token", install_signal_handlers=False
        )
        args.update(kw)
        return mdns.MdnsAdvertiser(**args)


class TestConstruction(AdvertiserCase):
    def test_invalid_auth_mode_rejected(self):
        with self.assertRaises(ValueError) as ctx:
            self.make(auth_mode="basic")
        self.assertIn("'basic'", str(ctx.exception))

    def test_txt_record_never_contains_token_and_has_all_keys(self):
        txt = self.make(path="/api")._build_txt("none")
        self.assertEqual(
            set(txt), {"txtvers", "version", "auth", "device", "path", "id"}
        )
        self.assertEqual(txt["auth"], "token")
        self.assertEqual(txt["device"], "none")


class TestRegister(AdvertiserCase):
    @patch(f"{MOD}.Zeroconf")
    def test_second_register_is_a_noop(self, zc_cls):
        adv = self.make()
        adv.register()
        adv.register()
        zc_cls.assert_called_once()
        zc_cls.return_value.register_service.assert_called_once()

    @patch(f"{MOD}.Zeroconf")
    def test_registration_failure_cleans_up(self, zc_cls):
        zc = zc_cls.return_value
        zc.register_service.side_effect = OSError("no multicast")
        adv = self.make()
        with self.assertLogs(MOD, level="WARNING") as logs:
            adv.register()
        self.assertTrue(any("mDNS register failed" in m for m in logs.output))
        self.assertFalse(adv._registered)
        zc.close.assert_called_once_with()
        self.assertIsNone(adv._zc)
        self.assertIsNone(adv._info)

    @patch(f"{MOD}.Zeroconf")
    def test_registration_failure_survives_close_failure(self, zc_cls):
        zc = zc_cls.return_value
        zc.register_service.side_effect = OSError("no multicast")
        zc.close.side_effect = RuntimeError("already closed")
        adv = self.make()
        with self.assertLogs(MOD, level="WARNING"):
            adv.register()
        self.assertFalse(adv._registered)
        self.assertIsNone(adv._zc)

    @patch(f"{MOD}.Zeroconf", side_effect=OSError("socket error"))
    def test_zeroconf_construction_failure_is_contained(self, _zc_cls):
        adv = self.make()
        with self.assertLogs(MOD, level="WARNING"):
            adv.register()
        self.assertFalse(adv._registered)
        self.assertIsNone(adv._zc)


class TestUpdateDeviceState(AdvertiserCase):
    @patch(f"{MOD}.Zeroconf")
    def test_unregistered_update_is_ignored_even_for_bad_state(self, zc_cls):
        adv = self.make()
        adv.update_device_state("whatever")
        zc_cls.return_value.update_service.assert_not_called()

    @patch(f"{MOD}.Zeroconf")
    def test_invalid_state_rejected_when_registered(self, zc_cls):
        adv = self.make()
        adv.register()
        with self.assertRaises(ValueError) as ctx:
            adv.update_device_state("busy")
        self.assertIn("'busy'", str(ctx.exception))
        zc_cls.return_value.update_service.assert_not_called()

    @patch(f"{MOD}.Zeroconf")
    def test_update_failure_is_logged_not_raised(self, zc_cls):
        zc_cls.return_value.update_service.side_effect = RuntimeError("socket gone")
        adv = self.make()
        adv.register()
        with self.assertLogs(MOD, level="WARNING") as logs:
            adv.update_device_state("connected")
        self.assertTrue(any("update_service failed" in m for m in logs.output))

    @patch(f"{MOD}.Zeroconf")
    def test_update_publishes_new_state(self, zc_cls):
        adv = self.make()
        adv.register()
        adv.update_device_state("connected")
        info = zc_cls.return_value.update_service.call_args.args[0]
        self.assertEqual(info.properties[b"device"], b"connected")


class TestUnregisterFailures(AdvertiserCase):
    @patch(f"{MOD}.Zeroconf")
    def test_goodbye_failure_still_closes_and_resets(self, zc_cls):
        zc = zc_cls.return_value
        zc.unregister_service.side_effect = RuntimeError("send failed")
        adv = self.make()
        adv.register()
        with self.assertLogs(MOD, level="WARNING") as logs:
            adv.unregister()
        self.assertTrue(any("unregister_service failed" in m for m in logs.output))
        zc.close.assert_called_once_with()
        self.assertIsNone(adv._zc)
        self.assertFalse(adv._registered)

    @patch(f"{MOD}.Zeroconf")
    def test_close_failure_is_swallowed(self, zc_cls):
        zc = zc_cls.return_value
        zc.close.side_effect = RuntimeError("close failed")
        adv = self.make()
        adv.register()
        adv.unregister()
        self.assertIsNone(adv._zc)
        self.assertIsNone(adv._info)
        self.assertFalse(adv._registered)


class TestSignalChain(AdvertiserCase):
    def _install(self, prev_int, prev_term):
        adv = self.make(install_signal_handlers=True)
        with patch(f"{MOD}.Zeroconf"):
            with patch(
                f"{MOD}.signal.signal", side_effect=[prev_int, prev_term]
            ) as sig:
                adv.register()
        handlers = {c.args[0]: c.args[1] for c in sig.call_args_list}
        return adv, handlers

    def test_handler_unregisters_then_calls_previous_handler(self):
        prev_int, prev_term = Mock(), Mock()
        adv, handlers = self._install(prev_int, prev_term)
        zc = adv._zc
        handlers[signal.SIGINT](signal.SIGINT, "frame")
        zc.unregister_service.assert_called_once()
        prev_int.assert_called_once_with(signal.SIGINT, "frame")
        prev_term.assert_not_called()
        self.assertFalse(adv._registered)

    def test_sigterm_uses_its_own_previous_handler(self):
        prev_int, prev_term = Mock(), Mock()
        _, handlers = self._install(prev_int, prev_term)
        handlers[signal.SIGTERM](signal.SIGTERM, None)
        prev_term.assert_called_once_with(signal.SIGTERM, None)
        prev_int.assert_not_called()

    def test_default_disposition_exits_with_signal_status(self):
        adv, handlers = self._install(signal.SIG_DFL, signal.SIG_IGN)
        with self.assertRaises(SystemExit) as ctx:
            handlers[signal.SIGINT](signal.SIGINT, None)
        self.assertEqual(ctx.exception.code, 128 + int(signal.SIGINT))
        with self.assertRaises(SystemExit) as ctx:
            handlers[signal.SIGTERM](signal.SIGTERM, None)
        self.assertEqual(ctx.exception.code, 128 + int(signal.SIGTERM))

    def test_previous_handler_runs_even_if_unregister_fails(self):
        prev_int = Mock()
        adv, handlers = self._install(prev_int, Mock())
        with patch.object(adv, "unregister", side_effect=RuntimeError("boom")):
            with self.assertRaises(RuntimeError):
                handlers[signal.SIGINT](signal.SIGINT, None)
        prev_int.assert_called_once_with(signal.SIGINT, None)


if __name__ == "__main__":
    unittest.main()
