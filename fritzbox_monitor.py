#!/usr/bin/env python3
"""Fritz!Box Network Monitor - Retrieves WAN, DHCP, and network info."""

from fritzconnection import FritzConnection
from fritzconnection.lib.fritzstatus import FritzStatus
import sys
import json
import time
from datetime import datetime


FRITZ_IP = "192.168.1.1"
FRITZ_USER = "weichelt"
FRITZ_PASSWORD = "equalis88"


def fmt_bytes(b):
    if b is None:
        return "N/A"
    for unit in ["B", "KB", "MB", "GB", "TB"]:
        if abs(b) < 1024:
            return f"{b:.2f} {unit}"
        b /= 1024
    return f"{b:.2f} PB"


def fmt_bitrate(bps):
    if bps is None:
        return "N/A"
    mbps = bps / 1_000_000
    return f"{mbps:.2f} Mbit/s"


def fmt_uptime(seconds):
    if seconds is None:
        return "N/A"
    d, r = divmod(seconds, 86400)
    h, r = divmod(r, 3600)
    m, s = divmod(r, 60)
    parts = []
    if d:
        parts.append(f"{int(d)}d")
    if h:
        parts.append(f"{int(h)}h")
    if m:
        parts.append(f"{int(m)}m")
    parts.append(f"{int(s)}s")
    return " ".join(parts)


def get_connection_info(fc):
    info = {}
    try:
        wan_common = fc.call_action("WANCommonIFC1", "GetCommonLinkProperties")
        info["access_type"] = wan_common.get("NewWANAccessType", "N/A")
        info["max_upload"] = wan_common.get("NewLayer1UpstreamMaxBitRate")
        info["max_download"] = wan_common.get("NewLayer1DownstreamMaxBitRate")
        info["physical_link"] = wan_common.get("NewPhysicalLinkStatus", "N/A")
    except Exception:
        pass

    try:
        addons = fc.call_action("WANCommonIFC1", "GetAddonInfos")
        info["current_upload_rate"] = addons.get("NewByteSendRate")
        info["current_download_rate"] = addons.get("NewByteReceiveRate")
        info["total_bytes_sent"] = addons.get("NewTotalBytesSent")
        info["total_bytes_received"] = addons.get("NewTotalBytesReceived")
        info["total_bytes_sent64"] = addons.get("NewX_AVM_DE_TotalBytesSent64")
        info["total_bytes_received64"] = addons.get("NewX_AVM_DE_TotalBytesReceived64")
        info["dns1"] = addons.get("NewDNSServer1", "N/A")
        info["dns2"] = addons.get("NewDNSServer2", "N/A")
    except Exception:
        pass

    return info


def get_wan_ip_info(fc):
    info = {}
    for service in ["WANIPConn1", "WANPPPConnection1"]:
        try:
            status = fc.call_action(service, "GetStatusInfo")
            info["connection_status"] = status.get("NewConnectionStatus", "N/A")
            info["uptime"] = status.get("NewUptime")
            info["last_error"] = status.get("NewLastConnectionError", "N/A")
            break
        except Exception:
            continue

    for service in ["WANIPConn1", "WANPPPConnection1"]:
        try:
            ip_info = fc.call_action(service, "GetExternalIPAddress")
            info["external_ip"] = ip_info.get("NewExternalIPAddress", "N/A")
            break
        except Exception:
            continue

    try:
        ipv6 = fc.call_action("WANIPConn1", "X_AVM_DE_GetExternalIPv6Address")
        info["external_ipv6"] = ipv6.get("NewExternalIPv6Address", "N/A")
    except Exception:
        info["external_ipv6"] = "N/A"

    return info


def get_dhcp_info(fc):
    info = {}
    try:
        dhcp = fc.call_action("LANHostConfigManagement1", "GetInfo")
        info["dhcp_enabled"] = dhcp.get("NewDHCPServerEnable")
        info["dhcp_configurable"] = dhcp.get("NewDHCPServerConfigurable")
        info["dhcp_relay"] = dhcp.get("NewDHCPRelay")
        info["ip_range_min"] = dhcp.get("NewMinAddress", "N/A")
        info["ip_range_max"] = dhcp.get("NewMaxAddress", "N/A")
        info["reserved_addresses"] = dhcp.get("NewReservedAddresses", "N/A")
        info["dns_servers"] = dhcp.get("NewDNSServers", "N/A")
        info["domain_name"] = dhcp.get("NewDomainName", "N/A")
        info["ip_routers"] = dhcp.get("NewIPRouters", "N/A")
        info["subnet_mask"] = dhcp.get("NewSubnetMask", "N/A")
    except Exception as e:
        info["error"] = str(e)
    return info


