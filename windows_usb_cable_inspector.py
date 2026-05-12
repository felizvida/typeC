#!/usr/bin/env python3
"""
Inspect USB devices and observed USB link capacity on Windows.

This is the best-effort Windows companion to the macOS-first inspector. Windows
exposes USB topology through hub DeviceIoControl requests, but it does not
consistently expose USB-C Power Delivery cable e-marker data to normal desktop
applications. This tool therefore reports observed/negotiated USB capability
and labels true cable maximum ratings as unavailable unless the OS or vendor
drivers expose enough data in PnP metadata.
"""

from __future__ import annotations

import argparse
import copy
import ctypes
import datetime as dt
import hashlib
import json
import os
import platform
import re
import subprocess
import sys
import time
from ctypes import wintypes
from dataclasses import dataclass
from typing import Any


GENERIC_READ = 0x80000000
GENERIC_WRITE = 0x40000000
FILE_SHARE_READ = 0x00000001
FILE_SHARE_WRITE = 0x00000002
OPEN_EXISTING = 3
INVALID_HANDLE_VALUE = ctypes.c_void_p(-1).value

IOCTL_USB_GET_ROOT_HUB_NAME = 0x220408
IOCTL_USB_GET_NODE_INFORMATION = 0x220408
IOCTL_USB_GET_NODE_CONNECTION_NAME = 0x220414
IOCTL_USB_GET_NODE_CONNECTION_INFORMATION_EX = 0x220448
IOCTL_USB_GET_NODE_CONNECTION_INFORMATION_EX_V2 = 0x22045C

USB_PROTOCOL_USB110 = 0x1
USB_PROTOCOL_USB200 = 0x2
USB_PROTOCOL_USB300 = 0x4

MAX_HCD_SCAN = 32
MAX_HUB_DEPTH = 8
VARIABLE_BUFFER_SIZE = 4096


USB_SPEEDS = {
    0: ("Low Speed", "1.5 Mb/s"),
    1: ("Full Speed", "12 Mb/s"),
    2: ("High Speed", "480 Mb/s"),
    3: ("SuperSpeed", "5 Gb/s"),
}


CONNECTION_STATUS = {
    0: "NoDeviceConnected",
    1: "DeviceConnected",
    2: "DeviceFailedEnumeration",
    3: "DeviceGeneralFailure",
    4: "DeviceCausedOvercurrent",
    5: "DeviceNotEnoughPower",
    6: "DeviceNotEnoughBandwidth",
    7: "DeviceHubNestedTooDeeply",
    8: "DeviceInLegacyHub",
    9: "DeviceEnumerating",
    10: "DeviceReset",
}


@dataclass
class CommandResult:
    stdout: str = ""
    stderr: str = ""
    error: str | None = None


class USB_DEVICE_DESCRIPTOR(ctypes.Structure):
    _fields_ = [
        ("bLength", ctypes.c_ubyte),
        ("bDescriptorType", ctypes.c_ubyte),
        ("bcdUSB", ctypes.c_ushort),
        ("bDeviceClass", ctypes.c_ubyte),
        ("bDeviceSubClass", ctypes.c_ubyte),
        ("bDeviceProtocol", ctypes.c_ubyte),
        ("bMaxPacketSize0", ctypes.c_ubyte),
        ("idVendor", ctypes.c_ushort),
        ("idProduct", ctypes.c_ushort),
        ("bcdDevice", ctypes.c_ushort),
        ("iManufacturer", ctypes.c_ubyte),
        ("iProduct", ctypes.c_ubyte),
        ("iSerialNumber", ctypes.c_ubyte),
        ("bNumConfigurations", ctypes.c_ubyte),
    ]


class USB_ENDPOINT_DESCRIPTOR(ctypes.Structure):
    _fields_ = [
        ("bLength", ctypes.c_ubyte),
        ("bDescriptorType", ctypes.c_ubyte),
        ("bEndpointAddress", ctypes.c_ubyte),
        ("bmAttributes", ctypes.c_ubyte),
        ("wMaxPacketSize", ctypes.c_ushort),
        ("bInterval", ctypes.c_ubyte),
    ]


