import asyncio
import hashlib
import json
import os
import platform
import sys
import time
import unittest
from pathlib import Path

import psutil

from . import recovery_trials as lab
from .recovery_lab import until


def source_hash():
    source = Path(lab.recovery.__file__).parent
    h = hashlib.sha256()
    for item in sorted(source.glob("*.py")):
        h.update(item.name.encode())
        h.update(item.read_bytes())
    return h.hexdigest()


class SeparateGateway(lab.Trials):
    async def wrap(self, upstream):
        await self.edge.stop()
        proc = await asyncio.create_subprocess_exec(
            sys.executable, "-m", "esim_loop_end", "run", str(self.edge.settings.path),
            stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.DEVNULL
        )
        self.addAsyncCleanup(self.shutdown, proc)
        self.assertTrue((await asyncio.wait_for(proc.stdout.readline(), 10)).startswith(b"Ready "))
        self.gateway = psutil.Process(proc.pid)
        return await super().wrap(upstream)

    async def exercise(self, kind, number):
        result = await super().exercise(kind, number)
        if number == 0 or (number + 1) % 50 == 0 or number + 1 == self.count:
            group = self.engine.groups[0]
            await until(lambda: not self.engine.tasks and not group.attempt and not group.retiring)
            await asyncio.sleep(0.03)
            sample = {"cycle": number + 1, "client": lab.resources(),
                          "gateway_rss": self.gateway.memory_info().rss,
                          "gateway_fds": self.gateway.num_fds()}
            self.observed.append(sample)
            print(json.dumps(sample), flush=True)
        return result

    async def test_trials(self):
        asyncio.get_running_loop().set_debug(False)
        self.count = int(os.getenv("CYCLES", "1000"))
        self.assertGreater(self.count, 0)
        self.observed = []
        started = time.monotonic()
        digest = source_hash()
        result = await self.measure("ssh_wss", self.count)
        self.assertEqual(len(self.origin.uploads), self.count)
        self.assertEqual(len(set(self.origin.uploads)), self.count)
        self.assertEqual(result["before"]["descriptors"], result["after"]["descriptors"])
        self.assertEqual(result["before"]["tasks"], result["after"]["tasks"])
        self.assertFalse(self.engine.tasks)
        self.assertFalse(self.link.sessions)
        report = {"python": platform.python_version(), "platform": platform.system(),
                      "seconds": round(time.monotonic()-started, 3), "source_sha256": digest,
                      "samples": self.observed, "recovery": {k: result[k] for k in (
                          "p50_ms", "p95_ms", "max_ms", "passed", "failed", "before", "after")}}
        Path(os.environ["RESULTS"]).write_text(json.dumps(report, indent=2) + "\n")


if __name__ == "__main__":
    unittest.main()
