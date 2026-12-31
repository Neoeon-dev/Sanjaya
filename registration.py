"""Fail-closed, DOM-only Pulse registration; called once per healthy refresh."""
from dataclasses import dataclass
from pathlib import Path
import json
import re
import time
from datetime import datetime

from playwright.sync_api import expect
import registration_config as config


PORTAL_URL = "https://pulse.iith.ac.in/academic-registration"
BASKET = "Liberal Arts Elective"
CODE = re.compile(r"(?:LA|CA)\d{4}")
ROOT = "academics-basket-registration"
LOG = Path("registration_attempts.log")
STATE = Path("registration_state.json")
WAIT_MS = 12_000


class UnsafeState(RuntimeError):
    """A page cannot be verified; never guess or click through it."""


class UnexpectedDialog(UnsafeState):
    pass


@dataclass
class Snapshot:
    registered: frozenset
    pending_count: int
    pending: frozenset


def exact_one(locator, label):
    if locator.count() != 1 or not locator.is_visible():
        raise UnsafeState(f"Expected one visible {label}")
    return locator


def visible(locator):
    return [item for item in locator.all() if item.is_visible()]


def note(message):
    line = f"[{datetime.now().isoformat(timespec='seconds')}] {message}"
    print(line)
    with LOG.open("a", encoding="utf-8") as f:
        f.write(line + "\n")


