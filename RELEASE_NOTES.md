# typeC v0.4.0

UI/UX polish release for `typeC`.

## Highlights

- Adds first-screen metric tiles for connection count, observed speed, cable identity, and confidence.
- Adds chip-style port cards so users can scan speed, power, alternate mode, and hidden identity status faster.
- Improves visual hierarchy, spacing, and color states while keeping the no-dependency local browser GUI.
- Tightens narrow-screen layout so toolbar controls and long status text behave better on small windows.

## Known Limitations

- A passive USB-C cable connected by itself often does not reveal its true maximum speed or power rating to the operating system.
- Windows desktop APIs do not consistently expose USB-PD cable e-marker VDOs, so the Windows tool remains best-effort.
- Release app bundles are unsigned unless Apple Developer ID credentials are provided separately. On unsigned builds, macOS may require Control-click > Open the first time.

## License

Apache-2.0.
