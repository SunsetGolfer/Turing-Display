#!/usr/bin/env python3
"""Fritz!Box + BHKW Monitor for Turing Smart Screen - Landscape 480x320.

Two data sources:
  * Fritz!Box (192.168.178.1): actual WAN traffic (rates, totals, line usage)
    System / host data of the Fritz!Box is parked (PARK_FRITZ_SYSTEM).
  * MQTT broker (192.168.1.3): BHKW values (RPM, flow/return temperatures, ...)

Version: 2.0.0 - 2026-12-29
"""

import json
import os
import signal
import sys
import threading
import time
from datetime import datetime

from PIL import Image, ImageDraw, ImageFont

try:
    from fritzconnection import FritzConnection
except ImportError:  # Fritz!Box part is optional (display still runs with MQTT only)
    FritzConnection = None

# ── Display config ──────────────────────────────────────────────
COM_PORT = "AUTO"
REVISION = "A"
REFRESH_INTERVAL = 2

# ── Fritz!Box (WAN usage) ───────────────────────────────────────
FRITZ_IP = "192.168.1.1"
FRITZ_USER = "weichelt"
FRITZ_PASSWORD = "equalis88"
FRITZ_TIMEOUT = 4  # seconds per API call

# System / host / DHCP data of the Fritz!Box is parked for now.
PARK_FRITZ_SYSTEM = True

# ── MQTT (BHKW values) ──────────────────────────────────────────
MQTT_HOST = "192.168.1.3"
MQTT_PORT = 1883
MQTT_STALE_TIMEOUT = 300  # 5 minutes
MQTT_USER = "mqtt"
MQTT_PASSWORD = "mqtt4all"
MQTT_TLS = False
MQTT_TOPIC_BASE = "bhkw"          # BHKW topics are bhkw/<key>
MQTT_RAW_TOPIC = "bhkw/#"         # wildcard for the complete BHKW stream
MQTT_KEEPALIVE = 30
MQTT_RECONNECT_DELAY = 5

# How a BHKW value is picked up from the MQTT stream:
#   key -> list of (topic, path) pairs; path = dot separated keys inside JSON
#   None as path = whole payload is the value (plain number/text)
# The topic list is tried in order: dedicated topic first, then the aggregate
# stream (bhkw/#: {"MomoRpm": 2311, ...}).
BHKW_FIELDS = [
    ("rpm", ["rpm_ist", "MomoRpm", "ZeusRpm", "Drehzahl", "RPM"], "u/min"),
    ("t_flow", ["vorlauf_hk1_ist", "T_VL_BHKW", "T_InletHK1", "T_Vorlauf", "VL"], "°C"),
    ("t_return", ["ruecklauf_hk1", "T_RL_BHKW", "T_OutletHK1", "T_Ruecklauf", "RL"], "°C"),
    ("t_return2", ["ruecklauf_hk2"], "°C"),
    ("t_flow2", ["vorlauf_hk2"], "°C"),
    ("t_outside", ["temp_aussen", "T_Extern"], "°C"),
    ("t_ww", ["temp_sp1", "T_SP1_WW"], "°C"),
    ("t_sp2", ["temp_sp2", "T_SP2_mitte"], "°C"),
    ("t_sp3", ["temp_sp3", "T_SP3_unten"], "°C"),
    ("energy_el", ["energie_el_kwh"], "kWh"),
    ("hours", ["betriebsstunden_h"], "h"),
    ("t_engine", ["kuehlfluessigkeit_c", "T_Engine"], "°C"),
    ("power_el", ["power_elec", "ElPower"], "W"),
    ("power_th", ["power_therm", "ThPower"], "W"),
    ("rpm_set", ["rpm_setpoint"], "u/min"),
    ("workload", ["_WorkLoad"], "%"),
    ("chp_mode", ["state_code", "ChpMode"], ""),
    ("state_hint", ["state_hint"], ""),
]

# Fallback: aggregate topic with all values in one JSON payload
BHKW_AGGREGATE_TOPICS = ["bhkw", "bhkw/state", "bhkw/all", "bhkw/sensors", "bhkw/telemetry"]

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
COLOR_TEXT = (240, 240, 250)
COLOR_DIM = (150, 150, 172)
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


