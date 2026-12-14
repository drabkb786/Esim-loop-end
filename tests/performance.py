import asyncio
import gc
import hashlib
import json
import os
import platform
import time
import tracemalloc
import unittest
from pathlib import Path
from unittest.mock import patch

from esim_loop_end import relay
from esim_loop_end.relay import close

from . import recovery_trials
from .recovery_lab import Origin, managed, until
from .recovery_trials import resources
from .support import port
from .test_core import tcp
from .test_ssh import SSHLab


class Throughput(SSHLab):
    async def series(self, port_number):
        block = os.urandom(16384)
        payload = block * 32
        digest = hashlib.sha256(payload).digest()
        start = asyncio.Event()
        reached = 0

        async def transfer():
            nonlocal reached
            r, w = await asyncio.open_connection("127.0.0.1", port_number)
            try:
                w.write(b"r")
                self.assertEqual(await r.readexactly(1), b"r")
                reached += 1
                await start.wait()
                w.write(payload)
                await w.drain()
                output = hashlib.sha256()
                for _ in range(32):
                    output.update(await r.readexactly(len(block)))
                    await asyncio.sleep(0)
                self.assertEqual(output.digest(), digest)
            finally:
                await close(w)

        before = resources()
        clients = [asyncio.create_task(transfer()) for _ in range(8)]
        try:
            await until(lambda: reached == len(clients), 10)
            active = resources()
            begin, cpu = time.monotonic(), time.process_time()
            start.set()
            await asyncio.wait_for(asyncio.gather(*clients), 20)
            seconds = time.monotonic() - begin
            cpu_ms = round((time.process_time() - cpu) * 1000, 2)
        finally:
            for client in clients:
                client.cancel()
            await asyncio.gather(*clients, return_exceptions=True)
        await asyncio.sleep(0.15)
        return {"before": before, "active": active, "after": resources(), "cpu_ms": cpu_ms,
                    "elapsed_ms": round(1000 * seconds, 2), "mib_per_second": round(8 / seconds, 2)}

    async def test_transfer(self):
        asyncio.get_running_loop().set_debug(False)
        report = {"python": platform.python_version(), "cases": {}}
        for key in ("direct", 16384, 32768, 65536, "ssh"):
            engine = None
            if key == "ssh":
                p, engine = await self.setup_route("ssh", channels=12)
            elif key == "direct":
                p = self.target
            else:
                p = port()
                engine = await self.run_engine(tcp(p, self.target))
            with patch.object(relay, "BUFFER_SIZE", key if isinstance(key, int) else 32768):
                report["cases"][str(key)] = [await self.series(p) for _ in range(3)]
            if engine:
                self.assertEqual(engine.stats["tcp"].uploaded, 24 * (524288 + 1))
                self.assertEqual(engine.stats["tcp"].downloaded, 24 * (524288 + 1))
                if key == "ssh":
                    pool = engine.pools["test"]
                    self.assertEqual((pool.established, pool.active), (1, 0))
                    report["ssh_connections"] = pool.established
                await engine.stop()
        origin = await Origin().start()
        self.addAsyncCleanup(origin.stop)
        engine = await self.run_engine(managed(port(), origin.port))
        await until(lambda: engine.groups[0].ready)
        await asyncio.sleep(1)
        await engine.stop()
        report["idle_echo_checks_including_startup"] = origin.accepted
        Path(os.environ["TRANSFER_RESULTS"]).write_text(json.dumps(report) + "\n")


class Memory(recovery_trials.Trials):
    async def exercise(self, kind, number):
        result = await super().exercise(kind, number)
        if (number + 1) % 30 == 0:
            await asyncio.sleep(0.25)
            before = tracemalloc.get_traced_memory()[0]
            gc.collect()
            after = tracemalloc.get_traced_memory()[0]
            self.samples.append({"trial": number+1, "traced_before": before, "traced_after": after, **resources()})
        return result

    async def test_trials(self):
        asyncio.get_running_loop().set_debug(False)
        self.samples = []
        tracemalloc.start(1)
        try:
            await self.measure("ssh_wss", 120)
        finally:
            tracemalloc.stop()
        Path(os.environ["MEMORY_RESULTS"]).write_text(json.dumps(self.samples) + "\n")


if __name__ == "__main__":
    unittest.main()
