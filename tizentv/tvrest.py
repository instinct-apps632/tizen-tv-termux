"""Read-only TV info over the local REST API (ports 8001/8002)."""

import json
import urllib.request


def reverse_ip(ip: str) -> str:
    """192.168.1.183 -> 183.1.168.192 (Samsung RTL-language quirk helper)."""
    parts = ip.strip().split(".")
    if len(parts) != 4:
        return ip
    return ".".join(reversed(parts))


def fetch_device_info(host: str, timeout: float = 3.0, ports=(8001, 8002)):
    """Return (port, info_dict) or (None, None) when no API answers."""
    for port in ports:
        try:
            req = urllib.request.Request(
                f"http://{host}:{port}/api/v2/",
                headers={"User-Agent": "tizen-tv-tool"},
            )
            with urllib.request.urlopen(req, timeout=timeout) as resp:
                return port, json.loads(resp.read().decode("utf-8", "replace"))
        except Exception:
            continue
    return None, None


def summarize(info: dict) -> dict:
    """Flatten the fields we care about out of /api/v2/."""
    info = info or {}
    device = info.get("device") or {}
    return {
        "name": info.get("name") or device.get("name") or "",
        "model": device.get("modelName") or device.get("model") or "",
        "tizen_version": info.get("version") or device.get("version") or "",
        "developer_mode": str(device.get("DeveloperMode", "")),
        "developer_ip": device.get("DeveloperIP") or "",
        "duid": device.get("duid") or info.get("id") or "",
        "ip": device.get("ip") or "",
    }


def tcp_reachable(host: str, port: int, timeout: float = 1.5) -> bool:
    import socket

    try:
        with socket.create_connection((host, port), timeout=timeout):
            return True
    except OSError:
        return False
