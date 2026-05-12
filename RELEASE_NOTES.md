# typeC v0.1.0

Initial release of `typeC`, a pair of no-dependency USB-C/USB capacity inspection tools.

## Highlights

- macOS CLI for USB-C port state, active transports, Thunderbolt/USB4 status, USB device speeds, power options, and exposed USB-PD identity VDOs.
- Windows CLI for observed USB hub topology, USB descriptor identity, and link-speed capability using Windows USB hub IOCTLs plus PnP/CIM metadata.
- Watch modes for plug/unplug comparisons.
- JSON output for automation and human-readable reports for quick inspection.
- Cross-platform GitHub Actions CI on Linux, macOS, and Windows with Python 3.11 and 3.12.
- Tagged release workflow that validates the project and publishes a GitHub release bundle.

## Known Limitations

- A passive USB-C cable connected by itself often does not reveal its true maximum speed or power rating to the operating system.
- Windows desktop APIs do not consistently expose USB-PD cable e-marker VDOs, so the Windows tool reports observed negotiated capability rather than guaranteed cable maximums.

## License

Apache-2.0.

