import asyncio
import json
import os
import platform
import time
import unittest
from pathlib import Path

from esim_loop_end.relay import close

from .endurance import source_hash
from .recovery_lab import until
from .recovery_trials import resources
from .support import echo, port
from .test_core import tcp
from .test_ssh import SSHLab
from .tls_lab import server_context


class MixedTraffic(SSHLab):
    async def test_soak(self):
        asyncio.get_running_loop().set_debug(False)
        duration = int(os.getenv("SOAK_SECONDS", "28800"))
        self.assertGreater(duration, 0)
        origin = await self.serve(echo, ssl=server_context(self.root))
        ports = {"clear": port(), "encrypted": port()}
        extra = tcp(ports["clear"], self.target, name="clear")
        secure = tcp(ports["encrypted"], origin, name="encrypted")
        extra += secure.replace('mode = "tcp"', 'mode = "tls"') + 'ca="ca.pem"\n'
        baseline = resources()
        ports["tcp"], engine = await self.setup_route(
            "ssh", extra=extra, limits="[limits]\nattempts_per_minute=600\ndrain_timeout=1\n"
        )
        started = time.monotonic()
        cpu = time.process_time()
        source = source_hash()
        samples = []
        rounds = 0
        size = 16384
        persistent = []
        next_sample = 0

        async def verify(stream):
            reader, writer = stream
            data = os.urandom(size)
            writer.write(data)
            await writer.drain()
            self.assertEqual(await reader.readexactly(size), data)

        async def short(address):
            stream = await asyncio.open_connection("127.0.0.1", address)
            try:
                await verify(stream)
            finally:
                await close(stream[1])

        try:
            for address in ports.values():
                persistent.append(await asyncio.open_connection("127.0.0.1", address))
            while time.monotonic() - started < duration:
                async with asyncio.timeout(10), asyncio.TaskGroup() as tasks:
                    for stream in persistent:
                        tasks.create_task(verify(stream))
                    for address in ports.values():
                        tasks.create_task(short(address))
                rounds += 1
                await until(lambda: len(engine.tasks) == 3)
                elapsed = time.monotonic() - started
                if elapsed >= next_sample:
                    samples.append({"seconds": round(elapsed, 2), "rounds": rounds, **resources()})
                    print(json.dumps(samples[-1]), flush=True)
                    next_sample = elapsed + min(60, max(1, duration // 12))
                await asyncio.sleep(0.5)
            for name, stats in engine.stats.items():
                self.assertEqual(stats.drain_expired, rounds if name == "encrypted" else 0)
                self.assertEqual(stats.accepted, rounds + 1)
                self.assertEqual(stats.uploaded, rounds * size * 2)
                self.assertEqual(stats.downloaded, stats.uploaded)
                self.assertEqual(stats.errors + stats.rejected, 0, str(stats))
            self.assertEqual(engine.pools["test"].established, 1)
        finally:
            await asyncio.gather(*(close(writer) for _, writer in persistent))
            await engine.stop()
        await until(lambda: not engine.tasks)
        await asyncio.sleep(0.25)
        drained = resources()
        for metric in ("tasks", "descriptors"):
            self.assertEqual(baseline[metric], drained[metric])
        report = {
            "python": platform.python_version(), "platform": platform.system(),
            "source_sha256": source, "requested_seconds": duration,
            "elapsed_seconds": round(time.monotonic() - started, 2),
            "cpu_seconds": round(time.process_time() - cpu, 3),
            "rounds": rounds, "sessions": (rounds + 1) * len(ports),
            "bytes_each_direction": rounds * size * 2 * len(ports),
            "tls_drain_expired": engine.stats["encrypted"].drain_expired,
            "before": baseline, "samples": samples, "after": drained,
        }
        Path(os.environ["RESULTS"]).write_text(json.dumps(report, indent=2) + "\n")


if __name__ == "__main__":
    unittest.main()
