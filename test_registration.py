"""Offline Playwright tests. All navigation is intercepted; no Pulse calls."""
import contextlib
import io
import os
from pathlib import Path
import tempfile
import unittest

from playwright.sync_api import sync_playwright
import registration as reg
import registration_config as cfg

# Known selectors from initial HTML and pending labels from the screenshot.
# Synthetic state transitions; this is NOT a live service or credential file.
FIXTURE = r"""
<div data-testid="academics-basket-registration">
 <div data-testid="registration-period">JAN-JUN 2027</div>
 <section>
  <header><h3>My registrations</h3><p id="summary">0 registered · 0 credits</p></header>
  <div id="draft"></div><ul id="registered"></ul>
 </section>
 <div data-testid="mandatory-submit-banner">
  <h2>Submit registration</h2><p id="banner">Adds and drops stay pending until you submit. This step is mandatory.</p>
  <button data-testid="submit-registration-draft" disabled>Submit</button>
 </div>
 <section>
  <h3>Registration baskets</h3>
  <button role="combobox" aria-label="Regular or Backlog">Regular</button>
  <button role="tab" id="ca-tab" aria-selected="true">Creative Arts</button>
  <button role="tab" id="la-tab" aria-selected="false">Liberal Arts Elective</button>
  <div role="tabpanel" aria-labelledby="ca-tab">
   <input data-testid="basket-offering-search">
   <div id="offerings"></div>
  </div>
 </section>
</div>
<script>
let pending = [], registered = [], clicks = [], offerings = [
 ["CA1000","Course is full"],["LA1001",""],["CA1002",""],
 ["LA1003",""],["LA1004","You already have a course in this timetable slot"]
], mode = "success", basket = "Creative Arts", external = false;
function render() {
 const draft = document.querySelector('#draft');
 draft.innerHTML = pending.map(c => '<div><div><span>'+c+'</span><span>Sample</span><span>Pending add</span><span>Liberal Arts Elective</span></div><div>1 credits · Elective · Regular</div><button>Remove</button></div>').join("");
 document.querySelector('#registered').innerHTML = registered.map(c =>
 '<li><span>'+c+'</span><span>Regular</span><span>JAN-JUN 2027</span><button title="Queue drop for '+c+'">DROP</button></li>').join("");
 document.querySelector('#summary').textContent = registered.length+" registered · 0 credits";
 let count=pending.length+(external?1:0);
 const b = document.querySelector('[data-testid="submit-registration-draft"]');
 b.disabled = count===0; b.textContent=count?'Submit ('+count+')':'Submit';
 document.querySelector('#banner').textContent=count?count+" pending change"+(count===1?'':'s')+" will not count until you submit.":"Adds and drops stay pending until you submit. This step is mandatory.";
 document.querySelector('#offerings').innerHTML=offerings.filter(x=>!registered.includes(x[0])&&!pending.includes(x[0])).map(x => '<article data-testid="offering-'+x[0]+'"><button>'+x[0]+'</button><h4>Sample</h4>'+(x[1]?'<p class="text-[11px] text-amber-700">'+x[1]+'</p>':'')+'<button aria-label="Queue '+x[0]+' under the selected basket tab, then Submit" onclick="addCourse(\''+x[0]+'\')">Add</button></article>').join("");
}
function addCourse(c){
 clicks.push("add:"+c+":"+basket);
 if (mode==="addfail") return;
 pending.push(c); render();
}
document.querySelector('#la-tab').onclick=()=>{
 basket="Liberal Arts Elective";
 document.querySelector('#la-tab').setAttribute('aria-selected','true');
 document.querySelector('#ca-tab').setAttribute('aria-selected','false');
 document.querySelector('[role="tabpanel"]').setAttribute('aria-labelledby','la-tab');
};
document.querySelector('[data-testid="submit-registration-draft"]').onclick=()=>{
 clicks.push("submit:"+pending.join(","));
 if(mode==="unexpectedNative"){if(!confirm("Unexpected confirmation")) return;}
 if(mode==="unexpectedModal"){
  let d=document.createElement("div");d.setAttribute("role","dialog");
  d.textContent="Unknown confirmation";document.body.append(d);return;
 }
 if(mode==="uncertain")return;
 if(mode==="partial"){registered.push(pending[0]);pending=[];render();return;}
 registered.push(...pending);pending=[];render();
};
render();
</script>
"""


class RegistrationTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.play = sync_playwright().start()
        executable = os.environ.get("CHROMIUM_EXECUTABLE")
        args = {"headless": True}
        if executable:
            args["executable_path"] = executable
        cls.browser = cls.play.chromium.launch(**args)

    @classmethod
    def tearDownClass(cls):
        cls.browser.close()
        cls.play.stop()

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.old_cwd = os.getcwd()
        os.chdir(self.tmp.name)
        self.ctx = self.browser.new_context()
        self.ctx.route("**/*", lambda route: route.fulfill(
            status=200, content_type="text/html", body=FIXTURE)
            if route.request.url == reg.PORTAL_URL else route.abort())
        self.page = self.ctx.new_page()
        self.page.goto(reg.PORTAL_URL)
        cfg.PREFERRED_COURSES = ["CA1000", "LA1001", "CA1002", "LA1003", "LA1004"]
        cfg.MAX_COURSES = 2
        cfg.DRY_RUN = False
        cfg.MAX_ADD_ATTEMPTS = 3
        cfg.MAX_SUBMIT_ATTEMPTS = 2
        cfg.NATIVE_CONFIRM_MESSAGE = None
        cfg.MODAL_CONFIRM_TEXT = None
        cfg.MODAL_CONFIRM_BUTTON = None
        self.notices = []
        self.stdout = contextlib.redirect_stdout(io.StringIO())
        self.stdout.__enter__()

    def tearDown(self):
        self.stdout.__exit__(None, None, None)
        self.ctx.close()
        os.chdir(self.old_cwd)
        self.tmp.cleanup()

    def manager(self):
        return reg.RegistrationManager(self.notices.append)

    def clicks(self):
        return self.page.evaluate("clicks")

    def test_dry_run_never_mutates_registration(self):
        cfg.DRY_RUN = True
        mgr = self.manager()
        self.assertFalse(mgr.tick(self.page))
        self.assertEqual(self.clicks(), [])
        self.assertFalse(reg.STATE.exists())
        self.assertIn("would queue ['LA1001', 'CA1002']", reg.LOG.read_text())

    def test_batch_priority_and_fresh_verification(self):
        mgr = self.manager()
        self.assertFalse(mgr.tick(self.page))
        self.assertEqual(self.clicks(), [
            "add:LA1001:Liberal Arts Elective", "add:CA1002:Liberal Arts Elective",
            "submit:LA1001,CA1002"])
        self.assertEqual(self.notices, [])
        # Model next healthy read, preserving server-side mock state.
        self.assertTrue(mgr.tick(self.page))
        self.assertEqual(self.notices, ["LA1001", "CA1002"])
        self.assertEqual(len(self.clicks()), 3)
        self.assertTrue(mgr.tick(self.page))
        self.assertEqual(len(self.clicks()), 3)

    def test_preexisting_registration_counts_and_never_duplicates(self):
        self.page.evaluate("registered=['LA1001'];render()")
        mgr = self.manager()
        mgr.tick(self.page)
        self.assertEqual(self.clicks(), ["add:CA1002:Liberal Arts Elective", "submit:CA1002"])
        self.assertTrue(mgr.tick(self.page))
        self.assertEqual(self.notices, ["CA1002"])

    def test_existing_unrelated_pending_never_submitted(self):
        self.page.evaluate("pending=['LA9999'];render()")
        mgr = self.manager()
        mgr.tick(self.page)
        self.assertEqual(self.clicks(), [])

    def test_pending_drop_never_submitted(self):
        self.page.evaluate("external=true;render()")
        mgr = self.manager()
        mgr.tick(self.page)
        self.assertEqual(self.clicks(), [])

    def test_partial_success_rechecks_before_retrying(self):
        self.page.evaluate("mode='partial'")
        mgr = self.manager()
        mgr.tick(self.page)
        initial = self.clicks()
        self.assertEqual(len(initial), 3)
        # First fresh snapshot: notify one verified success; no retry.
        mgr = self.manager()  # simulate process restart with persistent journal
        mgr.tick(self.page)
        self.assertEqual(self.notices, ["LA1001"])
        self.assertEqual(self.clicks(), initial)
        # Second matching snapshot allows a new attempt on a later refresh.
        mgr.tick(self.page)
        self.assertEqual(self.clicks(), initial)
        self.page.evaluate("mode='success'")
        mgr.tick(self.page)
        self.assertEqual(self.clicks()[-2:], [
            "add:CA1002:Liberal Arts Elective", "submit:CA1002"])
        self.assertTrue(mgr.tick(self.page))
        self.assertEqual(self.notices, ["LA1001", "CA1002"])

    def test_uncertain_submit_checks_draft_twice_and_is_bounded(self):
        self.page.evaluate("mode='uncertain'")
        mgr = self.manager()
        mgr.tick(self.page)
        self.assertEqual(len(self.clicks()), 3)
        mgr.tick(self.page)
        self.assertEqual(len(self.clicks()), 3)
        mgr.tick(self.page)
        self.assertEqual(self.clicks()[-1], "submit:LA1001,CA1002")
        self.assertEqual(len(self.clicks()), 4)
        mgr.tick(self.page)
        mgr.tick(self.page)
        self.assertEqual(len(self.clicks()), 4)
        self.assertTrue(mgr.state["hold"])

    def test_unexpected_modal_never_confirmed_or_retried(self):
        self.page.evaluate("mode='unexpectedModal'")
        mgr = self.manager()
        mgr.tick(self.page)
        self.assertTrue(mgr.state["hold"])
        self.assertEqual(len(self.clicks()), 3)
        self.page.evaluate("document.querySelector('[role=dialog]').remove()")
        mgr.tick(self.page)
        mgr.tick(self.page)
        self.assertEqual(len(self.clicks()), 3)

    def test_unexpected_native_dialog_is_dismissed_and_held(self):
        self.page.evaluate("mode='unexpectedNative'")
        mgr = self.manager()
        mgr.tick(self.page)
        self.assertTrue(mgr.state["hold"])
        self.assertEqual(self.page.evaluate("registered"), [])
        mgr.tick(self.page)
        self.assertEqual(len(self.clicks()), 3)

    def test_wrong_basket_mode_fails_closed(self):
        self.page.evaluate("document.querySelector('[role=combobox]').textContent='Backlog'")
        mgr = self.manager()
        mgr.tick(self.page)
        self.assertEqual(self.clicks(), [])

    def test_incomplete_registration_list_is_not_absence(self):
        self.page.evaluate("document.querySelector('#summary').textContent='3 registered · 0 credits'")
        mgr = self.manager()
        mgr.tick(self.page)
        self.assertEqual(self.clicks(), [])


if __name__ == "__main__":
    unittest.main(verbosity=2)