class USB_PIPE_INFO(ctypes.Structure):
    _fields_ = [
        ("EndpointDescriptor", USB_ENDPOINT_DESCRIPTOR),
        ("ScheduleOffset", ctypes.c_ulong),
    ]


class USB_NODE_CONNECTION_INFORMATION_EX(ctypes.Structure):
    _fields_ = [
        ("ConnectionIndex", ctypes.c_ulong),
        ("DeviceDescriptor", USB_DEVICE_DESCRIPTOR),
        ("CurrentConfigurationValue", ctypes.c_ubyte),
        ("Speed", ctypes.c_ubyte),
        ("DeviceIsHub", ctypes.c_ubyte),
        ("DeviceAddress", ctypes.c_ushort),
        ("NumberOfOpenPipes", ctypes.c_ulong),
        ("ConnectionStatus", ctypes.c_ulong),
    ]


class USB_NODE_CONNECTION_INFORMATION_EX_V2(ctypes.Structure):
    _fields_ = [
        ("ConnectionIndex", ctypes.c_ulong),
        ("Length", ctypes.c_ulong),
        ("SupportedUsbProtocols", ctypes.c_ulong),
        ("Flags", ctypes.c_ulong),
    ]


class USB_HUB_DESCRIPTOR(ctypes.Structure):
    _fields_ = [
        ("bDescriptorLength", ctypes.c_ubyte),
        ("bDescriptorType", ctypes.c_ubyte),
        ("bNumberOfPorts", ctypes.c_ubyte),
        ("wHubCharacteristics", ctypes.c_ushort),
        ("bPowerOnToPowerGood", ctypes.c_ubyte),
        ("bHubControlCurrent", ctypes.c_ubyte),
        ("bRemoveAndPowerMask", ctypes.c_ubyte * 64),
    ]


class USB_HUB_INFORMATION(ctypes.Structure):
    _fields_ = [
        ("HubDescriptor", USB_HUB_DESCRIPTOR),
        ("HubIsBusPowered", ctypes.c_ubyte),
    ]


class USB_NODE_INFORMATION_UNION(ctypes.Union):
    _fields_ = [
        ("HubInformation", USB_HUB_INFORMATION),
        ("Raw", ctypes.c_ubyte * 80),
    ]


class USB_NODE_INFORMATION(ctypes.Structure):
    _fields_ = [
        ("NodeType", ctypes.c_int),
        ("u", USB_NODE_INFORMATION_UNION),
    ]


def run_command(args: list[str], timeout: float = 20.0) -> CommandResult:
    try:
        completed = subprocess.run(
            args,
            check=False,
            capture_output=True,
            text=True,
            timeout=timeout,
        )
    except FileNotFoundError:
        return CommandResult(error=f"{args[0]} was not found")
    except subprocess.TimeoutExpired:
        return CommandResult(error=f"{' '.join(args)} timed out after {timeout:.0f}s")

    if completed.returncode != 0:
        return CommandResult(
            stdout=completed.stdout,
            stderr=completed.stderr,
            error=f"{' '.join(args)} exited with status {completed.returncode}",
        )

    return CommandResult(stdout=completed.stdout, stderr=completed.stderr)


def kernel32() -> Any:
    return ctypes.WinDLL("kernel32", use_last_error=True)


def create_file(path: str) -> int | None:
    k32 = kernel32()
    k32.CreateFileW.argtypes = [
        wintypes.LPCWSTR,
        wintypes.DWORD,
        wintypes.DWORD,
        wintypes.LPVOID,
        wintypes.DWORD,
        wintypes.DWORD,
        wintypes.HANDLE,
    ]
    k32.CreateFileW.restype = wintypes.HANDLE
    handle = k32.CreateFileW(
        path,
        GENERIC_READ | GENERIC_WRITE,
        FILE_SHARE_READ | FILE_SHARE_WRITE,
        None,
        OPEN_EXISTING,
        0,
        None,
    )
    if handle == INVALID_HANDLE_VALUE:
        return None
    return int(handle)


def close_handle(handle: int | None) -> None:
    if handle is None:
        return
    k32 = kernel32()
    k32.CloseHandle.argtypes = [wintypes.HANDLE]
    k32.CloseHandle.restype = wintypes.BOOL
    k32.CloseHandle(wintypes.HANDLE(handle))