# ── Formatting helpers ──────────────────────────────────────────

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


def fmt_temp(value):
    if value is None:
        return "--"
    return f"{float(value):.1f} °C"


def fmt_rpm(value):
    if value is None:
        return "--"
    return f"{int(round(float(value))):>4} U/min"


# ── Fritz!Box WAN data (usage, not capacity) ────────────────────

def fetch_fritz_wan(fc):
    """Fetch only the internet connection usage from the Fritz!Box.

    System data (hosts, DHCP, device info) is intentionally not fetched
    while PARK_FRITZ_SYSTEM is True.
    """
    data = {"ts": datetime.now(), "error": None}
    if fc is None:
        # no connection object yet (startup) - not an error, values follow
        data["error"] = "connecting..."
        return data

    def call(service, action, **kw):
        return fc.call_action(service, action, **kw)

    try:
        # Current throughput + totals (this is the actual usage)
        addon = call("WANCommonIFC1", "GetAddonInfos")
        data["rate_up"] = addon.get("NewByteSendRate", 0) or 0
        data["rate_down"] = addon.get("NewByteReceiveRate", 0) or 0
        data["total_sent"] = (addon.get("NewX_AVM_DE_TotalBytesSent64")
                              or addon.get("NewTotalBytesSent") or 0)
        data["total_recv"] = (addon.get("NewX_AVM_DE_TotalBytesReceived64")
                              or addon.get("NewTotalBytesReceived") or 0)
        data["link"] = addon.get("NewPhysicalLinkStatus", "?") or "?"

        # Only the negotiated capacity is needed as reference for the bars.
        try:
            wan = call("WANCommonIFC1", "GetCommonLinkProperties")
            data["max_up"] = wan.get("NewLayer1UpstreamMaxBitRate", 0) or 0
            data["max_down"] = wan.get("NewLayer1DownstreamMaxBitRate", 0) or 0
            data["access_type"] = wan.get("NewWANAccessType", "?") or "?"
        except Exception:
            data["max_up"] = data.get("max_up", 0)
            data["max_down"] = data.get("max_down", 0)

        # Connection uptime / status (small, useful for usage context)
        try:
            st = call("WANIPConn1", "GetStatusInfo")
            data["wan_uptime"] = st.get("NewUptime")
            data["wan_status"] = st.get("NewConnectionStatus", "?")
        except Exception:
            data["wan_status"] = "?"

        if not PARK_FRITZ_SYSTEM:
            # Parked system data - only fetched when explicitly enabled again
            try:
                dev = call("DeviceInfo1", "GetInfo")
                data["model"] = dev.get("NewModelName", "?")
                data["fw"] = dev.get("NewSoftwareVersion", "?")
                data["uptime"] = dev.get("NewUpTime")
            except Exception:
                pass
    except Exception as e:
        data["error"] = str(e)

    return data


class FritzSource:
    """Background thread that keeps the WAN usage fresh."""

    def __init__(self, interval=REFRESH_INTERVAL):
        self.interval = interval
        self._data = fetch_fritz_wan(None)
        self._lock = threading.Lock()
        self._fc = None
        self._thread = None
        self._stop = False
        self._last_attempt = 0.0
        # peak measured rates (bytes/s) from last successful fetch
        self._peak_rate_up = 0
        self._peak_rate_down = 0

    def start(self):
        if FritzConnection is None:
            return
        self._thread = threading.Thread(target=self._run, daemon=True)
        self._thread.start()

    def stop(self):
        self._stop = True

    def _run(self):
        while not self._stop:
            t0 = time.time()
            # while the router is unreachable, only retry every ~10 s
            with self._lock:
                last_error = self._data.get("error")
            if last_error and (time.time() - self._last_attempt) < 10:
                time.sleep(1)
                continue
            self._last_attempt = time.time()
            try:
                if self._fc is None:
                    self._fc = FritzConnection(
                        address=FRITZ_IP,
                        user=FRITZ_USER,
                        password=FRITZ_PASSWORD,
                        timeout=FRITZ_TIMEOUT,
                    )
                data = fetch_fritz_wan(self._fc)
            except Exception as e:
                self._fc = None
                data = {"ts": datetime.now(), "error": str(e)[:80]}
                # keep last known values visible while the router is unreachable
            with self._lock:
                if not data.get("error"):
                    self._data = data
                    # track peak rates (bytes/s)
                    rate_up = data.get("rate_up", 0) or 0
                    rate_down = data.get("rate_down", 0) or 0
                    if rate_up > self._peak_rate_up:
                        self._peak_rate_up = rate_up
                    if rate_down > self._peak_rate_down:
                        self._peak_rate_down = rate_down
                else:
                    # keep showing the last valid values while the router is unreachable
                    last = self._data if not self._data.get("error") else {}
                    merged = dict(last)
                    merged.update(data)
                    self._data = merged
            # Keep the requested cadence
            sleep = max(0.2, self.interval - (time.time() - t0))
            time.sleep(sleep)

    def get(self):
        with self._lock:
            return dict(self._data)


