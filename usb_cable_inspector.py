#!/usr/bin/env python3
"""
Inspect USB-C ports, connected USB devices, and any USB-PD cable identity data
that macOS exposes.

This tool reports observed/negotiated data. A passive cable plugged into only
one Mac port usually does not enumerate as a device, so macOS may have no way
to know its true maximum speed or power rating. When an e-marker is exposed
over USB-PD, the raw identity VDOs are included.
"""

from __future__ import annotations

import argparse
import copy
import datetime as dt
import hashlib
import json
import platform
import re
import subprocess
import sys
import time
from dataclasses import dataclass, field
from typing import Any


USB_SPEEDS: dict[int, tuple[str, str]] = {
    0: ("Unknown", "unknown"),
    1: ("Full Speed", "12 Mb/s"),
    2: ("High Speed", "480 Mb/s"),
    3: ("SuperSpeed", "5 Gb/s"),
    4: ("SuperSpeedPlus", "10 Gb/s or faster"),
}


IOREG_OBJECT_RE = re.compile(
    r"^\s*(?:\|\s*)*\+-o\s+(?P<name>.*?)\s+<class\s+(?P<class>[^,>]+)"
)
IOREG_PROPERTY_RE = re.compile(r'^\s*(?:\|\s*)*"(?P<key>[^"]+)"\s+=\s+(?P<value>.*)$')
HEX_BYTES_RE = re.compile(r"<([0-9a-fA-F ]+)>")


@dataclass
class CommandResult:
    stdout: str = ""
    stderr: str = ""
    error: str | None = None


@dataclass
class RegistryObject:
    name: str
    class_name: str
    properties: dict[str, Any] = field(default_factory=dict)
    raw_properties: dict[str, str] = field(default_factory=dict)


def run_command(args: list[str], timeout: float = 12.0) -> CommandResult:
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


def parse_ioreg_value(raw: str) -> Any:
    raw = raw.strip()
    if raw == "Yes":
        return True
    if raw == "No":
        return False
    if raw == "<>":
        return ""
    if raw.startswith('"') and raw.endswith('"'):
        return raw[1:-1]
    if re.fullmatch(r"-?\d+", raw):
        return int(raw)
    if raw.startswith("<") and raw.endswith(">"):
        return normalize_hex_blob(raw)
    if raw.startswith("(") and raw.endswith(")"):
        return parse_ioreg_array(raw)
    return raw


def parse_ioreg_array(raw: str) -> list[Any]:
    body = raw[1:-1].strip()
    if not body:
        return []

    if all(part.strip().lstrip("-").isdigit() for part in body.split(",")):
        return [int(part.strip()) for part in body.split(",") if part.strip()]

    strings = re.findall(r'"([^"]*)"', body)
    if strings:
        return strings

    return [part.strip() for part in body.split(",") if part.strip()]


def normalize_hex_blob(raw: str) -> str:
    match = HEX_BYTES_RE.fullmatch(raw.strip())
    if not match:
        return raw.strip()
    return match.group(1).replace(" ", "").lower()


def parse_ioreg_objects(text: str) -> list[RegistryObject]:
    objects: list[RegistryObject] = []
    current: RegistryObject | None = None
    collecting_properties = False
    brace_depth = 0

    for line in text.splitlines():
        start = IOREG_OBJECT_RE.match(line)
        if start:
            if current is not None and not collecting_properties:
                objects.append(current)
            current = RegistryObject(
                name=start.group("name").strip(),
                class_name=start.group("class").strip(),
            )
            collecting_properties = False
            brace_depth = 0
            continue

        if current is None:
            continue

        if "{" in line and not collecting_properties:
            collecting_properties = True

        if collecting_properties:
            prop = IOREG_PROPERTY_RE.match(line)
            if prop:
                key = prop.group("key")
                value = prop.group("value").strip()
                current.raw_properties[key] = value
                current.properties[key] = parse_ioreg_value(value)

            brace_depth += line.count("{") - line.count("}")
            if brace_depth <= 0:
                objects.append(current)
                current = None
                collecting_properties = False
                brace_depth = 0

    if current is not None:
        objects.append(current)

    return objects


def parse_location_id(value: Any) -> int | None:
    if value is None:
        return None
    if isinstance(value, int):
        return value
    if isinstance(value, str):
        text = value.strip()
        try:
            if text.lower().startswith("0x"):
                return int(text, 16)
            return int(text)
        except ValueError:
            return None
    return None


def port_number_from_location_id(location_id: int | None) -> int | None:
    if location_id is None:
        return None
    return ((location_id >> 24) & 0x0F) + 1


def fmt_hex_id(value: Any, width: int = 4) -> str | None:
    if value is None:
        return None
    if isinstance(value, int):
        return f"0x{value:0{width}x}"
    if isinstance(value, str):
        match = re.match(r"0x[0-9a-fA-F]+", value.strip())
        if match:
            return match.group(0).lower()
        if value.strip().isdigit():
            return f"0x{int(value):0{width}x}"
    return str(value)


def fmt_bcd_usb(value: Any) -> str | None:
    if not isinstance(value, int):
        return None
    major = (value >> 8) & 0xFF
    minor = (value >> 4) & 0x0F
    patch = value & 0x0F
    if patch:
        return f"{major}.{minor}{patch}"
    return f"{major}.{minor}"