def device_io_control(
    handle: int,
    code: int,
    in_buffer: Any | None,
    in_size: int,
    out_buffer: Any | None,
    out_size: int,
) -> tuple[bool, int, int]:
    k32 = kernel32()
    k32.DeviceIoControl.argtypes = [
        wintypes.HANDLE,
        wintypes.DWORD,
        wintypes.LPVOID,
        wintypes.DWORD,
        wintypes.LPVOID,
        wintypes.DWORD,
        ctypes.POINTER(wintypes.DWORD),
        wintypes.LPVOID,
    ]
    k32.DeviceIoControl.restype = wintypes.BOOL
    bytes_returned = wintypes.DWORD()
    ok = k32.DeviceIoControl(
        wintypes.HANDLE(handle),
        wintypes.DWORD(code),
        in_buffer,
        wintypes.DWORD(in_size),
        out_buffer,
        wintypes.DWORD(out_size),
        ctypes.byref(bytes_returned),
        None,
    )
    err = ctypes.get_last_error() if not ok else 0
    return bool(ok), int(bytes_returned.value), int(err)


def decode_utf16_from_buffer(buffer: ctypes.Array[Any], offset: int, byte_length: int | None) -> str:
    raw = bytes(buffer)
    if byte_length is None or byte_length <= offset:
        payload = raw[offset:]
    else:
        payload = raw[offset:byte_length]
    text = payload.decode("utf-16le", errors="ignore")
    return text.split("\x00", 1)[0].strip()


def normalize_device_path(symbolic_name: str) -> str:
    name = symbolic_name.strip()
    if name.startswith("\\??\\"):
        return "\\\\.\\" + name[4:]
    if name.startswith("\\\\?\\"):
        return name
    if name.startswith("\\"):
        return "\\\\.\\" + name.lstrip("\\")
    if name.startswith("\\\\.\\"):
        return name
    return "\\\\.\\" + name


def get_root_hub_name(hcd_handle: int) -> str | None:
    buffer = ctypes.create_string_buffer(VARIABLE_BUFFER_SIZE)
    ok, _, _ = device_io_control(
        hcd_handle,
        IOCTL_USB_GET_ROOT_HUB_NAME,
        None,
        0,
        buffer,
        len(buffer),
    )
    if not ok:
        return None
    actual_length = int.from_bytes(buffer.raw[:4], "little", signed=False)
    return decode_utf16_from_buffer(buffer, 4, actual_length)


def get_hub_port_count(hub_handle: int) -> int | None:
    info = USB_NODE_INFORMATION()
    info.NodeType = 0
    ok, _, _ = device_io_control(
        hub_handle,
        IOCTL_USB_GET_NODE_INFORMATION,
        ctypes.byref(info),
        ctypes.sizeof(info),
        ctypes.byref(info),
        ctypes.sizeof(info),
    )
    if not ok:
        return None
    return int(info.u.HubInformation.HubDescriptor.bNumberOfPorts)


def get_connection_info(hub_handle: int, port_number: int) -> USB_NODE_CONNECTION_INFORMATION_EX | None:
    info = USB_NODE_CONNECTION_INFORMATION_EX()
    info.ConnectionIndex = port_number
    ok, _, _ = device_io_control(
        hub_handle,
        IOCTL_USB_GET_NODE_CONNECTION_INFORMATION_EX,
        ctypes.byref(info),
        ctypes.sizeof(info),
        ctypes.byref(info),
        ctypes.sizeof(info),
    )
    return info if ok else None


def get_connection_info_v2(hub_handle: int, port_number: int) -> USB_NODE_CONNECTION_INFORMATION_EX_V2 | None:
    info = USB_NODE_CONNECTION_INFORMATION_EX_V2()
    info.ConnectionIndex = port_number
    info.Length = ctypes.sizeof(info)
    info.SupportedUsbProtocols = USB_PROTOCOL_USB110 | USB_PROTOCOL_USB200 | USB_PROTOCOL_USB300
    ok, _, _ = device_io_control(
        hub_handle,
        IOCTL_USB_GET_NODE_CONNECTION_INFORMATION_EX_V2,
        ctypes.byref(info),
        ctypes.sizeof(info),
        ctypes.byref(info),
        ctypes.sizeof(info),
    )
    return info if ok else None


