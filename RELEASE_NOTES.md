# typeC v0.1.1

macOS-first alignment release for `typeC`.

## Highlights

- Re-centers the project around the macOS inspector as the primary product surface.
- Primary macOS CLI for USB-C port state, active transports, Thunderbolt/USB4 status, USB device speeds, power options, and exposed USB-PD identity VDOs.
- Adds a top-level macOS capacity summary with confidence, evidence, limitations, and a recommended next step.
- Keeps the Windows implementation as a secondary companion for observed USB hub topology, USB descriptor identity, and link-speed capability.
- Updates GitHub Actions CI/CD so macOS validation gates releases and Windows compatibility checks are secondary.

## Known Limitations

- A passive USB-C cable connected by itself often does not reveal its true maximum speed or power rating to the operating system.
- Windows desktop APIs do not consistently expose USB-PD cable e-marker VDOs, so the Windows tool remains best-effort and secondary.

## License

Apache-2.0.
