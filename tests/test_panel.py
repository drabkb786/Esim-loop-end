import asyncio
import json
import os
import secrets
import socket
from unittest.mock import patch

import aiohttp
from aiohttp import web

from esim_loop_end import ConfigError, Engine, load
from esim_loop_end.management import Manager
from esim_loop_end.panel import app_for, credentials
from esim_loop_end.revisions import Revisions

from .support import Lab, port
from .test_core import tcp
from .recovery_lab import exchange, managed, until
from .test_ssh import SSHLab


class Console(Lab):
    async def asyncSetUp(self):
        await super().asyncSetUp()
        self.a, self.b, self.admin = port(), port(), port()
        self.config(tcp(self.a, self.target, name="first") + tcp(self.b, self.target, name="second"))
        self.manager = Manager(self.path, self.admin)
        await self.manager.start()
        self.addAsyncCleanup(self.manager.close)
        self.url = f"http://127.0.0.1:{self.admin}"
        self.keys = {role: secrets.token_urlsafe(32) for role in ("operator", "viewer")}
        runner = web.AppRunner(app_for(self.manager, self.keys), access_log=None)
        await runner.setup()
        self.addAsyncCleanup(runner.cleanup)
        await web.TCPSite(runner, "127.0.0.1", self.admin).start()
        self.session = aiohttp.ClientSession()
        self.addAsyncCleanup(self.session.close)
        self.headers = {"Origin": self.url}

    async def call(self, name, code=200, **data):
        async with self.session.post(self.url + "/api/" + name, headers=self.headers, json=data) as r:
            self.assertEqual(r.status, code, name)
            return await r.json()

    async def login(self, role="operator"):
        result = await self.call("login", key=self.keys[role])
        self.headers.update(Authorization="Bearer " + result["token"])
        self.headers["X-CSRF"] = result["csrf"]

    async def act(self, action, code=200, **data):
        return await self.call("action", code, generation=self.manager.generation,
                               action=action, confirm=action, **data)

    async def test_auth_host_csrf_expiry(self):
        await self.call("status", 401)
        with patch.dict(self.headers, Origin="http://localhost"):
            await self.call("login", 403, key=self.keys["operator"])
        with patch.dict(self.headers, Host="other.invalid"):
            await self.call("login", 403, key=self.keys["operator"])
        await self.login("viewer")
        await self.act("stop", 403)
        await self.call("config", 403)
        with patch.dict(self.headers, {"X-CSRF": ""}):
            await self.call("status", 403)
        self.assertTrue((await self.call("status"))["live"])
        await self.call("logout")
        await self.call("status", 401)
        await self.login()
        with patch("esim_loop_end.panel.time") as clock:
            clock.monotonic.return_value = 10**12
            await self.call("status", 401)

    async def test_limits_and_static_content(self):
        for name in ("/", "/panel.css", "/panel.js"):
            async with self.session.get(self.url + name) as r:
                self.assertEqual(r.status, 200)
                self.assertIn("frame-ancestors 'none'", r.headers["Content-Security-Policy"])
                self.assertNotIn(self.keys["operator"], await r.text())
        await self.call("login", 400, key="x" * 17000)
        for _ in range(8):
            await self.call("login", 401, key="invalid")
        await self.call("login", 429, key=self.keys["operator"])
        with patch.dict(os.environ, {"ESIM_OPERATOR_KEY": self.keys["viewer"],
                                     "ESIM_VIEWER_KEY": self.keys["viewer"]}):
            with self.assertRaises(ConfigError):
                credentials()

    async def test_isolated_disconnection_and_listener_control(self):
        await self.login()
        r1, w1 = await self.connect(self.a)
        r2, w2 = await self.connect(self.b)
        for r, w in ((r1, w1), (r2, w2)):
            w.write(b"packet")
            self.assertEqual(await asyncio.wait_for(r.readexactly(6), 2), b"packet")
        state = await self.call("status")
        self.assertEqual((state["uploaded"], state["downloaded"]), (12, 12))
        client = next(c for c in state["clients"] if c["listener"] == "first")
        await self.act("disconnect", id=client["id"])
        self.assertEqual(await asyncio.wait_for(r1.read(), 2), b"")
        await self.act("disable", id="first")
        with self.assertRaises(OSError):
            await asyncio.open_connection("127.0.0.1", self.a)
        await self.act("enable", id="first")
        await self.act("rebind", id="first")
        await exchange(self.a)
        w2.write(b"more")
        self.assertEqual(await asyncio.wait_for(r2.readexactly(4), 2), b"more")
        await until(lambda: len(self.manager.engine.clients) == 1)
        self.assertEqual(len((await self.call("status"))["clients"]), 1)

    async def test_engine_lifecycle_and_race(self):
        await self.login()
        await self.call("action", 409, action="stop", generation=0)
        await self.act("stop")
        with self.assertRaises(OSError):
            await Engine(load(self.path)).start()
        self.assertFalse((await self.call("status"))["running"])
        await self.call("action", 409, action="start", generation=0, confirm="start")
        await self.act("start")
        await self.act("restart")
        await exchange(self.b)
        for _ in range(500):
            self.manager.record("test", "heartbeat")
        self.assertEqual(len((await self.call("status"))["events"]), 128)

    async def test_preview_apply_restore_no_disruption(self):
        await self.login()
        r, w = await self.connect(self.a)
        original = self.path.read_bytes()
        await self.act("preview", 409, changes={"limits": {"clients": 0}})
        await self.act("preview", 409, changes={"routes": []})
        edits = {"limits": {"clients": 20}, "recovery": {"interval": 10}}
        preview = await self.act("preview", changes=edits)
        await self.act("apply", 409, changes=edits, digest="expired")
        self.assertEqual(self.path.read_bytes(), original)
        await self.act("apply", changes=edits, digest=preview["digest"])
        self.assertEqual(self.manager.engine.settings.limits.clients, 20)
        self.assertEqual(load(self.path).recovery.interval, 10)
        cfg = await self.call("config")
        key = cfg["backups"][0]
        self.assertNotIn("listeners", json.dumps(cfg))
        self.assertNotIn(self.keys["operator"], self.path.read_text())
        if os.name == "posix":
            self.assertEqual(self.path.stat().st_mode & 0o777, 0o600)
        await self.act("preview", 409, restore="../config")
        restore = await self.act("preview", restore=key)
        await self.act("apply", restore=key, digest=restore["digest"])
        self.assertEqual(load(self.path).revision, 3)
        self.assertEqual(load(self.path).limits.clients, 128)
        w.write(b"ok")
        self.assertEqual(await asyncio.wait_for(r.readexactly(2), 2), b"ok")

    async def test_atomic_failure_and_external_edit(self):
        store = self.manager.storage
        old = self.path.read_bytes()
        candidate = store.candidate({"limits": {"clients": 1}})
        replace = os.replace

        def failure(src, dst):
            if dst == self.path:
                raise PermissionError
            return replace(src, dst)

        with patch("esim_loop_end.revisions.os.replace", failure), self.assertRaises(PermissionError):
            store.apply(candidate, candidate[2])
        self.assertEqual(self.path.read_bytes(), old)
        self.assertEqual(store.settings.revision, 1)
        self.path.write_bytes(old + b"\n")
        with self.assertRaises(ConfigError):
            store.apply(candidate, candidate[2])
        await exchange(self.b)