def fmt_bcd_device(value: Any) -> str | None:
    if value is None:
        return None
    if isinstance(value, str):
        return value
    if isinstance(value, int):
        major = (value >> 8) & 0xFF
        minor = value & 0xFF
        return f"{major}.{minor:02x}"
    return str(value)


def decode_usb_speed(code: Any) -> dict[str, Any]:
    if not isinstance(code, int):
        return {"code": code, "name": "Unknown", "rate": "unknown"}
    name, rate = USB_SPEEDS.get(code, ("Unknown", "unknown"))
    return {"code": code, "name": name, "rate": rate}


def extract_vdos(raw_metadata: str | None) -> list[str]:
    if not raw_metadata:
        return []
    match = re.search(r'"VDOs"\s*=\s*\((?P<body>.*?)\)', raw_metadata)
    if not match:
        return []
    return [f"0x{blob}" for blob in re.findall(r"<([0-9a-fA-F]+)>", match.group("body"))]


def extract_metadata_int(raw_metadata: str | None, key: str) -> int | None:
    if not raw_metadata:
        return None
    match = re.search(rf'"{re.escape(key)}"\s*=\s*(\d+)', raw_metadata)
    if not match:
        return None
    return int(match.group(1))


def decode_pd_revision(value: Any) -> str | None:
    if value is None:
        return None
    if value == 2:
        return "USB PD 2.0"
    if value == 3:
        return "USB PD 3.x"
    return str(value)


def decode_cable_vdo(vdos: list[str], active_cable: bool | None = None) -> dict[str, Any]:
    """Best-effort decode of fields that are useful and low-risk to expose.

    USB-PD identity VDO layouts have revision differences, so this keeps the
    raw VDOs and only derives a small, explicitly best-effort summary.
    """

    decoded: dict[str, Any] = {"raw_vdos": vdos}
    if len(vdos) < 4:
        return decoded

    try:
        cable_vdo = int(vdos[3], 16)
    except ValueError:
        return decoded

    speed_code = cable_vdo & 0b111
    speed_map = {
        0: "USB 2.0 only or unspecified",
        1: "USB 3.2 Gen 1 class",
        2: "USB 3.2 Gen 2 / USB4 Gen 2 class",
        3: "USB4 Gen 3 class",
    }
    current_code = (cable_vdo >> 5) & 0b11
    current_map = {
        0: "USB Type-C default current or unspecified",
        1: "3 A",
        2: "5 A",
    }
    voltage_code = (cable_vdo >> 9) & 0b11
    voltage_map = {
        0: "20 V",
        1: "30 V",
        2: "40 V",
        3: "50 V",
    }

    decoded["best_effort_cable_vdo"] = {
        "vdo": vdos[3],
        "active_cable": active_cable,
        "highest_usb_speed_hint": speed_map.get(speed_code, f"reserved ({speed_code})"),
        "current_handling_hint": current_map.get(current_code, f"reserved ({current_code})"),
        "voltage_handling_hint": voltage_map.get(voltage_code, f"reserved ({voltage_code})"),
        "note": "Decoded conservatively from the exposed PD VDO; keep raw_vdos for exact verification.",
    }
    return decoded


def extract_power_source_options(raw_options: str | None) -> list[dict[str, Any]]:
    if not raw_options:
        return []

    options: list[dict[str, Any]] = []
    for item in re.findall(r"\{([^{}]+)\}", raw_options):
        option: dict[str, Any] = {}
        for key, out_key in [
            ("Max Current (mA)", "max_current_ma"),
            ("Max Power (mW)", "max_power_mw"),
            ("Voltage (mV)", "voltage_mv"),
        ]:
            match = re.search(rf'"{re.escape(key)}"\s*=\s*(\d+)', item)
            if match:
                option[out_key] = int(match.group(1))

        class_match = re.search(r'"Class"\s*=\s*"([^"]+)"', item)
        if class_match:
            option["class"] = class_match.group(1)

        uuid_match = re.search(r'"UUID"\s*=\s*"([^"]+)"', item)
        if uuid_match:
            option["uuid"] = uuid_match.group(1)

        if option:
            options.append(option)

    return options


def load_system_profiler() -> tuple[dict[str, Any], list[str]]:
    result = run_command(
        ["system_profiler", "-json", "SPUSBDataType", "SPThunderboltDataType", "SPPowerDataType"],
        timeout=25.0,
    )
    warnings: list[str] = []
    if result.error:
        warnings.append(result.error)
        return {}, warnings
    if result.stderr.strip():
        warnings.extend(filter_system_profiler_warnings(result.stderr))
    try:
        return json.loads(result.stdout), warnings
    except json.JSONDecodeError as exc:
        warnings.append(f"Could not parse system_profiler JSON: {exc}")
        return {}, warnings


def filter_system_profiler_warnings(stderr: str) -> list[str]:
    other_lines: list[str] = []

    for line in stderr.splitlines():
        if "SPUSBDevice: IOCreatePlugInInterfaceForService failed" in line:
            continue
        elif line.strip():
            other_lines.append(line.strip())

    return other_lines


