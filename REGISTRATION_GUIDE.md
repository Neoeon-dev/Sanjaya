# Sanjaya — LA/CA automatic registration extension

Based on `Neoeon-dev/Sanjaya` main, commit `e147367` (the source inspected on GitHub), your supplied registration page HTML, and your screenshots of the pending draft.

## Install

This standalone repository includes the updated monitor, registration helper,
local configuration, test files, and requirements. Follow the installation
instructions in README.md. The real config, browser profile, logs, and recovery
journal are deliberately ignored by Git.

## Configuration and testing

Edit `registration_config.py`:

```python
PREFERRED_COURSES = [
    # Enter YOUR exact course codes here, highest priority first.
]
MAX_COURSES = 0  # Replace with desired number, at most list length.
DRY_RUN = True
REGISTRATION_PERIOD = "JAN-JUN 2027"
```

The empty list means notification-only mode. With a populated list, the limit must be a positive integer at most the list length. Already-registered preferred courses count towards the limit regardless of their existing basket; the script never drops or moves them. It never substitutes codes not explicitly listed.

Run from the project folder with your existing Python environment:

```bash
python3 main.py
```

Log in and press Enter as before. Dry-run selects the **Liberal Arts Elective** tab in **Regular** mode and clears the offering search filter if needed, but does not click Add or Submit, or write a registration journal. Inspect the console and `registration_attempts.log`. It should report the actual intended batch (including skipped unavailable, duplicate, full, or conflicting courses). Dry-run keeps monitoring rather than stopping as though registration occurred.

Once the dry-run behavior matches your intended course list, change `DRY_RUN = False` **only when you are ready for actual registration and permitted to use the automation**. Use one instance of the script and do not edit the portal from another session while it runs.

## How actual registration works

1. The existing healthy refresh loop calls the registration helper, even if no newly detected code exists.
2. The helper confirms the period, complete My registrations list, draft count, and selected Regular Liberal Arts Elective basket. It refuses pre-existing/unrecognized pending drafts (including pending drops).
3. It selects exact course containers using `article[data-testid="offering-<CODE>"]` and the exact Queue accessible button name. It skips ambiguous duplicates, disabled controls, full courses, timetable clashes and observed prerequisite warnings.
4. It records intent to the local journal before every Add. It waits for the matching Pending add badge, exact code, Liberal Arts Elective basket, Regular mode, Remove button, and global draft count.
5. It adds eligible courses in priority order up to the limit, then presses the exact Submit button ONLY when the complete draft matches this batch. It will never click DROP or Remove.
6. Per your description, Submit normally registers directly. The script waits for the normal next healthy refresh and checks the exact registered rows and count. It sends the existing style of desktop notification for each newly confirmed course, and stops only once the configured number is verified.
7. A failed or uncertain click remains recorded. Before retry, two independent, matching healthy refreshes must confirm which courses are actually registered and which are still pending. An exact known draft can be submitted again, subject to per-course retry limits. A missing course with no draft may be re-added on a later healthy refresh. Unknown states are blocked.

Requested count is a cap on the number of preferred courses registered, not permission to exceed credit, prerequisite, timetable, or seat rules. It does not bypass any server validation. If fewer eligible courses exist than requested, monitoring continues.

## Unexpected confirmations, failures, and restart safety

No blanket dialog acceptance is permitted. If the portal changes and shows a new confirmation, it is not accepted; a native confirm is dismissed, and an unexpected web modal is left alone until refresh. A manual-review hold is recorded. Optional exact native confirmation text or exact web-modal text and button name can be configured only after inspecting that actual dialog.

The journal persists across process restarts and contains no password or cookie. Keep it after a failure so the script can reconcile with the portal. If it records a manual-review hold, **do not delete it to force a retry**. Stop the script, check My registrations and every pending add/drop on Pulse manually, resolve any draft yourself, and only then archive the journal deliberately if a new run is appropriate. A changed academic period or incompatible preference list with unresolved state also requires review.

## Tests

These state-machine tests run without a browser:
```bash
python3 -m unittest -v test_state_machine
```

The separate Playwright DOM integration tests use a synthetic mock page, intercepted locally; they do not navigate to the real portal:
```bash
playwright install chromium
python3 -m unittest -v test_registration
```

All ten state-machine tests passed while preparing this package. The initial saved HTML's registered-list count, period, basket and Regular controls, Add accessible labels, and Submit selector were independently checked. The browser integration tests are supplied but could not be run here because the workspace has Playwright but no usable Chromium binary. No live Add/Submit was executed.

The pending-add wrapper markup is inferred only from the visible screenshot: the code deliberately locates the pending badge and verified neighboring exact labels without assuming a wrapper class, and refuses submission if that visible structure cannot be matched. A dry-run cannot prove live pending/submission behavior. The first live batch must be treated as an initial integration test under your control.

## Existing behavior retained

Manual login and persistent Chromium context, the refresh cadence, page loading delay, academic-service-unreachable branch, error/backoff behavior, and original notification/beep functions remain unchanged. The only small detection adjustment is to take matches from actual offering cards rather than all text in the registration section, since your screenshots show that pending and registered codes disappear from the offering list but remain elsewhere on the page.
