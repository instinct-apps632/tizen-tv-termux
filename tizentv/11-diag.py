"""Automatic diagnostics: everything needed to understand the TV link in one run."""

from . import discovery, tvrest
from .client import SdbClient, SdbConnectError
from .installer import list_apps_raw

SAFE_PROBE_VERBS = (
    "0 getduid",
    "0 vd_applist",
    "0 was_execute probe.invalid",
    "0 debug probe.invalid",
    "0 capability",
    "0 getversion",
)


def collect(tv_ip: str, port: int = 26101, timeout: float = 6.0) -> dict:
    """Run every check. Network-touching; fully read-only on the TV."""
    state = {"tv_ip": tv_ip, "port": port}
    state["phone_ip"] = discovery.phone_ip()

    state["tcp"] = {
        str(p): tvrest.tcp_reachable(tv_ip, p, timeout=2.0) for p in (8001, 8002, port)
    }

    rest_port, info = tvrest.fetch_device_info(tv_ip, timeout=3.0)
    state["rest"] = tvrest.summarize(info) if info else None

    state["sdb"] = {"connected": False, "stage": "", "error": "", "device_id": "",
                    "max_data": 0, "duid": "", "capability": {}, "verbs": {}, "app_count": None}
    if state["tcp"].get(str(port)):
        client = SdbClient(tv_ip, port=port, timeout=timeout, attempts=3, attempt_delay=0.5)
        try:
            client.connect()
            sdb = state["sdb"]
            sdb["connected"] = True
            sdb["device_id"] = client.device_id
            sdb["max_data"] = client.max_data
            try:
                sdb["duid"] = client.shell_text("0 getduid").strip()
            except Exception as exc:
                sdb["verbs"]["0 getduid"] = f"error: {exc!r}"
            try:
                sdb["capability"] = client.capability()
            except Exception:
                sdb["capability"] = {}
            for verb in SAFE_PROBE_VERBS:
                try:
                    reply = client.shell_text(verb).strip()
                    if verb == "0 vd_applist":
                        lines = [l for l in reply.splitlines() if l.strip()]
                        sdb["app_count"] = len(lines)
                        sdb["verbs"][verb] = f"{len(lines)} lines"
                    else:
                        sdb["verbs"][verb] = reply[:120] if reply else "(empty)"
                except Exception as exc:
                    sdb["verbs"][verb] = f"error: {exc!r}"
        except SdbConnectError as exc:
            state["sdb"]["stage"] = exc.stage
            state["sdb"]["error"] = exc.detail
        except Exception as exc:
            state["sdb"]["stage"] = "unknown"
            state["sdb"]["error"] = repr(exc)
        finally:
            client.close()
    return state


def guidance(state: dict) -> list:
    """Pure function: diagnostic state -> ordered Hebrew findings/actions."""
    tips = []
    phone_ip = state.get("phone_ip") or ""
    rest = state.get("rest") or {}
    tcp = state.get("tcp") or {}
    sdb = state.get("sdb") or {}
    port = str(state.get("port", 26101))

    if not tcp.get(port):
        tips.append("fail_devmode")
    else:
        if sdb.get("connected"):
            tips.append("ok_sdb")
        elif sdb.get("stage") in ("handshake", "tcp") and "reset" in (sdb.get("error") or "").lower():
            tips.append("fail_reset")
        elif sdb.get("stage") == "auth":
            tips.append("fail_auth")
        else:
            tips.append("fail_other")

    dev_ip_tv = rest.get("developer_ip") or ""
    if phone_ip and dev_ip_tv:
        if dev_ip_tv == phone_ip:
            tips.append("ip_match_normal")
        elif dev_ip_tv == tvrest.reverse_ip(phone_ip):
            tips.append("ip_match_reversed")
        else:
            tips.append("ip_mismatch")
    elif phone_ip:
        tips.append("ip_unknown")

    if rest and (rest.get("developer_mode") or "") not in ("1", "true", "True", ""):
        tips.append("devmode_reported_off")
    return tips


def pasteback_block(state: dict) -> str:
    """Compact machine-readable block the user can paste back to Instinct."""
    rest = state.get("rest") or {}
    sdb = state.get("sdb") or {}
    lines = [
        f"tool=tizen-tv-termux",
        f"phone_ip={state.get('phone_ip', '')}",
        f"tv_ip={state.get('tv_ip', '')}",
        f"tcp8001={state.get('tcp', {}).get('8001')}",
        f"tcp8002={state.get('tcp', {}).get('8002')}",
        f"tcp26101={state.get('tcp', {}).get(str(state.get('port', 26101)))}",
        f"model={rest.get('model', '')}",
        f"tizen={rest.get('tizen_version', '')}",
        f"devmode={rest.get('developer_mode', '')}",
        f"dev_ip_on_tv={rest.get('developer_ip', '')}",
        f"sdb_connected={sdb.get('connected')}",
        f"sdb_stage={sdb.get('stage', '')}",
        f"sdb_error={sdb.get('error', '')[:160]}",
        f"device_id={sdb.get('device_id', '')}",
        f"duid={sdb.get('duid', '')}",
        f"apps={sdb.get('app_count')}",
    ]
    for verb, reply in (sdb.get("verbs") or {}).items():
        lines.append(f"verb[{verb}]={reply[:100]}")
    for key, value in (sdb.get("capability") or {}).items():
        lines.append(f"cap[{key}]={value}")
    return "\n".join(lines)
