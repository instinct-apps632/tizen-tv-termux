"""Find the phone's LAN IP and discover Samsung TVs on the subnet."""

import socket
from concurrent.futures import ThreadPoolExecutor

from . import tvrest


def phone_ip() -> str:
    """Best-effort LAN IP of this phone (no traffic is actually sent)."""
    sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    try:
        sock.connect(("192.168.1.1", 80))
        return sock.getsockname()[0]
    except OSError:
        pass
    finally:
        sock.close()
    try:
        return socket.gethostbyname(socket.gethostname())
    except OSError:
        return ""


def _has_open_sdb(host: str, port: int, timeout: float) -> str:
    return host if tvrest.tcp_reachable(host, port, timeout) else ""


def scan_subnet(base_ip: str, port: int = 26101, timeout: float = 0.35, workers: int = 64):
    """Scan base_ip's /24 for hosts with the SDB port open. Returns IPs."""
    parts = base_ip.split(".")
    if len(parts) != 4:
        return []
    prefix = ".".join(parts[:3])
    hosts = [f"{prefix}.{i}" for i in range(1, 255)]
    found = []
    with ThreadPoolExecutor(max_workers=workers) as pool:
        for result in pool.map(lambda h: _has_open_sdb(h, port, timeout), hosts):
            if result:
                found.append(result)
    return found


def describe_hosts(hosts, timeout: float = 2.0):
    """Attach REST info (model etc.) to each candidate host."""
    described = []
    for host in hosts:
        port, info = tvrest.fetch_device_info(host, timeout=timeout)
        described.append((host, tvrest.summarize(info) if info else None))
    return described