class RegistrationManager:
    def __init__(self, notify_success):
        self.codes = tuple(config.PREFERRED_COURSES)
        self.dry = config.DRY_RUN
        self.limit = config.MAX_COURSES
        self.notify_success = notify_success
        if not self.codes:
            return  # existing monitoring-only behavior
        if any(not isinstance(code, str) or not CODE.fullmatch(code)
               for code in self.codes):
            raise ValueError("Use exact LA/CA course codes, e.g. LA1234")
        if len(set(self.codes)) != len(self.codes):
            raise ValueError("Preferred course codes must be unique")
        if type(self.limit) is not int or not 1 <= self.limit <= len(self.codes):
            raise ValueError("Set MAX_COURSES to a number from 1 to the list length")
        if type(self.dry) is not bool:
            raise ValueError("DRY_RUN must be True or False")
        if (type(config.MAX_ADD_ATTEMPTS) is not int or config.MAX_ADD_ATTEMPTS < 1
                or type(config.MAX_SUBMIT_ATTEMPTS) is not int
                or config.MAX_SUBMIT_ATTEMPTS < 1):
            raise ValueError("Attempt limits must be positive integers")
        self.state = self.load_state()
        note(f"Registration initialized: {'DRY RUN' if self.dry else 'LIVE'}, "
             f"limit={self.limit}, priority={list(self.codes)}")

    def load_state(self):
        if not STATE.exists():
            return {
                "period": config.REGISTRATION_PERIOD, "phase": "idle",
                "batch": [], "add_attempts": {}, "submit_attempts": {},
                "fresh_reads": 0, "last_read": None, "notified": [], "hold": "",
            }
        s = json.loads(STATE.read_text(encoding="utf-8"))
        if s["period"] != config.REGISTRATION_PERIOD:
            raise ValueError("Registration journal belongs to a different period; "
                             "review it before moving it aside")
        if s["phase"] not in {"idle", "adding", "submitted"}:
            raise ValueError("Invalid registration journal phase")
        if (len(set(s["batch"])) != len(s["batch"])
                or not set(s["batch"]).issubset(self.codes)):
            raise ValueError("Unresolved journal contains codes outside current list")
        if len(s["batch"]) > self.limit:
            raise ValueError("Unresolved batch exceeds current course limit")
        if s["phase"] == "idle" and s["batch"]:
            raise ValueError("Invalid idle journal: batch is not empty")
        return s

    def save(self):
        if self.dry:
            raise RuntimeError("Dry-run must not write the registration journal")
        tmp = STATE.with_suffix(".tmp")
        with tmp.open("w", encoding="utf-8") as f:
            json.dump(self.state, f, indent=2)
            f.flush()
            # Persist the intent before any mutating click.
            import os
            os.fsync(f.fileno())
        tmp.replace(STATE)

    def set_idle(self):
        self.state.update(phase="idle", batch=[], fresh_reads=0,
                          last_read=None, hold="")
        self.save()

    def hold(self, reason):
        self.state["hold"] = reason
        self.save()
        note(f"MANUAL REVIEW REQUIRED: {reason}; no more Add/Submit clicks")

    def root(self, page):
        if page.url.split("?", 1)[0].rstrip("/") != PORTAL_URL:
            raise UnsafeState("Not on the verified Pulse registration page")
        root = exact_one(page.get_by_test_id(ROOT), "registration page")
        period = exact_one(root.get_by_test_id("registration-period"), "period")
        if period.inner_text().strip() != config.REGISTRATION_PERIOD:
            raise UnsafeState("Registration period is not the configured term")
        if "academics service unreachable" in root.inner_text().lower():
            raise UnsafeState("Academics service unreachable")
        return root

    @staticmethod
    def panel(root, heading):
        return exact_one(root.locator("section").filter(
            has=root.page.get_by_role("heading", name=heading, exact=True)
        ), heading)

    def snapshot(self, page, known_pending=()):
        """Read actual registrations and draft. Absence counts only if the
        registered summary agrees with the complete registered list."""
        root = self.root(page)
        my = self.panel(root, "My registrations")
        summary = re.findall(r"\b(\d+)\s+registered\b", my.inner_text())
        if len(summary) != 1:
            raise UnsafeState("Cannot establish complete registered-course count")
        registered = set()
        for drop in visible(my.locator('button[title^="Queue drop for "]')):
            title = drop.get_attribute("title")
            code = title.removeprefix("Queue drop for ")
            row = drop.locator("xpath=ancestor::li[1]")
            if (not code or row.count() != 1
                    or row.get_by_text(code, exact=True).count() != 1
                    or row.get_by_text("Pending add", exact=True).count()
                    or row.get_by_text(config.REGISTRATION_PERIOD, exact=True).count() != 1
                    or code in registered):
                raise UnsafeState("Registered-course row is ambiguous")
            registered.add(code)
        if len(registered) != int(summary[0]):
            raise UnsafeState("Registered rows do not match the visible registered count")

        banner = exact_one(root.get_by_test_id("mandatory-submit-banner"), "submit banner")
        submit = exact_one(banner.get_by_test_id("submit-registration-draft"), "Submit")
        label = " ".join(submit.inner_text().split())
        m = re.fullmatch(r"Submit\s*\((\d+)\)", label)
        if label == "Submit" and not submit.is_enabled():
            count = 0
            if "Adds and drops stay pending until you submit" not in banner.inner_text():
                raise UnsafeState("Unrecognized empty draft banner")
        elif m:
            count = int(m[1])
            stated = re.search(r"\b(\d+) pending changes? will not count until you submit",
                               banner.inner_text(), re.I)
            if count < 1 or not stated or int(stated[1]) != count:
                raise UnsafeState("Draft count and submit banner disagree")
        else:
            raise UnsafeState("Unrecognized Submit status")
        badges = visible(my.get_by_text("Pending add", exact=True))
        if count != len(badges):
            raise UnsafeState("Draft contains a drop, unknown change, or unexpected markup")

        # The screenshot establishes the exact labels, not the wrapper tag.
        # Walk upward from EACH pending badge, selecting the smallest ancestor
        # with the known course, basket, Regular mode and Remove control.
        # Fail closed rather than guessing a CSS class for pending rows.
        pending = set()
        for badge in badges:
            row = badge
            match = None
            for _ in range(12):
                row = row.locator("xpath=..")
                if row.count() != 1 or row.locator('button[title^="Queue drop for "]').count():
                    break
                if len(visible(row.get_by_text("Pending add", exact=True))) != 1:
                    break
                if (len(visible(row.get_by_role("button", name="Remove", exact=True))) != 1
                        or len(visible(row.get_by_text(BASKET, exact=True))) != 1
                        or not re.search(r"\bRegular\b", row.inner_text())):
                    continue
                candidates = [
                    code for code in known_pending
                    if len(visible(row.get_by_text(code, exact=True))) == 1
                ]
                if len(candidates) == 1:
                    match = candidates[0]
                    break
            if match is None or match in registered or match in pending:
                raise UnsafeState("Pending add is not an unambiguous known Regular LA basket course")
            pending.add(match)
        if count != len(pending):
            raise UnsafeState("Could not identify every pending course")
        return Snapshot(frozenset(registered), count, frozenset(pending))

    def select_basket(self, page):
        root = self.root(page)
        baskets = self.panel(root, "Registration baskets")
        mode = exact_one(baskets.get_by_role("combobox", name="Regular or Backlog",
                                           exact=True), "registration mode")
        if mode.inner_text().strip() != "Regular":
            raise UnsafeState("Regular mode is not selected; refusing Backlog")
        tab = exact_one(baskets.get_by_role("tab", name=BASKET, exact=True), BASKET)
        if tab.get_attribute("aria-selected") != "true":
            tab.click(timeout=WAIT_MS)
            expect(tab).to_have_attribute("aria-selected", "true", timeout=WAIT_MS)
        search = exact_one(baskets.get_by_test_id("basket-offering-search"), "course search")
        if search.input_value():
            search.fill("")
            expect(search).to_have_value("", timeout=WAIT_MS)
        return self.active_panel(page)

    def active_panel(self, page):
        baskets = self.panel(self.root(page), "Registration baskets")
        tab = exact_one(baskets.get_by_role("tab", name=BASKET, exact=True), BASKET)
        mode = exact_one(baskets.get_by_role("combobox", name="Regular or Backlog",
                                           exact=True), "registration mode")
        if tab.get_attribute("aria-selected") != "true" or mode.inner_text().strip() != "Regular":
            raise UnsafeState("Wrong basket or registration mode")
        panel = exact_one(baskets.get_by_role("tabpanel"), "active basket pane")
        if panel.get_attribute("aria-labelledby") != tab.get_attribute("id"):
            raise UnsafeState("Active pane does not belong to Liberal Arts Elective")
        return panel

    def eligible_button(self, page, code):
        panel = self.active_panel(page)
        cards = visible(panel.locator(f'article[data-testid="offering-{code}"]'))
        if len(cards) != 1:
            note(f"{code}: {'no visible offering' if not cards else 'ambiguous duplicate offerings'}")
            return None
        card = cards[0]
        if card.get_by_text(code, exact=True).count() != 1:
            note(f"{code}: offering code could not be verified")
            return None
        warnings = visible(card.locator("p.text-amber-700"))
        text = card.inner_text()
        if warnings or re.search(r"Course is full|You already have a course in this timetable slot|"
                                  r"Prerequisites not met", text, re.I):
            note(f"{code}: skipped — Pulse reports an eligibility warning")
            return None
        buttons = visible(card.get_by_role(
            "button", name=f"Queue {code} under the selected basket tab, then Submit",
            exact=True))
        if len(buttons) != 1 or not buttons[0].is_enabled():
            note(f"{code}: Add is missing, ambiguous, or disabled")
            return None
        return buttons[0]

    @staticmethod
    def dialogs(page):
        return visible(page.get_by_role("dialog").or_(page.get_by_role("alertdialog")))

    def safe_click(self, page, locator, *, submitting=False, count=0):
        """No blanket dialog acceptance. The supplied workflow has no confirm."""
        if self.dialogs(page):
            raise UnexpectedDialog("Existing modal; close or review it manually")
        unexpected = []

        def native_dialog(dialog):
            expected = config.NATIVE_CONFIRM_MESSAGE
            if (submitting and dialog.type == "confirm" and expected
                    and dialog.message == expected.format(count=count)):
                dialog.accept()
            else:
                unexpected.append(f"Unexpected native {dialog.type} dialog")
                dialog.dismiss()

        page.on("dialog", native_dialog)
        try:
            locator.click(timeout=WAIT_MS)
            # Allow an immediately rendered confirmation to become visible.
            page.wait_for_timeout(350)
            modals = self.dialogs(page)
            if modals:
                expected = config.MODAL_CONFIRM_TEXT
                button = config.MODAL_CONFIRM_BUTTON
                if (not submitting or len(modals) != 1 or not expected or not button
                        or " ".join(modals[0].inner_text().split())
                        != " ".join(expected.format(count=count).split())):
                    raise UnexpectedDialog("Unrecognized confirmation modal; not accepted")
                exact_one(modals[0].get_by_role("button", name=button, exact=True),
                          "confirmed submission action").click(timeout=WAIT_MS)
            if unexpected:
                raise UnexpectedDialog(unexpected[0])
        finally:
            page.remove_listener("dialog", native_dialog)

    def wait_for_draft(self, page, codes):
        deadline = time.monotonic() + WAIT_MS / 1000
        while time.monotonic() < deadline:
            if self.dialogs(page):
                raise UnexpectedDialog("Unexpected modal after Add")
            try:
                state = self.snapshot(page, codes)
                if state.pending == set(codes):
                    return state
            except UnsafeState:
                pass
            page.wait_for_timeout(250)
        raise UnsafeState("Add outcome not verified; inspect on the next refresh")

    def notify_verified(self, snap):
        for code in self.state["batch"]:
            if code in snap.registered and code not in self.state["notified"]:
                note(f"VERIFIED REGISTERED: {code} (fresh registration list)")
                self.state["notified"].append(code)
                self.save()
                try:
                    self.notify_success(code)
                except Exception as exc:
                    note(f"Success notification failed: {type(exc).__name__}")

    def enough(self, snap):
        return len(set(self.codes) & snap.registered) >= self.limit

    def submit(self, page, codes):
        codes = list(codes)
        snap = self.snapshot(page, codes)
        if set(codes) != snap.pending or not codes:
            raise UnsafeState("Refusing Submit: draft does not exactly match intended batch")
        if len(set(self.codes) & snap.registered) + len(codes) > self.limit:
            raise UnsafeState("Refusing Submit: batch would exceed course limit")
        if any(self.state["submit_attempts"].get(c, 0) >= config.MAX_SUBMIT_ATTEMPTS
               for c in codes):
            self.hold("Submit attempt limit reached with a pending batch")
            return
        submit = exact_one(self.root(page).get_by_test_id("submit-registration-draft"), "Submit")
        if not submit.is_enabled():
            raise UnsafeState("Submit is disabled")
        if self.dialogs(page):
            raise UnexpectedDialog("Existing modal before Submit")
        self.state.update(phase="submitted", batch=codes, fresh_reads=0, last_read=None)
        for c in codes:
            self.state["submit_attempts"][c] = self.state["submit_attempts"].get(c, 0) + 1
        self.save()  # record the intent BEFORE click, even if click times out
        note(f"SUBMIT ATTEMPT: {codes}")
        self.safe_click(page, submit, submitting=True, count=len(codes))
        note("Submit clicked; awaiting confirmation from a fresh registration list")

    def reconcile(self, page, snap):
        """Resolve last action using a fresh read BEFORE any new click."""
        batch = list(self.state["batch"])
        self.notify_verified(snap)
        missing = set(batch) - snap.registered
        if self.state["hold"]:
            if not missing and snap.pending_count == 0:
                self.set_idle()
                return self.enough(snap)
            note(f"MANUAL REVIEW: {self.state['hold']}")
            return False

        if not missing and not snap.pending_count:
            self.set_idle()
            return self.enough(snap)
        if not snap.pending.issubset(missing):
            raise UnsafeState("Draft contains a course outside the unresolved batch")

        # Require two matching independent refresh cycles before any action
        # following an uncertain Add/Submit. This also survives restarts.
        signature = [sorted(missing), sorted(snap.pending)]
        if self.state["last_read"] == signature:
            self.state["fresh_reads"] += 1
        else:
            self.state.update(last_read=signature, fresh_reads=1)
        self.save()
        if self.state["fresh_reads"] < 2:
            note(f"RECONCILE: missing={sorted(missing)}, pending={sorted(snap.pending)}; "
                 "wait for another healthy refresh")
            return False

        if snap.pending:
            # Re-submit ONLY if the verified draft consists exclusively of
            # still-unregistered, previously intended courses. No extras.
            ordered = [c for c in batch if c in snap.pending]
            note(f"RECONCILED verified draft: {ordered}")
            self.submit(page, ordered)
        else:
            note(f"RECONCILED absent after two healthy refreshes: {sorted(missing)}")
            # A new attempt is allowed on a later refresh, subject to limits.
            self.set_idle()
        return False

    def tick(self, page):
        """Called once after the existing reload and healthy-page checks.
        Return True ONLY when the requested registration limit is verified."""
        if not self.codes:
            return False
        try:
            batch = self.state["batch"]
            snap = self.snapshot(page, batch)
            if self.dry:
                if batch or snap.pending_count:
                    note("DRY RUN: unresolved/existing draft; no changes made")
                    return False
                remaining = max(0, self.limit - len(set(self.codes) & snap.registered))
                if not remaining:
                    note("DRY RUN: requested number already registered")
                    return False
                self.select_basket(page)
                candidates = []
                for code in self.codes:
                    if code not in snap.registered and self.eligible_button(page, code):
                        candidates.append(code)
                    if len(candidates) >= remaining:
                        break
                note(f"DRY RUN: would queue {candidates} in {BASKET}; "
                     "no Add, Submit or journal writes")
                return False

            if batch:
                return self.reconcile(page, snap)
            if self.state["hold"]:
                note(f"MANUAL REVIEW: {self.state['hold']}")
                return False
            if self.enough(snap):
                note("Requested number of preferred courses verified; stopping")
                return True

            self.select_basket(page)
            queued = []
            for code in self.codes:
                # Re-read immediately before each mutating click.
                snap = self.snapshot(page, queued)
                if snap.pending != set(queued):
                    raise UnsafeState("Pending draft changed during batch construction")
                if len(set(self.codes) & snap.registered) + len(queued) >= self.limit:
                    break
                if code in snap.registered or code in queued:
                    continue
                if (self.state["add_attempts"].get(code, 0) >= config.MAX_ADD_ATTEMPTS
                        or self.state["submit_attempts"].get(code, 0)
                        >= config.MAX_SUBMIT_ATTEMPTS):
                    note(f"{code}: retry limit reached; manual review required")
                    continue
                add = self.eligible_button(page, code)
                if add is None:
                    continue
                intended = queued + [code]
                self.state.update(phase="adding", batch=intended, fresh_reads=0, last_read=None)
                self.state["add_attempts"][code] = self.state["add_attempts"].get(code, 0) + 1
                self.save()
                note(f"ADD ATTEMPT: {code} → {BASKET}")
                self.safe_click(page, add)
                self.wait_for_draft(page, intended)
                queued = intended
                note(f"VERIFIED PENDING: {code}")
            if queued:
                self.submit(page, queued)
            return False
        except UnexpectedDialog as exc:
            if self.dry:
                note(f"DRY RUN: {exc}")
            else:
                self.hold(str(exc))
            return False
        except Exception as exc:
            # An attempted action is already journaled. Never retry in this
            # catch block or assume a timeout means failure.
            note(f"SAFE STOP FOR THIS CYCLE: {type(exc).__name__}: {exc}")
            return False
