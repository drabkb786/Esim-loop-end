import hashlib
import json
import re
import tarfile
import tomllib
import zipfile
from email.parser import BytesParser
from pathlib import Path

DIST = Path("dist")
ROOT = Path("src/esim_loop_end")
VERSION = tomllib.loads(Path("pyproject.toml").read_text())["project"]["version"]
PACKAGE = f"esim_loop_end-{VERSION}"
NOTICES = ("LICENSE", "THIRD_PARTY_NOTICES.md")


def check(condition, message):
    if not condition:
        raise ValueError(message)


def verify_wheel():
    path = DIST / f"{PACKAGE}-py3-none-any.whl"
    info = f"{PACKAGE}.dist-info"
    with zipfile.ZipFile(path) as wheel:
        names = wheel.namelist()
        check(len(names) == len(set(names)), "duplicate wheel entry")
        meta = BytesParser().parsebytes(wheel.read(f"{info}/METADATA"))
        check(meta["Name"] == "esim-loop-end" and meta["Version"] == VERSION, "wrong wheel")
        check(meta["License-Expression"] == "LicenseRef-Proprietary", "license metadata")
        for name in NOTICES:
            check(wheel.read(f"{info}/licenses/{name}") == Path(name).read_bytes(), name)
        files = [*ROOT.glob("*.py"), *ROOT.glob("static/*")]
        expected = {file.relative_to("src").as_posix(): file for file in files}
        actual = {name for name in names if not name.startswith(info + "/")}
        check(actual == set(expected), "unexpected or missing wheel contents")
        for name, file in expected.items():
            check(wheel.read(name) == file.read_bytes(), name)


def verify_archive():
    with tarfile.open(DIST / f"{PACKAGE}.tar.gz") as archive:
        for item in archive:
            name = Path(item.name)
            check(not name.is_absolute() and name.parts[0] == PACKAGE, "archive root")
            check(".." not in name.parts and (item.isfile() or item.isdir()), "archive entry")
            check(name.suffix not in (".key", ".pem", ".p12", ".log", ".lock"), "private file")
        for file in [*NOTICES, "CHANGELOG.md", "requirements.txt", "deploy/install.py",
                     "deploy/esim-loop-end.service", "compose.yaml", "Dockerfile", ".dockerignore",
                     "examples/local.toml", "tests/soak.py", "docs/DEPLOYMENT.md"]:
            check(archive.extractfile(f"{PACKAGE}/{file}").read() == Path(file).read_bytes(), file)


def pins():
    lines = Path("requirements.txt").read_text().splitlines()
    return {tuple(line.split()[0].split("==")) for line in lines if line and not line.startswith(" ")}


def verify_inventory():
    inventory = json.loads((DIST / "runtime.cdx.json").read_text())
    check(inventory["bomFormat"] == "CycloneDX", "missing software inventory")
    entries = {(re.sub("[-_.]+", "-", component["name"].lower()), component["version"])
               for component in inventory["components"]}
    check(entries == pins(), "dependency inventory differs from lock")


def write_sums():
    files = sorted(file for file in DIST.iterdir() if file.name != "SHA256SUMS")
    names = [file.name for file in files]
    allowed = {f"{PACKAGE}-py3-none-any.whl", f"{PACKAGE}.tar.gz", "runtime.cdx.json",
               "requirements.txt", "CHANGELOG.md", *NOTICES}
    check(set(names) == allowed, "release files differ from expected inventory")
    sums = [f"{hashlib.sha256(file.read_bytes()).hexdigest()}  {file.name}\n" for file in files]
    (DIST / "SHA256SUMS").write_text("".join(sums))


if __name__ == "__main__":
    verify_wheel()
    verify_archive()
    verify_inventory()
    write_sums()
