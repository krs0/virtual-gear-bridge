import asyncio
import dataclasses
import os
import re
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from virtual_gear_bridge import settings
from virtual_gear_bridge.apps import APPS, DEFAULT_APP
from virtual_gear_bridge.bridge import CONNECT_PROBLEM
from virtual_gear_bridge.gears import PhysicalGear
from virtual_gear_bridge.window import Window, render_page


class WindowTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.changes = []

        async def change(values):
            if "gear" not in values:
                raise ValueError("no gear")
            self.changes.append(values)

        self.window = Window(lambda: b"<html></html>", lambda: {"power": 150}, change)
        await self.window.__aenter__()
        self.addAsyncCleanup(self.window.__aexit__)
        self.host = self.window.url.removeprefix("http://")

    async def request(self, line, body="", **headers):
        headers = {"Host": self.host, "Content-Length": len(body), **headers}
        reader, writer = await asyncio.open_connection(*self.host.split(":"))
        head = "".join(f"{name}: {value}\r\n" for name, value in headers.items())
        writer.write(f"{line} HTTP/1.1\r\n{head}\r\n{body}".encode())
        self.addCleanup(writer.close)
        return reader

    async def status(self, *args, **headers):
        reader = await self.request(*args, **headers)
        return int((await reader.readline()).split()[1])

    async def test_serves_the_page_and_live_state(self):
        page = await (await self.request("GET /")).read()
        self.assertIn(b"200 OK", page)
        self.assertTrue(page.rstrip().endswith(b"</html>"))
        stream = await self.request("GET /state")
        await stream.readuntil(b"\r\n\r\n")
        self.assertEqual(await stream.readline(), b'data: {"power": 150}\n')

    async def test_accepts_changes_from_its_own_page(self):
        body = '{"gear": "39x14"}'
        self.assertEqual(await self.status("POST /change", body, Origin=self.window.url), 204)
        self.assertEqual(self.changes, [{"gear": "39x14"}])
        for bad in ("{}", "[]", "nonsense"):
            self.assertEqual(await self.status("POST /change", bad, Origin=self.window.url), 400)

    async def test_refuses_other_websites(self):
        body = '{"gear": "39x14"}'
        self.assertEqual(await self.status("POST /change", body, Origin="https://evil.test"), 403)
        self.assertEqual(await self.status("POST /change", body), 403)
        self.assertEqual(await self.status("GET /state", Host="evil.test"), 403)
        self.assertEqual(self.changes, [])

    async def test_unknown_pages_and_too_large_requests(self):
        self.assertEqual(await self.status("GET /other"), 404)
        reader = await self.request("POST /change", "", **{"Content-Length": 5000})
        self.assertEqual(await reader.read(), b"")

    async def test_without_edge_the_page_opens_in_the_browser(self):
        with (
            mock.patch("virtual_gear_bridge.window._find_edge", return_value=None),
            mock.patch("webbrowser.open") as browser,
            self.assertRaises(TimeoutError),  # there it cannot tell when the page is closed
        ):
            await asyncio.wait_for(self.window.show(), 0.05)
        browser.assert_called_once_with(self.window.url)

    async def test_edge_does_not_get_the_installers_compatibility_setting(self):
        process = mock.Mock(wait=mock.AsyncMock(), returncode=0)
        with (
            mock.patch.dict(os.environ, {"__COMPAT_LAYER": "Installer", "KEPT": "1"}),
            mock.patch("virtual_gear_bridge.window._find_edge", return_value="msedge.exe"),
            mock.patch("asyncio.create_subprocess_exec", return_value=process) as start,
        ):
            await self.window.show()
        environment = start.call_args.kwargs["env"]
        self.assertNotIn("__COMPAT_LAYER", environment)
        self.assertEqual(environment["KEPT"], "1")


class PageTests(unittest.TestCase):
    def test_every_app_fills_in_the_whole_page(self):
        for app in APPS.values():
            with self.subTest(app=app.key):
                page = render_page(app, APPS.values()).decode()
                self.assertNotIn("{{", page)
                for part in (app.setup_help, app.clicks_help, app.version_help):
                    self.assertIn(part, page)

    def test_an_app_that_is_turned_off_has_no_button(self):
        page = render_page(APPS["rouvy"], APPS.values(), ["rouvy"]).decode()
        self.assertRegex(page, 'data-app="zwift"[^>]* hidden>')
        self.assertNotRegex(page, 'data-app="rouvy"[^>]* hidden>')
        self.assertRegex(page, 'data-show="rouvy" checked>')
        self.assertRegex(page, 'data-show="zwift">')

    def test_no_mention_of_an_app_that_is_turned_off(self):
        for app in APPS.values():
            page = render_page(app, APPS.values(), [app.key]).decode()
            page = re.sub(r'(?s)<style>.*?</style>|<script>.*?</script>|<dialog id="settings".*?</dialog>', "", page)
            page = re.sub(r"<button data-app=[^>]* hidden>.*?</button>", "", page)
            page = re.sub(r"Zwift (Click V2|Cog)", "", page)  # what the hardware is called
            for other in APPS.values():
                if other is not app:
                    with self.subTest(app=app.key, other=other.key):
                        self.assertNotIn(other.name.lower(), (page + CONNECT_PROBLEM).lower())

    def test_another_app_leaves_no_trace_of_the_default_one(self):
        other = dataclasses.replace(
            DEFAULT_APP, key="other", name="Other", setup_help="", clicks_help="", version_help="",
            role="", role_hint="",
        )
        page = render_page(other, [other]).decode()
        self.assertIn("Waiting for Other", page)
        self.assertNotIn(DEFAULT_APP.name.lower(), page.lower())


class SettingsTests(unittest.TestCase):
    def test_remembers_which_apps_are_turned_off(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder, "settings.json")
            self.assertEqual(settings.load_hidden_apps(path), [])
            settings.save_hidden_apps(["zwift"], path)
            self.assertEqual(settings.load_hidden_apps(path), ["zwift"])
            path.write_text('{"hidden_apps": "zwift"}')
            self.assertEqual(settings.load_hidden_apps(path), [])

    def test_remembers_the_gear_and_the_app(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder, "settings.json")
            self.assertEqual(settings.load_gear(path), settings.DEFAULT_GEAR)
            settings.save_gear(PhysicalGear(39, 14), path)
            self.assertEqual(settings.load_gear(path), PhysicalGear(39, 14))
            self.assertIsNone(settings.load_app(path))
            settings.save_app("zwift", path)
            self.assertEqual(settings.load_app(path), "zwift")
            self.assertEqual(settings.load_gear(path), PhysicalGear(39, 14))  # still there
            path.write_text("[]")
            with self.assertLogs(settings.LOG, "WARNING"):
                self.assertEqual(settings.load_gear(path), settings.DEFAULT_GEAR)
