import argparse
import asyncio
import logging
import sys

from .cellular import DeviceError, profiles_cli
from .ownership import InstanceLock
from .revisions import Revisions
from .config import ConfigError, load
from .engine import Engine
from .watchdog import keep_alive, termination, watch


async def run(settings):
    stop = asyncio.Event()
    with termination(stop):
        async with Engine(settings) as engine:
            print(f"Ready · revision {settings.revision} · {len(settings.listeners)} listeners",
                  flush=True)
            await keep_alive(engine, stop)


async def probe(settings, name):
    engine = Engine(settings)
    try:
        result = await engine.probe(name)
        print(f"Upstream connection established in {result:.1f} ms")
    finally:
        await engine.stop()


def main(argv=None):
    parser = argparse.ArgumentParser(prog="esim-loop-end")
    parser.add_argument("command", choices=("check", "run", "watch", "probe", "panel", "backup", "restore", "profiles"))
    parser.add_argument("config", nargs="?", help="path to a TOML configuration")
    parser.add_argument("--listener", help="listener name for a manual upstream probe")
    parser.add_argument("--port", type=int)
    parser.add_argument("--modem", type=int)
    parser.add_argument("--backup-id")
    parser.add_argument("--switch")
    args = parser.parse_args(argv)
    if bool(args.config) != (args.command != "profiles"):
        parser.error("a config file is required except for profiles")
    if args.command != "panel" and (args.port is not None or args.modem is not None):
        parser.error("use --port and --modem only with panel")
    if args.port is not None and not 1024 <= args.port <= 65535:
        parser.error("invalid dashboard port")
    if args.modem is not None and args.modem < 0:
        parser.error("invalid modem index")
    if bool(args.backup_id) != (args.command == "restore"):
        parser.error("restore requires --backup-id")
    if args.switch is not None and args.command != "profiles":
        parser.error("use --switch only with profiles")
    if (args.command == "probe") != bool(args.listener):
        parser.error("use --listener only with probe and supply a name")
    logging.basicConfig(level=logging.WARNING, format="%(levelname)s %(name)s %(message)s")
    logging.getLogger("esim_loop_end.recovery").setLevel(logging.INFO)
    try:
        if args.command == "profiles":
            profiles_cli(args.switch)
            return 0
        if args.command == "panel":
            try:
                from .panel import serve
            except ImportError:
                raise ConfigError("install the panel extra") from None
            asyncio.run(serve(args.config, args.port or 8790, args.modem))
            return 0
        if args.command in ("backup", "restore"):
            from pathlib import Path
            lock = InstanceLock(Path(args.config).resolve())
            lock.acquire()
            try:
                store = Revisions(args.config)
                if args.command == "backup":
                    print(store.save())
                else:
                    candidate = store.candidate({}, args.backup_id, offline=True)
                    print("Restored revision", store.apply(candidate, candidate[2]).revision)
            finally:
                lock.release()
            return 0
        settings = load(args.config)
        if args.command == "check":
            print(f"Valid · revision {settings.revision} · {len(settings.listeners)} listeners"
                  f" · {len(settings.routes)} SSH routes")
        elif args.command == "run":
            asyncio.run(run(settings))
        elif args.command == "watch":
            asyncio.run(watch(settings))
        else:
            asyncio.run(probe(settings, args.listener))
    except DeviceError as exc:
        print(str(exc), file=sys.stderr)
        return 4
    except ConfigError as exc:
        print(f"Configuration rejected ({exc})", file=sys.stderr)
        return 2
    except (BlockingIOError, PermissionError):
        print("Instance lock unavailable or permission denied", file=sys.stderr)
        return 3
    except KeyboardInterrupt:
        return 130
    except Exception as exc:
        print(f"Operation failed ({type(exc).__name__})", file=sys.stderr)
        return 1
    return 0