def collect_usb_ioreg_devices() -> tuple[list[dict[str, Any]], list[str]]:
    result = run_command(["ioreg", "-p", "IOUSB", "-w0", "-l"])
    if result.error:
        return [], [result.error]

    devices: list[dict[str, Any]] = []
    for obj in parse_ioreg_objects(result.stdout):
        if obj.class_name != "IOUSBHostDevice":
            continue

        props = obj.properties
        location_id = parse_location_id(props.get("locationID"))
        if location_id is None and not any(
            key in props
            for key in ("USB Product Name", "kUSBProductString", "idVendor", "idProduct")
        ):
            continue

        speed_code = props.get("Device Speed", props.get("USBSpeed"))
        devices.append(
            compact_none(
                {
                    "name": clean_text(
                        props.get("USB Product Name")
                        or props.get("kUSBProductString")
                        or obj.name.split("@", 1)[0]
                    ),
                    "manufacturer": clean_text(
                        props.get("USB Vendor Name") or props.get("kUSBVendorString")
                    ),
                    "vendor_id": fmt_hex_id(props.get("idVendor")),
                    "product_id": fmt_hex_id(props.get("idProduct")),
                    "serial": clean_text(
                        props.get("USB Serial Number") or props.get("kUSBSerialNumberString")
                    ),
                    "location_id": f"0x{location_id:08x}" if location_id is not None else None,
                    "port_number_guess": port_number_from_location_id(location_id),
                    "usb_speed": decode_usb_speed(speed_code),
                    "usb_spec": fmt_bcd_usb(props.get("bcdUSB")),
                    "device_release": fmt_bcd_device(props.get("bcdDevice")),
                    "class": obj.class_name,
                }
            )
        )
    return devices, []


def collect_usb_devices_from_profiler(data: dict[str, Any]) -> list[dict[str, Any]]:
    devices: list[dict[str, Any]] = []

    def walk(item: dict[str, Any], bus_name: str | None = None, path: list[str] | None = None) -> None:
        path = path or []
        name = clean_text(item.get("_name"))
        next_path = path + ([name] if name else [])
        has_identity = any(
            key in item
            for key in ("vendor_id", "product_id", "location_id", "serial_num", "manufacturer")
        )
        if has_identity:
            location_id = parse_location_id(item.get("location_id"))
            devices.append(
                compact_none(
                    {
                        "name": name,
                        "manufacturer": clean_text(item.get("manufacturer")),
                        "vendor_id": parse_profiler_vendor_id(item.get("vendor_id")),
                        "product_id": item.get("product_id"),
                        "serial": clean_text(item.get("serial_num")),
                        "location_id": f"0x{location_id:08x}" if location_id is not None else item.get("location_id"),
                        "port_number_guess": port_number_from_location_id(location_id),
                        "device_release": item.get("bcd_device"),
                        "bus": bus_name,
                        "path": " / ".join(part for part in next_path if part),
                    }
                )
            )

        for child in item.get("_items", []) or []:
            if isinstance(child, dict):
                walk(child, bus_name or name, next_path)

    for bus in data.get("SPUSBDataType", []) or []:
        if isinstance(bus, dict):
            bus_name = clean_text(bus.get("_name"))
            for child in bus.get("_items", []) or []:
                if isinstance(child, dict):
                    walk(child, bus_name, [bus_name] if bus_name else [])

    return devices


def parse_profiler_vendor_id(value: Any) -> Any:
    if not isinstance(value, str):
        return value
    match = re.match(r"0x[0-9a-fA-F]+", value.strip())
    return match.group(0).lower() if match else value


def merge_usb_device_sources(
    profiler_devices: list[dict[str, Any]],
    ioreg_devices: list[dict[str, Any]],
) -> list[dict[str, Any]]:
    by_location: dict[str, dict[str, Any]] = {}
    ordered_locations: list[str] = []

    for source in (profiler_devices, ioreg_devices):
        for device in source:
            key = device.get("location_id") or device.get("name") or json.dumps(device, sort_keys=True)
            if key not in by_location:
                by_location[key] = {}
                ordered_locations.append(key)
            merged = by_location[key]
            for field_name, value in device.items():
                if value is not None and field_name not in merged:
                    merged[field_name] = value

    return [by_location[key] for key in ordered_locations]


def collect_ports(include_raw: bool = False) -> tuple[list[dict[str, Any]], list[str]]:
    warnings: list[str] = []
    objects: list[RegistryObject] = []
    for class_name in ("AppleTCControllerType10", "AppleTCControllerType11"):
        result = run_command(["ioreg", "-p", "IOAccessory", "-w0", "-r", "-l", "-c", class_name])
        if result.error:
            warnings.append(result.error)
            continue
        objects.extend(parse_ioreg_objects(result.stdout))

    ports: list[dict[str, Any]] = []
    for obj in objects:
        props = obj.properties
        port_type = clean_text(props.get("PortTypeDescription"))
        if port_type != "USB-C":
            continue

        raw_props = obj.raw_properties
        port = compact_none(
            {
                "port_number": props.get("PortNumber"),
                "description": clean_text(props.get("PortDescription") or props.get("Description") or obj.name),
                "port_type": port_type,
                "connected": props.get("IOAccessoryDetect"),
                "connection_active": props.get("ConnectionActive"),
                "connection_uuid": props.get("ConnectionUUID"),
                "usb_connect": clean_text(props.get("IOAccessoryUSBConnectString")),
                "usb_active": props.get("IOAccessoryUSBActive"),
                "usb_superspeed_active": props.get("IOAccessoryUSBSuperSpeedActive"),
                "active_transports": props.get("TransportsActive"),
                "provisioned_transports": props.get("TransportsProvisioned"),
                "supported_transports": props.get("TransportsSupported"),
                "active_cable": props.get("ActiveCable"),
                "optical_cable": props.get("OpticalCable"),
                "displayport_pin_assignment": props.get("DisplayPortPinAssignment"),
                "hpd_asserted": props.get("HPDAsserted"),
                "authorization_required": props.get("AuthorizationRequired"),
                "authorization_status": clean_text(props.get("UserAuthorizationStatusDescription")),
                "plug_orientation": props.get("PlugOrientation"),
                "plug_event_count": props.get("Plug Event Count"),
                "power_current_limits": props.get("IOAccessoryPowerCurrentLimits"),
                "sleep_power_current_limit_ma": props.get("IOAccessorySleepPowerCurrentLimit"),
                "raw_status_reg": raw_props.get("Status Reg"),
                "raw_data_status_reg": raw_props.get("Data Status Reg"),
                "raw_cf_vid_status_reg": raw_props.get("CF VID Status Reg"),
            }
        )
        if include_raw:
            port["raw_ioreg_properties"] = raw_props
        ports.append(port)

    return sorted(ports, key=lambda item: item.get("port_number") or 0), warnings


