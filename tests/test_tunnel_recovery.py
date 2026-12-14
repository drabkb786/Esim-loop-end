import asyncio
import os
import signal
import sys
import unittest

from esim_loop_end import ConfigError, Engine
from esim_loop_end.relay import close

from .recovery_lab import FAST, exchange, managed, until
from .support import Lab, port
from .test_ssh import SSHLab, keypair


class Link:
    def __init__(self, target):
        self.target = target
        self.port = port()
        self.online = True
        self.mute = False
        self.sessions = set()
        self.attempts = 0

    async def start(self):
        self.server = await asyncio.start_server(self.handle, "127.0.0.1", self.port)
        return self

    def cut(self):
        self.online = False
        for writer in self.sessions:
            writer.transport.abort()

    async def stop(self):
        self.server.close()
        self.cut()
        await self.server.wait_closed()

    async def handle(self, r, w):
        self.attempts += 1
        if not self.online:
            w.transport.abort()
            return
        self.sessions.add(w)
        other = None
        tasks = set()

        async def copy(reader, writer, inbound):
            while data := await reader.read(32768):
                if not (self.mute and inbound):
                    writer.write(data)
                    await writer.drain()

        try:
            upstream, other = await asyncio.open_connection("127.0.0.1", self.target)
            tasks = {asyncio.create_task(copy(upstream, w, True)),
                     asyncio.create_task(copy(r, other, False))}
            await asyncio.wait(tasks, return_when=asyncio.FIRST_COMPLETED)
        finally:
            for task in tasks:
                task.cancel()
            await asyncio.gather(*tasks, return_exceptions=True)
            self.sessions.remove(w)
            await asyncio.gather(close(w), close(other))


class Tunnels(SSHLab):
    async def asyncSetUp(self):
        await super().asyncSetUp()
        self.primary = await Link(self.ssh).start()
        self.addAsyncCleanup(self.primary.stop)
        self.backup = await Link(self.ssh).start()
        self.addAsyncCleanup(self.backup.stop)
        self.ssh = self.primary.port

    def standby(self):
        return f"""
backup_routes=["secondary"]
[[routes]]
name="secondary"
mode="ssh"
server="127.0.0.1:{self.backup.port}"
alias="lab"
user="{self.user}"
identity="user"
known_hosts="known_hosts"
"""

    async def recover(self, mode):
        p, engine = await self.setup_route(mode, recovery=FAST)
        group = engine.groups[0]
        await until(lambda: group.ready)
        r, w = await self.connect(p)
        w.write(b"before")
        self.assertEqual(await asyncio.wait_for(r.readexactly(6), 3), b"before")
        self.primary.cut()
        await until(lambda: group.failures > 0)
        self.assertEqual(await asyncio.wait_for(r.read(1), 3), b"")
        await close(w)
        self.primary.online = True
        await until(lambda: group.ready)
        await exchange(p, b"after")
        self.assertGreater(self.primary.attempts, 1)
        self.assertTrue(engine.healthy)

    async def test_native_reconnect(self):
        await self.recover("ssh")

    async def test_wrapped_tls_reconnect(self):
        await self.recover("ssh_tls")

    async def test_wss_reconnect(self):
        await self.recover("ssh_wss")

    async def test_server_switch_and_retained_lease(self):
        self.primary.cut()
        p, engine = await self.setup_route("ssh", recovery=FAST, extra=self.standby())
        group = engine.groups[0]
        await until(lambda: group.ready and group.index == 1)
        reader, writer = await self.connect(p)
        writer.write(b"one")
        self.assertEqual(await asyncio.wait_for(reader.readexactly(3), 2), b"one")
        old = engine.pools["secondary"]
        self.primary.online = True
        await until(lambda: group.ready and group.index == 0)
        await exchange(p)
        self.assertFalse(old.connection.is_closed())
        writer.write(b"two")
        self.assertEqual(await asyncio.wait_for(reader.readexactly(3), 2), b"two")
        await close(writer)
        await until(lambda: old.connection is None)
        self.primary.cut()
        self.backup.cut()
        await until(lambda: group.state == "backoff")
        failed, _ = await self.connect(p)
        self.assertEqual(await asyncio.wait_for(failed.read(), 1), b"")

    async def test_wrong_key_blocks_even_with_backup(self):
        self.trust.write_text("lab " + keypair(self.root / "bad-host"))
        _, engine = await self.setup_route("ssh", recovery=FAST, extra=self.standby())
        group = engine.groups[0]
        await until(lambda: group.state == "blocked")
        self.assertEqual(group.reason, "ssh-trust")
        await asyncio.sleep(0.25)
        self.assertEqual((self.primary.attempts, self.backup.attempts), (1, 0))

    async def test_wrong_user_key_does_not_cycle(self):
        keypair(self.root / "user")
        _, engine = await self.setup_route("ssh", recovery=FAST, extra=self.standby())
        group = engine.groups[0]
        await until(lambda: group.state == "blocked")
        self.assertEqual(group.reason, "ssh-auth")
        self.assertEqual(self.backup.attempts, 0)

    async def test_reject_backup_downgrade(self):
        with self.assertRaises(ConfigError):
            await self.setup_route("ssh_tls", recovery=FAST, extra=self.standby())

    async def test_network_change_during_ssh_stream(self):
        p, engine = await self.setup_route("ssh", recovery=FAST)
        group = engine.groups[0]
        await until(lambda: group.ready)
        engine.network_changed(False)
        await until(lambda: group.state == "waiting")
        before = self.primary.attempts
        engine.network_changed(True)
        await until(lambda: group.ready)
        await exchange(p)
        self.assertEqual(self.primary.attempts, before + 1)


@unittest.skipUnless(os.name == "posix", "POSIX process tests")
class ProcessRecovery(Lab):
    async def test_worker_crash_stall_duplicate_and_stop(self):
        p = port()
        cfg = managed(p, self.target).replace("[recovery]", "[recovery]\nwatchdog_timeout=2")
        self.config(cfg)
        cmd = [sys.executable, "-m", "esim_loop_end", "watch", str(self.path)]
        controller = await asyncio.create_subprocess_exec(
            *cmd, stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.PIPE
        )
        workers = []

        async def ready():
            line = await asyncio.wait_for(controller.stdout.readline(), 12)
            self.assertTrue(line.startswith(b"Ready worker pid="), line)
            pid = int(line.split(b"=")[1])
            workers.append(pid)
            await exchange(p)

        try:
            await ready()
            duplicate = await asyncio.create_subprocess_exec(
                *cmd, stdout=asyncio.subprocess.DEVNULL, stderr=asyncio.subprocess.DEVNULL
            )
            self.assertEqual(await asyncio.wait_for(duplicate.wait(), 4), 3)
            os.kill(workers[-1], signal.SIGKILL)
            await ready()
            os.kill(workers[-1], signal.SIGSTOP)
            await ready()
            self.assertEqual(len(set(workers)), 3)
        finally:
            if controller.returncode is None:
                controller.terminate()
            log = (await asyncio.wait_for(controller.communicate(), 8))[1]
        self.assertEqual(controller.returncode, 0)
        self.assertIn(b"worker stalled", log)
        async with Engine(self.config(cfg)) as local:
            self.assertTrue(local.running)