def get_downstream_hub_name(hub_handle: int, port_number: int) -> str | None:
    buffer = ctypes.create_string_buffer(VARIABLE_BUFFER_SIZE)
    buffer.raw = port_number.to_bytes(4, "little") + buffer.raw[4:]
    ok, _, _ = device_io_control(
        hub_handle,
        IOCTL_USB_GET_NODE_CONNECTION_NAME,
        buffer,
        len(buffer),
        buffer,
        len(buffer),
    )
    if not ok:
        return None
    actual_length = int.from_bytes(buffer.raw[4:8], "little", signed=False)
    name = decode_utf16_from_buffer(buffer, 8, actual_length)
    return name or None


def fmt_hex_id(value: int | None, width: int = 4) -> str | None:
    if value is None:
        return None
    return f"0x{value:0{width}x}"


def fmt_bcd(value: int | None) -> str | None:
    if value is None:
        return None
    major = (value >> 8) & 0xFF
    minor = (value >> 4) & 0x0F
    patch = value & 0x0F
    return f"{major}.{minor}{patch}" if patch else f"{major}.{minor}"


def decode_supported_protocols(mask: int | None) -> list[str]:
    if mask is None:
        return []
    protocols: list[str] = []
    if mask & USB_PROTOCOL_USB110:
        protocols.append("USB 1.1")
    if mask & USB_PROTOCOL_USB200:
        protocols.append("USB 2.0")
    if mask & USB_PROTOCOL_USB300:
        protocols.append("USB 3.x")
    return protocols


def decode_speed(speed: int | None, v2_flags: int | None = None) -> dict[str, Any]:
    if speed is None:
        return {"name": "Unknown", "rate": "unknown", "code": None}

    operating_superspeed = bool(v2_flags is not None and (v2_flags & 0x1))
    operating_superspeed_plus = bool(v2_flags is not None and (v2_flags & 0x4))

    if operating_superspeed_plus:
        return {
            "name": "SuperSpeedPlus or higher",
            "rate": "10 Gb/s or faster",
            "code": "superspeed_plus_or_higher",
        }
    if operating_superspeed and speed <= 2:
        return {"name": "SuperSpeed", "rate": "5 Gb/s or faster", "code": 3}

    name, rate = USB_SPEEDS.get(speed, ("Unknown", "unknown"))
    return {"name": name, "rate": rate, "code": speed}


def decode_v2_flags(flags: int | None) -> dict[str, bool]:
    if flags is None:
        return {}
    return {
        "operating_at_superspeed_or_higher": bool(flags & 0x1),
        "superspeed_capable_or_higher": bool(flags & 0x2),
        "operating_at_superspeed_plus_or_higher": bool(flags & 0x4),
        "superspeed_plus_capable_or_higher": bool(flags & 0x8),
    }


def descriptor_to_dict(descriptor: USB_DEVICE_DESCRIPTOR) -> dict[str, Any]:
    if descriptor.bLength == 0 and descriptor.idVendor == 0 and descriptor.idProduct == 0:
        return {}
    return compact_none(
        {
            "usb_spec": fmt_bcd(int(descriptor.bcdUSB)),
            "vendor_id": fmt_hex_id(int(descriptor.idVendor)),
            "product_id": fmt_hex_id(int(descriptor.idProduct)),
            "device_release": fmt_bcd(int(descriptor.bcdDevice)),
            "device_class": int(descriptor.bDeviceClass),
            "device_subclass": int(descriptor.bDeviceSubClass),
            "device_protocol": int(descriptor.bDeviceProtocol),
            "num_configurations": int(descriptor.bNumConfigurations),
        }
    )


