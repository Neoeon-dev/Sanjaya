"""Edit this file before running main.py. Dry-run is the default."""

# Exact codes, in descending priority. Only these codes can be queued.
PREFERRED_COURSES = [
    # "LA1234",
    # "CA1234",
]

# Number of preferred courses to end up registered for (including already
# registered preferred courses). Set this explicitly before enabling automation.
MAX_COURSES = 0

DRY_RUN = True

# Verified in the supplied Pulse page. Update deliberately for a new term.
REGISTRATION_PERIOD = "JAN-JUN 2027"

# After an uncertain submit, require two matching, fresh, authoritative page
# reads before another attempt. At most this many submissions per course.
MAX_SUBMIT_ATTEMPTS = 2
MAX_ADD_ATTEMPTS = 3

# Pulse currently submits directly. Leave these unset unless a future dialog
# is inspected and its exact wording/button are confirmed. The text may use
# {count} for the batch size, if and only if the wording really includes it.
NATIVE_CONFIRM_MESSAGE = None
MODAL_CONFIRM_TEXT = None
MODAL_CONFIRM_BUTTON = None
