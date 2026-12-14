import asyncio
import os
import secrets
import shutil

from aiohttp import web
from playwright.async_api import async_playwright, expect

from esim_loop_end.management import Manager
from esim_loop_end.panel import app_for

from .support import Lab, port
from .test_core import tcp


class Browser(Lab):
    async def test_console(self):
        a, b, admin = port(), port(), port()
        self.config(tcp(a, self.target, name="primary") + tcp(b, self.target, name="secondary"))
        manager = Manager(self.path, admin)
        await manager.start()
        self.addAsyncCleanup(manager.close)
        keys = {role: secrets.token_urlsafe(32) for role in ("operator", "viewer")}
        runner = web.AppRunner(app_for(manager, keys), access_log=None)
        await runner.setup()
        self.addAsyncCleanup(runner.cleanup)
        await web.TCPSite(runner, "127.0.0.1", admin).start()
        async with async_playwright() as pw:
            binary = os.environ.get("BROWSER_BIN") or shutil.which("google-chrome")
            browser = await pw.chromium.launch(executable_path=binary, headless=True)
            page = await browser.new_page(viewport={"width": 1400, "height": 920})
            errors = []
            page.on("pageerror", lambda err: errors.append(str(err)))
            try:
                await page.goto(f"http://127.0.0.1:{admin}/")

                async def click(label):
                    await page.get_by_role("button", name=label, exact=True).first.click()

                async def operate(selector):
                    await page.locator(selector).first.click()
                    await click("Confirm")
                    await expect(page.locator("#app")).to_have_attribute("aria-busy", "false")

                await page.locator("#key").fill(keys["operator"])
                await click("Sign in")
                await expect(page.locator("#summary tbody tr")).to_have_count(2)
                await operate("[data-action=stop]")
                await operate("[data-action=start]")
                await operate("[data-action=restart]")
                reader, writer = await self.connect(a)
                writer.write(b"hello")
                self.assertEqual(await asyncio.wait_for(reader.readexactly(5), 3), b"hello")
                await click("Clients")
                await operate("[data-action=disconnect]")
                self.assertEqual(await asyncio.wait_for(reader.read(), 3), b"")
                await click("Routes")
                await operate("[data-action=disable]")
                await operate("[data-action=enable]")
                await click("Settings")
                await page.locator('[data-option="limits.clients"]').fill("40")
                await operate("[data-action=edit]")
                await expect(page.locator("#detail h2").first).to_contain_text("revision 2")
                await operate("[data-action=restore]")
                await expect(page.locator('[data-option="limits.clients"]')).to_have_value("128")
                for width in (1400, 390):
                    await page.set_viewport_size({"width": width, "height": 844})
                    for label in ("Overview", "Routes", "Events", "Clients", "Cellular", "Settings"):
                        await click(label)
                        await expect(page.locator("#title")).to_have_text(label)
                        await expect(page.locator("main article:visible").first).to_be_visible()
                        self.assertTrue(await page.evaluate("document.documentElement.scrollWidth <= innerWidth"))
                await click("Sign out")
                await page.locator("#key").fill(keys["viewer"])
                await click("Sign in")
                await expect(page.locator("#summary tbody tr")).to_have_count(2)
                await expect(page.locator("[data-action]")).to_have_count(0)
                await expect(page.locator("[data-page=Settings]")).to_have_count(0)
                self.assertEqual(errors, [])
            finally:
                await browser.close()
