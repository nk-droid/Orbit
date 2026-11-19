"""Loopback HTTP/CONNECT proxy that only reaches public addresses.

Every request from the automated browser goes through this proxy. Each host is
resolved once, every resolved address must be public, and the connection is
made to the validated address so DNS rebinding can't change the target.
"""
import asyncio
import socket
import time
from collections import deque
from urllib.parse import urlsplit
from .urls import ALLOWED_PORTS, host_allowed, ip_literal, normal_host, public_address

_HOP = {"proxy-connection", "proxy-authorization", "connection", "keep-alive", "te", "trailer"}
_DENY = (b"HTTP/1.1 403 Forbidden\r\nContent-Type: text/plain; charset=utf-8\r\nConnection: close\r\n"
         b"Content-Length: 61\r\n\r\nBlocked by Orbit: this browser only reaches public websites.\n")


async def system_resolve(host, port):
    infos = await asyncio.get_running_loop().getaddrinfo(host, port, type=socket.SOCK_STREAM)
    return list(dict.fromkeys(info[4][0] for info in infos))


class EgressProxy:
    def __init__(self, resolver=system_resolve, allow=None, max_connections=64):
        self.resolver = resolver
        self.allow = allow  # (host, port) exact exception for ORBIT_ENV=test fixtures
        self.blocks = deque(maxlen=50)
        self.requests = 0
        self._limit = asyncio.Semaphore(max_connections)
        self._server = None
        self._tasks = set()

    @property
    def port(self):
        return self._server.sockets[0].getsockname()[1]

    async def start(self):
        self._server = await asyncio.start_server(self._accept, "127.0.0.1", 0, limit=65536)
        return self

    async def stop(self):
        if self._server:
            self._server.close()
            for task in list(self._tasks):
                task.cancel()
            await asyncio.gather(*self._tasks, return_exceptions=True)
            try:
                await asyncio.wait_for(self._server.wait_closed(), 2)
            except asyncio.TimeoutError:
                pass
            self._server = None

    def blocked_since(self, moment):
        return [entry for entry in self.blocks if entry["at"] >= moment]

    async def authorize(self, host, port):
        """Return the address to connect to, or None (and record why)."""
        host = normal_host(host.strip("[]"))
        if self.allow and (host, port) == self.allow:
            addresses = await self.resolver(host, port)
            return addresses[0] if addresses else None
        reason = None
        if port not in ALLOWED_PORTS:
            reason = "port"
        elif not ip_literal(host) and not host_allowed(host):
            reason = "local_name"
        else:
            try:
                addresses = [host] if ip_literal(host) and public_address(host) else ([] if ip_literal(host) else await self.resolver(host, port))
            except (OSError, UnicodeError):
                addresses = []
                reason = "unresolved"
            if not reason:
                if not addresses or not all(public_address(address) for address in addresses):
                    reason = "private_address"
                else:
                    return addresses[0]
        self.blocks.append({"at": time.time(), "host": host, "port": port, "reason": reason})
        return None

    async def _accept(self, reader, writer):
        task = asyncio.current_task()
        self._tasks.add(task)
        try:
            async with self._limit:
                await self._handle(reader, writer)
        except (asyncio.IncompleteReadError, asyncio.LimitOverrunError, ConnectionError, asyncio.TimeoutError, ValueError, OSError):
            pass
        finally:
            self._tasks.discard(task)
            writer.close()

    async def _handle(self, reader, writer):
        head = await asyncio.wait_for(reader.readuntil(b"\r\n\r\n"), 15)
        lines = head.decode("latin-1").split("\r\n")
        method, target, version = lines[0].split(" ", 2)
        self.requests += 1
        if method.upper() == "CONNECT":
            host, _, port = target.rpartition(":")
            address = await self.authorize(host, int(port))
            if address is None:
                writer.write(_DENY); await writer.drain(); return
            upstream_reader, upstream_writer = await asyncio.wait_for(asyncio.open_connection(address, int(port)), 15)
            writer.write(b"HTTP/1.1 200 Connection Established\r\n\r\n"); await writer.drain()
            await self._pipe(reader, writer, upstream_reader, upstream_writer)
            return
        parts = urlsplit(target)
        if parts.scheme != "http" or not parts.hostname:
            writer.write(_DENY); await writer.drain(); return
        port = parts.port or 80
        address = await self.authorize(parts.hostname, port)
        if address is None:
            writer.write(_DENY); await writer.drain(); return
        headers, upgrade = [], False
        for line in lines[1:]:
            if not line or ":" not in line:
                continue
            name = line.split(":", 1)[0].strip().lower()
            if name == "upgrade":
                upgrade = True
            if name not in _HOP:
                headers.append(line)
        if not any(line.lower().startswith("host:") for line in headers):
            headers.insert(0, f"Host: {parts.netloc}")
        # One request per upstream connection so a reused client connection can't
        # carry a second request to a different, unchecked host.
        headers.append("Connection: Upgrade" if upgrade else "Connection: close")
        path = (parts.path or "/") + (f"?{parts.query}" if parts.query else "")
        request = f"{method} {path} {version}\r\n" + "\r\n".join(headers) + "\r\n\r\n"
        upstream_reader, upstream_writer = await asyncio.wait_for(asyncio.open_connection(address, port), 15)
        upstream_writer.write(request.encode("latin-1")); await upstream_writer.drain()
        await self._pipe(reader, writer, upstream_reader, upstream_writer)

    async def _pipe(self, reader, writer, upstream_reader, upstream_writer):
        async def copy(source, target):
            try:
                while chunk := await source.read(65536):
                    target.write(chunk)
                    await target.drain()
            except (ConnectionError, OSError):
                pass
        tasks = [asyncio.create_task(copy(reader, upstream_writer)), asyncio.create_task(copy(upstream_reader, writer))]
        try:
            await asyncio.wait(tasks, return_when=asyncio.FIRST_COMPLETED)
        finally:
            for task in tasks:
                task.cancel()
            await asyncio.gather(*tasks, return_exceptions=True)
            upstream_writer.close()
