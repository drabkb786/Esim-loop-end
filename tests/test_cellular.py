import json
import os
import subprocess
import sys
import unittest
from unittest.mock import patch

from esim_loop_end.cellular import DeviceError, Profiles, modem
from esim_loop_end.ownership import InstanceLock

from .support import Lab


class Devices(unittest.TestCase):
    @patch("sys.platform", "linux")
    def test_filtered_modem_data(self):
        def read(*args):
            if "-m" in args:
                return {"modem": {"3gpp": {"registration-state": "home", "imei": "private"},
                                  "generic": {"access-technologies": ["lte", "5gnr", "private"],
                                              "signal-quality": {"value": "0", "recent": "no"},
                                              "bearers": ["/org/freedesktop/ModemManager1/Bearer/2"],
                                              "state": "connected"}}}
            self.assertEqual(args, ("mmcli", "-b", "2", "-J"))
            return {"bearer": {"status": {"connected": "yes"}, "properties": {"password": "private"},
                               "ipv6-config": {"address": "private", "method": "static"}}}

        output = modem(0, read)
        self.assertEqual(output["technology"], ["lte", "5gnr"])
        self.assertEqual(output["signal"], 0)
        self.assertFalse(output["recent"])
        self.assertEqual(output["families"], ["ipv6"])
        self.assertEqual(output["bearers"], 1)
        self.assertNotIn("private", json.dumps(output))
        self.assertEqual(modem(0, lambda *_: {})["status"], "unavailable")
        self.assertEqual(modem(None)["status"], "disabled")

    def setUp(self):
        self.device = "1" * 32
        self.row = {"iccid": "2" * 19, "profileState": "disabled", "isdpAid": "AB" * 16}
        self.writes = []
        self.failure = None
        self.adapter = Profiles(self.command)
        self.key = next(iter(self.adapter.read()[1]))

    def command(self, name, group, verb, *args):
        self.assertEqual(name, "lpac")
        if group == "chip":
            data = {"eidValue": self.device}
        elif verb == "list":
            data = [self.row]
        else:
            self.assertEqual((group, verb, args), ("profile", "enable", (self.row["isdpAid"],)))
            self.writes.append(verb)
            if self.failure:
                raise self.failure
            self.row["profileState"] = "enabled"
            data = None
        return {"payload": {"code": 0, "data": data}}

    def test_authorization_and_readback(self):
        with self.assertRaises(DeviceError):
            self.adapter.switch(self.key, lambda *_: False)
        self.assertFalse(self.writes)
        self.adapter.switch(self.key, lambda *_: True)
        with self.assertRaises(DeviceError):
            self.adapter.switch(self.key, lambda *_: True)
        self.assertEqual(self.writes, ["enable"])

    def test_replaced_card_or_revoked_permission(self):
        def swap(*_):
            self.device = "3" * 32
            return True

        with self.assertRaises(DeviceError):
            self.adapter.switch(self.key, swap)
        self.assertFalse(self.writes)
        with self.assertRaises(DeviceError):
            Profiles(lambda *_: {"payload": {"code": 1}}).read()

    def test_interrupted_write_never_repeats(self):
        self.failure = subprocess.TimeoutExpired("lpac", 1)
        with self.assertRaisesRegex(DeviceError, "unknown"):
            self.adapter.switch(self.key, lambda *_: True)
        self.assertEqual(self.writes, ["enable"])


@unittest.skipUnless(sys.platform == "linux", "Linux local terminal")
class LocalOnly(Lab):
    async def test_masked_output_and_exclusive_owner(self):
        from io import StringIO

        from esim_loop_end.cellular import profiles_cli

        row = ("AB" * 16, "1234", "disabled")
        with patch.dict(os.environ, HOME=str(self.root)), patch.object(
            Profiles, "read", return_value=("private", {"opaque": row})
        ), patch("sys.stdout", new_callable=StringIO) as out:
            profiles_cli(None)
            self.assertEqual(out.getvalue().strip(), "opaque   ****1234   disabled")
            with self.assertRaises(DeviceError):
                profiles_cli("opaque")
            lock = InstanceLock(self.root / ".local/state/esim-loop-end/reader")
            lock.acquire()
            try:
                with self.assertRaises(OSError):
                    profiles_cli(None)
            finally:
                lock.release()
