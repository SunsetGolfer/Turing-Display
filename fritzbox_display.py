#!/usr/bin/env python3
"""Fritz!Box Monitor for Turing Smart Screen - Landscape 480x320.
Version: 1.1.0 - 2026-03-20
"""

import os
import signal
import sys
import time
import math
from datetime import datetime

from PIL import Image, ImageDraw, ImageFont
from fritzconnection import FritzConnection

# Display config
COM_PORT = "AUTO"
REVISION = "A"
REFRESH_INTERVAL = 2
FRITZ_IP = "192.168.1.1"
FRITZ_USER = "weichelt"
FRITZ_PASSWORD = "equalis88"

W, H = 480, 320

FONT_DIR = "res/fonts"
FONT_REG = f"{FONT_DIR}/roboto/Roboto-Regular.ttf"
FONT_BOLD = f"{FONT_DIR}/roboto/Roboto-Bold.ttf"
FONT_LIGHT = f"{FONT_DIR}/roboto/Roboto-Light.ttf"
FONT_MONO = f"{FONT_DIR}/roboto-mono/RobotoMono-Regular.ttf"
FONT_MONOB = f"{FONT_DIR}/roboto-mono/RobotoMono-Bold.ttf"

COLOR_BG = (18, 18, 24)
COLOR_PANEL = (28, 28, 38)
COLOR_HEADER = (35, 35, 50)
COLOR_ACCENT = (0, 180, 255)
COLOR_ACCENT2 = (0, 255, 170)
COLOR_TEXT = (220, 220, 230)
COLOR_DIM = (120, 120, 140)
COLOR_UP = (0, 200, 120)
COLOR_DOWN = (0, 150, 255)
COLOR_WARN = (255, 180, 40)
COLOR_ERR = (255, 60, 60)
COLOR_WHITE = (255, 255, 255)
COLOR_BAR_BG = (40, 40, 55)
COLOR_GREEN = (0, 220, 100)

stop = False


def sighandler(signum, frame):
    global stop
    stop = True


def fmt_bytes(b):
    if b is None:
        return "    0 B"
    for unit in ["B", "KB", "MB", "GB", "TB"]:
        if abs(b) < 1024:
            return f"{b:>6.1f} {unit}"
        b /= 1024
    return f"{b:>6.1f} PB"


def fmt_bitrate_mbps(bps):
    if bps is None:
        return "0"
    return f"{bps / 1_000_000:.1f}"


def fmt_rate(bps):
    if bps is None or bps == 0:
        return "    0 B/s"
    for unit in ["B/s", "KB/s", "MB/s"]:
        if abs(bps) < 1024:
            return f"{bps:>6.0f} {unit}"
        bps /= 1024
    return f"{bps:>6.1f} GB/s"


def fmt_uptime_short(seconds):
    if not seconds:
        return "--"
    d, r = divmod(int(seconds), 86400)
    h, r = divmod(r, 3600)
    m, _ = divmod(r, 60)
    if d > 0:
        return f"{d}d {h}h"
    if h > 0:
        return f"{h}h {m}m"
    return f"{m}m"


