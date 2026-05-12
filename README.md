# USB-C Cable Inspector

This repo contains two no-dependency command-line inspectors:

- `usb_cable_inspector.py` for macOS
- `windows_usb_cable_inspector.py` for Windows

Both tools separate **observed negotiated capability** from **true cable maximum rating**. That matters because many passive USB-C cables do not identify themselves to the OS.

## macOS

The macOS tool combines:

- `system_profiler` USB, Thunderbolt/USB4, and power data
- `ioreg` USB-C port state from AppleHPM/IOAccessory
- USB-PD identity data, including raw VDOs when a partner or cable e-marker is exposed
- USB device link speed and port mapping
- A watch mode for plug/unplug events

## Quick Start

Run a one-time macOS report:

```bash
python3 usb_cable_inspector.py
```

Watch for insertion/removal changes:

```bash
python3 usb_cable_inspector.py --watch
```

Print machine-readable JSON:

```bash
python3 usb_cable_inspector.py --json
```

Include raw `ioreg` properties for deeper debugging:

```bash
python3 usb_cable_inspector.py --json --raw
```

## Windows

Run a one-time Windows report:

```powershell
python windows_usb_cable_inspector.py
```

Watch for insertion/removal changes:

```powershell
python windows_usb_cable_inspector.py --watch
```

Print machine-readable JSON:

```powershell
python windows_usb_cable_inspector.py --json
```

The Windows tool combines:

- USB hub topology via Windows USB hub `DeviceIoControl` requests
- Observed USB connection speed, including SuperSpeed/SuperSpeedPlus flags when the hub driver exposes them
- USB device descriptor VID/PID, USB version, and device release
- PowerShell/CIM PnP metadata for friendly names and USB-C/USB4/Thunderbolt-related devices

## What It Can Tell You

On macOS, for each USB-C port, the report includes:

- Whether macOS sees a connection
- Active transports such as `USB2`, `USB3`, `DisplayPort`, and `CC`
- Whether SuperSpeed lanes are active
- Thunderbolt/USB4 receptacle status
- Enumerated USB devices and their observed link speeds
- Exposed power source options, such as voltage, current, and watts
- USB-PD partner identity at `SOP`
- Cable e-marker identity at `SOP'` / `SOP''` when macOS exposes it

On Windows, the report includes:

- Connected USB devices by hub and port
- Observed link speed, such as Full Speed, High Speed, SuperSpeed, or SuperSpeedPlus-or-higher
- Device VID/PID and USB descriptor version
- PnP friendly names and related USB-C/USB4/Thunderbolt devices when visible

## Important Limitation

macOS and Windows often cannot identify a passive USB-C cable when only one end is plugged into the computer. Many cables do not enumerate as USB devices, and a passive non-e-marked cable may expose no cable identity at all.

Windows has an extra limitation: generic desktop APIs do not consistently expose USB-C Power Delivery cable e-marker VDOs. The Windows version is therefore strongest for observed USB data speed, topology, and device identity. True cable wattage/speed rating still requires e-marker data, a vendor-specific driver path, or a dedicated cable tester.

So the tool separates:

- **Observed negotiated capability:** what is active right now, such as a 5 Gb/s USB link or a 5 V / 1.5 A power option.
- **Cable maximum rating:** only available when an e-marker or other reliable identity data is exposed.

For best results, plug the cable into the computer and connect the other end to the thing you care about: charger, dock, display, SSD, hub, or phone. Then run `--watch` and compare the report before and after insertion.

## Tests

```bash
python3 -m unittest
```

## CI/CD

GitHub Actions runs the test suite and Python compile checks on every push to `main` and on pull requests. The matrix covers Linux, macOS, and Windows on Python 3.11 and 3.12.

Pushing a semantic version tag such as `v0.1.0` runs the release workflow, re-validates the project, builds a ZIP source bundle, writes a SHA-256 checksum, and publishes a GitHub release.

## License

Apache-2.0. See `LICENSE`.