# ── MQTT: BHKW values ───────────────────────────────────────────

def _extract_value(payload, path):
    """Extract a scalar from an MQTT payload (JSON or plain)."""
    try:
        obj = json.loads(payload)
    except Exception:
        # plain payload: try number
        try:
            return float(payload.strip().replace(",", "."))
        except Exception:
            return payload.strip() or None

    if path is None:
        if isinstance(obj, dict):
            # single-key JSON like {"MomoRpm": 2311} or {"value": 2311}
            if "value" in obj:
                return _scalar(obj.get("value"))
            for k, v in obj.items():
                if isinstance(v, (int, float, str)):
                    return _scalar(v)
                if isinstance(v, dict) and "value" in v:
                    return _scalar(v["value"])
            return None
        return _scalar(obj)

    cur = obj
    for part in path.split("."):
        if isinstance(cur, dict):
            cur = cur.get(part)
        else:
            return None
        if cur is None:
            return None
    return _scalar(cur)


def _scalar(v):
    if isinstance(v, dict):
        if "value" in v:
            return _scalar(v["value"])
        return None
    if isinstance(v, list):
        if v and isinstance(v[0], dict) and "value" in v[0]:
            return _scalar(v[0]["value"])
        return None
    if isinstance(v, (int, float)):
        return float(v)
    if isinstance(v, str):
        try:
            return float(v.replace(",", "."))
        except Exception:
            return v
    return None


