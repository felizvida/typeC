# typeC v0.2.0

GUI-focused release for `typeC`.

## Highlights

- Adds a no-dependency local browser GUI for macOS.
- Adds a `typeC.command` Finder launcher for the GUI.
- Shows confidence, evidence, limitations, recommendation, and port detail in the first screen.
- Keeps the CLI as the inspector engine and advanced fallback.
- Keeps Windows support best-effort and documented rather than feature-parity-driven.

## Known Limitations

- A passive USB-C cable connected by itself often does not reveal its true maximum speed or power rating to the operating system.
- Windows desktop APIs do not consistently expose USB-PD cable e-marker VDOs, so the Windows tool remains best-effort.

## License

Apache-2.0.
