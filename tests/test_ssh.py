import asyncio
import getpass
import os
import shutil
import unittest

import asyncssh

from esim_loop_end import ConfigError, Engine, load
from esim_loop_end.policy import Endpoint
from esim_loop_end.relay import close

from .support import Lab, port
from .test_core import tcp
from .tls_lab import certificates


def keypair(path):
    key = asyncssh.generate_private_key("ssh-ed25519")
    path.touch(mode=0o600)
    key.write_private_key(path)
    return key.export_public_key().decode()


@unittest.skipUnless(os.name == "posix" and shutil.which("sshd"), "OpenSSH server required")
class SSHLab(Lab):
    async def asyncSetUp(self):
        await super().asyncSetUp()
        certificates(self.root)
        self.ssh = port()
        self.user = getpass.getuser()
        host = keypair(self.root / "host")
        user = keypair(self.root / "user")
        (self.root / "authorized_keys").write_text(user)
        self.trust = self.root / "known_hosts"
        self.trust.write_text("lab " + host)
        conf = self.root / "sshd_config"
        conf.write_text(f"""
Port {self.ssh}
ListenAddress 127.0.0.1
LogLevel ERROR
HostKey {self.root}/host
AuthorizedKeysFile {self.root}/authorized_keys
PidFile {self.root}/test.pid
PasswordAuthentication no
KbdInteractiveAuthentication no
UsePAM no
PermitRootLogin prohibit-password
AllowUsers {self.user}
AllowTcpForwarding local
PermitOpen 127.0.0.1:{self.target}
StrictModes no
MaxSessions 0
""")
        server = await asyncio.create_subprocess_exec(
            shutil.which("sshd"), "-D", "-e", "-f", str(conf), stderr=asyncio.subprocess.PIPE
        )
        self.addAsyncCleanup(self.shutdown, server)
        for _ in range(40):
            if server.returncode is not None:
                self.fail((await server.stderr.read()).decode())
            try:
                _, writer = await asyncio.open_connection("127.0.0.1", self.ssh)
            except OSError:
                await asyncio.sleep(0.05)
            else:
                await close(writer)
                break
        else:
            self.fail("OpenSSH did not start")

    async def shutdown(self, server):
        if server.returncode is None:
            server.terminate()
        await asyncio.wait_for(server.wait(), 3)

    async def setup_route(self, mode, channels=3, server_label="server", recovery="", extra="",
                          wrap=None, gateway_attempts=120, limits=None):
        gateway_port = self.ssh
        mutual = mode in ("ssh_tls", "ssh_wss")
        if mode != "ssh":
            gateway_port = port()
            gateway_mode = mode[4:] + "_gateway"
            cfg = f"""
[limits]
drain_timeout=1
attempts_per_minute={gateway_attempts}
[[listeners]]
name="edge"
mode="{gateway_mode}"
bind="127.0.0.1:{gateway_port}"
target="127.0.0.1:{self.ssh}"
"""
            if mutual:
                cfg += f'ca="ca.pem"\ncert="{server_label}.pem"\nkey="{server_label}.key"\n'
            path = self.root / f"{mode}.toml"
            path.write_text(cfg)
            edge = await Engine(load(path)).start()
            self.addAsyncCleanup(edge.stop)
            self.edge = edge
        if wrap:
            gateway_port = await wrap(gateway_port)
        p = port()
        cfg = f"""
[limits]
setup_timeout=5
drain_timeout=1
[[routes]]
name="test"
mode="{mode}"
server="127.0.0.1:{gateway_port}"
user="{self.user}"
identity="user"
known_hosts="known_hosts"
alias="lab"
channels={channels}
"""
        if mutual:
            cfg += 'ca="ca.pem"\ncert="client.pem"\nkey="client.key"\n'
        cfg += tcp(p, self.target) + 'route="test"\n'
        if limits:
            cfg = limits + cfg[cfg.index("[[routes]]"):]
        if recovery:
            cfg = recovery + cfg[cfg.index("[[routes]]"):] + 'recover=true\nhealth_check="echo"\n'
        return p, await self.run_engine(cfg + extra)


class SSH(SSHLab):

    async def exchange_two(self, mode):
        p, engine = await self.setup_route(mode)
        first, second = await asyncio.gather(self.connect(p), self.connect(p))
        for i, (r, w) in enumerate([first, second]):
            data = bytes([i]) + os.urandom(90000)
            w.write(data)
            await w.drain()
            self.assertEqual(await asyncio.wait_for(r.readexactly(len(data)), 6), data)
        self.assertEqual(engine.pools["test"].established, 1)
        self.assertEqual(engine.pools["test"].active, 2)
        await close(first[1])
        second[1].write(b"again")
        self.assertEqual(await asyncio.wait_for(second[0].readexactly(5), 2), b"again")
        await close(second[1])
        await engine.stop()
        self.assertEqual(engine.pools["test"].active, 0)

    async def test_native(self):
        await self.exchange_two("ssh")

    async def test_tls(self):
        await self.exchange_two("ssh_tls")

    async def test_ws(self):
        await self.exchange_two("ssh_ws")

    async def test_wss(self):
        await self.exchange_two("ssh_wss")

    async def test_wrong_key(self):
        self.trust.write_text("lab " + keypair(self.root / "incorrect"))
        for mode in ("ssh", "ssh_tls", "ssh_wss"):
            p, engine = await self.setup_route(mode)
            r, _ = await self.connect(p)
            self.assertEqual(await asyncio.wait_for(r.read(), 6), b"")
            self.assertEqual(engine.pools["test"].established, 0)
            self.assertEqual(engine.stats["tcp"].errors, 1)
            await engine.stop()

    async def test_invalid_outer_identity(self):
        p, engine = await self.setup_route("ssh_wss", server_label="wrong")
        r, _ = await self.connect(p)
        self.assertEqual(await asyncio.wait_for(r.read(), 6), b"")
        self.assertEqual(engine.pools["test"].established, 0)

    async def test_probe_does_not_consume_one_client_channel(self):
        p, engine = await self.setup_route("ssh", channels=1)
        pool = engine.pools["test"]
        target = Endpoint("127.0.0.1", self.target)
        _, probe = await pool.open(target, probe=True)
        try:
            with self.assertRaises(ConnectionError):
                await pool.open(target, probe=True)
            reader, writer = await self.connect(p)
            writer.write(b"traffic")
            self.assertEqual(await asyncio.wait_for(reader.readexactly(7), 3), b"traffic")
            self.assertEqual((pool.active, pool.probes), (1, 1))
            self.assertFalse(pool.idle.is_set())
            await close(writer)
        finally:
            await close(probe)
            pool.release(probe=True)
        await asyncio.wait_for(pool.idle.wait(), 3)
        self.assertEqual((pool.active, pool.probes), (0, 0))

    async def test_channel_limit(self):
        p, engine = await self.setup_route("ssh", channels=1)
        r, w = await self.connect(p)
        w.write(b"a")
        self.assertEqual(await asyncio.wait_for(r.readexactly(1), 4), b"a")
        extra, _ = await self.connect(p)
        self.assertEqual(await asyncio.wait_for(extra.read(), 2), b"")
        w.write(b"b")
        self.assertEqual(await asyncio.wait_for(r.readexactly(1), 2), b"b")
        self.assertEqual(engine.pools["test"].established, 1)

    async def test_deny_udp_over_ssh(self):
        _, engine = await self.setup_route("ssh")
        await engine.stop()
        cfg = self.path.read_text().replace('mode = "tcp"', 'mode = "udp"')
        with self.assertRaises(ConfigError):
            self.config(cfg)