def get_hosts(fc):
    hosts = []
    try:
        count_resp = fc.call_action("Hosts1", "GetHostNumberOfEntries")
        count = count_resp.get("NewHostNumberOfEntries", 0)

        for i in range(count):
            try:
                host = fc.call_action("Hosts1", "GetGenericHostEntry", NewIndex=i)
                hosts.append({
                    "index": i,
                    "hostname": host.get("NewHostName", "Unknown"),
                    "ip": host.get("NewIPAddress", "N/A"),
                    "mac": host.get("NewMACAddress", "N/A"),
                    "active": host.get("NewActive", False),
                    "address_source": host.get("NewAddressSource", "N/A"),
                    "lease_time": host.get("NewLeaseTimeRemaining"),
                    "interface": host.get("NewInterfaceType", "N/A"),
                })
            except Exception:
                continue
    except Exception:
        pass
    return hosts


def get_device_info(fc):
    try:
        info = fc.call_action("DeviceInfo1", "GetInfo")
        return {
            "model": info.get("NewModelName", "N/A"),
            "firmware": info.get("NewSoftwareVersion", "N/A"),
            "uptime": info.get("NewUpTime"),
        }
    except Exception:
        return {}


def get_wan_capacity(fc):
    capacity = {}
    try:
        wan_common = fc.call_action("WANCommonIFC1", "GetCommonLinkProperties")
        capacity["access_type"] = wan_common.get("NewWANAccessType", "N/A")
        capacity["max_upload_bps"] = wan_common.get("NewLayer1UpstreamMaxBitRate")
        capacity["max_download_bps"] = wan_common.get("NewLayer1DownstreamMaxBitRate")
        capacity["link_status"] = wan_common.get("NewPhysicalLinkStatus", "N/A")
    except Exception:
        pass

    try:
        addons = fc.call_action("WANCommonIFC1", "GetAddonInfos")
        capacity["current_upload_bps"] = addons.get("NewByteSendRate")
        capacity["current_download_bps"] = addons.get("NewByteReceiveRate")
    except Exception:
        pass

    try:
        sent = fc.call_action("WANCommonIFC1", "GetTotalBytesSent")
        capacity["total_bytes_sent"] = sent.get("NewTotalBytesSent")
    except Exception:
        pass

    try:
        recv = fc.call_action("WANCommonIFC1", "GetTotalBytesReceived")
        capacity["total_bytes_received"] = recv.get("NewTotalBytesReceived")
    except Exception:
        pass

    return capacity


def collect_all(fc):
    data = {
        "timestamp": datetime.now().isoformat(),
        "device": get_device_info(fc),
        "connection": get_connection_info(fc),
        "wan_ip": get_wan_ip_info(fc),
        "dhcp": get_dhcp_info(fc),
        "hosts": get_hosts(fc),
    }
    return data