def collect_cc_components(include_raw: bool = False) -> tuple[list[dict[str, Any]], list[str]]:
    result = run_command(["ioreg", "-p", "IOService", "-w0", "-r", "-l", "-c", "IOPortTransportComponentCC"])
    if result.error:
        return [], [result.error]

    components: list[dict[str, Any]] = []
    for obj in parse_ioreg_objects(result.stdout):
        props = obj.properties
        raw = obj.raw_properties
        raw_metadata = raw.get("Metadata")
        address = clean_text(props.get("AddressDescription") or props.get("Address Description") or props.get("ComponentName"))
        port_number = props.get("ParentPortNumber") or props.get("ParentBuiltInPortNumber")
        vdos = extract_vdos(raw_metadata)
        component = compact_none(
            {
                "port_number": port_number,
                "address": address,
                "kind": classify_pd_address(address),
                "description": clean_text(props.get("Description") or obj.name),
                "vendor_id": fmt_hex_id(props.get("Vendor ID") or extract_metadata_int(raw_metadata, "Vendor ID")),
                "product_id": fmt_hex_id(props.get("Product ID") or extract_metadata_int(raw_metadata, "Product ID")),
                "bcd_device": fmt_bcd_device(extract_metadata_int(raw_metadata, "bcdDevice")),
                "specification_revision": decode_pd_revision(props.get("Specification Revision")),
                "raw_vdos": vdos,
            }
        )
        if classify_pd_address(address) == "cable_e_marker":
            component["cable_vdo_decode"] = decode_cable_vdo(vdos)
        if include_raw:
            component["raw_ioreg_properties"] = raw
        components.append(component)

    return components, []


def classify_pd_address(address: str | None) -> str:
    if not address:
        return "unknown"
    normalized = address.replace(" ", "")
    if normalized == "SOP":
        return "connected_partner"
    if normalized in {"SOP'", "SOP''", "SOPp", "SOPpp"}:
        return "cable_e_marker"
    return "unknown"


def collect_power_sources(include_raw: bool = False) -> tuple[list[dict[str, Any]], list[str]]:
    result = run_command(["ioreg", "-p", "IOService", "-w0", "-r", "-l", "-c", "IOPortFeaturePowerSource"])
    if result.error:
        return [], [result.error]

    sources: list[dict[str, Any]] = []
    for obj in parse_ioreg_objects(result.stdout):
        props = obj.properties
        raw = obj.raw_properties
        source = compact_none(
            {
                "port_number": props.get("ParentPortNumber") or props.get("ParentBuiltInPortNumber"),
                "name": clean_text(props.get("PowerSourceName") or obj.name),
                "description": clean_text(props.get("Description")),
                "priority": props.get("Priority"),
                "options": extract_power_source_options(raw.get("PowerSourceOptions")),
            }
        )
        if include_raw:
            source["raw_ioreg_properties"] = raw
        sources.append(source)

    return sources, []


def collect_thunderbolt_ports(data: dict[str, Any]) -> list[dict[str, Any]]:
    ports: list[dict[str, Any]] = []
    for bus in data.get("SPThunderboltDataType", []) or []:
        if not isinstance(bus, dict):
            continue
        for key, value in bus.items():
            if not key.startswith("receptacle_") or not isinstance(value, dict):
                continue
            port_number = parse_int(value.get("receptacle_id_key"))
            ports.append(
                compact_none(
                    {
                        "port_number": port_number,
                        "bus": bus.get("_name"),
                        "controller": clean_text(bus.get("device_name_key")),
                        "vendor": clean_text(bus.get("vendor_name_key")),
                        "current_speed": clean_text(value.get("current_speed_key")),
                        "status": clean_text(value.get("receptacle_status_key")),
                        "link_status": clean_text(value.get("link_status_key")),
                    }
                )
            )
    return ports


def parse_int(value: Any) -> int | None:
    if value is None:
        return None
    if isinstance(value, int):
        return value
    if isinstance(value, str):
        try:
            return int(value, 0)
        except ValueError:
            return None
    return None


