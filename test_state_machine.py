"""Fast state-machine unit tests (no browser or network required).
DOM integration is separately tested by test_registration.py.
"""
from contextlib import redirect_stdout
import io
import os
import tempfile
import unittest
from unittest.mock import patch

import registration as reg
import registration_config as cfg


class Button:
    def __init__(self, name):
        self.name = name

    def is_enabled(self):
        return True


class Root:
    def get_by_test_id(self, name):
        return Button("submit")


class Portal:
    def __init__(self):
        self.registered = set()
        self.pending = set()
        self.events = []
        self.mode = "success"
        self.active = False
        self.warnings = {"CA1000"}


class Simulator(reg.RegistrationManager):
    """Implement only the DOM boundary. Exercise production journal,
    eligibility ordering, retry, and verification logic unmodified."""
    def snapshot(self, portal, known_pending=()):
        if not portal.pending.issubset(known_pending):
            raise reg.UnsafeState("unknown pending")
        return reg.Snapshot(frozenset(portal.registered), len(portal.pending),
                            frozenset(portal.pending))

    def select_basket(self, portal):
        portal.active = True

    def eligible_button(self, portal, code):
        if portal.active and code not in portal.warnings:
            return Button(code)

    def root(self, portal):
        return Root()

    def dialogs(self, portal):
        return []

    def safe_click(self, portal, locator, *, submitting=False, count=0):
        if self.dry:
            raise AssertionError("Dry-run should never click Add or Submit!")
        if not submitting:
            assert self.state["phase"] == "adding"
            assert reg.STATE.exists()
            assert locator.name in self.state["batch"]
            portal.events.append("add:" + locator.name)
            portal.pending.add(locator.name)
            return
        assert self.state["phase"] == "submitted"
        assert reg.STATE.exists()
        portal.events.append("submit:" + ",".join(self.state["batch"]))
        if portal.mode == "unexpected":
            raise reg.UnexpectedDialog("unexpected")
        if portal.mode == "uncertain":
            return
        if portal.mode == "partial":
            portal.registered.add(self.state["batch"][0])
        else:
            portal.registered.update(portal.pending)
        portal.pending.clear()

    def wait_for_draft(self, portal, codes):
        snap = self.snapshot(portal, codes)
        if snap.pending != set(codes):
            raise reg.UnsafeState("uncertain")
        return snap


class StateTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.original = os.getcwd()
        os.chdir(self.tmp.name)
        self.stdout = redirect_stdout(io.StringIO())
        self.stdout.__enter__()
        self.exact = patch.object(reg, "exact_one", lambda l, label: l)
        self.exact.start()
        cfg.PREFERRED_COURSES = ["CA1000", "LA1001", "CA1002", "LA1003"]
        cfg.MAX_COURSES = 2
        cfg.DRY_RUN = False
        cfg.MAX_ADD_ATTEMPTS = 3
        cfg.MAX_SUBMIT_ATTEMPTS = 2
        self.portal = Portal()
        self.notices = []

    def tearDown(self):
        self.exact.stop()
        self.stdout.__exit__(None, None, None)
        os.chdir(self.original)
        self.tmp.cleanup()

    def manager(self):
        return Simulator(self.notices.append)

    def test_dry_run(self):
        cfg.DRY_RUN = True
        self.manager().tick(self.portal)
        self.assertFalse(reg.STATE.exists())
        self.assertFalse(self.portal.events)

    def test_batch_with_priority_and_confirmed_success(self):
        mgr = self.manager()
        self.assertFalse(mgr.tick(self.portal))
        self.assertEqual(self.portal.events, [
            "add:LA1001", "add:CA1002", "submit:LA1001,CA1002"])
        self.assertFalse(self.notices)
        self.assertTrue(mgr.tick(self.portal))
        self.assertEqual(self.notices, ["LA1001", "CA1002"])
        self.assertEqual(len(self.portal.events), 3)

    def test_existing_registration_counts(self):
        self.portal.registered.add("LA1001")
        mgr = self.manager()
        mgr.tick(self.portal)
        self.assertEqual(self.portal.events, ["add:CA1002", "submit:CA1002"])
        self.assertTrue(mgr.tick(self.portal))

    def test_external_pending_blocks(self):
        self.portal.pending.add("LA9999")
        self.manager().tick(self.portal)
        self.assertFalse(self.portal.events)

    def test_partial_then_restart(self):
        self.portal.mode = "partial"
        self.manager().tick(self.portal)
        self.portal.mode = "success"
        mgr = self.manager()
        mgr.tick(self.portal)
        self.assertEqual(self.notices, ["LA1001"])
        self.assertEqual(len(self.portal.events), 3)
        mgr.tick(self.portal)
        self.assertEqual(len(self.portal.events), 3)
        mgr.tick(self.portal)
        self.assertEqual(self.portal.events[-2:], ["add:CA1002","submit:CA1002"])
        self.assertTrue(mgr.tick(self.portal))
        self.assertEqual(self.notices, ["LA1001","CA1002"])

    def test_uncertain_submit_two_reads_and_limit(self):
        self.portal.mode = "uncertain"
        mgr = self.manager()
        mgr.tick(self.portal)
        mgr.tick(self.portal)
        self.assertEqual(len(self.portal.events), 3)
        mgr.tick(self.portal)
        self.assertEqual(len(self.portal.events), 4)
        mgr.tick(self.portal)
        mgr.tick(self.portal)
        self.assertEqual(len(self.portal.events), 4)
        self.assertTrue(mgr.state["hold"])

    def test_unexpected_dialog_holds(self):
        self.portal.mode = "unexpected"
        mgr = self.manager()
        mgr.tick(self.portal)
        mgr.tick(self.portal)
        mgr.tick(self.portal)
        self.assertTrue(mgr.state["hold"])
        self.assertEqual(len(self.portal.events), 3)

    def test_invalid_config(self):
        cfg.PREFERRED_COURSES = ["CS1000"]
        with self.assertRaises(ValueError):
            self.manager()

    def test_changed_config_with_unresolved_journal(self):
        self.portal.mode = "uncertain"
        self.manager().tick(self.portal)
        cfg.PREFERRED_COURSES = ["LA1003"]
        cfg.MAX_COURSES = 1
        with self.assertRaises(ValueError):
            self.manager()

    def test_disabled_monitoring_mode(self):
        cfg.PREFERRED_COURSES = []
        cfg.MAX_COURSES = 0
        self.assertFalse(self.manager().tick(self.portal))
        self.assertFalse(self.portal.events)
        self.assertFalse(reg.STATE.exists())


if __name__ == "__main__":
    unittest.main(verbosity=2)