def print_dashboard(data):
    dev = data.get("device", {})
    conn = data.get("connection", {})
    wan = data.get("wan_ip", {})
    dhcp = data.get("dhcp", {})
    hosts = data.get("hosts", [])

    print("=" * 60)
    print("  FRITZ!BOX NETWORK MONITOR")
    print("=" * 60)

    print("\n[DEVICE]")
    print(f"  Model:    {dev.get('model', 'N/A')}")
    print(f"  Firmware: {dev.get('firmware', 'N/A')}")
    print(f"  Uptime:   {fmt_uptime(dev.get('uptime'))}")

    print("\n[WAN CONNECTION]")
    print(f"  Status:         {conn.get('physical_link', 'N/A')}")
    print(f"  Access Type:    {conn.get('access_type', 'N/A')}")
    print(f"  Max Upload:     {fmt_bitrate(conn.get('max_upload'))}")
    print(f"  Max Download:   {fmt_bitrate(conn.get('max_download'))}")
    print(f"  Upload Rate:    {fmt_bytes(conn.get('current_upload_rate'))}/s")
    print(f"  Download Rate:  {fmt_bytes(conn.get('current_download_rate'))}/s")

    sent = conn.get("total_bytes_sent64") or conn.get("total_bytes_sent")
    recv = conn.get("total_bytes_received64") or conn.get("total_bytes_received")
    print(f"  Total Sent:     {fmt_bytes(int(sent)) if sent else 'N/A'}")
    print(f"  Total Received: {fmt_bytes(int(recv)) if recv else 'N/A'}")

    print("\n[EXTERNAL IP]")
    print(f"  IPv4: {wan.get('external_ip', 'N/A')}")
    print(f"  IPv6: {wan.get('external_ipv6', 'N/A')}")
    print(f"  Connection: {wan.get('connection_status', 'N/A')}")
    print(f"  Uptime:     {fmt_uptime(wan.get('uptime'))}")
    print(f"  DNS:        {conn.get('dns1', 'N/A')}, {conn.get('dns2', 'N/A')}")

    print("\n[DHCP SERVER]")
    print(f"  Enabled:      {dhcp.get('dhcp_enabled', 'N/A')}")
    print(f"  IP Range:     {dhcp.get('ip_range_min', 'N/A')} - {dhcp.get('ip_range_max', 'N/A')}")
    print(f"  Router:       {dhcp.get('ip_routers', 'N/A')}")
    print(f"  Subnet Mask:  {dhcp.get('subnet_mask', 'N/A')}")
    print(f"  DNS Servers:  {dhcp.get('dns_servers', 'N/A')}")
    print(f"  Domain:       {dhcp.get('domain_name', 'N/A')}")
    reserved = dhcp.get("reserved_addresses", "N/A")
    if reserved and reserved != "N/A":
        print(f"  Reserved:     {reserved}")

    active_hosts = [h for h in hosts if h.get("active")]
    inactive_hosts = [h for h in hosts if not h.get("active")]

    print(f"\n[DHCP HOSTS] ({len(active_hosts)} active / {len(hosts)} total)")
    print(f"  {'Hostname':<25} {'IP Address':<16} {'MAC':<18} {'Source':<8} {'Lease':<10} {'Interface'}")
    print(f"  {'-'*25} {'-'*16} {'-'*18} {'-'*8} {'-'*10} {'-'*10}")

    for h in sorted(hosts, key=lambda x: (not x["active"], x.get("hostname", ""))):
        marker = "*" if h["active"] else " "
        lease = fmt_uptime(h["lease_time"]) if h.get("lease_time") and h["lease_time"] > 0 else "-"
        print(f"  {marker}{h['hostname']:<24} {h['ip']:<16} {h['mac']:<18} {h['address_source']:<8} {lease:<10} {h['interface']}")

    print("\n" + "=" * 60)


def monitor_loop(fc, interval=5):
    try:
        while True:
            data = collect_all(fc)
            print("\033[2J\033[H")
            print_dashboard(data)
            print(f"\n  Refreshing every {interval}s | Ctrl+C to exit")
            time.sleep(interval)
    except KeyboardInterrupt:
        print("\nStopped.")


def main():
    import argparse
    parser = argparse.ArgumentParser(description="Fritz!Box Network Monitor")
    parser.add_argument("--ip", default=FRITZ_IP, help="Fritz!Box IP address")
    parser.add_argument("--user", default=FRITZ_USER, help="Username")
    parser.add_argument("--password", default=FRITZ_PASSWORD, help="Password")
    parser.add_argument("--json", action="store_true", help="Output as JSON")
    parser.add_argument("--loop", action="store_true", help="Continuous monitoring")
    parser.add_argument("--interval", type=int, default=5, help="Refresh interval (seconds)")
    args = parser.parse_args()

    try:
        fc = FritzConnection(address=args.ip, user=args.user, password=args.password)
    except Exception as e:
        print(f"Error connecting to Fritz!Box at {args.ip}: {e}", file=sys.stderr)
        sys.exit(1)

    if args.json:
        data = collect_all(fc)
        print(json.dumps(data, indent=2, default=str))
    elif args.loop:
        monitor_loop(fc, args.interval)
    else:
        data = collect_all(fc)
        print_dashboard(data)


if __name__ == "__main__":
    main()
