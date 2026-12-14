import asyncio
import base64
import hmac
from urllib.parse import urlsplit

import h11

from .policy import Denied, Endpoint

HEADER_LIMIT = 16384
HOP = {
    b"connection", b"proxy-connection", b"keep-alive", b"te", b"trailer",
    b"upgrade", b"proxy-authenticate", b"proxy-authorization", b"expect",
}


def values(event, key):
    return [value for field, value in event.headers if field == key]


def headers(event):
    tokens = {v.strip().lower() for field in values(event, b"connection") for v in field.split(b",")}
    if tokens & {b"host", b"content-length", b"transfer-encoding"}:
        raise ValueError("invalid connection options")
    if values(event, b"content-length") and values(event, b"transfer-encoding"):
        raise ValueError("ambiguous framing")
    return [(k, v) for k, v in event.headers if k not in HOP | tokens]


def destination(request):
    if request.http_version != b"1.1" or values(request, b"upgrade"):
        raise ValueError("HTTP/1.1 required")
    host, = values(request, b"host")
    raw = request.target.decode("ascii")
    if request.method == b"CONNECT":
        dest = Endpoint.parse(raw)
        if Endpoint.parse(host.decode("ascii"), dest.port) != dest:
            raise ValueError("inconsistent authority")
        if values(request, b"content-length") or values(request, b"transfer-encoding"):
            raise ValueError("unexpected CONNECT body")
        return dest, None
    url = urlsplit(raw)
    if url.scheme != "http" or "#" in raw or "\\" in raw or url.username is not None:
        raise ValueError("absolute http URL required")
    dest = Endpoint.parse(url.netloc, 80)
    if Endpoint.parse(host.decode("ascii"), 80) != dest:
        raise ValueError("inconsistent authority")
    path = (url.path or "/") + (("?" + url.query) if "?" in raw else "")
    return dest, path.encode("ascii")


async def receive(conn, reader, timeout):
    while True:
        event = conn.next_event()
        if event is h11.PAUSED or isinstance(event, h11.ConnectionClosed):
            raise ConnectionError("unexpected end of HTTP exchange")
        if event is not h11.NEED_DATA:
            return event
        data = await asyncio.wait_for(reader.read(8192), timeout)
        conn.receive_data(data)


async def send(conn, writer, event, timeout):
    packet = conn.send(event)
    if packet:
        writer.write(packet)
        await asyncio.wait_for(writer.drain(), timeout)


async def reject(writer, code):
    reason = {400: "Bad Request", 403: "Forbidden", 407: "Proxy Authentication Required",
              417: "Expectation Failed", 502: "Bad Gateway"}[code]
    extra = b'Proxy-Authenticate: Basic realm="local"\r\n' if code == 407 else b""
    writer.write(f"HTTP/1.1 {code} {reason}\r\n".encode() + extra +
                 b"Connection: close\r\nContent-Length: 0\r\n\r\n")
    await writer.drain()


async def copy_body(source, reader, dest, writer, timeout, stats, outbound):
    while True:
        event = await receive(source, reader, timeout)
        if isinstance(event, h11.EndOfMessage):
            await send(dest, writer, h11.EndOfMessage(), timeout)
            return
        if not isinstance(event, h11.Data):
            raise h11.RemoteProtocolError("unexpected HTTP event")
        await send(dest, writer, event, timeout)
        if outbound:
            stats.uploaded += len(event.data)
        else:
            stats.downloaded += len(event.data)


async def serve(session):
    reader, writer = session.client
    listener = session.listener
    inbound = h11.Connection(h11.SERVER, max_incomplete_event_size=HEADER_LIMIT)
    timeout = session.limits.idle_timeout
    try:
        req = await receive(inbound, reader, timeout)
        if not isinstance(req, h11.Request):
            raise h11.RemoteProtocolError("request expected")
        auth = values(req, b"proxy-authorization")
        token = base64.b64encode(listener.user.encode() + b":" + listener.password)
        if len(auth) != 1 or not hmac.compare_digest(auth[0], b"Basic " + token):
            session.stats.rejected += 1
            return await reject(writer, 407)
        target, path = destination(req)
        cleaned = headers(req)
        expect = values(req, b"expect")
        if expect and (path is None or [v.lower() for v in expect] != [b"100-continue"]):
            return await reject(writer, 417)
        if path is not None:
            request = h11.Request(method=req.method, target=path, headers=cleaned)
    except (ValueError, h11.ProtocolError):
        session.stats.rejected += 1
        return await reject(writer, 400)
    try:
        await session.dial(target)
    except Denied:
        session.stats.rejected += 1
        return await reject(writer, 403)
    except Exception:
        session.stats.errors += 1
        return await reject(writer, 502)
    remote, outbound = session.upstream
    if path is None:
        writer.write(b"HTTP/1.1 200 Connection Established\r\n\r\n")
        await writer.drain()
        tail, _ = inbound.trailing_data
        if tail:
            outbound.write(tail)
            await outbound.drain()
            session.stats.uploaded += len(tail)
        return await session.forward()

    session.promote()
    origin = h11.Connection(h11.CLIENT, max_incomplete_event_size=HEADER_LIMIT)
    await send(origin, outbound, request, timeout)
    if expect:
        await send(inbound, writer, h11.InformationalResponse(status_code=100, headers=[]), timeout)
    await copy_body(inbound, reader, origin, outbound, timeout, session.stats, True)
    try:
        async with asyncio.timeout(timeout):
            while True:
                response = await receive(origin, remote, timeout)
                if isinstance(response, h11.Response):
                    break
                if not isinstance(response, h11.InformationalResponse) or response.status_code == 101:
                    raise ValueError("unsupported response")
        result = h11.Response(status_code=response.status_code, reason=response.reason,
                              headers=headers(response) + [(b"connection", b"close")])
    except (ConnectionError, TimeoutError, ValueError, h11.ProtocolError):
        session.stats.errors += 1
        return await reject(writer, 502)
    await send(inbound, writer, result, timeout)
    await copy_body(origin, remote, inbound, writer, timeout, session.stats, False)
