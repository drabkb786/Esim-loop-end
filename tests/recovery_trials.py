import asyncio
import hashlib
import json
import math
import os
import platform
import socket
import statistics
import time
import unittest
from pathlib import Path
from unittest.mock import patch

import psutil

from esim_loop_end import recovery
from esim_loop_end.relay import close

from .recovery_lab import FAST, Origin, exchange, managed, until
from .support import port
from .test_ssh import SSHLab
from .test_tunnel_recovery import Link
from .tls_lab import server_context


def percentile(values, fraction):
    return sorted(values)[math.ceil(len(values) * fraction) - 1]


def source_digest():
    root = Path(__file__).resolve().parents[1]
    h = hashlib.sha256()
    for folder in ("src/esim_loop_end", "tests"):
        for path in sorted((root / folder).glob("*.py")):
            h.update(path.read_bytes())
    return h.hexdigest()


def resources():
    proc = psutil.Process()
    return {"rss": proc.memory_info().rss, "descriptors": proc.num_fds(),
                "tasks": len(asyncio.all_tasks())}


class Trials(SSHLab):
    async def asyncSetUp(self):
        self.origin = Origin()
        with patch("tests.support.echo", self.origin.handle):
            await super().asyncSetUp()
        self.addAsyncCleanup(self.origin.stop)

    async def wrap(self, upstream):
        self.link = await Link(upstream).start()
        self.addAsyncCleanup(self.link.stop)
        return self.link.port

    async def exercise(self, kind, number):
        reader, writer = await asyncio.open_connection("127.0.0.1", self.local)
        try:
            return await self.interrupt(kind, number, reader, writer)
        finally:
            self.origin.hold = None
            await close(writer)

    async def interrupt(self, kind, number, reader, writer):
        group = self.engine.groups[0]
        msg = f"record-{kind}-{number}".encode()
        self.origin.hold = msg
        writer.write(msg)
        await writer.drain()
        await until(lambda: msg in self.origin.uploads, 3)
        start = time.monotonic()

        def stamp():
            return round(1000 * (time.monotonic() - start), 3)

        if kind in ("tcp", "tls", "rotate"):
            await self.origin.stop()
        elif kind in ("ssh", "ssh_tls", "ssh_wss"):
            self.link.cut()
        elif kind == "loss":
            self.origin.silent = True
        elif kind == "delay":
            self.origin.delay = 0.4
        elif kind == "dns":
            self.dns_fail = True
        await until(lambda: group.state == "backoff", 6)
        detected = stamp()
        if kind in ("tcp", "tls", "rotate"):
            label = "renewed" if kind == "rotate" and number % 2 == 0 else "server"
            ctx = None if kind == "tcp" else server_context(self.root, label)
            await self.origin.start(ctx)
        elif kind in ("ssh", "ssh_tls", "ssh_wss"):
            self.link.online = True
        else:
            self.origin.silent = False
            self.origin.delay = 0
            self.dns_fail = False
        restored = stamp()
        self.origin.hold = None
        await until(lambda: group.ready, 6)
        ready = stamp()
        await exchange(self.local)
        finished = stamp()
        if kind not in ("loss", "delay", "dns"):
            self.assertEqual(await asyncio.wait_for(reader.read(1), 3), b"")
        self.assertEqual(self.origin.uploads.count(msg), 1)
        return [number, detected, restored, ready, finished]

    async def measure(self, kind, count):
        original = recovery.resolve
        self.dns_fail = False

        async def resolve(*args, **kwargs):
            if self.dns_fail:
                raise socket.gaierror
            return await original(*args, **kwargs)

        with patch.object(recovery, "resolve", resolve):
            if kind.startswith("ssh"):
                opts = FAST.replace("timeout=0.30", "timeout=2.0").replace("misses=2", "misses=1")
                self.local, self.engine = await self.setup_route(
                    kind, recovery=opts, wrap=self.wrap, gateway_attempts=1000
                )
            else:
                tls = kind in ("tls", "rotate")
                await self.origin.start(server_context(self.root) if tls else None)
                self.local = port()
                cfg = managed(self.local, self.origin.port, tls=tls)
                cfg = cfg.replace("misses=2", "misses=1").replace("timeout=0.30", "timeout=0.15")
                self.engine = await self.run_engine(cfg)
            try:
                await until(lambda: self.engine.groups[0].ready)
                before = resources()
                samples = []
                checkpoints = []
                for number in range(count):
                    samples.append(await self.exercise(kind, number))
                    if (number + 1) % 30 == 0:
                        checkpoints.append({"completed": number + 1, **resources()})
                await asyncio.sleep(0.25)
                draining = resources()
                group = self.engine.groups[0]
                await until(lambda: not self.engine.tasks and not group.retiring and not group.attempt)
                after = resources()
            finally:
                await self.engine.stop()
                if kind.startswith("ssh"):
                    if kind != "ssh":
                        await self.edge.stop()
                    await self.link.stop()
                else:
                    await self.origin.stop()
        elapsed = [round(row[4] - row[2], 3) for row in samples]
        return {"p50_ms": round(statistics.median(elapsed), 3), "p95_ms": percentile(elapsed, 0.95),
                    "max_ms": max(elapsed), "passed": len(samples), "failed": 0,
                    "before": before, "checkpoints": checkpoints, "draining": draining, "after": after, "samples": samples}

    async def test_trials(self):
        asyncio.get_running_loop().set_debug(False)
        count = int(os.environ.get("TRIALS", "30"))
        self.assertGreater(count, 0)
        report = {"python": platform.python_version(), "platform": platform.system(),
                      "source_sha256": source_digest(),
                      "columns": ["trial", "detected_ms", "restored_ms", "ready_ms", "fresh_ms"],
                      "cases": {}}
        modes = ("tcp", "tls", "rotate", "loss", "delay", "dns", "ssh", "ssh_tls", "ssh_wss")
        chosen = os.environ.get("TRIAL_CASE")
        if chosen:
            self.assertIn(chosen, modes)
        for kind in (chosen,) if chosen else modes:
            result = await self.measure(kind, count)
            report["cases"][kind] = result
            print(kind, count, "p95 ms", result["p95_ms"], flush=True)
        output = Path(os.environ.get("RESULTS", "recovery-trials.json"))
        output.write_text(json.dumps(report, separators=(",", ":")) + "\n", encoding="utf-8")


if __name__ == "__main__":
    unittest.main()
