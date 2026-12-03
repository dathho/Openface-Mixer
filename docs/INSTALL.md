# Installation

## Requirements

- Linux 6.12 or newer (Digiface USB support in `snd-usb-audio`), or for the Fireface 802, UFX,
  800 or 400 a FireWire port and the `snd-fireface` driver (in the kernel since 5.x), or for the
  USB Firefaces the interface in Class Compliant mode (`snd-usb-audio`, any recent kernel),
  or for the HDSPe cards the `snd-hdspm` driver (in the kernel; cards before 2022) or the
  `snd-hdspe` driver (cards from 2022 on; see
  [hardware notes](HARDWARE.md#selecting-and-using-supported-interfaces)).
- The Digiface USB on its standard firmware, **not** Class Compliant mode. Its Class Compliant
  firmware has no hardware mixer (no TotalMix), so there is nothing for Openface Mixer to
  control; switch back with RME's Firmware Update Tool (Windows or macOS).
- PipeWire with WirePlumber for PipeWire's rate and buffer settings. The hardware mixer works
  without it (under JACK alone, for example).
- Python 3.10+ with PySide6.
- libusb 1.0 and udev rules for the Digiface and FireWire access (installed by `make install`).
- Build tools: a C compiler, `pkg-config`, and the libpipewire development headers.
- `amixer` (alsa-utils) and `pactl` (libpulse).

On Arch / CachyOS:

```sh
sudo pacman -S --needed pyside6 qt6-svg libpipewire libusb alsa-utils libpulse gcc pkgconf make
```

On Debian 13 / Ubuntu 25.04 or newer:

```sh
sudo apt install python3-pyside6.qtwidgets python3-pyside6.qtnetwork python3-pyside6.qtsvg libpipewire-0.3-dev libusb-1.0-0-dev alsa-utils pulseaudio-utils build-essential pkg-config
```

Ubuntu 24.04 and Debian 12 have no PySide6 packages. There, leave the three `python3-pyside6`
packages out and install PySide6 for your user with pip:
`pip install --user --break-system-packages PySide6-Essentials`.

## Install from source

```sh
git clone https://github.com/thomas-nelson23/Openface-Mixer.git
cd Openface-Mixer
make install
```

This installs to `~/.local` (or `make install PREFIX=/somewhere/else`), adds **Openface Mixer**
to your app menu and installs the engine's user services. The services are started on demand by
the app and enabled at login for devices with Desktop Audio selections. Installing an update
restores services for existing selections; after a package upgrade, open each configured device
in the app once to enable its service.

Remove it with `make uninstall` (with the same `PREFIX=` if you gave one). The udev rules belong
to root, so it prints the one command that removes them. Mixes and presets stay.

On Arch, [packaging/aur](../packaging/aur) has a recipe for a system package
(`openface-mixer-git`). A packaged copy is updated by the package manager, not by the
**Updates** section.

## Updates

**Updates** in the settings panel shows which version is installed. A few seconds after the app
starts it looks on GitHub for a newer one, without a word unless there is one: then the gear
button gets a dot and the section lists what is new. Untick *Check when the app starts* to look
only when you press **Check for updates**.

*Update to* chooses what you get:

- **Releases** (the default): versions that have been tried, tagged `vX.Y.Z` on `main`. A
  copy that is already past the newest release stays as it is until the next one. Until the
  first release is tagged, this follows `main`.
- **Latest changes**: every change as soon as it is merged into `main`. For testers.
- **Desktop Audio preview**: the `desktop-audio` branch, where the new Desktop Audio routing
  and recording controls are being worked on before they come to `main`. Work in progress:
  things may change or break.

**Update and restart** backs up `~/.config/openface-mixer` (the newest three backups are
kept), fast-forwards the checkout you installed from, reinstalls and restarts. Choosing a
preview, or going back from one to Releases or Latest changes, shows **Switch and restart**,
which switches that checkout to the other branch the same way. Keep the checkout where it is
and on `main` or the preview's branch; if it has local changes or commits of its own, update
by hand with `git pull && make install`.

What changed in each version is in [CHANGELOG.md](../CHANGELOG.md), with a list of fixes that
still need a tester with the hardware.