def connection_to_dict(
    hub_name: str,
    hub_path: str,
    port_number: int,
    info: USB_NODE_CONNECTION_INFORMATION_EX,
    v2: USB_NODE_CONNECTION_INFORMATION_EX_V2 | None,
    depth: int,
) -> dict[str, Any]:
    flags = int(v2.Flags) if v2 is not None else None
    descriptor = descriptor_to_dict(info.DeviceDescriptor)
    return compact_none(
        {
            "hub_name": hub_name,
            "hub_path": hub_path,
            "hub_depth": depth,
            "port_number": port_number,
            "connection_status": CONNECTION_STATUS.get(int(info.ConnectionStatus), str(int(info.ConnectionStatus))),
            "connected": int(info.ConnectionStatus) == 1,
            "device_is_hub": bool(info.DeviceIsHub),
            "device_address": int(info.DeviceAddress) if info.DeviceAddress else None,
            "speed": decode_speed(int(info.Speed), flags),
            "supported_protocols": decode_supported_protocols(int(v2.SupportedUsbProtocols) if v2 else None),
            "speed_flags": decode_v2_flags(flags),
            "descriptor": descriptor,
            "identity": {
                "vendor_id": descriptor.get("vendor_id"),
                "product_id": descriptor.get("product_id"),
            }
            if descriptor.get("vendor_id") or descriptor.get("product_id")
            else None,
        }
    )


def enumerate_hub(
    hub_name: str,
    hcd_name: str,
    depth: int,
    visited: set[str],
    warnings: list[str],
) -> list[dict[str, Any]]:
    if depth > MAX_HUB_DEPTH:
        warnings.append(f"Stopped at hub depth {depth}; possible loop below {hub_name}.")
        return []

    if hub_name.lower() in visited:
        return []
    visited.add(hub_name.lower())

    hub_path = normalize_device_path(hub_name)
    handle = create_file(hub_path)
    if handle is None:
        warnings.append(f"Could not open USB hub {hub_name}.")
        return []

    try:
        port_count = get_hub_port_count(handle)
        if not port_count:
            warnings.append(f"Could not read port count for USB hub {hub_name}.")
            return []

        connections: list[dict[str, Any]] = []
        for port_number in range(1, port_count + 1):
            info = get_connection_info(handle, port_number)
            if info is None:
                continue
            v2 = get_connection_info_v2(handle, port_number)
            record = connection_to_dict(
                hub_name=hub_name,
                hub_path=hub_path,
                port_number=port_number,
                info=info,
                v2=v2,
                depth=depth,
            )
            record["host_controller"] = hcd_name
            if should_keep_connection(record):
                connections.append(record)

            if bool(info.DeviceIsHub):
                downstream = get_downstream_hub_name(handle, port_number)
                if downstream:
                    record["downstream_hub_name"] = downstream
                    connections.extend(
                        enumerate_hub(
                            downstream,
                            hcd_name=hcd_name,
                            depth=depth + 1,
                            visited=visited,
                            warnings=warnings,
                        )
                    )
        return connections
    finally:
        close_handle(handle)


def should_keep_connection(record: dict[str, Any]) -> bool:
    if record.get("connected"):
        return True
    if record.get("descriptor"):
        return True
    status = record.get("connection_status")
    return status not in (None, "NoDeviceConnected")


def collect_usb_topology(max_hcd: int = MAX_HCD_SCAN) -> tuple[list[dict[str, Any]], list[str]]:
    warnings: list[str] = []
    connections: list[dict[str, Any]] = []
    found_controllers = 0
    visited_hubs: set[str] = set()

    for index in range(max_hcd):
        hcd_name = f"HCD{index}"
        hcd_path = f"\\\\.\\{hcd_name}"
        handle = create_file(hcd_path)
        if handle is None:
            continue

        found_controllers += 1
        try:
            root_hub = get_root_hub_name(handle)
        finally:
            close_handle(handle)

        if not root_hub:
            warnings.append(f"Could not resolve root hub for {hcd_name}.")
            continue
        connections.extend(enumerate_hub(root_hub, hcd_name, 0, visited_hubs, warnings))

    if found_controllers == 0:
        warnings.append(
            "No USB host controllers could be opened through \\\\.\\HCD*. "
            "The PnP fallback may still show devices, but link speed will be limited."
        )

    return connections, warnings


