# typeC: macOS USB-C Inspector

`typeC` is a macOS-first, no-dependency tool for inspecting what a USB-C cable or connected USB-C setup is actually negotiating with a Mac. The recommended interface is an informative local browser GUI, with the CLI kept as the underlying engine and advanced fallback.

The Windows implementation is included and useful, but it is best-effort. When Windows cannot expose the same USB-C or USB-PD details as macOS, the project documents the gap and reports the strongest observed evidence available instead of forcing feature parity.

## Platform Policy

- **Primary:** `usb_cable_inspector.py` on macOS.
- **Best-effort:** `windows_usb_cable_inspector.py` on Windows.
- **Release gate:** macOS validation.
- **Compatibility checks:** Windows helper tests and script compilation run in CI as secondary, non-blocking checks.
- **Parity rule:** macOS drives the feature set. Windows can lag, differ, or omit features when the OS APIs do not expose equivalent data, as long as the limitation is documented.

Both tools separate **observed negotiated capability** from **true cable maximum rating**. That distinction matters because many passive USB-C cables do not identify themselves to the operating system.

## Easiest macOS Install

For common users, use the packaged app from GitHub Releases:

1. Download `typeC-vX.Y.Z-macOS.dmg` from the latest release.
2. Open the disk image.
3. Double-click `typeC.app`.

No Python or terminal is required for the packaged app.

Current release builds are unsigned unless the maintainer signs them with Apple Developer ID credentials before publishing. If macOS blocks first launch, Control-click `typeC.app`, choose **Open**, then confirm once. A signed and notarized build is the planned lowest-friction distribution path.

## macOS GUI

Run the GUI:

```bash
python3 usb_cable_inspector_gui.py
```

Or double-click `typeC.command` from Finder.

The GUI opens a local `127.0.0.1` browser dashboard with:

- Overall confidence, evidence, limitations, and recommendation
- Port-by-port connection state
- Observed USB link speed, power options, DisplayPort activity, and e-marker visibility
- Detailed per-port evidence
- Auto-refresh for plug/unplug checks
- JSON export for debugging or sharing

## macOS Engine

The macOS inspector engine combines:

- `system_profiler` USB, Thunderbolt/USB4, and power data
- `ioreg` USB-C port state from AppleHPM/IOAccessory
- USB-PD identity data, including raw VDOs when a partner or cable e-marker is exposed
- USB device link speed and port mapping
- A top-level capacity summary with confidence, evidence, limitations, and a recommended next step
- A watch mode for plug/unplug comparisons

Run a one-time CLI report:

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

On macOS, the GUI and CLI report:

- Overall confidence for the current cable/setup assessment
- Whether each USB-C port is connected
- Active transports such as `USB2`, `USB3`, `DisplayPort`, and `CC`
- Whether SuperSpeed lanes are active
- Thunderbolt/USB4 receptacle status
- Enumerated USB devices and their observed link speeds
- Exposed power source options, such as voltage, current, and watts
- USB-PD partner identity at `SOP`
- Cable e-marker identity at `SOP'` / `SOP''` when macOS exposes it

## Secondary Windows Companion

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

The Windows companion reports:

- Connected USB devices by hub and port
- Observed link speed, such as Full Speed, High Speed, SuperSpeed, or SuperSpeedPlus-or-higher
- Device VID/PID and USB descriptor version
- PnP friendly names and related USB-C/USB4/Thunderbolt devices when visible

Windows support is best-effort rather than feature-parity-driven. It is strongest for observed USB data speed, topology, and device identity. True cable wattage/speed rating still requires e-marker data, a vendor-specific driver path, or a dedicated cable tester.

## Important Limitation

macOS and Windows often cannot identify a passive USB-C cable when only one end is plugged into the computer. Many cables do not enumerate as USB devices, and a passive non-e-marked cable may expose no cable identity at all.

If the app says **connection detected; cable identity hidden**, the Mac is seeing something through the cable, but macOS is not exposing the cable's own e-marker identity. In that case, typeC can report the negotiated behavior it observes, such as a phone connected at 480 Mb/s or an SSD connected at 10 Gb/s, but it cannot prove the cable's printed maximum rating.

The tools therefore separate:

- **Observed negotiated capability:** what is active right now, such as a 10 Gb/s USB link or a 20 V / 3 A power option.
- **Cable maximum rating:** only available when an e-marker or other reliable identity data is exposed.

For best macOS results, plug the cable into the Mac and connect the other end to the thing you care about: charger, dock, display, SSD, hub, or phone. Then run `--watch` and compare the report before and after insertion.

## Tests

```bash
python3 -m unittest
```

For macOS-only validation:

```bash
python3 -m unittest test_usb_cable_inspector.py test_usb_cable_inspector_gui.py
```

## Build the macOS App

Install the packaging dependency and build local app artifacts:

```bash
python3 -m pip install -r requirements-build.txt
scripts/build_macos_app.sh local
```

The build writes:

- `artifacts/typeC-local-macOS.dmg`
- `artifacts/typeC-local-macOS-app.zip`
- `artifacts/typeC-local-macOS.sha256`

## CI/CD

GitHub Actions runs macOS primary validation on every push to `main` and on pull requests. The macOS job compiles the GUI and inspector engine, then runs the macOS test suite on Python 3.11 and 3.12.

Secondary compatibility jobs compile both scripts and run the Windows helper tests on Linux and Windows. Those checks are intentionally non-blocking.

The CI workflow also builds a macOS `.app` and `.dmg` artifact so packaging failures are caught before release.

Pushing a semantic version tag such as `v0.3.0` runs the release workflow. Releases are gated by macOS validation, then a macOS app ZIP, macOS DMG, source ZIP, and SHA-256 checksums are published to GitHub Releases.

## License

Apache-2.0. See `LICENSE`.