def fetch_data(fc):
    data = {"ts": datetime.now(), "error": None}
    try:
        # Device info
        dev = fc.call_action("DeviceInfo1", "GetInfo")
        data["model"] = dev.get("NewModelName", "?")
        data["fw"] = dev.get("NewSoftwareVersion", "?")
        data["uptime"] = dev.get("NewUpTime")

        # WAN capacity
        wan = fc.call_action("WANCommonIFC1", "GetCommonLinkProperties")
        data["access_type"] = wan.get("NewWANAccessType", "?")
        data["max_up"] = wan.get("NewLayer1UpstreamMaxBitRate")
        data["max_down"] = wan.get("NewLayer1DownstreamMaxBitRate")
        data["link"] = wan.get("NewPhysicalLinkStatus", "?")

        # Current rates
        addon = fc.call_action("WANCommonIFC1", "GetAddonInfos")
        data["rate_up"] = addon.get("NewByteSendRate", 0)
        data["rate_down"] = addon.get("NewByteReceiveRate", 0)
        data["total_sent"] = addon.get("NewX_AVM_DE_TotalBytesSent64") or addon.get("NewTotalBytesSent")
        data["total_recv"] = addon.get("NewX_AVM_DE_TotalBytesReceived64") or addon.get("NewTotalBytesReceived")
        data["dns1"] = addon.get("NewDNSServer1", "")

        # External IP
        for svc in ["WANIPConn1", "WANPPPConnection1"]:
            try:
                ip = fc.call_action(svc, "GetExternalIPAddress")
                data["ext_ip"] = ip.get("NewExternalIPAddress", "?")
                break
            except Exception:
                continue

        try:
            st = fc.call_action("WANIPConn1", "GetStatusInfo")
            data["wan_uptime"] = st.get("NewUptime")
            data["wan_status"] = st.get("NewConnectionStatus", "?")
        except Exception:
            data["wan_status"] = "?"

        try:
            ipv6 = fc.call_action("WANIPConn1", "X_AVM_DE_GetExternalIPv6Address")
            data["ext_ipv6"] = ipv6.get("NewExternalIPv6Address", "")
        except Exception:
            data["ext_ipv6"] = ""

        # DHCP
        dhcp = fc.call_action("LANHostConfigManagement1", "GetInfo")
        data["dhcp_on"] = dhcp.get("NewDHCPServerEnable", False)
        data["dhcp_min"] = dhcp.get("NewMinAddress", "")
        data["dhcp_max"] = dhcp.get("NewMaxAddress", "")
        data["router_ip"] = dhcp.get("NewIPRouters", "")
        data["subnet"] = dhcp.get("NewSubnetMask", "")

        # Hosts
        cnt = fc.call_action("Hosts1", "GetHostNumberOfEntries").get("NewHostNumberOfEntries", 0)
        data["host_count"] = cnt
        active = []
        dhcp_hosts = []
        for i in range(min(cnt, 300)):
            try:
                h = fc.call_action("Hosts1", "GetGenericHostEntry", NewIndex=i)
                if h.get("NewActive"):
                    host_info = {
                        "name": h.get("NewHostName", "?")[:20],
                        "ip": h.get("NewIPAddress", ""),
                        "iface": h.get("NewInterfaceType", ""),
                        "mac": h.get("NewMACAddress", ""),
                        "lease_time": h.get("NewLeaseTimeRemaining", 0),
                        "dhcp": h.get("NewAddressSource", "") == "DHCP",
                    }
                    active.append(host_info)
                    if host_info["dhcp"]:
                        dhcp_hosts.append(host_info)
            except Exception:
                continue
        data["active_hosts"] = active
        data["active_count"] = len(active)
        # Sort DHCP hosts by lease time remaining (shortest = most recent)
        dhcp_hosts.sort(key=lambda x: x.get("lease_time", 0))
        data["dhcp_hosts"] = dhcp_hosts[:3]  # Last 3 DHCP requests

    except Exception as e:
        data["error"] = str(e)

    return data


def draw_rounded_rect(draw, xy, radius, fill):
    x0, y0, x1, y1 = xy
    draw.rectangle([x0 + radius, y0, x1 - radius, y1], fill=fill)
    draw.rectangle([x0, y0 + radius, x1, y1 - radius], fill=fill)
    draw.pieslice([x0, y0, x0 + 2 * radius, y0 + 2 * radius], 180, 270, fill=fill)
    draw.pieslice([x1 - 2 * radius, y0, x1, y0 + 2 * radius], 270, 360, fill=fill)
    draw.pieslice([x0, y1 - 2 * radius, x0 + 2 * radius, y1], 90, 180, fill=fill)
    draw.pieslice([x1 - 2 * radius, y1 - 2 * radius, x1, y1], 0, 90, fill=fill)


def draw_bar(draw, x, y, w, h, pct, color, bg_color=COLOR_BAR_BG):
    draw.rectangle([x, y, x + w, y + h], fill=bg_color)
    fw = int(w * min(pct, 100) / 100)
    if fw > 0:
        draw.rectangle([x, y, x + fw, y + h], fill=color)