class BhkwSource:
    """Subscribe to the MQTT broker and keep the BHKW values."""

    def __init__(self, fields=BHKW_FIELDS):
        self.fields = fields
        self._lock = threading.Lock()
        self._values = {}      # key -> (value, ts)
        self._agg_topics = set(BHKW_AGGREGATE_TOPICS)
        self._client = None
        self._thread = None
        self._stop = False
        self._connected = False
        self._error = None
        self._last_msg = 0.0

    # -- public API -------------------------------------------------
    def start(self):
        try:
            import paho.mqtt.client as mqtt
        except ImportError:
            self._error = "paho-mqtt not installed"
            return
        self._mqtt = mqtt
        self._thread = threading.Thread(target=self._run, daemon=True)
        self._thread.start()

    def stop(self):
        self._stop = True
        self._teardown()

    def get(self):
        with self._lock:
            return {
                "values": {k: v[0] for k, v in self._values.items()},
                "ages": {k: (time.time() - v[1]) for k, v in self._values.items()},
                "connected": self._connected,
                "error": self._error,
                "last_msg_age": (time.time() - self._last_msg) if self._last_msg else None,
            }

    # -- internals --------------------------------------------------
    def _run(self):
        while not self._stop:
            connected_once = self._connect_once()
            if self._stop:
                break
            if connected_once:
                # connected: keep running until the connection drops
                while not self._stop and self._client is not None and self._connected:
                    time.sleep(1)
            if not self._stop:
                time.sleep(MQTT_RECONNECT_DELAY)

    def _teardown(self):
        client, self._client = self._client, None
        if client is None:
            return
        self._connected = False
        try:
            client.disconnect()
        except Exception:
            pass
        try:
            client.loop_stop()
        except Exception:
            pass

    def _connect_once(self):
        mqtt = self._mqtt
        try:
            client = mqtt.Client(mqtt.CallbackAPIVersion.VERSION2,
                                 client_id=f"turing-bhkw-{os.getpid()}",
                                 clean_session=True)
        except Exception:
            client = mqtt.Client(client_id=f"turing-bhkw-{os.getpid()}", clean_session=True)

        if MQTT_USER:
            client.username_pw_set(MQTT_USER, MQTT_PASSWORD)
        if MQTT_TLS:
            client.tls_set()
        client.reconnect_delay_set(min_delay=1, max_delay=10)

        client.on_connect = self._on_connect
        client.on_message = self._on_message
        client.on_disconnect = self._on_disconnect

        self._client = client
        try:
            client.connect(MQTT_HOST, MQTT_PORT, MQTT_KEEPALIVE)
            client.loop_start()
            return True
        except Exception as e:
            self._error = str(e)[:80]
            self._connected = False
            self._teardown()
            return False

    def _on_connect(self, client, userdata, flags, rc, properties=None):
        self._connected = True
        self._error = None
        # subscribe to dedicated per-value topics + the aggregate stream
        for topic in self._sub_topics():
            try:
                client.subscribe(topic, qos=0)
            except Exception:
                pass
        # also listen to the complete BHKW stream (the wildcard delivers
        # every BHKW message, whatever the exact topic layout is)
        try:
            client.subscribe(MQTT_RAW_TOPIC, qos=0)
        except Exception:
            pass

    def _on_disconnect(self, client, userdata, *args):
        self._connected = False

    def _sub_topics(self):
        topics = set()
        for key, names, unit in self.fields:
            for name in names:
                topics.add(f"{MQTT_TOPIC_BASE}/{name}")
                topics.add(f"{MQTT_TOPIC_BASE}/{name}/state")
                topics.add(f"{MQTT_TOPIC_BASE}/{name}/value")
        topics.update(self._agg_topics)
        return sorted(topics)

    def _on_message(self, client, userdata, msg):
        topic = msg.topic
        try:
            payload = msg.payload.decode("utf-8", errors="replace")
        except Exception:
            return
        self._last_msg = time.time()

        # 1) aggregate JSON payload: {"MomoRpm": 2311, "_WorkLoad": 45, ...}
        if topic in self._agg_topics or topic.rstrip("/") in self._agg_topics:
            self._apply_agg(payload)
            return

        # 2) per-value topic whose path names a field
        #    (bhkw/<name>, bhkw/<name>/state, bhkw/<name>/value ...)
        parts = [p for p in topic.split("/") if p]
        if parts and parts[0] == MQTT_TOPIC_BASE:
            for i in range(1, len(parts)):
                key = self._match_key(parts[i])
                if key:
                    self._set(key, _extract_value(payload, None))
                    return

        # 3) a JSON object in the BHKW stream may carry several values at once
        self._apply_agg(payload)

    def _apply_agg(self, payload):
        try:
            obj = json.loads(payload)
        except Exception:
            return
        if not isinstance(obj, dict):
            return
        # flatten one level: some streams send {"MomoRpm": {"value": 2311}}
        flat = {}
        for k, v in obj.items():
            flat[k] = v
            if isinstance(v, dict):
                for k2, v2 in v.items():
                    flat.setdefault(k2, v2)
        for key, names, unit in self.fields:
            for name in names:
                if name in flat:
                    val = _scalar(flat[name])
                    if val is not None:
                        self._set(key, val)
                        break

    def _match_key(self, name):
        low = name.lower()
        for key, names, unit in self.fields:
            for n in names:
                if low == n.lower():
                    return key
        return None

    def _set(self, key, val):
        if val is None or (isinstance(val, float) and val != val):
            return
        with self._lock:
            self._values[key] = (val, time.time())


# ── Rendering ───────────────────────────────────────────────────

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
    fw = int(w * min(max(pct, 0), 100) / 100)
    if fw > 0:
        draw.rectangle([x, y, x + fw, y + h], fill=color)


