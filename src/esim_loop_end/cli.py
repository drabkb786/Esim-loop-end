import argparse
import asyncio
import logging
import sys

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
    parser.add_argument("command", choices=("check", "run", "watch", "probe"))
    parser.add_argument("config", help="path to a TOML configuration")
    parser.add_argument("--listener", help="listener name for a manual upstream probe")
    args = parser.parse_args(argv)
    if (args.command == "probe") != bool(args.listener):
        parser.error("use --listener only with probe and supply a name")
    logging.basicConfig(level=logging.WARNING, format="%(levelname)s %(name)s %(message)s")
    logging.getLogger("esim_loop_end.recovery").setLevel(logging.INFO)
    try:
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
