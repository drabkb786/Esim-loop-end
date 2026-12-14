import asyncio
import logging
import os
import signal
import socket
import subprocess
import sys
import time
from collections import deque
from contextlib import contextmanager, suppress

from .ownership import InstanceLock

log = logging.getLogger("esim_loop_end.watchdog")


@contextmanager
def termination(stop):
    loop = asyncio.get_running_loop()
    previous = {}
    try:
        signals = [signal.SIGTERM, signal.SIGINT]
        if sys.platform == "win32":
            signals.append(signal.SIGBREAK)
        for sig in signals:
            previous[sig] = signal.getsignal(sig)
            signal.signal(sig, lambda *_: loop.call_soon_threadsafe(stop.set))
        yield
    finally:
        for sig, handler in previous.items():
            signal.signal(sig, handler)


def notify(message):
    endpoint = os.environ.get("NOTIFY_SOCKET")
    if not endpoint or not sys.platform.startswith("linux"):
        return
    if endpoint.startswith("@"):
        endpoint = "\0" + endpoint[1:]
    with suppress(OSError), socket.socket(socket.AF_UNIX, socket.SOCK_DGRAM) as sock:
        sock.setblocking(False)
        sock.sendto(message.encode("ascii"), endpoint)


async def keep_alive(engine, stop):
    delay = min(1.0, engine.settings.recovery.watchdog_timeout / 4)
    if os.environ.get("WATCHDOG_USEC", "").isdigit():
        delay = min(delay, max(0.05, int(os.environ["WATCHDOG_USEC"]) / 3000000))
    worker = os.environ.get("ESIM_LOOP_WATCHED") == "1"
    notify("READY=1")
    try:
        while not stop.is_set():
            if not engine.healthy:
                raise RuntimeError("background service stopped")
            ready = all(group.ready for group in engine.groups)
            notify("WATCHDOG=1\nSTATUS=" + ("Operational" if ready else "Routes unavailable"))
            if worker:
                print("PULSE", flush=True)
            try:
                await asyncio.wait_for(stop.wait(), delay)
            except TimeoutError:
                continue
    finally:
        notify("STOPPING=1")


async def terminate(process, grace):
    if process.returncode is None:
        with suppress(ProcessLookupError):
            if sys.platform == "win32":
                try:
                    process.send_signal(signal.CTRL_BREAK_EVENT)
                except OSError:
                    process.terminate()
            else:
                process.terminate()
        try:
            await asyncio.wait_for(process.wait(), grace)
        except TimeoutError:
            with suppress(ProcessLookupError):
                process.kill()
    await process.wait()


async def observe(process, timeout):
    loop = asyncio.get_running_loop()
    deadline = loop.time() + timeout
    while True:
        try:
            line = await asyncio.wait_for(process.stdout.readline(), deadline - loop.time())
        except TimeoutError:
            return "stalled"
        if not line:
            try:
                await asyncio.wait_for(process.wait(), 1)
            except TimeoutError:
                return "stalled"
            return "exited"
        if line.strip() == b"PULSE":
            deadline = loop.time() + timeout
        elif line.startswith(b"Ready "):
            print(f"Ready worker pid={process.pid}", flush=True)


async def supervise(settings, stop):
    config = settings.path
    opts = settings.recovery
    history: deque[float] = deque()
    flags = 0
    if sys.platform == "win32":
        flags = subprocess.CREATE_NEW_PROCESS_GROUP
    stopping = asyncio.create_task(stop.wait())
    env = dict(os.environ, ESIM_LOOP_WATCHED="1")
    for key in ("NOTIFY_SOCKET", "WATCHDOG_USEC", "WATCHDOG_PID"):
        env.pop(key, None)
    try:
        while not stop.is_set():
            worker = await asyncio.create_subprocess_exec(
                sys.executable, "-m", "esim_loop_end", "run", str(config),
                creationflags=flags,
                env=env, stdin=asyncio.subprocess.DEVNULL, stdout=asyncio.subprocess.PIPE,
            )
            observation = asyncio.create_task(observe(worker, opts.watchdog_timeout))
            try:
                await asyncio.wait((observation, stopping), return_when=asyncio.FIRST_COMPLETED)
                if stop.is_set():
                    return
                reason = observation.result()
            finally:
                observation.cancel()
                await asyncio.gather(observation, return_exceptions=True)
                await terminate(worker, settings.limits.drain_timeout + 2 if stop.is_set() else 1)
            if stop.is_set() or (reason == "exited" and worker.returncode == 0):
                return
            if worker.returncode in (2, 3):
                raise RuntimeError("invalid configuration or duplicate instance")
            now = time.monotonic()
            while history and history[0] <= now - opts.restart_window:
                history.popleft()
            if len(history) >= opts.restart_limit:
                raise RuntimeError("restart budget exhausted")
            history.append(now)
            delay = min(opts.base_delay * 2 ** min(len(history) - 1, 20), opts.max_delay)
            log.warning("worker %s, restart in %.2fs", reason, delay)
            try:
                await asyncio.wait_for(stop.wait(), delay)
            except TimeoutError:
                continue
    finally:
        stopping.cancel()
        await asyncio.gather(stopping, return_exceptions=True)


async def watch(settings):
    lock = InstanceLock(settings.path.with_name(settings.path.name + ".watch"))
    stop = asyncio.Event()
    lock.acquire()
    try:
        with termination(stop):
            await supervise(settings, stop)
    finally:
        lock.release()