def render(wan, bhkw):
    img = Image.new("RGB", (W, H), COLOR_BG)
    draw = ImageDraw.Draw(img)

    f_title = ImageFont.truetype(FONT_BOLD, 22)
    f_label = ImageFont.truetype(FONT_BOLD, 15)
    f_value = ImageFont.truetype(FONT_BOLD, 18)
    f_small = ImageFont.truetype(FONT_REG, 13)
    f_mono = ImageFont.truetype(FONT_MONO, 15)

    ts = wan.get("ts", datetime.now())
    time_str = ts.strftime("%H:%M:%S")

    # ── Header bar ──
    draw.rectangle([0, 0, W - 1, 36], fill=COLOR_HEADER)
    draw.text((14, 7), "FRITZ!BOX", font=f_title, fill=COLOR_ACCENT)
    draw.text((140, 10), "INTERNET USAGE", font=f_label, fill=COLOR_TEXT)

    link = wan.get("link", "?")
    link_color = COLOR_GREEN if link == "Up" else COLOR_ERR
    draw.ellipse([W - 152, 12, W - 144, 24], fill=link_color)
    draw.text((W - 138, 10), link, font=f_label, fill=link_color)
    draw.text((W - 94, 9), time_str, font=f_value, fill=COLOR_TEXT)

    # ── LEFT: WAN usage (rates = actual usage, not the capacity) ──
    col1_x = 8
    col1_w = 232
    draw_rounded_rect(draw, (col1_x, 40, col1_x + col1_w, 184), 8, COLOR_PANEL)

    draw.text((col1_x + 12, 46), "INTERNET CONNECTION", font=f_label, fill=COLOR_ACCENT)
    acc = wan.get("access_type", "?")
    if acc and acc != "?":
        draw.text((col1_x + 170, 46), acc, font=f_small, fill=COLOR_DIM)

    if wan.get("error") and "rate_up" not in wan:
        if wan.get("error") == "connecting...":
            draw.text((col1_x + 12, 70), "Fritz!Box:", font=f_label, fill=COLOR_DIM)
            draw.text((col1_x + 12, 90), f"connecting to {FRITZ_IP}", font=f_small, fill=COLOR_DIM)
        else:
            draw.text((col1_x + 12, 70), "FRITZ FAIL:", font=f_label, fill=COLOR_ERR)
            draw.text((col1_x + 12, 90), str(wan["error"])[:34], font=f_small, fill=COLOR_DIM)
    else:
        if wan.get("error"):
            # router unreachable: keep showing the last known usage values
            draw.text((col1_x + 12, 166), "router offline: last values", font=f_small, fill=COLOR_WARN)
        max_up = wan.get("max_up", 0) or 0
        rate_up = wan.get("rate_up", 0) or 0
        max_down = wan.get("max_down", 0) or 0
        rate_down = wan.get("rate_down", 0) or 0
        up_pct = (rate_up / (max_up / 8)) * 100 if max_up > 0 else 0
        down_pct = (rate_down / (max_down / 8)) * 100 if max_down > 0 else 0

        # Upload: actual rate + bar showing how much of the line is used
        draw.text((col1_x + 12, 66), "UP", font=f_label, fill=COLOR_UP)
        draw_bar(draw, col1_x + 42, 68, 88, 10, up_pct, COLOR_UP)
        draw.text((col1_x + 136, 64), fmt_rate(rate_up), font=f_mono, fill=COLOR_UP)
        draw.text((col1_x + 12, 84), f"{up_pct:.1f}% of {fmt_bitrate_mbps(max_up)} Mbit/s", font=f_small, fill=COLOR_DIM)

        # Download
        draw.text((col1_x + 12, 114), "DN", font=f_label, fill=COLOR_DOWN)
        draw_bar(draw, col1_x + 42, 116, 88, 10, down_pct, COLOR_DOWN)
        draw.text((col1_x + 136, 112), fmt_rate(rate_down), font=f_mono, fill=COLOR_DOWN)
        draw.text((col1_x + 12, 132), f"{down_pct:.1f}% of {fmt_bitrate_mbps(max_down)} Mbit/s", font=f_small, fill=COLOR_DIM)

        # Totals (cumulative data through the WAN interface)
        ts_b = wan.get("total_sent", 0) or 0
        tr_b = wan.get("total_recv", 0) or 0
        draw.text((col1_x + 12, 148), "Total out:", font=f_small, fill=COLOR_DIM)
        draw.text((col1_x + 78, 147), fmt_bytes(int(ts_b)) if ts_b else "N/A", font=f_mono, fill=COLOR_TEXT)
        draw.text((col1_x + 12, 166), "Total in:", font=f_small, fill=COLOR_DIM)
        draw.text((col1_x + 78, 165), fmt_bytes(int(tr_b)) if tr_b else "N/A", font=f_mono, fill=COLOR_TEXT)

    # ── RIGHT: BHKW from MQTT ──
    col2_x = 248
    col2_w = 224
    draw_rounded_rect(draw, (col2_x, 40, col2_x + col2_w, 184), 8, COLOR_PANEL)

    draw.text((col2_x + 12, 46), "BHKW", font=f_label, fill=COLOR_ACCENT)
    mqtt_ok = bhkw.get("connected")
    mqtt_color = COLOR_GREEN if mqtt_ok else COLOR_ERR
    draw.ellipse([col2_x + 58, 50, col2_x + 66, 58], fill=mqtt_color)
    draw.text((col2_x + 70, 46), "MQTT", font=f_label, fill=mqtt_color)

    vals = bhkw.get("values", {})
    age = bhkw.get("last_msg_age")
    if not mqtt_ok and not vals:
        draw.text((col2_x + 12, 70), "MQTT not connected", font=f_small, fill=COLOR_ERR)
        if bhkw.get("error"):
            draw.text((col2_x + 12, 86), str(bhkw["error"])[:30], font=f_small, fill=COLOR_DIM)
    elif not vals:
        draw.text((col2_x + 12, 70), "waiting for BHKW data...", font=f_small, fill=COLOR_DIM)
        draw.text((col2_x + 12, 86), f"broker {MQTT_HOST}", font=f_small, fill=COLOR_DIM)
    else:
        # Main rows: RPM, flow, return (temperature) - the values asked for
        ret = vals.get("t_return")
        if ret is None:
            ret = vals.get("t_return2")
        ages = bhkw.get("ages", {})
        def pick_color(key, default):
            return COLOR_ERR if ages.get(key, 0) > MQTT_STALE_TIMEOUT else default

        ret_key = "t_return" if vals.get("t_return") is not None else "t_return2"
        rows = [
            ("RPM", fmt_rpm(vals.get("rpm")), pick_color("rpm", COLOR_ACCENT2)),
            ("FLOW", fmt_temp(vals.get("t_flow")), pick_color("t_flow", COLOR_WARN)),
            ("RET", fmt_temp(ret), pick_color(ret_key, COLOR_ACCENT)),
        ]
        y = 64
        for label, value, color in rows:
            draw.text((col2_x + 16, y + 1), label, font=f_label, fill=COLOR_TEXT)
            draw.text((col2_x + 64, y - 1), value, font=f_mono, fill=color)
            y += 26

        # Optional extra values (small line)
        extra = []
        if vals.get("power_el") is not None:
            extra.append(f"{int(round(vals['power_el']))}W")
        if vals.get("power_th") is not None:
            extra.append(f"{int(round(vals['power_th']))}Wth")
        if vals.get("t_engine") is not None:
            extra.append(f"Eng {vals['t_engine']:.0f}°C")
        if extra:
            draw.text((col2_x + 12, 142), "  ".join(extra), font=f_small, fill=COLOR_TEXT)

        # zweiter Heizkreis / Warmwasser - kompakt, eine Zeile
        hl2 = []
        if vals.get("t_flow2") is not None:
            hl2.append(f"HK2 {vals['t_flow2']:.0f}°")
        if vals.get("t_ww") is not None:
            hl2.append(f"WW {vals['t_ww']:.0f}°")
        if vals.get("t_sp3") is not None:
            hl2.append(f"SP3 {vals['t_sp3']:.0f}°")
        if hl2:
            draw.text((col2_x + 12, 158), "  ".join(hl2), font=f_small, fill=COLOR_DIM)

        if age is not None:
            draw.text((col2_x + 12, 174), f"last msg {age:.0f}s ago", font=f_small, fill=COLOR_DIM)
        if not mqtt_ok:
            draw.text((col2_x + 150, 174), "MQTT offline", font=f_small, fill=COLOR_WARN)

    # ── BOTTOM LEFT: BHKW details + status ──
    bottom_y = 192
    draw_rounded_rect(draw, (col1_x, bottom_y, col1_x + col1_w, H - 1), 8, COLOR_PANEL)
    draw.text((col1_x + 14, bottom_y + 4), "BHKW - MQTT", font=f_label, fill=COLOR_ACCENT)
    draw.text((col1_x + 14, bottom_y + 22), f"broker: {MQTT_HOST}", font=f_small, fill=COLOR_DIM)

    # show values whenever we have them, even if the broker just dropped
    if vals:
        rows2 = [
            ("Engine temp", "t_engine", fmt_temp(vals.get("t_engine")) if vals.get("t_engine") is not None else "--"),
            ("Outside", "t_outside", fmt_temp(vals.get("t_outside")) if vals.get("t_outside") is not None else "--"),
            ("Elec power", "power_el", f"{vals['power_el']:.0f} W" if vals.get("power_el") is not None else "--"),
            ("Therm power", "power_th", f"{vals['power_th']:.0f} W" if vals.get("power_th") is not None else "--"),
            ("Energy", "energy_el", f"{vals['energy_el']/1000:.1f} MWh" if vals.get("energy_el") is not None else "--"),
            ("State", "state_hint", str(vals.get("state_hint")) if vals.get("state_hint") is not None else "--"),
        ]
        y = bottom_y + 36
        for label, key, value in rows2:
            if y + 15 > H - 1:
                break
            v_color = pick_color(key, COLOR_TEXT)
            draw.text((col1_x + 14, y), label, font=f_small, fill=COLOR_DIM)
            draw.text((col1_x + 108, y - 2), str(value), font=f_mono, fill=v_color)
            y += 15
    elif mqtt_ok:
        draw.text((col1_x + 14, bottom_y + 46), "waiting for BHKW values...", font=f_small, fill=COLOR_DIM)
    else:
        draw.text((col1_x + 14, bottom_y + 46), "no data - check broker/topic", font=f_small, fill=COLOR_DIM)

    # ── BOTTOM RIGHT: parked note (system data) ──
    draw_rounded_rect(draw, (col2_x, bottom_y, col2_x + col2_w, H - 1), 8, COLOR_PANEL)
    draw.text((col2_x + 12, bottom_y + 4), "PARKED", font=f_label, fill=COLOR_ACCENT)
    draw.text((col2_x + 12, bottom_y + 18), "Fritz system data", font=f_small, fill=COLOR_DIM)
    ts_b = wan.get("total_sent", 0) or 0
    tr_b = wan.get("total_recv", 0) or 0
    max_up = wan.get("max_up", 0) or 0
    max_down = wan.get("max_down", 0) or 0
    peak_up = wan.get("peak_rate_up", 0) or 0
    peak_down = wan.get("peak_rate_down", 0) or 0
    peak_up_str = fmt_rate(peak_up) + "/s" if peak_up else "–"
    peak_down_str = fmt_rate(peak_down) + "/s" if peak_down else "–"
    parked_lines = [
        ("Total out", fmt_bytes(int(ts_b)) if ts_b else "N/A"),
        ("Total in", fmt_bytes(int(tr_b)) if tr_b else "N/A"),
        ("Max out", fmt_bitrate_mbps(max_up) + " Mbit" if max_up else "N/A"),
        ("Max in", fmt_bitrate_mbps(max_down) + " Mbit" if max_down else "N/A"),
        ("Peak up", peak_up_str),
        ("Peak dn", peak_down_str),
    ]
    y = bottom_y + 30
    for label, val in parked_lines:
        if y + 14 > H - 1:
            break
        draw.text((col2_x + 12, y), label, font=f_small, fill=COLOR_DIM)
        draw.text((col2_x + 88, y - 2), str(val), font=f_mono, fill=COLOR_TEXT)
        y += 16

    return img




