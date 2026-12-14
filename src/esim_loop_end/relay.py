import asyncio
from contextlib import suppress
from dataclasses import dataclass

BUFFER_SIZE = 32768


@dataclass
class Stats:
    accepted: int = 0
    rejected: int = 0
    errors: int = 0
    drain_expired: int = 0
    uploaded: int = 0
    downloaded: int = 0


async def close(*writers):
    closing = []
    for writer in writers:
        if writer is not None:
            with suppress(Exception):
                writer.close()
                closing.append(writer)
    if closing:
        with suppress(TimeoutError):
            async with asyncio.timeout(2):
                for writer in closing:
                    with suppress(Exception):
                        await writer.wait_closed()


async def relay(client, upstream, stats, limits):
    loop = asyncio.get_running_loop()
    idle = asyncio.timeout(limits.idle_timeout)

    async def pump(reader, writer, outbound):
        while data := await reader.read(BUFFER_SIZE):
            writer.write(data)
            await writer.drain()
            if outbound:
                stats.uploaded += len(data)
            else:
                stats.downloaded += len(data)
            if not idle.expired():
                idle.reschedule(loop.time() + limits.idle_timeout)
        if writer.can_write_eof():
            writer.write_eof()
            await writer.drain()

    async with idle:
        tasks = {
            asyncio.create_task(pump(client[0], upstream[1], True)),
            asyncio.create_task(pump(upstream[0], client[1], False)),
        }
        try:
            done, pending = await asyncio.wait(tasks, return_when=asyncio.FIRST_COMPLETED)
            for task in done:
                task.result()
            if pending:
                completed, remaining = await asyncio.wait(pending, timeout=limits.drain_timeout)
                for task in completed:
                    task.result()
                if remaining:
                    stats.drain_expired += 1
        finally:
            for task in tasks:
                task.cancel()
            await asyncio.gather(*tasks, return_exceptions=True)