def attach_related_data(
    ports: list[dict[str, Any]],
    usb_devices: list[dict[str, Any]],
    cc_components: list[dict[str, Any]],
    power_sources: list[dict[str, Any]],
    thunderbolt_ports: list[dict[str, Any]],
) -> None:
    for port in ports:
        port_number = port.get("port_number")
        port["usb_devices"] = [
            device for device in usb_devices if device.get("port_number_guess") == port_number
        ]
        port["pd_components"] = [
            component for component in cc_components if component.get("port_number") == port_number
        ]
        port["power_sources"] = [
            source for source in power_sources if source.get("port_number") == port_number
        ]
        port["thunderbolt_usb4"] = next(
            (tb for tb in thunderbolt_ports if tb.get("port_number") == port_number),
            None,
        )
        port["capacity_assessment"] = assess_port_capacity(port)


def summarize_macos_capacity(ports: list[dict[str, Any]]) -> dict[str, Any]:
    connected_ports = [port for port in ports if port_is_connected(port)]
    cable_markers = find_cable_markers(ports)
    fastest = fastest_port_usb_link(ports)
    best_power = best_port_power_option(ports)
    active_tb = [
        port
        for port in ports
        if (port.get("thunderbolt_usb4") or {}).get("status") not in (None, "receptacle_no_devices_connected")
    ]
    active_displayport = [
        port for port in ports if "DisplayPort" in (port.get("active_transports") or [])
    ]

    signals: list[str] = []
    limitations: list[str] = []

    if not ports:
        limitations.append("No Apple USB-C controller port records were found in IORegistry.")
    if not connected_ports:
        signals.append("No active USB-C connection is currently visible to macOS.")
    if cable_markers:
        port_numbers = sorted(
            {marker["port_number"] for marker in cable_markers if marker.get("port_number") is not None}
        )
        port_label = ", ".join(str(number) for number in port_numbers) if port_numbers else "an unknown port"
        signals.append(
            f"Cable e-marker identity is exposed on port(s) {port_label}; this is the strongest OS-visible cable evidence."
        )
    else:
        if connected_ports:
            labels = ", ".join(
                str(port.get("port_number"))
                for port in connected_ports
                if port.get("port_number") is not None
            )
            signals.append(
                "USB-C connection is visible"
                f" on port(s) {labels or 'unknown'}, but cable identity is not exposed to macOS."
            )
        limitations.append(
            "No cable e-marker VDOs were exposed, so true maximum speed and wattage remain inferred from observed behavior."
        )
    if fastest:
        link = fastest["usb_link"]
        device = fastest.get("device") or {}
        signals.append(
            "Fastest observed USB link: "
            f"{link.get('name')} ({link.get('rate')})"
            f" on port {fastest.get('port_number')} via {device.get('name', 'USB device')}."
        )
    if best_power:
        option = best_power["power_option"]
        signals.append(
            "Best exposed power option: "
            f"{option.get('max_power_mw', 0) / 1000:g} W "
            f"on port {best_power.get('port_number')}."
        )
    if active_tb:
        labels = ", ".join(str(port.get("port_number")) for port in active_tb if port.get("port_number") is not None)
        signals.append(f"Thunderbolt/USB4 activity is visible on port(s) {labels or 'unknown'}.")
    if active_displayport:
        labels = ", ".join(
            str(port.get("port_number")) for port in active_displayport if port.get("port_number") is not None
        )
        signals.append(f"DisplayPort alternate mode is active on port(s) {labels or 'unknown'}.")

    if cable_markers:
        confidence = "strong"
        recommendation = "Use the raw VDOs for exact cable identity verification if you need a spec-level answer."
    elif fastest or best_power or active_tb or active_displayport:
        confidence = "medium"
        recommendation = (
            "This is a negotiated-capability result; use an e-marked cable path or hardware cable tester "
            "for a guaranteed maximum rating."
        )
    elif connected_ports:
        confidence = "low"
        recommendation = "Connect the far end to a charger, dock, display, SSD, hub, or phone and rerun with --watch."
    else:
        confidence = "none"
        recommendation = "Plug in the cable and connect the far end to a real device or charger, then rerun the report."

    return compact_none(
        {
            "platform_focus": "macOS primary",
            "confidence": confidence,
            "connected_port_count": len(connected_ports),
            "has_cable_e_marker": bool(cable_markers),
            "cable_e_markers": cable_markers,
            "observed_fastest_usb_link": fastest,
            "observed_best_power_option": best_power,
            "signals": signals,
            "limitations": limitations,
            "recommendation": recommendation,
        }
    )


def port_is_connected(port: dict[str, Any]) -> bool:
    assessment = port.get("capacity_assessment") or {}
    return bool(
        port.get("connected")
        or port.get("connection_active")
        or port.get("usb_devices")
        or assessment.get("status") == "connected"
    )


def find_cable_markers(ports: list[dict[str, Any]]) -> list[dict[str, Any]]:
    markers: list[dict[str, Any]] = []
    for port in ports:
        for component in port.get("pd_components", []) or []:
            if component.get("kind") != "cable_e_marker":
                continue
            marker = compact_none(
                {
                    "port_number": port.get("port_number"),
                    "address": component.get("address"),
                    "vendor_id": component.get("vendor_id"),
                    "product_id": component.get("product_id"),
                    "bcd_device": component.get("bcd_device"),
                    "specification_revision": component.get("specification_revision"),
                    "raw_vdos": component.get("raw_vdos"),
                    "cable_vdo_decode": component.get("cable_vdo_decode"),
                }
            )
            markers.append(marker)
    return markers


