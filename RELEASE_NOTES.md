# typeC v0.3.0

Packaged macOS app release for `typeC`.

## Highlights

- Publishes a CI-built macOS `.dmg` and `.app.zip` release artifact so common users do not need Python or Terminal.
- Adds a repeatable `scripts/build_macos_app.sh` packaging path using PyInstaller.
- Adds a GUI Quit button and packaged-app idle timeout so the local dashboard server can exit cleanly.
- Updates CI/CD to validate macOS app packaging before release.
- Keeps Windows support best-effort and secondary.

## Known Limitations

- A passive USB-C cable connected by itself often does not reveal its true maximum speed or power rating to the operating system.
- Windows desktop APIs do not consistently expose USB-PD cable e-marker VDOs, so the Windows tool remains best-effort.
- Release app bundles are unsigned unless Apple Developer ID credentials are provided separately. On unsigned builds, macOS may require Control-click > Open the first time.

## License

Apache-2.0.
