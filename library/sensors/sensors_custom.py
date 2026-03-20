# turing-smart-screen-python - a Python system monitor and library for USB-C displays like Turing Smart Screen or XuanFang
# https://github.com/mathoudebine/turing-smart-screen-python/
# Copyright (C) 2021-2023  Matthieu Houdebine (mathoudebine)
#
# This program is free software: you can redistribute it and/or modify
# it under the terms of the GNU General Public License as published by
# the Free Software Foundation, either version 3 of the License, or
# (at your option) any later version.
#
# This program is distributed in the hope that it will be useful,
# but WITHOUT ANY WARRANTY; without even the implied warranty of
# MERCHANTABILITY or FITNESS FOR A PARTICULAR PURPOSE.  See the
# GNU General Public License for more details.
#
# You should have received a copy of the GNU General Public License
# along with this program.  If not, see <https://www.gnu.org/licenses/>.

# This file allows to add custom data source as sensors and display them in System Monitor themes
# There is no limitation on how much custom data source classes can be added to this file
# See CustomDataExample theme for the theme implementation part

import math
import platform
from abc import ABC, abstractmethod
from typing import List


# Custom data classes must be implemented in this file, inherit the CustomDataSource and implement its 2 methods
class CustomDataSource(ABC):
    @abstractmethod
    def as_numeric(self) -> float:
        # Numeric value will be used for graph and radial progress bars
        # If there is no numeric value, keep this function empty
        pass

    @abstractmethod
    def as_string(self) -> str:
        # Text value will be used for text display and radial progress bar inner text
        # Numeric value can be formatted here to be displayed as expected
        # It is also possible to return a text unrelated to the numeric value
        # If this function is empty, the numeric value will be used as string without formatting
        pass

    @abstractmethod
    def last_values(self) -> List[float]:
        # List of last numeric values will be used for plot graph
        # If you do not want to draw a line graph or if your custom data has no numeric values, keep this function empty
        pass


# Example for a custom data class that has numeric and text values
class ExampleCustomNumericData(CustomDataSource):
    # This list is used to store the last 10 values to display a line graph
    last_val = [math.nan] * 10  # By default, it is filed with math.nan values to indicate there is no data stored

    def as_numeric(self) -> float:
        # Numeric value will be used for graph and radial progress bars
        # Here a Python function from another module can be called to get data
        # Example: self.value = my_module.get_rgb_led_brightness() / audio.system_volume() ...
        self.value = 75.845

        # Store the value to the history list that will be used for line graph
        self.last_val.append(self.value)
        # Also remove the oldest value from history list
        self.last_val.pop(0)

        return self.value

    def as_string(self) -> str:
        # Text value will be used for text display and radial progress bar inner text.
        # Numeric value can be formatted here to be displayed as expected
        # It is also possible to return a text unrelated to the numeric value
        # If this function is empty, the numeric value will be used as string without formatting
        # Example here: format numeric value: add unit as a suffix, and keep 1 digit decimal precision
        return f'{self.value:>5.1f}%'
        # Important note! If your numeric value can vary in size, be sure to display it with a default size.
        # E.g. if your value can range from 0 to 9999, you need to display it with at least 4 characters every time.
        # --> return f'{self.as_numeric():>4}%'
        # Otherwise, part of the previous value can stay displayed ("ghosting") after a refresh

    def last_values(self) -> List[float]:
        # List of last numeric values will be used for plot graph
        return self.last_val


# Example for a custom data class that only has text values
class ExampleCustomTextOnlyData(CustomDataSource):
    def as_numeric(self) -> float:
        # If there is no numeric value, keep this function empty
        pass

    def as_string(self) -> str:
        # If a custom data class only has text values, it won't be possible to display graph or radial bars
        return "Python: " + platform.python_version()

    def last_values(self) -> List[float]:
        # If a custom data class only has text values, it won't be possible to display line graph
        pass


# =====================================================================
# Fritz!Box custom sensors
# =====================================================================
import library.sensors.fritzbox_source as fb


