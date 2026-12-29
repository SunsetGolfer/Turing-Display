# Fritz!Box data source - shared connection and cached data
# Fast (every 2s): WAN rates only
# Slow (every 60s): IP, DHCP, hosts, status
# Version: 1.2.0 - 2026-03-20

import threading
import time
from fritzconnection import FritzConnection

import library.config as config

FRITZ_IP = config.CONFIG_DATA["config"].get("FRITZ_IP", "192.168.1.1")
FRITZ_USER = config.CONFIG_DATA["config"].get("FRITZ_USER", "")
FRITZ_PASSWORD = config.CONFIG_DATA["config"].get("FRITZ_PASSWORD", "")

_cache = {}
_cache_lock = threading.Lock()
_fc = None
_last_fast_fetch = 0
_last_slow_fetch = 0
_cycle_count = 0
SLOW_FETCH_CYCLES = 30  # 30 cycles * 2s = 60s


def _get_fc():
    global _fc
    if _fc is None:
        _fc = FritzConnection(address=FRITZ_IP, user=FRITZ_USER, password=FRITZ_PASSWORD)
    return _fc


def _fetch_fast(fc):
    """Fetch fast-changing data: rates and totals."""
    data = {}
    addon = fc.call_action("WANCommonIFC1", "GetAddonInfos")
    data["rate_up"] = addon.get("NewByteSendRate", 0)
    data["rate_down"] = addon.get("NewByteReceiveRate", 0)
    data["total_sent"] = addon.get("NewX_AVM_DE_TotalBytesSent64") or addon.get("NewTotalBytesSent", 0)
    data["total_recv"] = addon.get("NewX_AVM_DE_TotalBytesReceived64") or addon.get("NewTotalBytesReceived", 0)
    return data


def _fetch_slow(fc):
    """Fetch slow-changing data: IP, DHCP, WAN info, hosts."""
    data = {}
    
    # WAN link
    wan = fc.call_action("WANCommonIFC1", "GetCommonLinkProperties")
    data["access_type"] = wan.get("NewWANAccessType", "?")
    data["max_up"] = wan.get("NewLayer1UpstreamMaxBitRate", 0)
    data["max_down"] = wan.get("NewLayer1DownstreamMaxBitRate", 0)
    data["link_status"] = wan.get("NewPhysicalLinkStatus", "?")

    # DNS
    addon = fc.call_action("WANCommonIFC1", "GetAddonInfos")
    data["dns1"] = addon.get("NewDNSServer1", "")

    # External IP
    ext_ip = "?"
    for svc in ["WANIPConn1", "WANPPPConnection1"]:
        try:
            ext_ip = fc.call_action(svc, "GetExternalIPAddress").get("NewExternalIPAddress", "?")
            break
        except Exception:
            continue
    data["ext_ip"] = ext_ip

    # WAN status
    try:
        st = fc.call_action("WANIPConn1", "GetStatusInfo")
        data["wan_status"] = st.get("NewConnectionStatus", "?")
        data["wan_uptime"] = st.get("NewUptime")
    except Exception:
        data["wan_status"] = "?"
        data["wan_uptime"] = None

    # DHCP
    dhcp = fc.call_action("LANHostConfigManagement1", "GetInfo")
    data["dhcp_enabled"] = dhcp.get("NewDHCPServerEnable", False)
    data["dhcp_min"] = dhcp.get("NewMinAddress", "")
    data["dhcp_max"] = dhcp.get("NewMaxAddress", "")
    data["router_ip"] = dhcp.get("NewIPRouters", "")

    # Hosts
    try:
        cnt = fc.call_action("Hosts1", "GetHostNumberOfEntries").get("NewHostNumberOfEntries", 0)
        data["host_count"] = cnt
        active = 0
        dhcp_count = 0
        static_count = 0
        for i in range(min(cnt, 300)):
            try:
                h = fc.call_action("Hosts1", "GetGenericHostEntry", NewIndex=i)
                if h.get("NewActive"):
                    active += 1
                    if h.get("NewAddressSource") == "DHCP":
                        dhcp_count += 1
                    else:
                        static_count += 1
            except Exception:
                continue
        data["active_hosts"] = active
        data["dhcp_count"] = dhcp_count
        data["static_count"] = static_count
    except Exception:
        pass

    return data


def _ensure_fresh():
    """Fetch data from Fritz!Box. Fast data every call, slow data every N cycles."""
    global _last_fast_fetch, _last_slow_fetch, _cache, _cycle_count
    now = time.time()
    
    with _cache_lock:
        data = {}
        try:
            fc = _get_fc()
            
            # Fast data: fetch every time (rate limited to 0.5s)
            if now - _last_fast_fetch >= 0.5:
                data.update(_fetch_fast(fc))
                _last_fast_fetch = now
            
            # Slow data: fetch every N cycles
            _cycle_count += 1
            if _cycle_count >= SLOW_FETCH_CYCLES or "ext_ip" not in _cache:
                _cycle_count = 0
                data.update(_fetch_slow(fc))
                _last_slow_fetch = now

        except Exception as e:
            data["error"] = str(e)

        _cache.update(data)


def get(key, default=None):
    _ensure_fresh()
    with _cache_lock:
        return _cache.get(key, default)


def fmt_bytes(b):
    if not b:
        return "0 B"
    b = int(b)
    for unit in ["B", "KB", "MB", "GB", "TB"]:
        if abs(b) < 1024:
            return f"{b:.1f} {unit}"
        b /= 1024
    return f"{b:.1f} PB"


def fmt_rate(bps):
    if not bps:
        return "0 B/s"
    bps = int(bps)
    for unit in ["B/s", "KB/s", "MB/s"]:
        if abs(bps) < 1024:
            return f"{bps:.0f} {unit}"
        bps /= 1024
    return f"{bps:.1f} GB/s"


def fmt_uptime(seconds):
    if not seconds:
        return "--"
    s = int(seconds)
    d, r = divmod(s, 86400)
    h, r = divmod(r, 3600)
    m, _ = divmod(r, 60)
    if d > 0:
        return f"{d}d {h}h {m}m"
    if h > 0:
        return f"{h}h {m}m"
    return f"{m}m"


def fmt_mbps(bps):
    if not bps:
        return "0"
    return f"{int(bps) / 1_000_000:.1f}"