def fastest_port_usb_link(ports: list[dict[str, Any]]) -> dict[str, Any] | None:
    best: dict[str, Any] | None = None
    best_score = -1
    for port in ports:
        for device in port.get("usb_devices", []) or []:
            speed = device.get("usb_speed")
            if not isinstance(speed, dict):
                continue
            score = usb_speed_score(speed)
            if score <= best_score:
                continue
            best_score = score
            best = compact_none(
                {
                    "port_number": port.get("port_number"),
                    "port_description": port.get("description"),
                    "usb_link": speed,
                    "device": compact_none(
                        {
                            "name": device.get("name"),
                            "manufacturer": device.get("manufacturer"),
                            "vendor_id": device.get("vendor_id"),
                            "product_id": device.get("product_id"),
                            "location_id": device.get("location_id"),
                        }
                    ),
                }
            )
    return best


def usb_speed_score(speed: dict[str, Any]) -> int:
    code = speed.get("code")
    if isinstance(code, int):
        return code
    return -1


def best_port_power_option(ports: list[dict[str, Any]]) -> dict[str, Any] | None:
    best: dict[str, Any] | None = None
    best_power = -1
    for port in ports:
        for source in port.get("power_sources", []) or []:
            for option in source.get("options", []) or []:
                power = option.get("max_power_mw", 0)
                if power <= best_power:
                    continue
                best_power = power
                best = compact_none(
                    {
                        "port_number": port.get("port_number"),
                        "port_description": port.get("description"),
                        "source": source.get("name"),
                        "power_option": dict(option),
                    }
                )
    return best


def assess_port_capacity(port: dict[str, Any]) -> dict[str, Any]:
    connected = bool(port.get("connected") or port.get("connection_active"))
    devices = port.get("usb_devices", [])
    power_sources = port.get("power_sources", [])
    pd_components = port.get("pd_components", [])
    cable_markers = [
        component for component in pd_components if component.get("kind") == "cable_e_marker"
    ]

    max_speed = max_usb_speed(devices)
    power_option = max_power_option(power_sources)
    signals: list[str] = []
    limitations: list[str] = []

    if not connected and not devices:
        signals.append("No active USB-C connection detected on this port.")
    else:
        if cable_markers:
            signals.append("A USB-PD cable e-marker is exposed; raw VDOs are included.")
        else:
            limitations.append("No cable e-marker was exposed to macOS for this port.")

        if max_speed:
            signals.append(f"Fastest enumerated USB device link: {max_speed['name']} ({max_speed['rate']}).")
        elif port.get("usb_superspeed_active"):
            signals.append("SuperSpeed USB lanes are active, but no individual USB device speed was resolved.")
        elif "USB2" in (port.get("active_transports") or []):
            signals.append("USB2 transport is active.")

        tb = port.get("thunderbolt_usb4")
        if tb and tb.get("status") != "receptacle_no_devices_connected":
            signals.append(f"Thunderbolt/USB4 receptacle reports {tb.get('current_speed')}.")

        if "DisplayPort" in (port.get("active_transports") or []):
            signals.append("DisplayPort alternate mode is active.")

        if power_option:
            watts = power_option.get("max_power_mw", 0) / 1000.0
            volts = power_option.get("voltage_mv", 0) / 1000.0
            amps = power_option.get("max_current_ma", 0) / 1000.0
            signals.append(f"Best exposed source option: {watts:g} W ({volts:g} V at {amps:g} A).")

    if not cable_markers and connected:
        limitations.append(
            "The report is an observed negotiated capability, not proof of the cable's maximum rating."
        )
    if connected and not devices and not cable_markers:
        limitations.append(
            "A cable by itself may only show CC attach state; connect a charger, dock, display, or USB device for more evidence."
        )

    return compact_none(
        {
            "status": "connected" if connected or devices else "no_connection",
            "has_cable_e_marker": bool(cable_markers),
            "observed_fastest_usb_link": max_speed,
            "observed_best_power_source_option": power_option,
            "signals": signals,
            "limitations": limitations,
        }
    )


def max_usb_speed(devices: list[dict[str, Any]]) -> dict[str, Any] | None:
    best: dict[str, Any] | None = None
    for device in devices:
        speed = device.get("usb_speed")
        if not isinstance(speed, dict) or not isinstance(speed.get("code"), int):
            continue
        if best is None or speed["code"] > best["code"]:
            best = speed
    return best


def max_power_option(power_sources: list[dict[str, Any]]) -> dict[str, Any] | None:
    best: dict[str, Any] | None = None
    for source in power_sources:
        for option in source.get("options", []) or []:
            if best is None or option.get("max_power_mw", 0) > best.get("max_power_mw", 0):
                best = dict(option)
                best["source"] = source.get("name")
    return best