def render(data):
    img = Image.new("RGB", (W, H), COLOR_BG)
    draw = ImageDraw.Draw(img)

    # Fonts
    f_title = ImageFont.truetype(FONT_BOLD, 16)
    f_label = ImageFont.truetype(FONT_REG, 11)
    f_value = ImageFont.truetype(FONT_BOLD, 14)
    f_big = ImageFont.truetype(FONT_BOLD, 22)
    f_small = ImageFont.truetype(FONT_LIGHT, 10)
    f_mono = ImageFont.truetype(FONT_MONO, 10)
    f_huge = ImageFont.truetype(FONT_BOLD, 28)

    # ── Header bar ──
    draw_rounded_rect(draw, (0, 0, W - 1, 32), 0, COLOR_HEADER)
    draw.text((12, 8), "FRITZ!BOX", font=f_title, fill=COLOR_ACCENT)
    model = data.get("model", "?")
    draw.text((130, 9), model, font=f_label, fill=COLOR_DIM)
    ts = data.get("ts", datetime.now())
    time_str = ts.strftime("%H:%M:%S")
    draw.text((W - 80, 8), time_str, font=f_value, fill=COLOR_TEXT)

    link = data.get("link", "?")
    link_color = COLOR_GREEN if link == "Up" else COLOR_ERR
    draw.text((W - 140, 10), f"●", font=f_label, fill=link_color)
    draw.text((W - 128, 9), link, font=f_label, fill=link_color)

    # ── Error state ──
    if data.get("error"):
        draw.text((10, 100), f"Connection Error:", font=f_value, fill=COLOR_ERR)
        draw.text((10, 120), data["error"][:50], font=f_small, fill=COLOR_DIM)
        return img

    # ── LEFT COLUMN: WAN Speed ──
    col1_x = 8
    col1_w = 232

    # Panel background
    draw_rounded_rect(draw, (col1_x, 38, col1_x + col1_w, 178), 8, COLOR_PANEL)

    # Section header
    draw.text((col1_x + 10, 42), "WAN CONNECTION", font=f_label, fill=COLOR_ACCENT)
    acc = data.get("access_type", "?")
    draw.text((col1_x + 150, 42), acc, font=f_label, fill=COLOR_DIM)

    # Upload bar
    max_up = data.get("max_up", 0) or 0
    rate_up = data.get("rate_up", 0) or 0
    up_pct = (rate_up / (max_up / 8)) * 100 if max_up > 0 else 0
    draw.text((col1_x + 10, 58), "UP", font=f_label, fill=COLOR_UP)
    draw_bar(draw, col1_x + 32, 60, col1_w - 80, 10, up_pct, COLOR_UP)
    draw.text((col1_x + 32 + col1_w - 75, 57), fmt_rate(rate_up), font=f_mono, fill=COLOR_UP)
    draw.text((col1_x + 10, 74), f"{fmt_bitrate_mbps(max_up)} Mbit/s max", font=f_small, fill=COLOR_DIM)

    # Download bar
    max_down = data.get("max_down", 0) or 0
    rate_down = data.get("rate_down", 0) or 0
    down_pct = (rate_down / (max_down / 8)) * 100 if max_down > 0 else 0
    draw.text((col1_x + 10, 92), "DN", font=f_label, fill=COLOR_DOWN)
    draw_bar(draw, col1_x + 32, 94, col1_w - 80, 10, down_pct, COLOR_DOWN)
    draw.text((col1_x + 32 + col1_w - 75, 91), fmt_rate(rate_down), font=f_mono, fill=COLOR_DOWN)
    draw.text((col1_x + 10, 108), f"{fmt_bitrate_mbps(max_down)} Mbit/s max", font=f_small, fill=COLOR_DIM)

    # Totals
    ts_b = data.get("total_sent", 0)
    tr_b = data.get("total_recv", 0)
    draw.text((col1_x + 10, 126), "Sent:", font=f_label, fill=COLOR_DIM)
    draw.text((col1_x + 48, 126), fmt_bytes(int(ts_b)) if ts_b else "N/A", font=f_mono, fill=COLOR_TEXT)
    draw.text((col1_x + 10, 142), "Recv:", font=f_label, fill=COLOR_DIM)
    draw.text((col1_x + 48, 142), fmt_bytes(int(tr_b)) if tr_b else "N/A", font=f_mono, fill=COLOR_TEXT)

    # Uptime
    wup = data.get("wan_uptime")
    draw.text((col1_x + 140, 126), "Uptime:", font=f_label, fill=COLOR_DIM)
    draw.text((col1_x + 185, 126), fmt_uptime_short(wup), font=f_mono, fill=COLOR_TEXT)
    draw.text((col1_x + 140, 142), "Box:", font=f_label, fill=COLOR_DIM)
    draw.text((col1_x + 172, 142), fmt_uptime_short(data.get("uptime")), font=f_mono, fill=COLOR_TEXT)

    # Firmware
    draw.text((col1_x + 10, 158), f"FW: {data.get('fw', '?')}", font=f_small, fill=COLOR_DIM)

    # ── RIGHT COLUMN: External IP ──
    col2_x = 248
    col2_w = 224

    draw_rounded_rect(draw, (col2_x, 38, col2_x + col2_w, 100), 8, COLOR_PANEL)
    draw.text((col2_x + 10, 42), "EXTERNAL IP", font=f_label, fill=COLOR_ACCENT)
    draw.text((col2_x + 10, 58), data.get("ext_ip", "?"), font=f_value, fill=COLOR_WHITE)
    ipv6 = data.get("ext_ipv6", "")
    if ipv6:
        draw.text((col2_x + 10, 76), ipv6[:30], font=f_mono, fill=COLOR_DIM)
    draw.text((col2_x + 10, 90), f"DNS: {data.get('dns1', '')}", font=f_mono, fill=COLOR_DIM)

    # ── DHCP Panel ──
    draw_rounded_rect(draw, (col2_x, 106, col2_x + col2_w, 178), 8, COLOR_PANEL)
    draw.text((col2_x + 10, 110), "DHCP SERVER", font=f_label, fill=COLOR_ACCENT)
    dhcp_color = COLOR_GREEN if data.get("dhcp_on") else COLOR_ERR
    dhcp_txt = "ON" if data.get("dhcp_on") else "OFF"
    draw.text((col2_x + 120, 110), dhcp_txt, font=f_label, fill=dhcp_color)
    draw.text((col2_x + 10, 126), f"Range: {data.get('dhcp_min', '?')} - {data.get('dhcp_max', '?')}", font=f_mono, fill=COLOR_TEXT)
    draw.text((col2_x + 10, 140), f"Router: {data.get('router_ip', '?')}", font=f_mono, fill=COLOR_TEXT)
    draw.text((col2_x + 10, 154), f"Mask:   {data.get('subnet', '?')}", font=f_mono, fill=COLOR_DIM)

    # ── Recent DHCP Requests Panel ──
    dhcp_req_y = 186
    draw_rounded_rect(draw, (col2_x, dhcp_req_y, col2_x + col2_w, H - 1), 8, COLOR_PANEL)
    draw.text((col2_x + 10, dhcp_req_y + 4), "RECENT DHCP", font=f_label, fill=COLOR_ACCENT)
    
    dhcp_hosts = data.get("dhcp_hosts", [])
    row_h = 14
    for i, host in enumerate(dhcp_hosts[:3]):
        row_y = dhcp_req_y + 20 + i * row_h
        name = host.get("name", "?")[:12]
        ip = host.get("ip", "?")
        iface = host.get("iface", "")
        iface_short = "WiFi" if "802.11" in iface else ("Eth" if "Ethernet" in iface else iface[:4])
        lease = host.get("lease_time", 0)
        lease_str = f"{lease}s" if lease < 3600 else f"{lease // 3600}h"
        draw.text((col2_x + 10, row_y), name, font=f_mono, fill=COLOR_TEXT)
        draw.text((col2_x + 100, row_y), ip, font=f_mono, fill=COLOR_DIM)
        iface_color = COLOR_ACCENT if "802.11" in iface else COLOR_ACCENT2
        draw.text((col2_x + 185, row_y), iface_short, font=f_mono, fill=iface_color)
        draw.text((col2_x + 200, row_y), lease_str, font=f_mono, fill=COLOR_DIM)

    # ── BOTTOM: Active Hosts (left side only) ──
    bottom_y = 186
    draw_rounded_rect(draw, (col1_x, bottom_y, col1_x + col1_w, H - 1), 8, COLOR_PANEL)

    ac = data.get("active_count", 0)
    tc = data.get("host_count", 0)
    draw.text((col1_x + 12, bottom_y + 4), "ACTIVE HOSTS", font=f_label, fill=COLOR_ACCENT)
    draw.text((col1_x + 130, bottom_y + 4), f"{ac} / {tc}", font=f_label, fill=COLOR_WARN if ac > 50 else COLOR_GREEN)

    # Column headers
    hdr_y = bottom_y + 20
    draw.text((col1_x + 12, hdr_y), "HOSTNAME", font=f_small, fill=COLOR_DIM)
    draw.text((col1_x + 140, hdr_y), "IP ADDRESS", font=f_small, fill=COLOR_DIM)

    # Host list - fit as many as possible
    row_h = 13
    max_rows = (H - bottom_y - 38) // row_h
    hosts = data.get("active_hosts", [])

    # Sort: WiFi first, then Ethernet, then others
    def sort_key(h):
        iface = h.get("iface", "")
        if "802.11" in iface:
            return (0, h["name"])
        elif "Ethernet" in iface:
            return (1, h["name"])
        return (2, h["name"])

    hosts_sorted = sorted(hosts, key=sort_key)

    for i, h in enumerate(hosts_sorted[:max_rows]):
        row_y = hdr_y + 14 + i * row_h
        name = h["name"][:18]  # Truncate to fit within left column
        ip = h.get("ip", "")[:15]  # Truncate IP if needed

        # Truncate on overflow
        if row_y + row_h > H - 4:
            remaining = len(hosts_sorted) - i
            if remaining > 0:
                draw.text((col1_x + 12, row_y), f"... +{remaining} more", font=f_small, fill=COLOR_DIM)
            break

        draw.text((col1_x + 12, row_y), name, font=f_mono, fill=COLOR_TEXT)
        draw.text((col1_x + 140, row_y), ip, font=f_mono, fill=COLOR_DIM)

    return img


