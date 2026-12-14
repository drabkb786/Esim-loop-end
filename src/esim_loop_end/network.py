import asyncio
import hashlib
import ipaddress
import os
import socket
import subprocess
import sys
import time
from dataclasses import dataclass
from itertools import pairwise
from pathlib import Path

import psutil


@dataclass(frozen=True)
class NetworkState:
    available: bool
    fingerprint: bytes


def read_lines(path):
    try:
        return Path(path).read_text(errors="replace").splitlines()
    except OSError:
        return []


def routing_context():
    if sys.platform.startswith("linux"):
        for line in read_lines("/proc/net/route"):
            fields = line.split()
            if len(fields) >= 8 and fields[1] == "00000000" and fields[7] == "00000000":
                yield tuple(fields[:4] + fields[6:8])
        for line in read_lines("/proc/net/ipv6_route"):
            fields = line.split()
            if len(fields) >= 10 and fields[0] == "0" * 32 and fields[1] == "00":
                yield tuple(fields[:6] + fields[8:])
    if sys.platform == "win32":
        import winreg

        try:
            command = Path(os.environ["SYSTEMROOT"]) / "System32" / "route.exe"
            routes = subprocess.run([str(command), "print"], capture_output=True, timeout=3,
                                    creationflags=subprocess.CREATE_NO_WINDOW, check=True)
            for row in routes.stdout.splitlines():
                if b"0.0.0.0" in row.split()[:1] or b"::/0" in row.split():
                    yield tuple(row.split())
        except (KeyError, OSError, subprocess.SubprocessError):
            pass
        path = r"SYSTEM\CurrentControlSet\Services\Tcpip\Parameters\Interfaces"
        try:
            with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, path) as root:
                for i in range(winreg.QueryInfoKey(root)[0]):
                    with winreg.OpenKey(root, winreg.EnumKey(root, i)) as key:
                        for field in ("NameServer", "DhcpNameServer"):
                            try:
                                yield winreg.QueryValueEx(key, field)[0]
                            except OSError:
                                continue
        except OSError:
            pass
    else:
        for line in read_lines("/etc/resolv.conf"):
            if line.split()[:1] in (["nameserver"], ["search"], ["options"], ["domain"]):
                yield tuple(line.split())


def linux_addresses():
    lines = read_lines("/proc/net/fib_trie")
    v6 = read_lines("/proc/net/if_inet6")
    if not lines and not v6:
        raise OSError("network state unavailable")
    addresses = set()
    for previous, line in pairwise(lines):
        if "/32 host LOCAL" in line and previous.split():
            ip = ipaddress.ip_address(previous.split()[-1])
            if not (ip.is_loopback or ip.is_link_local or ip.is_unspecified):
                addresses.add(("local", str(ip), "32"))
    for line in v6:
        fields = line.split()
        if len(fields) >= 6:
            ip = ipaddress.IPv6Address(int(fields[0], 16))
            if not (ip.is_loopback or ip.is_link_local or ip.is_unspecified):
                addresses.add((fields[5], str(ip), fields[2]))
    return addresses


def interface_addresses():
    stats = psutil.net_if_stats()
    addresses = []
    for interface, entries in psutil.net_if_addrs().items():
        if interface not in stats or not stats[interface].isup:
            continue
        for addr in entries:
            if addr.family not in (socket.AF_INET, socket.AF_INET6):
                continue
            ip = ipaddress.ip_address(addr.address.split("%")[0])
            if not (ip.is_loopback or ip.is_link_local or ip.is_unspecified):
                addresses.append((interface, str(ip), addr.netmask or ""))
    return addresses


def snapshot():
    try:
        addresses = interface_addresses()
    except (OSError, psutil.Error):
        if not sys.platform.startswith("linux"):
            raise
        addresses = linux_addresses()
    context = (sorted(addresses), tuple(routing_context()))
    return NetworkState(bool(addresses), hashlib.sha256(repr(context).encode()).digest())


class Debounce:
    def __init__(self, seconds):
        self.seconds = seconds
        self.current = self.pending = None
        self.deadline = 0

    def update(self, sample, now):
        if self.current is None:
            self.current = sample
            return True
        if sample == self.current:
            self.pending = None
        elif self.pending != sample:
            self.pending = sample
            self.deadline = now + self.seconds
        elif now >= self.deadline:
            self.current, self.pending = sample, None
            return True
        return False


async def monitor(engine):
    opts = engine.settings.recovery
    debounce = Debounce(opts.debounce)
    last = time.time()
    while engine.running:
        opts = engine.settings.recovery
        debounce.seconds = opts.debounce
        try:
            sample = await asyncio.to_thread(snapshot)
        except (OSError, psutil.Error, ValueError):
            engine.observation = None
            await asyncio.sleep(opts.poll_interval)
            continue
        wall = time.time()
        resumed = abs(wall - last) > max(15, 3 * opts.poll_interval)
        last = wall
        first = debounce.current is None
        changed = debounce.update(sample, time.monotonic()) or resumed
        if changed and (not first or not sample.available):
            engine.network_changed(sample.available, external_only=True)
        engine.observation = debounce.current
        delay = min(opts.poll_interval, opts.debounce) if debounce.pending else opts.poll_interval
        await asyncio.sleep(delay)
