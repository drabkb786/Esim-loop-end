#!/usr/bin/env python3
import argparse
import fcntl
import hashlib
import os
import re
import secrets
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

BASE = Path("/opt/esim-loop-end")
STATE = Path("/var/lib/esim-loop-end")
ENV = Path("/etc/esim-loop-end.env")
UNIT = Path("/etc/systemd/system/esim-loop-end.service")
SOURCE = Path(__file__).resolve().parent
USER = "esimloop"
CONFIG = STATE / "config.toml"


def execute(*args, **kwargs):
    subprocess.run([str(a) for a in args], check=True, **kwargs)


def system(*args):
    execute("systemctl", *args)


def link(name, destination):
    temp = BASE / (name + ".new")
    temp.unlink(missing_ok=True)
    temp.symlink_to(destination)
    temp.replace(BASE / name)


def verify(wheel, digest):
    if not wheel or not re.fullmatch(r"esim_loop_end-[0-9][a-z0-9.]*-py3-none-any\.whl", wheel.name):
        raise SystemExit("Supply a built Esim Loop End wheel")
    if not digest or hashlib.sha256(wheel.read_bytes()).hexdigest() != digest:
        raise SystemExit("SHA-256 mismatch")


def prepare(args):
    if not Path("/usr/share/python-wheels").exists() and not shutil.which("virtualenv"):
        execute("apt-get", "update")
        execute("apt-get", "install", "-y", "python3-venv", "ca-certificates")
    if subprocess.run(["/usr/bin/id", "-u", USER], check=False, stdout=subprocess.DEVNULL,
                      stderr=subprocess.DEVNULL).returncode:
        execute("useradd", "--system", "--user-group", "--no-create-home", "--home-dir", STATE,
                "--shell", "/usr/sbin/nologin", USER)
    execute("install", "-d", "-o", USER, "-g", USER, "-m", "0700", STATE)
    if not CONFIG.exists():
        execute("/usr/sbin/runuser", "-u", USER, "--", "/usr/bin/tee", CONFIG,
                input=(SOURCE.parent / "examples/local.toml").read_bytes(), stdout=subprocess.DEVNULL)
    if not ENV.exists():
        with ENV.open("x") as stream:
            stream.write("ESIM_MODE=" + ("panel" if args.panel else "run") + "\n")
            stream.write("ESIM_OPERATOR_KEY=" + secrets.token_urlsafe(36) + "\n")
    release = BASE / "releases" / args.sha256
    if not (release / "installed").is_file():
        release.parent.mkdir(parents=True, mode=0o755, exist_ok=True)
        with tempfile.TemporaryDirectory(dir=BASE) as staging:
            package = Path(staging) / args.wheel.name
            shutil.copyfile(args.wheel, package)
            verify(package, args.sha256)
            os.umask(0o022)
            try:
                execute(sys.executable, "-I", "-m", "venv", "--clear", release)
                python = release / "bin/python"
                execute(python, "-I", "-m", "pip", "--isolated", "install", "--require-hashes", "--only-binary=:all:",
                        "-r", SOURCE.parent / "requirements.txt")
                execute(python, "-I", "-m", "pip", "--isolated", "install", "--no-index", str(package) + "[all]")
                execute(python, "-I", "-m", "pip", "--isolated", "check")
                (release / "installed").touch()
            finally:
                os.umask(0o077)
    execute("install", "-m", "0644", SOURCE / UNIT.name, UNIT)
    return release


def environment():
    variables = {"PATH": "/usr/bin:/bin", "HOME": str(STATE), "PYTHONDONTWRITEBYTECODE": "1"}
    for line in ENV.read_text().splitlines():
        if not line or line.startswith("#"):
            continue
        name, value = line.split("=", 1)
        if not re.fullmatch(r"ESIM_[A-Z0-9_]+", name) or not re.fullmatch(r"[A-Za-z0-9._+=/@:-]+", value):
            raise SystemExit("Use simple unquoted ESIM_ settings in the service environment file")
        variables[name] = value
    if variables.get("ESIM_MODE") not in ("run", "panel"):
        raise SystemExit("Invalid service mode")
    return variables


def owned(release, action, *rest):
    execute("/usr/sbin/runuser", "-u", USER, "--", release / "bin/esim-loop-end", action, CONFIG, *rest,
            env=environment(), cwd=STATE)


def activate(release, start):
    owned(release, "check")
    current = BASE / "current"
    previous = current.resolve() if current.is_symlink() else None
    active = subprocess.run(["/usr/bin/systemctl", "is-active", "--quiet", UNIT.name], check=False).returncode == 0
    system("daemon-reload")
    link("current", release)
    try:
        if active or start:
            system("restart", UNIT.name)
            system("is-active", "--quiet", UNIT.name)
        if start:
            system("enable", UNIT.name)
    except subprocess.CalledProcessError:
        if previous and previous != release:
            link("current", previous)
            if active:
                system("restart", UNIT.name)
        raise
    if previous and previous != release:
        link("previous", previous)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("action", choices=["install", "backup", "restore", "rollback", "uninstall"])
    parser.add_argument("--wheel", type=Path)
    parser.add_argument("--sha256")
    parser.add_argument("--backup-id")
    parser.add_argument("--start", action="store_true")
    parser.add_argument("--panel", action="store_true")
    parser.add_argument("--dry-run", action="store_true")
    args = parser.parse_args()
    if sys.version_info < (3, 11) or not Path("/etc/debian_version").is_file():
        raise SystemExit("Requires Debian or Ubuntu with Python 3.11+")
    if args.action == "install":
        verify(args.wheel, args.sha256)
    if args.action == "restore" and not args.backup_id:
        parser.error("restore requires --backup-id")
    if args.dry_run:
        print(f"Validated {args.action} inputs. Service {UNIT.name}, state {STATE}. No changes made.")
        return
    if os.geteuid() or not Path("/run/systemd/system").is_dir():
        raise SystemExit("Run as root on a systemd host")
    os.environ["PATH"] = "/usr/sbin:/usr/bin:/sbin:/bin"
    os.umask(0o077)
    with Path("/run/esim-loop-end-installer.lock").open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        if args.action == "install":
            execute("install", "-d", "-m", "0755", BASE, BASE / "releases")
            activate(prepare(args), args.start)
        elif args.action == "rollback":
            activate((BASE / "previous").resolve(strict=True), args.start)
        elif args.action == "uninstall":
            if UNIT.exists():
                system("disable", "--now", UNIT.name)
                UNIT.unlink()
                system("daemon-reload")
            for name in ("current", "previous"):
                (BASE / name).unlink(missing_ok=True)
            releases = BASE / "releases"
            for release in releases.glob("*"):
                if re.fullmatch(r"[a-f0-9]{64}", release.name) and (release / "installed").is_file():
                    shutil.rmtree(release)
            print("Retained service account, configuration, backups and environment file")
        else:
            rest = ("--backup-id", args.backup_id) if args.action == "restore" else ()
            owned(BASE / "current", args.action, *rest)


if __name__ == "__main__":
    main()