def run_simulated():
    """Run with simulated display, saving to screencap.png."""
    print("Running in SIMULATED mode - see screencap.png")
    try:
        fc = FritzConnection(address=FRITZ_IP, user=FRITZ_USER, password=FRITZ_PASSWORD)
    except Exception as e:
        print(f"Cannot connect to Fritz!Box: {e}")
        sys.exit(1)

    while not stop:
        data = fetch_data(fc)
        img = render(data)
        img.save("screencap.png", "PNG")
        time.sleep(REFRESH_INTERVAL)
    print("Stopped.")


def run_lcd():
    """Run on real Turing Smart Screen."""
    from library.lcd.lcd_comm_rev_a import LcdCommRevA
    from library.lcd.lcd_comm_rev_b import LcdCommRevB
    from library.lcd.lcd_comm_rev_c import LcdCommRevC
    from library.lcd.lcd_comm_rev_d import LcdCommRevD
    from library.lcd.lcd_simulated import LcdSimulated
    from library.lcd.lcd_comm import Orientation
    from library.log import logger

    if REVISION == "A":
        lcd = LcdCommRevA(com_port=COM_PORT, display_width=320, display_height=480)
    elif REVISION == "B":
        lcd = LcdCommRevB(com_port=COM_PORT)
    elif REVISION == "C":
        lcd = LcdCommRevC(com_port=COM_PORT)
    elif REVISION == "D":
        lcd = LcdCommRevD(com_port=COM_PORT)
    elif REVISION == "SIMU":
        lcd = LcdSimulated(display_width=320, display_height=480)
    else:
        print(f"Unknown revision: {REVISION}")
        sys.exit(1)

    lcd.Reset()
    lcd.InitializeComm()
    lcd.SetBrightness(level=20)
    lcd.SetOrientation(orientation=Orientation.LANDSCAPE)

    try:
        fc = FritzConnection(address=FRITZ_IP, user=FRITZ_USER, password=FRITZ_PASSWORD)
    except Exception as e:
        print(f"Cannot connect to Fritz!Box: {e}")
        sys.exit(1)

    print(f"Fritz!Box Display running ({REFRESH_INTERVAL}s refresh). Ctrl+C to stop.")

    while not stop:
        t0 = time.perf_counter()
        data = fetch_data(fc)
        img = render(data)
        lcd.DisplayPILImage(img, 0, 0)
        elapsed = time.perf_counter() - t0
        sleep_time = max(0.1, REFRESH_INTERVAL - elapsed)
        time.sleep(sleep_time)

    lcd.closeSerial()
    print("Stopped.")


if __name__ == "__main__":
    signal.signal(signal.SIGINT, sighandler)
    signal.signal(signal.SIGTERM, sighandler)
    if os.name == "posix":
        signal.signal(signal.SIGQUIT, sighandler)

    import argparse
    parser = argparse.ArgumentParser(description="Fritz!Box Turing Display")
    parser.add_argument("--simu", action="store_true", help="Simulated mode (saves to screencap.png)")
    parser.add_argument("--ip", default=FRITZ_IP)
    parser.add_argument("--user", default=FRITZ_USER)
    parser.add_argument("--password", default=FRITZ_PASSWORD)
    parser.add_argument("--interval", type=int, default=REFRESH_INTERVAL)
    parser.add_argument("--revision", default=REVISION)
    parser.add_argument("--port", default=COM_PORT)
    args = parser.parse_args()

    FRITZ_IP = args.ip
    FRITZ_USER = args.user
    FRITZ_PASSWORD = args.password
    REFRESH_INTERVAL = args.interval
    REVISION = args.revision
    COM_PORT = args.port

    if args.simu:
        run_simulated()
    else:
        run_lcd()
