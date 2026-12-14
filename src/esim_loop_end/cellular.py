import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import time
from pathlib import Path

from .ownership import InstanceLock


def cli_json(tool, *args):
    binary = shutil.which(tool)
    if not binary:
        raise FileNotFoundError
    result = subprocess.run([binary, *args], check=True, timeout=10 if tool == "mmcli" else 45,
                            stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL)
    if len(result.stdout) > 1024 * 1024:
        raise ValueError
    return json.loads(result.stdout)


def choice(value, allowed):
    return value if isinstance(value, str) and value in allowed else None


def yes(value):
    return str(value).lower() in ("yes", "true", "1")


def modem(index, run=cli_json):
    if index is None:
        return {"status": "disabled"}
    if not sys.platform.startswith("linux") or type(index) is not int or index < 0:
        return {"status": "unsupported"}
    try:
        fields = run("mmcli", "-m", str(index), "-J")["modem"]
        generic = fields["generic"]
        signal = generic.get("signal-quality", {})
        quality = str(signal.get("value", ""))
        tech = generic.get("access-technologies", [])
        if isinstance(tech, str):
            tech = tech.split(", ")
        allowed = ("gsm", "gprs", "edge", "umts", "hsdpa", "hsupa", "hspa", "hspa+",
                   "lte", "5gnr", "lte-cat-m", "lte-nb-iot", "evdo0", "evdoa", "evdob")
        result = {
            "status": "available", "sampled": time.time(),
            "technology": [v for v in tech if choice(v, allowed)],
            "signal": int(quality) if quality.isdecimal() and 0 <= int(quality) <= 100 else None,
            "recent": yes(signal["recent"]) if "recent" in signal else None,
            "registration": choice(fields.get("3gpp", {}).get("registration-state"),
                                   ("idle", "home", "roaming", "searching", "denied", "emergency-only")),
            "state": choice(generic.get("state"), ("connected", "registered", "connecting",
                            "enabled", "disabled", "locked", "searching", "failed", "disconnecting")),
            "bearers": None, "families": [],
        }
        paths = generic.get("bearers")
        if isinstance(paths, list) and len(paths) <= 8:
            count = 0
            families = set()
            for path in paths:
                match = re.fullmatch(r"/org/freedesktop/ModemManager1/Bearer/(\d+)", path)
                if not match:
                    return result
                b = run("mmcli", "-b", match[1], "-J")["bearer"]
                if yes(b["status"]["connected"]):
                    count += 1
                    for family in ("ipv4", "ipv6"):
                        if b.get(family + "-config", {}).get("method") in ("static", "dhcp", "ppp"):
                            families.add(family)
            result.update(bearers=count, families=sorted(families))
        return result
    except (OSError, ValueError, KeyError, AttributeError, TypeError, subprocess.SubprocessError):
        return {"status": "unavailable"}


class DeviceError(Exception):
    pass


class Profiles:
    def __init__(self, run=cli_json):
        self.run = run

    def command(self, *args):
        try:
            payload = self.run("lpac", *args)["payload"]
            if payload["code"] != 0:
                raise DeviceError("Device request rejected")
            return payload.get("data")
        except (OSError, ValueError, KeyError, AttributeError, TypeError, subprocess.SubprocessError):
            raise DeviceError("Cannot verify the configured lpac reader") from None

    def identity(self):
        data = self.command("chip", "info")
        if isinstance(data, dict) and re.fullmatch(r"[0-9]{32}", str(data.get("eidValue", ""))):
            return str(data["eidValue"])
        raise DeviceError("Cannot verify device identity")

    def read(self):
        eid = self.identity()
        data = self.command("profile", "list")
        if not isinstance(data, list) or len(data) > 128:
            raise DeviceError("Invalid device response")
        result = {}
        seen = set()
        for row in data:
            if not isinstance(row, dict):
                raise DeviceError("Invalid profile")
            aid, iccid = str(row.get("isdpAid", "")), str(row.get("iccid", ""))
            state = str(row.get("profileState", "")).lower()
            if (not re.fullmatch(r"(?:[a-fA-F0-9]{2}){5,16}", aid)
                    or not re.fullmatch(r"\d{18,22}", iccid)
                    or state not in ("enabled", "disabled") or aid.upper() in seen):
                raise DeviceError("Unsupported profile metadata")
            seen.add(aid.upper())
            token = hashlib.sha256(f"{eid}:{aid}:{iccid}".encode()).hexdigest()[:16]
            result[token] = (aid, iccid[-4:], state)
        if self.identity() != eid:
            raise DeviceError("Device changed during discovery")
        return eid, result

    def switch(self, token, confirm):
        eid, profiles = self.read()
        target = profiles.get(token)
        if not target or target[2] != "disabled":
            raise DeviceError("Select one disabled profile from a fresh inventory")
        if not confirm(token, target[1]):
            raise DeviceError("No change requested")
        if self.read() != (eid, profiles):
            raise DeviceError("Inventory changed before confirmation")
        try:
            self.command("profile", "enable", target[0])
            current, after = self.read()
            if current != eid or after.get(token, (None, None, None))[2] != "enabled":
                raise DeviceError
        except DeviceError:
            raise DeviceError("Outcome unknown. Check the device offline before another action") from None


def profiles_cli(token):
    if sys.platform != "linux":
        raise DeviceError("The lpac adapter is Linux-only")
    folder = Path.home() / ".local/state/esim-loop-end"
    folder.mkdir(mode=0o700, parents=True, exist_ok=True)
    lock = InstanceLock(folder / "reader")
    lock.acquire()
    try:
        device = Profiles()
        if not token:
            _, rows = device.read()
            for key, (_, suffix, state) in rows.items():
                print(f"{key}   ****{suffix}   {state}")
            if not rows:
                print("No installed profiles")
            return
        if not sys.stdin.isatty() or not sys.stdout.isatty() or os.environ.get("SSH_CONNECTION"):
            raise DeviceError("Switching requires a local interactive device terminal")

        def confirm(key, suffix):
            print(f"Enable ****{suffix} on the selected reader. Mobile access may stop.")
            print("Confirm authorization and access to an offline recovery method.")
            return input(f"Type ENABLE {key} to proceed > ").strip() == f"ENABLE {key}"

        device.switch(token, confirm)
        print("Enabled state verified. Check the data connection separately.")
    finally:
        lock.release()