def collect_pnp_snapshot() -> tuple[dict[str, Any], list[str]]:
    script = r"""
$ErrorActionPreference = 'SilentlyContinue'
$items = Get-CimInstance Win32_PnPEntity | ForEach-Object {
  [pscustomobject]@{
    name = $_.Name
    pnp_device_id = $_.PNPDeviceID
    manufacturer = $_.Manufacturer
    service = $_.Service
    status = $_.Status
    class_guid = $_.ClassGuid
  }
}
[pscustomobject]@{
  usb_devices = @($items | Where-Object {
    $_.pnp_device_id -match '^(USB|USBSTOR)\\' -or
    $_.name -match 'USB|UCSI|Thunderbolt|USB4|Type-C'
  })
  typec_related = @($items | Where-Object {
    $_.name -match 'UCSI|USB4|Thunderbolt|Type-C|USB Connector' -or
    $_.pnp_device_id -match 'UCSI|USB4|THUNDERBOLT|UCM'
  })
} | ConvertTo-Json -Depth 5 -Compress
"""
    result = run_command(
        ["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-Command", script],
        timeout=35.0,
    )
    if result.error:
        return {"usb_devices": [], "typec_related": []}, [result.error]

    try:
        data = json.loads(result.stdout or "{}")
    except json.JSONDecodeError as exc:
        return {"usb_devices": [], "typec_related": []}, [f"Could not parse PowerShell JSON: {exc}"]

    return normalize_powershell_json(data), []


def normalize_powershell_json(value: Any) -> dict[str, Any]:
    if not isinstance(value, dict):
        return {"usb_devices": [], "typec_related": []}
    return {
        "usb_devices": ensure_list(value.get("usb_devices")),
        "typec_related": ensure_list(value.get("typec_related")),
    }


def ensure_list(value: Any) -> list[Any]:
    if value is None:
        return []
    if isinstance(value, list):
        return value
    return [value]


def parse_pnp_usb_identity(pnp_device_id: str | None) -> dict[str, Any]:
    if not pnp_device_id:
        return {}
    match = re.search(r"VID_([0-9A-Fa-f]{4}).*?PID_([0-9A-Fa-f]{4})", pnp_device_id)
    serial = pnp_device_id.rsplit("\\", 1)[-1] if "\\" in pnp_device_id else None
    return compact_none(
        {
            "vendor_id": f"0x{match.group(1).lower()}" if match else None,
            "product_id": f"0x{match.group(2).lower()}" if match else None,
            "serial": serial,
        }
    )


def enrich_with_pnp(connections: list[dict[str, Any]], pnp_devices: list[dict[str, Any]]) -> None:
    candidates = []
    for device in pnp_devices:
        identity = parse_pnp_usb_identity(device.get("pnp_device_id"))
        if not identity:
            continue
        candidates.append((identity, device))

    for connection in connections:
        identity = connection.get("identity") or {}
        vendor_id = identity.get("vendor_id")
        product_id = identity.get("product_id")
        if not vendor_id or not product_id:
            continue
        matches = [
            pnp
            for parsed, pnp in candidates
            if parsed.get("vendor_id") == vendor_id and parsed.get("product_id") == product_id
        ]
        if not matches:
            continue
        best = matches[0]
        connection["pnp"] = compact_none(
            {
                "name": clean_text(best.get("name")),
                "manufacturer": clean_text(best.get("manufacturer")),
                "pnp_device_id": clean_text(best.get("pnp_device_id")),
                "service": clean_text(best.get("service")),
                "status": clean_text(best.get("status")),
            }
        )


def collect_snapshot() -> dict[str, Any]:
    warnings: list[str] = []
    topology: list[dict[str, Any]] = []

    if platform.system() == "Windows":
        topology, topology_warnings = collect_usb_topology()
        warnings.extend(topology_warnings)
    else:
        warnings.append("USB topology IOCTL collection is available only on Windows.")

    pnp, pnp_warnings = collect_pnp_snapshot() if platform.system() == "Windows" else ({"usb_devices": [], "typec_related": []}, [])
    warnings.extend(pnp_warnings)
    enrich_with_pnp(topology, pnp.get("usb_devices", []))

    return {
        "timestamp": dt.datetime.now(dt.timezone.utc).astimezone().isoformat(timespec="seconds"),
        "host": {
            "system": platform.system(),
            "release": platform.release(),
            "version": platform.version(),
            "machine": platform.machine(),
        },
        "usb_connections": topology,
        "pnp_usb_devices": annotate_pnp_devices(pnp.get("usb_devices", [])),
        "typec_related_pnp_devices": pnp.get("typec_related", []),
        "capacity_assessment": assess_capacity(topology, pnp.get("typec_related", [])),
        "warnings": dedupe(warnings),
        "note": (
            "Windows can usually report observed USB device link speed and topology. "
            "It does not consistently expose USB-C PD cable e-marker data to normal applications, "
            "so true cable maximum wattage/speed may remain unknown."
        ),
    }


