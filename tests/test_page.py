"""Runs the window's page in Edge, without showing it, and looks at what it displays."""

import html
import json
import re
import subprocess
import tempfile
import unittest
from pathlib import Path

from virtual_gear_bridge import window
from virtual_gear_bridge.apps import APPS

RIDING = {
    "name": "KICKR V5 Virtual", "app": "rouvy", "app_connected": True, "kickr": True,
    "error": None, "power": 150, "cadence": 85, "ratio": 2.04, "grade": 1.04,
    "chainring": 39, "cog": 14, "shown": ["rouvy", "zwift"],
}
STATES = {
    "riding": {},
    "no gear yet": {"ratio": None},
    "waiting": {"app_connected": False, "ratio": None},
    "no kickr": {"kickr": False, "power": None, "cadence": None},
    "kickr busy": {"kickr": False, "error": "In use <b>elsewhere</b>."},
    "other gear": {"chainring": 30, "cog": 34},
    "one app": {"shown": ["rouvy"]},
}
# Takes the place of the connection to the app, and of the clock behind the
# animation, so the states can be played one by one.
SCRIPT = """
window.resizeTo = () => {};
let drawFrame;
window.requestAnimationFrame = draw => { drawFrame = draw; };
window.EventSource = class { constructor() { window.updates = this; } close() {} };
addEventListener("load", () => {
  const seen = {}, $ = id => document.getElementById(id);
  const text = id => $(id).textContent, box = id => $(id).getBoundingClientRect();
  const middle = box => (box.left + box.right) / 2;
  const visible = element => element.getClientRects().length > 0;
  try {
    for (const [name, state] of Object.entries(STATES)) {
      updates.onmessage({data: JSON.stringify(state)});
      drawFrame(performance.now());
      const chain = box("chain"), panel = $("ring").ownerSVGElement.getBoundingClientRect();
      seen[name] = {
        title: text("title"), hint: text("hint"), green: $("title").classList.contains("on"),
        highlighted: $("hint").querySelector("b")?.textContent ?? null,
        ratio: text("ratio"), power: text("power"), hill: text("hill"),
        gear: [$("chainring").value, $("cog-teeth").value],
        off_centre: Math.round(middle(chain) - middle(panel)),
        number_off: Math.round(middle(box("chainring")) - middle(box("ring"))),
        app_buttons: [...document.querySelectorAll("[data-app]")].filter(visible).length,
      };
    }
    $("kickr").click(); seen.kickr_question = visible($("open-setup"));
    $("app").click(); seen.app_question = visible($("open-setup"));
    $("open-setup").click(); seen.setup = $("help").open && $("setup-help").open;
  } catch (error) { seen.error = String(error); }
  const result = document.createElement("pre");
  result.id = "result"; result.textContent = JSON.stringify(seen);
  document.body.append(result);
});
"""


@unittest.skipUnless(window._find_edge(), "needs Edge")
class PageInEdgeTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        states = json.dumps({name: RIDING | change for name, change in STATES.items()})
        script = f"<script>const STATES = {states};{SCRIPT}</script>"
        page = window.render_page(APPS["rouvy"], APPS.values()).decode()
        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as folder:
            file = Path(folder, "page.html")
            file.write_text(page.replace("<style>", script + "<style>", 1), "utf-8")
            edge = subprocess.run(
                [
                    window._find_edge(), "--headless=new", "--disable-gpu", "--no-first-run",
                    f"--user-data-dir={Path(folder, 'profile')}", "--window-size=460,900",
                    "--virtual-time-budget=1000", "--dump-dom", file.as_uri(),
                ],
                capture_output=True, encoding="utf-8", timeout=60,
            )
        found = re.search(r'<pre id="result">(.*?)</pre>', edge.stdout, re.S)
        if not found:
            raise AssertionError(f"the page did not run: {edge.stderr[-500:]}")
        cls.seen = json.loads(html.unescape(found[1]))

    def test_the_script_runs(self):
        self.assertNotIn("error", self.seen)

    def test_the_title_is_green_only_when_all_works(self):
        titles = {name: (self.seen[name]["title"], self.seen[name]["green"]) for name in STATES}
        self.assertEqual(titles["riding"], ("Ready to ride", True))
        self.assertEqual(titles["no gear yet"], ("Connected", False))
        self.assertEqual(titles["waiting"], ("Waiting for Rouvy", False))
        self.assertEqual(titles["no kickr"], ("Looking for the KICKR", False))
        self.assertEqual(titles["kickr busy"], ("Can't connect to the KICKR", False))

    def test_the_trainer_to_choose_is_highlighted_only_while_waiting(self):
        for name in STATES:
            expected = RIDING["name"] if name == "waiting" else None
            self.assertEqual(self.seen[name]["highlighted"], expected, name)
        self.assertIn("Start Rouvy and choose KICKR V5 Virtual as", self.seen["waiting"]["hint"])

    def test_text_from_the_app_is_never_read_as_html(self):
        self.assertEqual(self.seen["kickr busy"]["hint"], "In use <b>elsewhere</b>.")

    def test_numbers(self):
        riding, waiting = self.seen["riding"], self.seen["waiting"]
        self.assertEqual((riding["ratio"], riding["power"], riding["hill"]), ("2.04", "150", "1.0"))
        self.assertEqual((waiting["ratio"], waiting["hill"]), ("–", "–"))
        self.assertEqual(self.seen["no kickr"]["power"], "–")
        self.assertEqual(riding["gear"], ["39", "14"])

    def test_the_gear_picture_is_centred(self):
        for name in ("riding", "other gear"):
            with self.subTest(name):
                self.assertAlmostEqual(self.seen[name]["off_centre"], 0, delta=2)
                self.assertAlmostEqual(self.seen[name]["number_off"], 0, delta=2)

    def test_one_app_needs_no_buttons_to_switch(self):
        self.assertEqual(self.seen["riding"]["app_buttons"], 2)
        self.assertEqual(self.seen["one app"]["app_buttons"], 0)

    def test_the_question_mark_opens_how_it_should_look(self):
        self.assertEqual((self.seen["kickr_question"], self.seen["app_question"]), (False, True))
        self.assertTrue(self.seen["setup"])