# ── Run modes ───────────────────────────────────────────────────

def run_simulated():
    """Run with simulated display, saving to screencap.png."""
    print("Running in SIMULATED mode - see screencap.png")
    fritz = FritzSource()
    fritz.start()
    bhkw = BhkwSource()
    bhkw.start()

    while not stop:
        img = render(fritz.get(), bhkw.get())
        img.save("screencap.png", "PNG")
        time.sleep(REFRESH_INTERVAL)
    fritz.stop()
    bhkw.stop()
    print("Stopped.")


def run_lcd():
    """Run on real Turing Smart Screen."""
    from library.lcd.lcd_comm_rev_a import LcdCommRevA
    from library.lcd.lcd_comm_rev_b import LcdCommRevB
    from library.lcd.lcd_comm_rev_c import LcdCommRevC
    from library.lcd.lcd_comm_rev_d import LcdCommRevD
    from library.lcd.lcd_simulated import LcdSimulated
    from library.lcd.lcd_comm import Orientation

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

    print(f"LCD revision {REVISION}, port {COM_PORT}, {lcd.get_width()}x{lcd.get_height()}")

    lcd.Reset()
    lcd.InitializeComm()
    lcd.SetBrightness(level=20)
    lcd.SetOrientation(orientation=Orientation.LANDSCAPE)

    fritz = FritzSource()
    fritz.start()
    bhkw = BhkwSource()
    bhkw.start()

    print(f"Fritz!Box/BHKW Display running ({REFRESH_INTERVAL}s refresh). Ctrl+C to stop.")
    print(f"  Fritz!Box WAN via {FRITZ_IP}")
    print(f"  MQTT  {MQTT_HOST}:{MQTT_PORT} user={MQTT_USER}")

    # Draw something immediately so the screen is never blank while the
    # background threads do their first (possibly slow) fetch.
    lcd.DisplayPILImage(render(fritz.get(), bhkw.get()), 0, 0)

    while not stop:
        t0 = time.perf_counter()
        img = render(fritz.get(), bhkw.get())
        lcd.DisplayPILImage(img, 0, 0)
        elapsed = time.perf_counter() - t0
        sleep_time = max(0.1, REFRESH_INTERVAL - elapsed)
        time.sleep(sleep_time)

    fritz.stop()
    bhkw.stop()
    lcd.closeSerial()
    print("Stopped.")