def collect_snapshot(include_raw: bool = False) -> dict[str, Any]:
    warnings: list[str] = []
    profiler, profiler_warnings = load_system_profiler()
    warnings.extend(profiler_warnings)

    profiler_devices = collect_usb_devices_from_profiler(profiler)
    ioreg_devices, usb_warnings = collect_usb_ioreg_devices()
    warnings.extend(usb_warnings)
    usb_devices = merge_usb_device_sources(profiler_devices, ioreg_devices)

    ports, port_warnings = collect_ports(include_raw=include_raw)
    warnings.extend(port_warnings)
    cc_components, cc_warnings = collect_cc_components(include_raw=include_raw)
    warnings.extend(cc_warnings)
    power_sources, power_warnings = collect_power_sources(include_raw=include_raw)
    warnings.extend(power_warnings)
    thunderbolt_ports = collect_thunderbolt_ports(profiler)

    attach_related_data(ports, usb_devices, cc_components, power_sources, thunderbolt_ports)
    capacity_summary = summarize_macos_capacity(ports)

    return {
        "timestamp": dt.datetime.now(dt.timezone.utc).astimezone().isoformat(timespec="seconds"),
        "host": {
            "system": platform.system(),
            "release": platform.release(),
            "machine": platform.machine(),
        },
        "capacity_summary": capacity_summary,
        "ports": ports,
        "usb_devices": usb_devices,
        "warnings": dedupe(warnings),
        "note": (
            "macOS can report negotiated/observed USB-C, USB-PD, Thunderbolt, and USB device data. "
            "A passive cable plugged into only one port often cannot reveal its true max speed or wattage."
        ),
    }


def clean_text(value: Any) -> str | None:
    if value is None:
        return None
    text = str(value).strip()
    return " ".join(text.split()) if text else None


def compact_none(data: dict[str, Any]) -> dict[str, Any]:
    return {key: value for key, value in data.items() if value is not None}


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
    copy_snapshot = copy.deepcopy(snapshot)
    copy_snapshot.pop("timestamp", None)
    copy_snapshot.pop("warnings", None)
    return copy_snapshot


