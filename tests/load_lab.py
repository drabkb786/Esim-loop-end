import asyncio
import hashlib
import json
import os
import platform
import statistics
import time
import unittest
from pathlib import Path

from esim_loop_end.relay import close

from .recovery_lab import until
from .recovery_trials import percentile, resources
from .support import echo, port
from .test_core import tcp
from .test_ssh import SSHLab
from .tls_lab import server_context

LIMITS = """
[limits]
clients=128
handshakes=128
drain_timeout=1
attempts_per_minute=4096
setup_timeout=30
"""


class Load(SSHLab):
    async def transfer(self, kind, address, engine, count):
        data = os.urandom(65536)
        expected = hashlib.sha256(data).digest()
        connections = []
        latencies = []
        start_state = resources()

        async def setup():
            reader, writer = await asyncio.open_connection("127.0.0.1", address)
            connections.append((reader, writer))
            writer.write(b"ready")
            self.assertEqual(await reader.readexactly(5), b"ready")

        async def exchange(reader, writer):
            start = time.perf_counter()
            writer.write(data)
            await writer.drain()
            result = await reader.readexactly(len(data))
            self.assertEqual(hashlib.sha256(result).digest(), expected)
            latencies.append(round(1000 * (time.perf_counter() - start), 3))

        try:
            for i in range(0, count, 16):
                await asyncio.gather(*(setup() for _ in range(min(16, count - i))))
            if engine:
                self.assertEqual(len(engine.tasks), count)
                if count == 128:
                    blocked, extra = await asyncio.open_connection("127.0.0.1", address)
                    try:
                        self.assertEqual(await blocked.read(1), b"")
                        self.assertEqual(engine.stats["tcp"].rejected, 1)
                    finally:
                        await close(extra)
            active = resources()
            started, cpu = time.perf_counter(), time.process_time()
            for _ in range(4):
                await asyncio.gather(*(exchange(*stream) for stream in connections))
            elapsed = time.perf_counter() - started
            cpu_ms = round((time.process_time() - cpu) * 1000, 2)
            loaded = resources()
        finally:
            await asyncio.gather(*(close(w) for _, w in connections))
        if engine:
            await until(lambda: not engine.tasks, 8)
        await asyncio.sleep(0.2)
        drained = resources()
        if kind != "ssh" or count != 1:
            self.assertEqual(drained["descriptors"], start_state["descriptors"])
            self.assertEqual(drained["tasks"], start_state["tasks"])
        return {"clients": count, "cpu_ms": cpu_ms, "mib_s": round(count * 0.5 / elapsed, 2),
                    "median_ms": statistics.median(latencies), "p95_ms": percentile(latencies, 0.95),
                    "before": start_state, "active": active, "loaded": loaded, "drained": drained}

    async def test_load(self):
        asyncio.get_running_loop().set_debug(False)
        result = {"python": platform.python_version(), "platform": platform.system(), "cases": {}}
        for kind in ("direct", "tcp", "tls", "ssh"):
            engine = None
            if kind == "direct":
                p = self.target
            elif kind == "ssh":
                p, engine = await self.setup_route("ssh", channels=128, limits=LIMITS)
            else:
                p = port()
                cfg = LIMITS + tcp(p, self.target)
                if kind == "tls":
                    origin = await self.serve(echo, ssl=server_context(self.root))
                    cfg = LIMITS + tcp(p, origin).replace('mode = "tcp"', 'mode = "tls"') + 'ca="ca.pem"\n'
                engine = await self.run_engine(cfg)
            try:
                samples = []
                for count in (1, 32, 128):
                    async with asyncio.timeout(50):
                        samples.append(await self.transfer(kind, p, engine, count))
                    print(kind, count, samples[-1]["loaded"], flush=True)
                result["cases"][kind] = samples
                if engine:
                    stats = engine.stats["tcp"]
                    self.assertEqual(stats.uploaded, 161 * (5 + 4 * 65536))
                    self.assertEqual(stats.uploaded, stats.downloaded)
                if kind == "ssh":
                    self.assertEqual(engine.pools["test"].established, 1)
            finally:
                if engine:
                    await engine.stop()
        Path(os.environ["RESULTS"]).write_text(json.dumps(result, indent=2) + "\n")


if __name__ == "__main__":
    unittest.main()
