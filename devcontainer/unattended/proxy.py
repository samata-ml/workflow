#!/usr/bin/env python3
"""HTTPS CONNECT proxy for the unattended runner: exact allowed names on port 443 only.

The proxy resolves each name itself, refuses the request if any answer is not a public
address and connects to a checked address without resolving again. It logs names and
outcomes, never request contents. TLS stays between the client and the destination.
"""

import argparse
import ipaddress
import json
import re
import socket
import sys
import threading
from pathlib import Path

PORT = 443
HEAD_LIMIT = 8192
HEAD_TIMEOUT = 10
CONNECT_TIMEOUT = 10
AUTHORITY = re.compile(r"([A-Za-z0-9](?:[A-Za-z0-9.-]{0,251}[A-Za-z0-9])?):([0-9]{1,5})")


class Denied(Exception):
    pass


def allowed_host(head: bytes, allowed: list[str]) -> str:
    """The destination name of one well-formed CONNECT request for an allowed host."""
    fields = head.split(b"\r\n", 1)[0].split(b" ")
    if len(fields) != 3 or fields[0] != b"CONNECT" or fields[2] not in (b"HTTP/1.0", b"HTTP/1.1"):
        raise Denied("not a CONNECT request")
    match = AUTHORITY.fullmatch(fields[1].decode("latin-1"))
    if not match:
        raise Denied("malformed authority")
    host = match.group(1).lower()
    if int(match.group(2)) != PORT:
        raise Denied("port is not 443")
    try:
        ipaddress.ip_address(host)
    except ValueError:
        pass
    else:
        raise Denied("IP literal")
    if host not in allowed:
        raise Denied("name is not allowed")
    return host


def is_public(address: str) -> bool:
    ip = ipaddress.ip_address(address.split("%")[0])
    ip = getattr(ip, "ipv4_mapped", None) or ip
    return ip.is_global and not ip.is_multicast and not ip.is_reserved


def public_addresses(host: str, resolve=socket.getaddrinfo) -> list[str]:
    """Every address of the name; one private or reserved answer refuses them all."""
    try:
        answers = resolve(host, PORT, type=socket.SOCK_STREAM)
    except OSError:
        raise Denied("name does not resolve") from None
    addresses = list(dict.fromkeys(answer[4][0] for answer in answers))
    if not addresses:
        raise Denied("name does not resolve")
    if not all(is_public(address) for address in addresses):
        raise Denied("name resolves to an address that is not public")
    return addresses


def read_head(client: socket.socket) -> bytes:
    head = b""
    while b"\r\n\r\n" not in head:
        if len(head) > HEAD_LIMIT:
            raise Denied("request head is too long")
        chunk = client.recv(4096)
        if not chunk:
            raise Denied("request ended early")
        head += chunk
    return head


def pump(source: socket.socket, sink: socket.socket) -> None:
    try:
        while chunk := source.recv(65536):
            sink.sendall(chunk)
    except OSError:
        pass
    finally:
        try:
            sink.shutdown(socket.SHUT_WR)
        except OSError:
            pass


def connect(addresses: list[str]) -> socket.socket:
    for address in addresses:
        try:
            return socket.create_connection((address, PORT), timeout=CONNECT_TIMEOUT)
        except OSError:
            continue
    raise Denied("destination is unreachable")


def handle(client: socket.socket, allowed: list[str], resolve=socket.getaddrinfo) -> None:
    host = "?"
    with client:
        try:
            client.settimeout(HEAD_TIMEOUT)
            head = read_head(client)
            host = allowed_host(head, allowed)
            upstream = connect(public_addresses(host, resolve))
        except (Denied, OSError) as exc:
            reason = str(exc) if isinstance(exc, Denied) else "connection error"
            print(f"deny {host}: {reason}", file=sys.stderr, flush=True)
            try:
                client.sendall(b"HTTP/1.1 403 Forbidden\r\nConnection: close\r\n\r\n")
            except OSError:
                pass
            return
        print(f"allow {host}", file=sys.stderr, flush=True)
        with upstream:
            client.settimeout(None)
            upstream.settimeout(None)
            try:
                client.sendall(b"HTTP/1.1 200 Connection established\r\n\r\n")
                early = head.split(b"\r\n\r\n", 1)[1]
                if early:
                    upstream.sendall(early)
            except OSError:
                return
            back = threading.Thread(target=pump, args=(upstream, client), daemon=True)
            back.start()
            pump(client, upstream)
            back.join()


def serve(listener: socket.socket, allowed: list[str], resolve=socket.getaddrinfo) -> None:
    while True:
        try:
            client, _ = listener.accept()
        except OSError:
            return
        threading.Thread(target=handle, args=(client, allowed, resolve), daemon=True).start()


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument("--config", required=True, help="the reviewed configuration")
    parser.add_argument("--listen", required=True, help="address to listen on")
    args = parser.parse_args(argv)
    config = json.loads(Path(args.config).read_text(encoding="utf-8"))
    listener = socket.create_server((args.listen, config["proxyPort"]))
    serve(listener, config["allowedHosts"])
    return 0


if __name__ == "__main__":
    sys.exit(main())
