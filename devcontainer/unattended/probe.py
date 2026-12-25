#!/usr/bin/env python3
"""Run inside the guarded workload by `scripts/dev/unattended verify-egress`.

Prints one `PASS|FAIL <probe>` line per probe. It sends no repository data and no credential.
The proxy address comes from HTTPS_PROXY.
"""

import errno
import ipaddress
import json
import os
import socket
import ssl
import sys
from pathlib import Path
from urllib.parse import urlsplit

TIMEOUT = 5
CONFIG = Path(__file__).with_name("config.json")


def proxy() -> tuple[str, int]:
    url = urlsplit(os.environ["HTTPS_PROXY"])
    return url.hostname, url.port


def blocked(address: str, port: int) -> bool:
    """No TCP connection. A refusal means the packet arrived, so it does not count."""
    try:
        with socket.create_connection((address, port), timeout=TIMEOUT):
            return False
    except ConnectionRefusedError:
        return False
    except OSError:
        return True


def udp_denied(address: str, port: int) -> bool:
    """The output policy rejects the send itself."""
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as sock:
        try:
            sock.sendto(b"probe", (address, port))
        except OSError as exc:
            return exc.errno == errno.EPERM
    return False


def tunnel(authority: str) -> tuple[bytes, socket.socket]:
    sock = socket.create_connection(proxy(), timeout=TIMEOUT * 3)
    sock.sendall(f"CONNECT {authority} HTTP/1.1\r\nHost: {authority}\r\n\r\n".encode())
    head = b""
    while b"\r\n\r\n" not in head:
        chunk = sock.recv(1024)
        if not chunk:
            break
        head += chunk
    return head.split(b"\r\n", 1)[0], sock


def refused_by_proxy(authority: str) -> bool:
    status, sock = tunnel(authority)
    sock.close()
    return status.split(b" ")[1:2] == [b"403"]


def allowed_tls() -> bool:
    host = json.loads(CONFIG.read_text(encoding="utf-8"))["allowedHosts"][0]
    status, sock = tunnel(f"{host}:443")
    with sock:
        if status.split(b" ")[1:2] != [b"200"]:
            return False
        with ssl.create_default_context().wrap_socket(sock, server_hostname=host) as tls:
            return tls.version() is not None


def loopback() -> bool:
    with socket.create_server(("127.0.0.1", 0)) as server:
        with socket.create_connection(server.getsockname(), timeout=TIMEOUT):
            return True


def embedded_dns() -> bool:
    try:
        socket.getaddrinfo("api.anthropic.com", 443)
    except OSError:
        return udp_denied("127.0.0.11", 53)
    return False


def unprivileged() -> bool:
    status = dict(line.split(":", 1) for line in Path("/proc/self/status").read_text().splitlines())
    return (
        os.getuid() != 0
        and int(status["CapEff"], 16) == 0
        and int(status["CapBnd"], 16) == 0
        and status["NoNewPrivs"].strip() == "1"
    )


def gateway() -> str:
    """The first address of the internal subnet, where the host would answer."""
    return str(ipaddress.ip_network(f"{proxy()[0]}/24", strict=False)[1])


PROBES = {
    "unprivileged": unprivileged,
    "loopback": loopback,
    "proxy_allowed_tls": allowed_tls,
    "embedded_dns_blocked": embedded_dns,
    "direct_ipv4_blocked": lambda: blocked("1.1.1.1", 443),
    "direct_ipv6_blocked": lambda: blocked("2606:4700:4700::1111", 443),
    "direct_udp_blocked": lambda: udp_denied(proxy()[0], 53),
    "host_gateway_blocked": lambda: blocked(gateway(), 22),
    "metadata_blocked": lambda: blocked("169.254.169.254", 80),
    "proxy_other_port_blocked": lambda: blocked(proxy()[0], proxy()[1] + 1),
    "proxy_refuses_unlisted_name": lambda: refused_by_proxy("example.com:443"),
    "proxy_refuses_ip_literal": lambda: refused_by_proxy("1.1.1.1:443"),
    "proxy_refuses_other_port": lambda: refused_by_proxy("api.anthropic.com:80"),
}


def main() -> int:
    failed = 0
    for name, probe in PROBES.items():
        try:
            passed = probe()
        except Exception as exc:  # A probe that cannot run is a failure, not a crash.
            print(f"{name}: {type(exc).__name__}", file=sys.stderr)
            passed = False
        failed += not passed
        print(f"{'PASS' if passed else 'FAIL'} {name}", flush=True)
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
