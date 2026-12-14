import json
import re
from http.client import HTTPSConnection
from pathlib import Path


def wheels(name, version):
    if not re.fullmatch(r"[a-z0-9-]+", name) or not re.fullmatch(r"[0-9.]+", version):
        raise ValueError("invalid requirement")
    conn = HTTPSConnection("pypi.org", timeout=15)
    try:
        conn.request("GET", f"/pypi/{name}/{version}/json")
        response = conn.getresponse()
        if response.status != 200:
            raise ValueError(f"PyPI lookup failed for {name}")
        release = json.load(response)
    finally:
        conn.close()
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
        if not entry or entry.startswith(" "):
            continue
        entry = entry.split()[0]
        digests = sorted(set(wheels(*entry.split("=="))))
        if not digests:
            raise SystemExit("no supported wheel for " + entry)
        if not all(re.fullmatch("[0-9a-f]{64}", digest) for digest in digests):
            raise SystemExit("invalid digest")
        print(" \\\n".join([entry, *("    --hash=sha256:" + d for d in digests)]))
