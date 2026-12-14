import hmac
import ipaddress
import struct

from .policy import Denied, Endpoint


def pack_address(host, port):
    addr = ipaddress.ip_address(host)
    return (b"\x01" if addr.version == 4 else b"\x04") + addr.packed + struct.pack("!H", port)


def parse_address(packet):
    if not packet:
        raise ValueError("missing address")
    kind = packet[0]
    pos = 1
    if kind == 3 and len(packet) > 1:
        size = packet[1]
        pos = 2
    elif kind in (1, 4):
        size = 4 if kind == 1 else 16
    else:
        raise ValueError("unsupported address type")
    end = pos + size
    if len(packet) < end + 2:
        raise ValueError("truncated address")
    host = packet[pos:end].decode("ascii") if kind == 3 else str(ipaddress.ip_address(packet[pos:end]))
    return host, int.from_bytes(packet[end:end+2], "big"), packet[end+2:]


async def reply(writer, data):
    writer.write(data)
    await writer.drain()


async def serve4(session):
    reader, writer = session.client
    try:
        version, cmd, port, ip = struct.unpack("!BBH4s", await reader.readexactly(8))
        if version != 4 or cmd != 1 or ip[:3] == bytes(3):
            raise Denied
        for _ in range(256):
            if await reader.readexactly(1) == b"\x00":
                break
        else:
            raise Denied
        await session.dial(Endpoint(str(ipaddress.IPv4Address(ip)), port))
    except Exception as exc:
        if isinstance(exc, (Denied, ValueError)):
            session.stats.rejected += 1
        else:
            session.stats.errors += 1
        return await reply(writer, b"\x00\x5b" + bytes(6))
    await reply(writer, b"\x00\x5a" + bytes(6))
    await session.forward()


async def serve5(session):
    reader, writer = session.client
    read = reader.readexactly
    version, count = await read(2)
    if version != 5 or 2 not in await read(count):
        session.stats.rejected += 1
        return await reply(writer, b"\x05\xff")
    await reply(writer, b"\x05\x02")
    version, length = await read(2)
    user = await read(length)
    password = await read((await read(1))[0])
    valid = hmac.compare_digest(user, session.listener.user.encode())
    valid &= hmac.compare_digest(password, session.listener.password)
    if version != 1 or not valid:
        session.stats.rejected += 1
        return await reply(writer, b"\x01\x01")
    await reply(writer, b"\x01\x00")
    version, command, reserved, kind = await read(4)

    async def fail(code):
        await reply(writer, bytes([5, code, 0, 1]) + bytes(6))

    if version != 5 or reserved or command not in (1, 3):
        return await fail(7)
    if kind == 3:
        size = await read(1)
        data = size + await read(size[0] + 2)
    elif kind in (1, 4):
        data = await read(6 if kind == 1 else 18)
    else:
        return await fail(8)
    try:
        host, port, _ = parse_address(bytes([kind]) + data)
        if command == 3:
            if not session.listener.udp:
                return await fail(7)
            from .datagrams import associate

            return await associate(session, host, port)
        await session.dial(Endpoint(host, port))
    except (Denied, ValueError):
        session.stats.rejected += 1
        return await fail(2)
    except Exception:
        if session.ready:
            raise
        session.stats.errors += 1
        return await fail(5)
    sockname = None if session.pool else session.upstream[1].get_extra_info("sockname")
    address = pack_address(*sockname[:2]) if sockname else pack_address(str(ipaddress.IPv4Address(0)), 0)
    await reply(writer, b"\x05\x00\x00" + address)
    await session.forward()