def annotate_pnp_devices(devices: list[dict[str, Any]]) -> list[dict[str, Any]]:
    annotated: list[dict[str, Any]] = []
    for device in devices:
        entry = dict(device)
        entry.update(parse_pnp_usb_identity(device.get("pnp_device_id")))
        annotated.append(compact_none(entry))
    return annotated


def assess_capacity(connections: list[dict[str, Any]], typec_related: list[dict[str, Any]]) -> dict[str, Any]:
    fastest = fastest_connection(connections)
    signals: list[str] = []
    limitations: list[str] = []

    if fastest:
        speed = fastest.get("speed", {})
        name = speed.get("name", "Unknown")
        rate = speed.get("rate", "unknown")
        label = connection_label(fastest)
        signals.append(f"Fastest observed USB link: {name} ({rate}) on {label}.")
    else:
        signals.append("No connected USB device with link-speed data was found.")

    if typec_related:
        signals.append(
            f"Found {len(typec_related)} USB-C/USB4/Thunderbolt-related PnP device(s); "
            "these may indicate installed connector manager drivers."
        )
    else:
        limitations.append("No USB-C connector manager metadata was visible through PnP/CIM.")

    limitations.append(
        "No USB-PD cable e-marker VDO path is exposed by this generic Windows collector."
    )
    limitations.append(
        "This is observed negotiated capability, not proof of the cable's maximum rating."
    )

    return {
        "observed_fastest_usb_link": fastest,
        "signals": signals,
        "limitations": limitations,
    }


def fastest_connection(connections: list[dict[str, Any]]) -> dict[str, Any] | None:
    def score(connection: dict[str, Any]) -> int:
        code = (connection.get("speed") or {}).get("code")
        if code == "superspeed_plus_or_higher":
            return 4
        if isinstance(code, int):
            return code
        return -1

    usable = [connection for connection in connections if connection.get("connected")]
    if not usable:
        return None
    return max(usable, key=score)


def connection_label(connection: dict[str, Any]) -> str:
    pnp = connection.get("pnp") or {}
    name = pnp.get("name") or "USB device"
    return f"{name}, {connection.get('host_controller')} hub port {connection.get('port_number')}"


def compact_none(data: dict[str, Any]) -> dict[str, Any]:
    return {key: value for key, value in data.items() if value is not None}


def clean_text(value: Any) -> str | None:
    if value is None:
        return None
    text = str(value).strip()
    return " ".join(text.split()) if text else None


def dedupe(values: list[str]) -> list[str]:
    seen: set[str] = set()
    result: list[str] = []
    for value in values:
        clean = value.strip()
        if clean and clean not in seen:
            seen.add(clean)
            result.append(clean)
    return result


def stable_snapshot(snapshot: dict[str, Any]) -> dict[str, Any]:
    clone = copy.deepcopy(snapshot)
    clone.pop("timestamp", None)
    clone.pop("warnings", None)
    return clone


