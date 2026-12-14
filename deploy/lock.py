import json
import re
import urllib.request
from pathlib import Path


def wheels(name, version):
    if not re.fullmatch(r"[a-z0-9-]+", name) or not re.fullmatch(r"[0-9.]+", version):
        raise ValueError("invalid requirement")
    with urllib.request.urlopen(f"https://pypi.org/pypi/{name}/{version}/json", timeout=15) as response:
        release = json.load(response)
    for file in release["urls"]:
        if file["yanked"] or not file["filename"].endswith(".whl"):
            continue
        _, py, abi, platform = file["filename"].rsplit("-", 3)
        if not ("py3" in py or py in ("cp311", "cp312", "cp313") or abi == "abi3"):
            continue
        if platform.startswith(("any.", "win_amd64.")) or (
            "manylinux" in platform and platform.endswith(("x86_64.whl", "aarch64.whl"))
        ):
            yield file["digests"]["sha256"]


if __name__ == "__main__":
    for entry in Path("requirements.txt").read_text().splitlines():
        digests = sorted(set(wheels(*entry.split("=="))))
        if not digests:
            raise SystemExit("no supported wheel for " + entry)
        print("WHEELS", entry, ",".join(digests), flush=True)