class FritzExternalIP(CustomDataSource):
    def as_numeric(self) -> float:
        pass

    def as_string(self) -> str:
        return fb.get("ext_ip", "?")

    def last_values(self) -> List[float]:
        pass


class FritzConnectionStatus(CustomDataSource):
    def as_numeric(self) -> float:
        pass

    def as_string(self) -> str:
        status = fb.get("link_status", "?")
        uptime = fb.get("wan_uptime")
        if uptime:
            return f"{status} ({fb.fmt_uptime(uptime)})"
        return status

    def last_values(self) -> List[float]:
        pass


class FritzDownloadRate(CustomDataSource):
    last_val = [math.nan] * 120

    def as_numeric(self) -> float:
        val = float(fb.get("rate_down", 0) or 0)
        self.last_val.append(val)
        self.last_val.pop(0)
        return val

    def as_string(self) -> str:
        return fb.fmt_rate(fb.get("rate_down", 0))

    def last_values(self) -> List[float]:
        return self.last_val


class FritzUploadRate(CustomDataSource):
    last_val = [math.nan] * 120

    def as_numeric(self) -> float:
        val = float(fb.get("rate_up", 0) or 0)
        self.last_val.append(val)
        self.last_val.pop(0)
        return val

    def as_string(self) -> str:
        return fb.fmt_rate(fb.get("rate_up", 0))

    def last_values(self) -> List[float]:
        return self.last_val


class FritzDownloadMax(CustomDataSource):
    def as_numeric(self) -> float:
        return float(fb.get("max_down", 0) or 0)

    def as_string(self) -> str:
        return fb.fmt_mbps(fb.get("max_down", 0)) + " Mbit/s"

    def last_values(self) -> List[float]:
        pass


class FritzUploadMax(CustomDataSource):
    def as_numeric(self) -> float:
        return float(fb.get("max_up", 0) or 0)

    def as_string(self) -> str:
        return fb.fmt_mbps(fb.get("max_up", 0)) + " Mbit/s"

    def last_values(self) -> List[float]:
        pass


class FritzTotalSent(CustomDataSource):
    def as_numeric(self) -> float:
        pass

    def as_string(self) -> str:
        return fb.fmt_bytes(fb.get("total_sent", 0))

    def last_values(self) -> List[float]:
        pass


class FritzTotalReceived(CustomDataSource):
    def as_numeric(self) -> float:
        pass

    def as_string(self) -> str:
        return fb.fmt_bytes(fb.get("total_recv", 0))

    def last_values(self) -> List[float]:
        pass


class FritzDhcpStatus(CustomDataSource):
    def as_numeric(self) -> float:
        pass

    def as_string(self) -> str:
        on = fb.get("dhcp_enabled", False)
        return "ON" if on else "OFF"

    def last_values(self) -> List[float]:
        pass


class FritzDhcpRange(CustomDataSource):
    def as_numeric(self) -> float:
        pass

    def as_string(self) -> str:
        mn = fb.get("dhcp_min", "?")
        mx = fb.get("dhcp_max", "?")
        return f"{mn} - {mx}"

    def last_values(self) -> List[float]:
        pass


class FritzActiveHosts(CustomDataSource):
    def as_numeric(self) -> float:
        return float(fb.get("active_hosts", 0))

    def as_string(self) -> str:
        active = fb.get("active_hosts", 0)
        total = fb.get("host_count", 0)
        return f"{active}/{total}"

    def last_values(self) -> List[float]:
        pass


class FritzRouterIP(CustomDataSource):
    def as_numeric(self) -> float:
        pass

    def as_string(self) -> str:
        return fb.get("router_ip", "?")

    def last_values(self) -> List[float]:
        pass


class FritzUptime(CustomDataSource):
    def as_numeric(self) -> float:
        return float(fb.get("uptime", 0) or 0)

    def as_string(self) -> str:
        return fb.fmt_uptime(fb.get("uptime"))

    def last_values(self) -> List[float]:
        pass


class FritzModel(CustomDataSource):
    def as_numeric(self) -> float:
        pass

    def as_string(self) -> str:
        return fb.get("model", "?")

    def last_values(self) -> List[float]:
        pass
