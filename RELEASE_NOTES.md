# typeC v0.3.1

Cable-detection wording fix for `typeC`.

## Highlights

- Clarifies the common case where macOS detects a connected phone, dock, SSD, or charger through the cable, but does not expose the cable's own e-marker identity.
- Updates the GUI headline to report **connection detected; cable identity hidden** instead of leaving users to infer whether anything was detected.
- Updates the CLI summary with an explicit "USB-C connection is visible" signal when cable identity is hidden.
- Renames the low-level active-cable field in port details to avoid implying that no cable is plugged in.

## Known Limitations

- A passive USB-C cable connected by itself often does not reveal its true maximum speed or power rating to the operating system.
- Windows desktop APIs do not consistently expose USB-PD cable e-marker VDOs, so the Windows tool remains best-effort.
- Release app bundles are unsigned unless Apple Developer ID credentials are provided separately. On unsigned builds, macOS may require Control-click > Open the first time.

## License

Apache-2.0.
