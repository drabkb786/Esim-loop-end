import asyncio
import socket
from typing import Any, TypedDict

from .relay import close


class WebSocketOptions(TypedDict):
    compression: None
    max_size: int
    max_queue: int
    write_limit: int
    ping_interval: int
    ping_timeout: int
    close_timeout: int


OPTIONS: WebSocketOptions = {"compression": None, "max_size": 65536, "max_queue": 4, "write_limit": 32768,
               "ping_interval": 30, "ping_timeout": 5, "close_timeout": 2}


async def open_ws(route, timeout):
    from websockets.asyncio.client import connect

    server = route.server
    scheme = "wss" if route.context else "ws"
    opts: dict[str, Any] = {}
    if route.context:
        opts.update(ssl=route.context, server_hostname=server.host)
    loop = asyncio.get_running_loop()
    addresses = await loop.getaddrinfo(server.host, server.port, type=socket.SOCK_STREAM)
    if not addresses:
        raise OSError("no gateway address")
    for index, (family, kind, proto, _, address) in enumerate(addresses):
        sock = socket.socket(family, kind, proto)
        sock.setblocking(False)
        try:
            await loop.sock_connect(sock, address)
            sock.setsockopt(socket.SOL_SOCKET, socket.SO_KEEPALIVE, 1)
        except OSError:
            sock.close()
            if index == len(addresses) - 1:
                raise
            continue
        except BaseException:
            sock.close()
            raise
        try:
            return await connect(f"{scheme}://{server.authority}/ssh", sock=sock, proxy=None,
                                 open_timeout=timeout, **opts, **OPTIONS)
        except BaseException:
            sock.close()
            raise


async def bridge(ws, stream, stats):
    reader, writer = stream

    async def from_ws():
        async for message in ws:
            if not isinstance(message, bytes):
                await ws.close(1003, "binary required")
                return
            writer.write(message)
            await writer.drain()
            stats.uploaded += len(message)

    async def to_ws():
        while data := await reader.read(32768):
            await ws.send(data)
            stats.downloaded += len(data)

    tasks = {asyncio.create_task(from_ws()), asyncio.create_task(to_ws())}
    try:
        done, _ = await asyncio.wait(tasks, return_when=asyncio.FIRST_COMPLETED)
        for task in done:
            task.result()
    finally:
        for task in tasks:
            task.cancel()
        await asyncio.gather(*tasks, return_exceptions=True)


async def gateway(engine, listener):
    from websockets.asyncio.server import serve
    from websockets.exceptions import WebSocketException

    limits = engine.settings.limits

    async def handle(ws):
        if not engine.admit(listener, ws.remote_address):
            await ws.close(1013)
            return
        stats = engine.stats[listener.name]
        engine.track(listener, asyncio.current_task())
        stream = None
        try:
            engine.opening += 1
            try:
                async with asyncio.timeout(engine.settings.limits.setup_timeout):
                    stream = await asyncio.open_connection(listener.target.host, listener.target.port)
            finally:
                engine.opening -= 1
            await bridge(ws, stream, stats)
        except (OSError, WebSocketException, EOFError):
            stats.errors += 1
        finally:
            await close(stream and stream[1])
            engine.tasks.discard(asyncio.current_task())

    def check(ws, request):
        if request.path != "/ssh" or "Origin" in request.headers:
            return ws.respond(403, "forbidden")
        return None

    return await serve(handle, listener.bind.host, listener.bind.port,
                       ssl=listener.context, start_serving=False,
                       open_timeout=limits.setup_timeout, server_header=None,
                       process_request=check, **OPTIONS)