def fingerprint(snapshot: dict[str, Any]) -> str:
    payload = json.dumps(stable_snapshot(snapshot), sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()


def port_index(snapshot: dict[str, Any]) -> dict[int, dict[str, Any]]:
    ports: dict[int, dict[str, Any]] = {}
    for port in snapshot.get("ports", []):
        number = port.get("port_number")
        if isinstance(number, int):
            ports[number] = port
    return ports


def summarize_changes(previous: dict[str, Any], current: dict[str, Any]) -> dict[str, Any]:
    previous_ports = port_index(previous)
    current_ports = port_index(current)
    changed_ports: list[int] = []
    for number in sorted(set(previous_ports) | set(current_ports)):
        old = previous_ports.get(number)
        new = current_ports.get(number)
        if json.dumps(old, sort_keys=True) != json.dumps(new, sort_keys=True):
            changed_ports.append(number)

    previous_devices = {
        device_identity(device): device for device in previous.get("usb_devices", [])
    }
    current_devices = {
        device_identity(device): device for device in current.get("usb_devices", [])
    }
    added = [current_devices[key] for key in sorted(set(current_devices) - set(previous_devices))]
    removed = [previous_devices[key] for key in sorted(set(previous_devices) - set(current_devices))]

    return {
        "changed_ports": changed_ports,
        "added_usb_devices": added,
        "removed_usb_devices": removed,
    }


def device_identity(device: dict[str, Any]) -> str:
    fields = [
        device.get("location_id"),
        device.get("vendor_id"),
        device.get("product_id"),
        device.get("serial"),
        device.get("name"),
    ]
    return "|".join(str(field) for field in fields if field is not None)


def print_human_snapshot(snapshot: dict[str, Any], only_ports: set[int] | None = None) -> None:
    print(f"USB-C Cable Inspector - {snapshot['timestamp']}")
    print()

    if only_ports is None:
        print_capacity_summary(snapshot.get("capacity_summary") or {})
        print()

    ports = snapshot.get("ports", [])
    if only_ports is not None:
        ports = [port for port in ports if port.get("port_number") in only_ports]

    for port in ports:
        print(format_port(port))
        print()

    warnings = snapshot.get("warnings", [])
    if warnings:
        print("Warnings:")
        for warning in warnings:
            for line in warning.splitlines():
                print(f"  - {line}")
        print()

    print("Note:")
    print(f"  {snapshot['note']}")


def print_capacity_summary(summary: dict[str, Any]) -> None:
    print("Overall Assessment")
    print("------------------")
    print(f"Confidence: {summary.get('confidence', 'unknown')}")
    for signal in summary.get("signals", []):
        print(f"- {signal}")
    for limitation in summary.get("limitations", []):
        print(f"- Limitation: {limitation}")
    if summary.get("recommendation"):
        print(f"Recommendation: {summary['recommendation']}")


def format_port(port: dict[str, Any]) -> str:
    lines: list[str] = []
    title = port.get("description") or f"Port {port.get('port_number')}"
    lines.append(f"{title}")
    lines.append("-" * len(title))
    lines.append(f"Connected: {yes_no(port.get('connected') or port.get('connection_active'))}")
    lines.append(f"USB attach: {port.get('usb_connect', 'Unknown')}")
    lines.append(f"Active transports: {fmt_list(port.get('active_transports'))}")
    lines.append(f"Provisioned transports: {fmt_list(port.get('provisioned_transports'))}")
    lines.append(f"SuperSpeed active: {yes_no(port.get('usb_superspeed_active'))}")
    lines.append(f"Active/electronically active cable flag: {yes_no(port.get('active_cable'))}")
    lines.append(f"Optical cable: {yes_no(port.get('optical_cable'))}")

    tb = port.get("thunderbolt_usb4")
    if tb:
        lines.append(
            "Thunderbolt/USB4: "
            f"{tb.get('current_speed', 'unknown speed')}, {tb.get('status', 'unknown status')}"
        )

    assessment = port.get("capacity_assessment", {})
    lines.append("Assessment:")
    for signal in assessment.get("signals", []):
        lines.append(f"  - {signal}")
    for limitation in assessment.get("limitations", []):
        lines.append(f"  - Limitation: {limitation}")

    components = port.get("pd_components", [])
    if components:
        lines.append("USB-PD identity:")
        for component in components:
            label = component.get("address") or component.get("kind") or "component"
            ids = []
            if component.get("vendor_id"):
                ids.append(f"VID {component['vendor_id']}")
            if component.get("product_id"):
                ids.append(f"PID {component['product_id']}")
            if component.get("specification_revision"):
                ids.append(component["specification_revision"])
            lines.append(f"  - {label} ({component.get('kind', 'unknown')}): {', '.join(ids) or 'identity exposed'}")
            if component.get("raw_vdos"):
                lines.append(f"    VDOs: {', '.join(component['raw_vdos'])}")
            cable_decode = component.get("cable_vdo_decode", {}).get("best_effort_cable_vdo")
            if cable_decode:
                lines.append(
                    "    Cable hints: "
                    f"{cable_decode['highest_usb_speed_hint']}, "
                    f"{cable_decode['current_handling_hint']}, "
                    f"{cable_decode['voltage_handling_hint']}"
                )

    devices = port.get("usb_devices", [])
    if devices:
        lines.append("USB devices on this port:")
        for device in devices:
            speed = device.get("usb_speed") or {}
            device_bits = [
                device.get("manufacturer"),
                device.get("vendor_id"),
                device.get("product_id"),
                device.get("usb_spec"),
            ]
            detail = ", ".join(str(bit) for bit in device_bits if bit)
            lines.append(f"  - {device.get('name', 'Unknown USB device')}: {detail}")
            if speed:
                lines.append(f"    Link: {speed.get('name')} ({speed.get('rate')})")

    power_sources = port.get("power_sources", [])
    if power_sources:
        lines.append("Power source options:")
        for source in power_sources:
            if not source.get("options"):
                lines.append(f"  - {source.get('name', 'Power source')}: no options exposed")
                continue
            for option in source["options"]:
                lines.append(
                    "  - "
                    f"{source.get('name', 'Power source')}: "
                    f"{option.get('max_power_mw', 0) / 1000:g} W, "
                    f"{option.get('voltage_mv', 0) / 1000:g} V, "
                    f"{option.get('max_current_ma', 0) / 1000:g} A"
                )

    return "\n".join(lines)


def fmt_list(value: Any) -> str:
    if isinstance(value, list):
        return ", ".join(str(item) for item in value) if value else "none"
    if value is None:
        return "none"
    return str(value)


def yes_no(value: Any) -> str:
    if value is True:
        return "yes"
    if value is False:
        return "no"
    if value is None:
        return "unknown"
    return str(value)


def print_json(data: dict[str, Any]) -> None:
    print(json.dumps(data, indent=2, sort_keys=True))


def watch(args: argparse.Namespace) -> int:
    previous = collect_snapshot(include_raw=args.raw)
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
            current = collect_snapshot(include_raw=args.raw)
            current_fingerprint = fingerprint(current)
            if current_fingerprint == previous_fingerprint:
                continue

            changes = summarize_changes(previous, current)
            if args.json:
                print_json({"event": "changed", "changes": changes, "snapshot": current})
            else:
                print()
                print(f"Change detected - {current['timestamp']}")
                if changes["added_usb_devices"]:
                    print("Added USB devices:")
                    for device in changes["added_usb_devices"]:
                        print(f"  - {device.get('name', 'Unknown')} at {device.get('location_id', 'unknown location')}")
                if changes["removed_usb_devices"]:
                    print("Removed USB devices:")
                    for device in changes["removed_usb_devices"]:
                        print(f"  - {device.get('name', 'Unknown')} from {device.get('location_id', 'unknown location')}")
                print()
                changed_ports = set(changes["changed_ports"])
                print_human_snapshot(current, only_ports=changed_ports or None)

            previous = current
            previous_fingerprint = current_fingerprint
    except KeyboardInterrupt:
        if not args.json:
            print("\nStopped.")
        return 0


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="Report observed USB-C cable, port, USB device, power, and USB-PD identity data on macOS.",
    )
    parser.add_argument(
        "--watch",
        action="store_true",
        help="Poll for USB-C/USB changes and print a report when something changes.",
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
        "--raw",
        action="store_true",
        help="Include raw ioreg properties in JSON/human data structures.",
    )
    return parser


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)

    if platform.system() != "Darwin":
        print("This tool is for macOS because it reads system_profiler and ioreg.", file=sys.stderr)
        return 2

    if args.interval <= 0:
        parser.error("--interval must be greater than 0")

    if args.watch:
        return watch(args)

    snapshot = collect_snapshot(include_raw=args.raw)
    if args.json:
        print_json(snapshot)
    else:
        print_human_snapshot(snapshot)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
