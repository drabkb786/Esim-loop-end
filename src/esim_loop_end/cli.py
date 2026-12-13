import argparse
import asyncio
import logging
import signal
import sys

from .config import ConfigError, load
from .engine import Engine


async def run(settings):
    stop = asyncio.Event()
    loop = asyncio.get_running_loop()
    handlers = []
    try:
        for sig in (signal.SIGTERM, signal.SIGINT):
            try:
                loop.add_signal_handler(sig, stop.set)
                handlers.append(sig)
            except NotImplementedError:
                break
        async with Engine(settings):
            print(f"Ready · revision {settings.revision} · {len(settings.listeners)} listeners",
                  flush=True)
            await stop.wait()
    finally:
        for sig in handlers:
            loop.remove_signal_handler(sig)


async def probe(settings, name):
    engine = Engine(settings)
    try:
        result = await engine.probe(name)
        print(f"Upstream connection established in {result:.1f} ms")
    finally:
        await engine.stop()


def main(argv=None):
    parser = argparse.ArgumentParser(prog="esim-loop-end")
    parser.add_argument("command", choices=("check", "run", "probe"))
    parser.add_argument("config", help="path to a TOML configuration")
    parser.add_argument("--listener", help="listener name for a manual upstream probe")
    args = parser.parse_args(argv)
    if (args.command == "probe") != bool(args.listener):
        parser.error("use --listener only with probe and supply a name")
    logging.basicConfig(level=logging.WARNING, format="%(levelname)s %(name)s %(message)s")
    try:
        settings = load(args.config)
        if args.command == "check":
            print(f"Valid · revision {settings.revision} · {len(settings.listeners)} listeners"
                  f" · {len(settings.routes)} SSH routes")
        elif args.command == "run":
            asyncio.run(run(settings))
        else:
            asyncio.run(probe(settings, args.listener))
    except ConfigError as exc:
        print(f"Configuration rejected ({exc})", file=sys.stderr)
        return 2
    except KeyboardInterrupt:
        return 130
    except Exception as exc:
        print(f"Operation failed ({type(exc).__name__})", file=sys.stderr)
        return 1
    return 0