if __name__ == "__main__":
    signal.signal(signal.SIGINT, sighandler)
    signal.signal(signal.SIGTERM, sighandler)
    if os.name == "posix":
        signal.signal(signal.SIGQUIT, sighandler)

    import argparse
    parser = argparse.ArgumentParser(description="Fritz!Box + BHKW Turing Display")
    parser.add_argument("--simu", action="store_true", help="Simulated mode (saves to screencap.png)")
    parser.add_argument("--ip", default=FRITZ_IP)
    parser.add_argument("--user", default=FRITZ_USER)
    parser.add_argument("--password", default=FRITZ_PASSWORD)
    parser.add_argument("--mqtt-host", default=MQTT_HOST)
    parser.add_argument("--mqtt-port", type=int, default=MQTT_PORT)
    parser.add_argument("--mqtt-user", default=MQTT_USER)
    parser.add_argument("--mqtt-password", default=MQTT_PASSWORD)
    parser.add_argument("--interval", type=int, default=REFRESH_INTERVAL)
    parser.add_argument("--revision", default=REVISION)
    parser.add_argument("--port", default=COM_PORT)
    args = parser.parse_args()

    FRITZ_IP = args.ip
    FRITZ_USER = args.user
    FRITZ_PASSWORD = args.password
    MQTT_HOST = args.mqtt_host
    MQTT_PORT = args.mqtt_port
    MQTT_USER = args.mqtt_user
    MQTT_PASSWORD = args.mqtt_password
    REFRESH_INTERVAL = args.interval
    REVISION = args.revision
    COM_PORT = args.port

    if args.simu:
        run_simulated()
    else:
        run_lcd()