def fingerprint(snapshot: dict[str, Any]) -> str:
    payload = json.dumps(stable_snapshot(snapshot), sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()


def print_json(snapshot: dict[str, Any]) -> None:
    print(json.dumps(snapshot, indent=2, sort_keys=True))


def print_human_snapshot(snapshot: dict[str, Any]) -> None:
    print(f"Windows USB Cable Inspector - {snapshot['timestamp']}")
    print()

    assessment = snapshot.get("capacity_assessment", {})
    print("Assessment")
    print("----------")
    for signal in assessment.get("signals", []):
        print(f"- {signal}")
    for limitation in assessment.get("limitations", []):
        print(f"- Limitation: {limitation}")
    print()

    connections = snapshot.get("usb_connections", [])
    if connections:
        print("USB Connections")
        print("---------------")
        for connection in connections:
            print(format_connection(connection))
            print()
    else:
        print("USB Connections")
        print("---------------")
        print("No USB topology connections were reported.")
        print()

    typec = snapshot.get("typec_related_pnp_devices", [])
    if typec:
        print("USB-C / USB4 Related PnP Devices")
        print("--------------------------------")
        for item in typec:
            print(f"- {item.get('name') or item.get('pnp_device_id')}")
        print()

    warnings = snapshot.get("warnings", [])
    if warnings:
        print("Warnings")
        print("--------")
        for warning in warnings:
            print(f"- {warning}")
        print()

    print("Note")
    print("----")
    print(snapshot["note"])


def format_connection(connection: dict[str, Any]) -> str:
    pnp = connection.get("pnp") or {}
    descriptor = connection.get("descriptor") or {}
    speed = connection.get("speed") or {}
    lines = [
        f"- {pnp.get('name') or 'USB device'}",
        f"  Host controller: {connection.get('host_controller')}",
        f"  Hub port: {connection.get('port_number')} on {connection.get('hub_name')}",
        f"  Status: {connection.get('connection_status')}",
        f"  Link: {speed.get('name', 'Unknown')} ({speed.get('rate', 'unknown')})",
        f"  VID/PID: {descriptor.get('vendor_id', 'unknown')} / {descriptor.get('product_id', 'unknown')}",
    ]
    if descriptor.get("usb_spec"):
        lines.append(f"  USB spec from descriptor: {descriptor['usb_spec']}")
    if connection.get("device_is_hub"):
        lines.append("  Device is a hub: yes")
    protocols = connection.get("supported_protocols")
    if protocols:
        lines.append(f"  Port protocols: {', '.join(protocols)}")
    flags = connection.get("speed_flags")
    if flags:
        flag_bits = [name for name, enabled in flags.items() if enabled]
        if flag_bits:
            lines.append(f"  Speed flags: {', '.join(flag_bits)}")
    if pnp.get("manufacturer"):
        lines.append(f"  Manufacturer: {pnp['manufacturer']}")
    if pnp.get("pnp_device_id"):
        lines.append(f"  PnP ID: {pnp['pnp_device_id']}")
    return "\n".join(lines)


def watch(args: argparse.Namespace) -> int:
    previous = collect_snapshot()
    previous_fingerprint = fingerprint(previous)
    if args.json:
        print_json({"event": "baseline", "snapshot": previous})
    else:
        print_human_snapshot(previous)
        print()
        print(f"Watching every {args.interval:g}s. Press Ctrl-C to stop.")

    try:
        while True:
            time.sleep(args.interval)
            current = collect_snapshot()
            current_fingerprint = fingerprint(current)
            if current_fingerprint == previous_fingerprint:
                continue
            if args.json:
                print_json({"event": "changed", "snapshot": current})
            else:
                print()
                print(f"Change detected - {current['timestamp']}")
                print_human_snapshot(current)
            previous = current
            previous_fingerprint = current_fingerprint
    except KeyboardInterrupt:
        if not args.json:
            print("\nStopped.")
        return 0


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="Report observed USB device link speed and USB-C-related metadata on Windows.",
    )
    parser.add_argument(
        "--watch",
        action="store_true",
        help="Poll for USB changes and print a report when something changes.",
    )
    parser.add_argument(
        "--interval",
        type=float,
        default=2.0,
        help="Polling interval for --watch, in seconds. Default: 2.",
    )
    parser.add_argument(
        "--json",
        action="store_true",
        help="Print machine-readable JSON instead of the human report.",
    )
    parser.add_argument(
        "--allow-non-windows",
        action="store_true",
        help="Run the PnP fallback path even when not on Windows. Useful only for parser tests.",
    )
    return parser


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)

    if args.interval <= 0:
        parser.error("--interval must be greater than 0")

    if platform.system() != "Windows" and not args.allow_non_windows:
        print("This tool is for Windows. Use usb_cable_inspector.py on macOS.", file=sys.stderr)
        return 2

    if args.watch:
        return watch(args)

    snapshot = collect_snapshot()
    if args.json:
        print_json(snapshot)
    else:
        print_human_snapshot(snapshot)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
