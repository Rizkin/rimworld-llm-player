"""Read-only: seconds since last system-wide user input (user32.GetLastInputInfo). No focus/input."""

from __future__ import annotations

import ctypes
import json
import sys
import time
from ctypes import wintypes


class LASTINPUTINFO(ctypes.Structure):
    _fields_ = [("cbSize", wintypes.UINT), ("dwTime", wintypes.DWORD)]


def idle_seconds() -> float:
    info = LASTINPUTINFO()
    info.cbSize = ctypes.sizeof(LASTINPUTINFO)
    ctypes.windll.user32.GetLastInputInfo(ctypes.byref(info))
    return (ctypes.windll.kernel32.GetTickCount() - info.dwTime) / 1000.0


if __name__ == "__main__":
    samples = int(sys.argv[1]) if len(sys.argv) > 1 else 1
    for i in range(samples):
        print(json.dumps({"utc": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()), "idle_s": idle_seconds()}))
        if i + 1 < samples:
            time.sleep(5)