class Controls(Lab):
    async def test_self_access_and_rollback(self):
        admin = port()
        self.config(tcp(port(), admin))
        with self.assertRaises(ConfigError):
            Manager(self.path, admin)
        self.config(tcp(port(), self.target))
        store = Revisions(self.path)
        key = store.save()
        self.config(tcp(port(), self.target))
        changed = Revisions(self.path)
        with self.assertRaises(ConfigError):
            changed.candidate({}, key)
        candidate = changed.candidate({}, key, offline=True)
        changed.apply(candidate, candidate[2])
        self.assertEqual(load(self.path).listeners[0].bind, store.settings.listeners[0].bind)

    async def test_udp_and_supervisor_toggle(self):
        p, udp = port(), port(udp=True)
        self.config(managed(p, self.target) + f'''
[[listeners]]
name="udp"
mode="udp"
bind="127.0.0.1:{udp}"
target="127.0.0.1:{port(udp=True)}"
''')
        manager = Manager(self.path, port())
        await manager.start()
        self.addAsyncCleanup(manager.close)
        engine = manager.engine
        await until(lambda: engine.groups[0].ready)
        for listener in engine.settings.listeners:
            await engine.set_listener(listener, False)
            await engine.set_listener(listener, True)
        await until(lambda: engine.groups[0].ready)
        await exchange(p)
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as sock:
            sock.sendto(b"ok", ("127.0.0.1", udp))
            await until(lambda: engine.stats["udp"].uploaded == 2)


class ManagedSSH(SSHLab):
    async def test_route_reset(self):
        p, unmanaged = await self.setup_route("ssh")
        await unmanaged.stop()
        manager = Manager(self.path, port())
        await manager.start()
        self.addAsyncCleanup(manager.close)
        await exchange(p)
        self.assertTrue(manager.status()["routes"][0]["connected"])
        await manager.engine.restart_route("test")
        self.assertFalse(manager.status()["routes"][0]["connected"])
        await exchange(p)

class Sampling(Lab):
    async def test_console_reuses_supervised_network_observation(self):
        from esim_loop_end.network import NetworkState

        self.config(managed(port(), self.target).replace("[recovery]", "[recovery]\npoll_interval=0.05"))
        manager = Manager(self.path, port())
        with patch("esim_loop_end.network.snapshot", return_value=NetworkState(True, b"test")), patch(
            "esim_loop_end.management.snapshot"
        ) as duplicate:
            await manager.start()
            try:
                await until(lambda: manager.system["network"] is True and manager.rates, 5)
                duplicate.assert_not_called()
                self.assertIsNotNone(manager.system["rss"])
                self.assertTrue(manager.rates)
            finally:
                await manager.close()
