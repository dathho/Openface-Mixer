# Openface Mixer

A TotalMix-style mixer and control panel for the **RME Digiface USB**, the
**RME Fireface 802** (FireWire, or USB in Class Compliant mode), the **RME Fireface UFX**
(FireWire or USB in Class Compliant mode), the **RME Fireface UCX II, UFX II, UFX III and UFX+**
(USB in Class Compliant mode), the **RME Fireface 800 and 400** (FireWire), and the **RME HDSPe RayDAT,
AIO, AIO Pro and AES** (PCIe) on Linux. [Other TotalMix interfaces](#interfaces-not-supported-yet)
are not supported yet.

![Openface Mixer: mixer view with input, playback and output rows, presets and hardware panel](docs/screenshots/mixer.png)

RME's TotalMix only runs on Windows and macOS. Linux streams audio to these interfaces
(`snd-usb-audio` for the Digiface since kernel 6.12 and USB Firefaces,
`snd-fireface` for the 802, UFX, 800 and 400 over FireWire, `snd-hdspm` or `snd-hdspe` for the HDSPe
cards), but nothing gave them the TotalMix workflow. Openface Mixer drives the interface's own
DSP mixer, over USB or FireWire on the Firefaces and the Digiface and through the kernel driver
on the HDSPe cards, with the familiar TotalMix workflow.

- **Mixer view:** Hardware Inputs, Playback and Hardware Outputs, one row each.
  Pick an output, and the input and playback faders set the submix sent to it.
- **Matrix view:** route any input or playback channel to any output with a click.
- **Presets:** 8 snapshot slots, like TotalMix, plus export and import of mixes as files.
- **Workspaces:** *Save workspace* in the Mix section of the settings puts everything for one
  interface in one file, as TotalMix's workspaces do: the mix, names, colours, icons, layouts,
  presets, control room, device and effect settings, and the meter and ARC key options.
  *Load workspace* checks the whole file before it changes anything, keeps the mix it replaces
  for *Restore previous mix* and reopens the window. A workspace for another interface is
  refused. Solo, the network remote's settings, and Desktop Audio selection/names are local
  settings rather than workspace contents.
- **UI scale:** the settings panel scales the whole window from 80% to 200%, on top of the
  desktop's display scale. The window is laid out larger or smaller (not rasterised and
  stretched), so it stays sharp at every scale, and the change applies right away. The Settings
  panel is a frameless slide-out flush with the mixer (it opens at full width the first time,
  follows the mixer and stays aligned after a scale change). Double-click its header to make it
  a separate, display-height window; double-click again to dock it.
- **Fader groups:** 4 groups that move together relatively. Hold Shift to move one fader alone.
- **Mute and solo groups like TotalMix:** 4 of each, switched with **MUTE 1–4** and **SOLO 1–4**
  at the end of the Hardware Inputs title. A mute group mutes its channels in the submix they
  were added in, so no other output is muted by mistake; a solo group solos its channels.
- **Submix tools like TotalMix:** right-click an output to copy its mix and paste it into
  another, or to mirror it (the other output then plays the same mix and follows every change).
  Right-click an input or playback channel to copy, paste or clear its sends to every output.
  **Trim** makes each fader move all of its channel's sends together, in every submix, and
  **Cue** on an output plays its mix on Main Out.
- **Channel strips:** compact, laid out like Pro Tools: name tag on top, pan with its value,
  solo, mute, stereo link, fader with its scale beside the peak meter, and level and peak
  readouts at the bottom. Active Mute buttons are yellow and active Solo buttons are red,
  including group and global controls. The Hardware Outputs row holds the output master faders.
- **Channel names, colours and icons like TotalMix:** right-click a strip → *Rename…* to give
  it your own name, *Color* to pick a colour for its name tag, and *Icon* for one of some fifty
  instrument, studio and device icons on the tag (all saved per device). *Custom channel
  names* in the Display section of the settings switches between your names and the standard
  ones.
- **Fold a row:** click the title of the Hardware Inputs, Playback or Hardware Outputs row to
  fold it to a slim strip of channel names over their meters; the other rows take the height.
  A folded row still shows which channels are soloed, muted or have clipped. Click the title
  again to unfold it. Which rows are folded is remembered per device.
- **Hide unused channels:** *Show* in the Display box hides whole channel groups (ADAT 1–4,
  AES, S/PDIF, Analog, Phones, as the interface has them) from the mixer and matrix. Hidden
  channels keep their routing; hiding one switches its solo off.
- **Layouts:** eight *Layouts* slots in the Display section store the view: hidden channel
  groups and strips, folded rows and *Custom channel names*. Click *Store*, then a slot, to save
  the view under a name; click a filled slot to bring it back. A layout never changes the mix
  (a strip it hides has its solo switched off). Layouts are saved per device.
- **Meters like TotalMix:** the bright bar is the RMS level and the dimmer bar above it the
  peak, on interfaces that report RMS (Digiface, USB Firefaces, and HDSPe inputs and
  playback; the FireWire Firefaces show peak only). In the Display section, *Show RMS level*
  switches the RMS bar off, *Peak hold* sets how long the peak line stays, and on the HDSPe
  cards *Clip after* sets how many full-scale samples in a row light the clip light. These are
  kept for this computer, for all devices.
- **Solo like TotalMix:** solo-in-place, post fader, in the current submix only.
- **Pan and stereo link like TotalMix:** a mono channel is 3 dB down on both sides at the
  centre. Linking two channels keeps what each had on its own, and unlinking brings it back.
- **Hardware panel:** clock source, ADAT or S/PDIF per optical port, and input lock/sync/rate status.
  On the Fireface 802, UCX II and supported UFX models also the AES/S/PDIF and optical options of TotalMix's settings
  dialog, on the Fireface 800 and 400 the line levels and the S/PDIF, optical and word clock
  options, on the HDSPe cards clock mode, preferred sync reference, internal rate, levels (AIO)
  and the S/PDIF, AES and word clock options.
- **Channel settings (Fireface 802):** the ⚙ on each hardware input and output strip, like
  TotalMix's wrench: phase invert on every channel, level and gain on inputs AN 1–8, 48V and
  Inst on inputs AN 9–12, and level on outputs AN 1–8.
- **Channel settings (Fireface UCX II):** phase invert on every channel, gain on AN 1–8, 48V on
  AN 1/2, level on AN 3–8, Hi-Z on AN 3/4, and level on outputs AN 1–6 and the phones.
- **Channel settings (Fireface UFX and UFX II):** phase invert, input gain/reference levels,
  microphone phantom power, Hi-Z and Autoset, plus analog output levels.
  The UFX III provides the same controls across its analog inputs and outputs, and the UFX+
  exposes its supported analog levels and microphone options.
  On UFX, UFX II and UFX III, each input's **⚙** next to Mute opens settings with Stereo, FX Send, and,
  for AN 9–12, Gain, 48V and Inst. UFX II and III also have Gain on AN 1–8; on the original
  UFX those inputs have reference levels instead. Linked inputs also have Width: 1 is stereo,
  0 sums to mono, and −1 swaps sides. Width affects mixer routing across submixes, not the
  hardware FX send. Stereo changes close the popout; reopen it on the resulting strip.
  Playback strips also have a **⚙** with Stereo and linked-pair Width. The original UFX has
  playback FX Send there; UFX II and III playback FX Send is not yet supported.
  Output settings include phase, analog reference levels and FX Return. On UFX II and III,
  input FX Send and output FX Return values are unknown and left untouched until set in the app;
  only input sends set in the app follow mute and solo. Editing a linked pair sets both channels.
  These FX controls still need hardware verification. Output strips remain stereo pairs; independent
  mono outputs and submixes are not yet supported.
  At the bottom of each input and playback strip, the output button shows the destination that
  strip's fader and pan control. Open it to select a different output for that strip or check
  its sends on and off. The selected output name is bold and green when its send is enabled.
  Enabling a send restores its last level, or starts at −60 dB if no level is known. The list
  uses custom output names and includes hidden outputs; mirrored outputs share
  their source's sends. Selecting an output in the global submix selector resets all strips to
  that output. Solo remains in the globally selected submix. This selector controls hardware
  outputs.
  In the settings' **Global** section, **Mute** and **Solo** indicate active channel or group mutes and solos.
  Switch either off to clear those selections temporarily, then on to restore them. The remembered
  selections last for this session until the mix is replaced or another active selection is
  cleared; solos are restored only on visible channels. The **Reverb** and **Delay** buttons
  independently switch and indicate the global effects; **FX controls…** opens separate floating
  Reverb and Delay windows, initially aligned
  with the input and playback rows. Closing one leaves the other open; use **FX controls…** again
  to reopen it. **FX presets** stores or recalls ten named presets containing both effects and the
  supported channel FX sends and returns.
  Each compact input, playback and output strip has an **FX** switch and a short send/return fader.
  Enabling a level restores its last value or starts at −60 dB. UFX II/III playback FX controls
  are disabled because their mapping is not established. On those models **FX?**, the effect
  windows, and **?** on the global buttons identify unknown hardware settings; the app leaves
  them untouched until set. Enabling an effect sends its displayed parameters. A preset with
  unknown values warns on recall and leaves those hardware values unchanged. UFX+ input FX Send
  and output FX Return are also available. These controls need hardware verification.
- **TotalMix FX effects (Fireface 802, original UFX and UCX II):** the **EQ** and **D** buttons on every
  hardware input and output strip open TotalMix's EQ panel (Low Cut and a 3-band parametric EQ
  with its response curve) and Dynamics panel (compressor, expander and Auto Level); they light
  while an effect is on. Each opens a floating window; several can be open at once, and a
  second click on the button closes it. Each window's **Presets** menu stores, recalls, replaces
  or deletes named presets. EQ and Dynamics have separate, expandable lists shared across
  channels and supported interface models, including their on/off switches. If a preset uses
  settings unavailable on the target model, the app shows the adjustments and asks before
  applying them. **Reset** restores that window's controls to their model defaults and switches
  its effects off, without changing the other window. EQ bands 1, 2 and 3 use red, green and
  blue controls and matching frequency markers on the overall response curve. In Dynamics, red controls are for
  compression and green for expansion. The transfer curve is red above the compressor threshold,
  green below the expander threshold and blue between them. A dot follows the channel peak meter
  along the curve; it is an estimate, not a
  dynamics gain-reduction reading. Output meters may be post-fader. UFX II and III channel
  EQ and Dynamics are not yet available because their
  hardware mappings are unverified. **FX** in the top bar (Ctrl+E) opens Reverb and Echo at
  the end of the outputs row on the 802 and UCX II; on the UFX it opens the separate windows
  described above. They are fed by the **FX Send** in each input and playback channel's settings
  and heard through each output's **FX Return**. A muted channel, or one left out by a solo, sends nothing to the reverb and echo, and
  a stereo pair uses its left channel's effects on both sides. On the UCX II the outputs also have **Room EQ** (delay, volume calibration and 9
  bands, in a window of its own) and inputs AN 1–4 **Autoset**. Right-click a strip → *Copy effects* / *Paste effects*
  to reuse settings.

- **Input options (Fireface 800):** the ⚙ on inputs AN 1 and AN 7–10: front or rear jack on
  AN 1, 7 and 8, 48V on AN 7–10, and Drive, Limiter and Speaker Emulation on the AN 1
  instrument input.
- **Input options (Fireface 400):** 48V and gain on AN 1/2, instrument, pad and gain on AN 3/4.
- **PipeWire desktop audio:** Select **None** or up to 32 hardware output pairs in Settings.
  On a fresh install, the first mono hardware input and first stereo output pair are selected
  by default. Selected pairs appear as named ports on one virtual playback device
  (`ofm:<name>/audio_in 1`,
  `audio_in 2`, …). Their named `ofm:monitor_…` output ports link to the selected RME
  playback channels. Their playback-send strips (marked **DA**) appear at the right of the
  Playback row. Openface does not claim
  the default output;
  apps connect when you select this device in GNOME Sound settings. Its named channels support
  GNOME's speaker test, and the monitor ports in qpwgraph provide its peak detection.
  Under **Hardware inputs**, select up to 32 mono channels or stereo pairs to expose each as a
  separate desktop recording device. These carry the interface's capture channels, not a DSP
  submix. Each has a **DA M** (mono) or **DA S** (stereo) fader pinned at the right of Hardware
  Inputs, controlled by the **Cntrl Rm** display toggle. The fader changes that device's recording
  level on both its desktop device and its duplex-block ports, independently of other selections
  and of hardware monitoring. Its bottom selector changes its hardware input without disconnecting
  applications; multiple devices can use the same source with independent gains. The device keeps
  its original name, which is also the selection shown in Settings. Its meter shows the hardware
  level before this gain. Input devices
  disappear at sample rates where their channels are unavailable.
  The same selections also appear in a separate **Openface Mixer** PipeWire block.
  Its `ofm:capture/…` outputs and `ofm:playback/…` inputs can be connected to applications.
  Playback input names include the selected pair, individual PCM channel and speaker position,
  for example `ofm:playback/B 5 27:FL`. This leaves room for custom 5.1/7.1 output
  configurations. Capture ports use concise channel labels too, such
  as `ofm:capture/AN 9:MONO`. In qpwgraph, the engine automatically connects the
  matching `ofm:hardware_capture/…` and `ofm:hardware_playback/…` ports to the interface.
  The Desktop Audio sink's monitor ports also connect to the interface. These are PCM
  hardware channels, not DSP submixes. Ports whose hardware channels are unavailable at the current rate remain visible
  but unlinked. Application links are manual: adding or removing devices rebuilds the routing block
  and disconnects them, and PipeWire restarts also remove them. Reloading an unchanged selection
  preserves existing links. The GNOME devices remain separate.
  The **Desktop Audio** lamp under **Settings → Status** reports hardware link status; hover over
  it for each selected input and output. Outputs count as linked when both the desktop device
  and Routing block connect to the hardware; inputs count when the Routing block connects.
- **PipeWire's sample rate and buffer** at the end of the Clock box: Auto, or a rate from 44.1
  to 192 kHz and a buffer from 32 to 2048 frames.
- **Several interfaces:** pick the device in the settings panel. Each has its own mix, presets
  and engine, so a Digiface and a Fireface can run side by side.
- **Engine lifecycle:** the app starts the engine when it opens. After exit, it keeps running
  whenever any Desktop Audio output pairs or input devices are selected, keeping them available
  without active streams. Select **None** for each direction to disconnect them from the hardware.
  With either selected, the installed per-device user service starts the engine at login and
  restores the saved mix and Desktop Audio devices; selecting None for both disables login startup.
  Login startup requires the installed systemd user service. A source checkout still runs its own
  engine while the app is open; login uses the installed engine. Application routing links remain
  the responsibility of PipeWire or a graph manager such as qpwgraph. If login startup reports a
  static service, update the installation to install the current service unit.

> **How mixing works:** Openface Mixer drives the interface's own DSP mixer (over USB on the
> Digiface, over FireWire or USB MIDI on the Firefaces, through `snd-hdspm` or `snd-hdspe` on the HDSPe cards), like TotalMix, so input monitoring has no added latency and the mix keeps running in the
> interface even with the computer idle. Desktop Audio's optional recording gains are applied
> in software. See
> [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md) and [docs/HARDWARE.md](docs/HARDWARE.md).

### Matrix view

![Matrix view: click a cell to route any input or playback channel to any output](docs/screenshots/matrix.png)

## Requirements

- Linux 6.12 or newer (Digiface USB support in `snd-usb-audio`), or for the Fireface 802, UFX,
  800 or 400 a FireWire port and the `snd-fireface` driver (in the kernel since 5.x), or for the
  USB Firefaces the interface in Class Compliant mode (`snd-usb-audio`, any recent kernel),
  or for the HDSPe cards the `snd-hdspm` driver (in the kernel; cards before 2022) or the
  `snd-hdspe` driver (cards from 2022 on, see below)
- The Digiface USB on its standard firmware, **not** Class Compliant mode. Its Class Compliant
  firmware has no hardware mixer (no TotalMix), so there is nothing for Openface Mixer to
  control; switch back with RME's Firmware Update Tool (Windows or macOS)
- PipeWire with WirePlumber for PipeWire's rate and buffer settings. The hardware mixer works
  without it (under JACK alone, for example)
- Python 3.10+ with PySide6
- libusb 1.0 and udev rules for the Digiface and FireWire access (installed by `make install`)
- Build tools: a C compiler, `pkg-config`, and the libpipewire development headers
- `amixer` (alsa-utils) and `pactl` (libpulse)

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

## Install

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
to root, so it prints the one command that
removes them. Mixes and presets stay.

On Arch, [packaging/aur](packaging/aur) has a recipe for a system package
(`openface-mixer-git`). A packaged copy is updated by the package manager, not by the
**Updates** section.

### Updates

**Updates** in the settings panel shows which version is installed. A few seconds after the
app starts it looks on GitHub for a newer one, without a word unless there is one: then the
gear button gets a dot and the section lists what is new. Untick *Check when the app starts*
to look only when you press **Check for updates**.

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

What changed in each version is in [CHANGELOG.md](CHANGELOG.md), with a list of fixes that
still need a tester with the hardware.

## First run

1. Open **Openface Mixer**. It opens the interface that is connected; to pick another, use
   **Device** at the top of the settings, where the connected interfaces say so.
2. Monitoring works in any PipeWire profile, because the mix happens in the interface. To
   *record* all 32 inputs in apps, switch the Digiface to the **Pro Audio** profile: click
   *Record all inputs* in the settings panel (Digiface only), or pick the profile in your sound
   settings.
3. In **Settings → Desktop Audio**, check output pairs to add ports to the single virtual
   Openface playback device, or choose **None** to remove it. The selected ports connect to
   the corresponding RME playback channels. Under **Hardware inputs**, select mono channels or
   stereo pairs to expose as desktop recording devices.
4. Click an output's name tag (bottom row) to select its submix, then raise input and playback
   faders. Alternatively, click cells in the **Matrix** view.

### Sample rate and buffer

*PipeWire rate* and *Buffer* in the Clock box set PipeWire's `clock.force-rate` and
`clock.force-quantum` (with `pw-metadata`), so they apply to every program and every device, not
only this interface. **Auto** lets PipeWire choose and writes nothing. A forced value lasts
until PipeWire restarts; Openface Mixer does not set it again at login, because it is not the
app's alone (two devices' windows, or another tool, could disagree) and the app may not be
running. For a permanent choice, set `default.clock.rate` and `default.clock.quantum` in a file
under `~/.config/pipewire/pipewire.conf.d/`.

The interface follows the rate PipeWire plays at. On an HDSPe card, *Internal rate* is the
rate the card runs at while nothing plays (and its master rate when *Clock mode* is Master); as
soon as PipeWire opens the card it sets the card to the PipeWire rate. On the FireWire
Firefaces the rate comes from the driver the same way, and *Clock source* only says where the
clock comes from. With an external clock (word clock, ADAT, AES), choose the rate that clock
runs at.

### Controls

| Action | How |
| --- | --- |
| Fine fader move | Ctrl + drag (or Ctrl + scroll) |
| Fader from the keyboard | Click a fader (or Tab to it), then Up/Down (1 dB, Ctrl = 0.5 dB), Page Up/Down (6 dB), Home (0 dB), End (-∞) |
| Fader to 0 dB | Double-click or Alt-click |
| Type a fader level | Double-click the level under the fader (or press Enter on the fader), type `-12`, `+3` or `off`, then Enter. Esc cancels |
| Centre pan | Double-click the knob (or Home); Left/Right move it |
| Reset peak / clip | Click the meter |
| Solo | **S** on a strip: solo-in-place in the current submix |
| Store a preset | Click an empty slot. To overwrite one, click **Store**, then the slot (Esc cancels), or right-click it. In a narrow window: **Presets ▾** |
| Export / import a mix | Settings → Mix |
| Save or load everything for this interface | Settings → Mix → *Save workspace…* / *Load workspace…* |
| Store or recall a layout | Settings → Display → *Layouts*: **Store**, then a slot (Esc cancels); click a filled slot to recall it |
| Recall a preset | Click a lit slot |
| Take back a recall, import, reset, paste or clear | Right-click a slot → *Restore previous mix* (in a narrow window: **Presets ▾**). It brings back the mix as it was just before |
| Fader groups | Right-click a strip → *Fader group*. Hold Shift to move one fader alone. |
| Mute and solo groups | Right-click a strip → *Mute group in …* (for the submix being edited) or *Solo group*, then switch the group with **MUTE 1–4** or **SOLO 1–4** |
| Copy a submix | Right-click an output → *Copy mix*, then right-click another → *Paste mix from …* or *Mirror mix of …*. *Remove mirror* gives the output its own copy again |
| Copy or clear a channel's sends | Right-click an input or playback strip → *Copy sends*, *Paste sends from …* or *Clear sends…* |
| Trim | **Trim** at the end of the Hardware Inputs title: a fader moves all of its channel's sends by the same amount, in every submix. Sends that are off stay off |
| Cue | **Cue** on an output strip: hear that output's mix on Main Out. Press it again, or another output's, to end it |
| Desktop audio | Select hardware inputs and output pairs under **Settings → Desktop Audio** |
| Rename a channel | Double-click its name, or right-click the strip → *Rename…* (empty = standard name). Settings → Display → *Custom channel names* toggles custom / standard names |
| Fold a row | Click the row's title (or Tab to it and press Space or Enter). Click again to unfold. In a folded row of inputs or playback channels, a click on a name unfolds it too |
| Hide channels | Right-click a strip → *Hide channel*, or Settings → Display → *Show*: untick a channel group. Right-click empty mixer space to bring hidden ones back |
| Matrix | Click an empty cell for 0 dB, drag up or down to set its level, double-click or Delete to clear it. Scrolling moves the grid; Ctrl + scroll changes a level. Arrow keys move the selection, Enter types a level |
| Mixer / Matrix view | Ctrl+1 / Ctrl+2 |
| Effects (802, original UFX, UCX II) | **EQ** / **D** on a strip open or close floating windows; **Reset** restores defaults and switches off that window's effects. **FX** or Ctrl+E opens Reverb and Echo. Knobs: drag or scroll (Shift = fine), double-click for the default, right-click or Enter to type a value. Esc or Ctrl+W closes a panel |
| Show or hide settings | Ctrl+, (or the gear). Settings open in a separate window without reducing the mixer, follow it when moved, and return beside it when reopened. The mixer reopens at its last size, with settings open or closed as you left them |

### Keyboard shortcuts

The same list is in the app: **Keyboard shortcuts** at the bottom of the settings, then
**Show**. The effects are on the Fireface 802, original UFX and UCX II.

| Where | Keys | What they do |
| --- | --- | --- |
| Window | Ctrl+, | Show or hide settings |
| Window | Ctrl+1, Ctrl+2 | Mixer, Matrix |
| Window | Tab, Shift+Tab | Next, previous control |
| Window | Esc | Cancel Store or typing |
| Window | Ctrl+Q | Quit |
| Row title | Space, Enter | Fold or unfold the row |
| Fader | Up, Down | 1 dB (Ctrl: 0.5 dB) |
| Fader | Page Up / Down | 6 dB |
| Fader | Home | 0 dB |
| Fader | End | Off (-∞) |
| Fader | Enter | Type a level |
| Pan knob | Left, Right | Pan |
| Pan knob | Home | Centre |
| Matrix | Arrow keys | Move the selection |
| Matrix | Enter | Type a level |
| Matrix | Delete | Clear the cell |
| Effects | Ctrl+E | Reverb and Echo |
| Effects | Esc, Ctrl+W | Close a panel |
| Effects knob | Arrow keys | Turn (Shift: fine) |
| Effects knob | Page Up / Down | Ten steps |
| Effects knob | Home | Default value |
| Effects knob | Enter | Type a value |

### Desktop shortcuts

A running mixer takes commands, so the desktop's own keyboard shortcut settings can give it
global hotkeys. On KDE Plasma: *System Settings → Keyboard → Shortcuts → Add New → Command or
Script*. On GNOME: *Settings → Keyboard → View and Customize Shortcuts → Custom Shortcuts*.

| Command | What it does |
| --- | --- |
| `openface-mixer --dim` | Dim on or off |
| `openface-mixer --mute-main` | Main Out mute on or off |
| `openface-mixer --recall 3` | Recall preset 3 (1 to 8) |
| `openface-mixer --show` | Show the window, starting the mixer if needed |

With two interfaces, add `--device <key>` (for example `--device ff802`). If that mixer is not
running, a command other than `--show` does nothing, so a hotkey never opens a window by
surprise: it prints why and exits with status 1.

### Control room and ARC USB

At the right of **Hardware Outputs**, the **Control Room** section has Main Out, Speaker B and
Phones strips that mirror the assigned hardware output controls and meters, with the assigned
destination shown below each fader. Assigned outputs are hidden from the ordinary Hardware
Outputs strips, even when the Control Room section is hidden; they remain available in the
matrix and submix selector.
Their channel settings, including FX Return where supported, remain accessible from the Control
Room strip. Speaker B uses Main Out's fader and mute, as it does when switched on. Choose
**None** for an assignment in the settings to hide its strip; Phones
can also have several pairs, or be cleared with **None**. Without Main Out, its monitoring
switches and Recall are inactive; Phones and Talkback continue to work. Use **Display → Show →
Cntrl Rm** to show or hide the section without changing its routing.

Selected Desktop Audio playback pairs also have **DA** strips pinned at the right of the
Playback row. These mirror the playback source strips: their faders and pan control the send
to the selected output submix, not the output master or recording level. The destination
button can select another submix for a strip. Stereo linking follows the playback row;
unavailable ports disappear until the sample rate permits them. The **Cntrl Rm** display toggle
also shows or hides these strips. Selecting a Desktop Audio playback pair does not add a
Control Room output strip; its hardware output remains in the Hardware Outputs row unless
assigned to Main Out, Speaker B or Phones. As with other source strips, solo is cleared if neither
view shows that channel. Each pinned section scrolls horizontally when needed.

The **Control Room** box in the settings panel has TotalMix's monitoring switches. They act on
the output pair set as **Main Out** and are not part of presets:

| Switch | What it does |
| --- | --- |
| Dim | Lowers Main Out by the amount set under *Dim* (20 dB to start with) |
| Recall | Sets Main Out to the level set under *Recall level* |
| Mono | Sums Main Out to mono |
| Speaker B | Sends the Main Out mix to the Speaker B pair instead, at the Main Out level. Pick the pair under *Speaker B* first; it stays silent while Speaker B is off |
| Talkback | Sends the talkback mic input to the Phones, with the rest of their mix turned down by the amount set under *Talkback dim* |
| Ext In | Replaces the Main Out mix with the External In input pair |
| Cue | **Cue** on an output strip plays that output's mix on Main Out, at the Main Out level, until it is pressed again or another output is cued. Dim, Speaker B and Talkback still work. Not saved |

*Phones* takes up to four headphone outputs. Talkback always goes to all of them; tick further
outputs under *Talkback to* if others should hear it too.

Plug in an **RME ARC USB** (into the computer, not the Digiface) and it works with the default
TotalMix layout printed on it:

- Rows 1 and 2: recall presets 1 to 8.
- Row 3: Mono, Volume Phones 1 and 2, External Input.
- Bottom: Talkback (tap to latch, hold to talk), Speaker B, Dim.
- Encoder: Main Out volume in 0.5 dB steps, or the volume of the first or second Phones output
  (in the order they were ticked) while its key is lit. With one Phones output both keys
  select it and both light up. Faders grouped with it follow, as with the mouse.

Key LEDs follow the state. **Keys** beside the ARC's status in the Control Room box lists the
keys: each can do any of these functions instead, and *Reset to default* brings back the printed
layout. The choice is kept for this computer, not with the mix. The ARC needs no driver or
setup; Openface Mixer must be running for it to work (its window can be hidden, see below).

### Mackie Control sharing (experimental)

The **Mackie Control** settings section can share one Mackie Control surface between this mixer
and a DAW. This is separate from the ARC USB and is off on every launch. Install the optional
`python-rtmidi` package to enable it. Focus changes do **not** change audio routing or turn
off direct monitoring.

Enable sharing to create four ALSA MIDI ports. Connect the surface output to **Openface surface
in**, **Openface surface out** to the surface input, **Openface daw out** to the DAW's Mackie
input, and the DAW's Mackie output to **Openface daw in**. Do not also connect the surface
directly to the DAW, or connect these ports back to one another: MIDI feedback loops can result.
The port-open status does not verify these connections or that a DAW is
running. Set the DAW to Mackie/Logic Control, not HUI.

In **Hardware mixer** focus, the first eight faders address the first eight visible playback
strips' sends to the currently selected submix, including stereo links and mirrored submixes.
They edit those sends directly, without fader-group or Trim following. Other surface controls
do nothing in this mode. Refresh sends current hardware fader positions to the surface. In
**DAW** focus, MIDI messages and live DAW feedback pass through; no hardware sends are changed.
DAW faders wait for current DAW feedback and pickup before accepting movement. If no feedback
arrives after switching, reconnect or refresh the DAW control surface. DAW feedback and
connection recovery are not yet guaranteed across every controller or DAW.

Faders require pickup when their target changes; touch-sensitive fader feedback is deferred
until release. A focus switch is refused while a surface button or fader is held. Changing
hardware submix or strip mapping during a touched fader blocks that fader until release.
This first prototype has not been validated against physical Mackie hardware or Cubase.

### Network remote (OSC)

Openface Mixer can be controlled over the network by anything that speaks TotalMix FX's
**Global OSC** (TotalMix FX 2.1 and later): a Q-SYS or Crestron plugin, Bitfocus Companion, a
Stream Deck, TouchOSC. Tick **Allow OSC control** in the **Network remote** section of the settings sidebar and
point the controller at this computer's IP address and the UDP port shown there (7001, the
TotalMix default). Replies go back to the address and port each controller sends from; a
controller that listens on a port of its own (TouchOSC, or anything set up for TotalMix's "Port
outgoing") also gets everything at the **Send to** host and **Port out** (9001, the TotalMix
default).

What a controller can do, with TotalMix's addresses and zero-based channel numbers:

| Address | What it does |
| --- | --- |
| `/mix/in/<ch>/<out>/faderlin`, `fader` | Send from an input to an output pair (0..1 TotalMix fader position, or dB) |
| `/mix/pb/<ch>/<out>/faderlin`, `fader` | The same for a playback channel |
| `/mix/in/<ch>/<out>/solo`, `/mix/pb/…/solo` | Solo, and select that output pair's submix |
| `/input/<ch>/mute`, `/playback/<ch>/mute` | Channel mute |
| `/input/<ch>/stereo`, `/playback/<ch>/stereo` | Link or unlink a pair |
| `/output/<ch>/faderlin`, `volume`, `mute` | Output pair level and mute |
| `/controlroom/dim`, `mainmono`, `speakerb`, `talkback`, `externalin` | Control Room switches |
| `/globalsolo` | Switch all solos off (0) |
| `/snapshot/load/<1-8>`, `/snapshot/save/<1-8>` | Recall or store a preset |
| `/sendall`, `/sendstate`, `/sendsubmix/<out>`, `/sendchan/<bus>/<ch>` | Ask for the current state |

Openface Mixer sends names, link state, faders, mutes, solos, the Control Room switches, the lit
preset and (unless switched off) peak levels in dB to `/level/in|pb|out/<ch>`, whenever they
change. Writing to either channel of a linked pair changes both. Phase, EQ, dynamics and
TotalMix's global mute have no equivalent and are ignored.

Anyone who can reach the port can change the mix while the remote is on, so only turn it on in
a network you trust. The remote works only while Openface Mixer is running. You can start the
app without showing its window with `openface-mixer --background --device <key>`; it is not
configured to start at login.

A mixer started in the background has an icon in the system tray: click it to show or hide the
window, right-click it for Dim, Mute main out, the presets and Quit. The icon gets a cyan dot while Dim
or the main out mute is on, and is greyed with a red dot while the engine is stopped or the
interface can't be used. **Tray icon** can show it **Always** (closing the
window then only hides it, for any mixer) or **Never**. On a desktop without a tray (GNOME without
an extension) nothing changes.

### Fireface 802

Connect the 802 over **FireWire** or **USB**. Openface Mixer opens the connected interface, or
pick it under **Device** in the settings panel: **RME Fireface 802** is the FireWire connection
(`openface-mixer --device ff802`), **RME Fireface 802 (USB)** the USB one
(`openface-mixer --device ff802usb`). The app starts the selected engine on demand; the two
connections keep separate mixes. Selected Desktop Audio pairs appear as ports on one virtual
device, linked to the selected RME playback channels.

Over USB, Linux runs the 802 only in **Class Compliant mode** (switch it on at the 802, see its
manual). There the mixer is controlled through the 802's second USB MIDI port, the way RME's
TotalMix FX for iPad does it, so the 802's MIDI ports must not be held open exclusively by another
program (sharing them through PipeWire's MIDI bridge is fine). Class Compliant mode streams 22
playback channels (AN 1–8, PH 9–12, AES, ADAT 1–8); all 30 hardware inputs and outputs are in the
mix.

Openface Mixer is the source of truth for the 802's DSP, as TotalMix is: when it connects it
sends the whole mix and all settings, including the effects (low cut, EQ, dynamics, auto level,
FX sends and returns, reverb and echo; all off until you switch them on). Over FireWire the
clock source and the options are the exception: Openface Mixer shows the clock the 802 runs
from and does not touch them until you change one of them. Don't run
`snd-fireface-ctl-service` alongside it.

### Fireface UCX II

The UCX II works like the 802 over USB: switch it to **Class Compliant mode** (see its manual),
connect it over USB and pick **RME Fireface UCX II** under **Device** (or run
`openface-mixer --device ucx2`); its engine is `openface-mixer-engine@ucx2`. All 20 inputs (AN 1–8,
S/PDIF, AES, ADAT), 20 playback channels and 20 outputs (AN 1–6, phones PH 7/8, S/PDIF, AES,
ADAT) are in the mix. Openface Mixer sets the UCX II's *CC Mix* option to TotalMix so its DSP
mixer is what you hear, and, as on the 802, sends the effects as set in Openface Mixer (channel
effects, room EQ, reverb and echo; all off until you switch them on). The MIDI port rule of the 802 applies, and don't run oscmix alongside it.

### Fireface UFX III

The UFX III works over USB in Class Compliant mode; choose **RME Fireface UFX III** under
**Device** (or run `openface-mixer --device ufx3`). At 44.1/48 kHz it exposes 94 input,
playback and output channels; at 88.2/96 kHz it exposes 54, and at 176.4/192 kHz it exposes 34.
Its mixer register mapping and channel settings are based on the public oscmix UFX III mapping.
They have not yet been validated on a physical UFX III, so confirm routing and levels with
monitor volumes low before relying on them.

### Fireface UFX+

Use **RME Fireface UFX+** or `openface-mixer --device ufxplus` with USB in Class
Compliant mode. With the interface disconnected, select SETUP/REV → Options →
Hardware/Diagnosis → Interface Mode → CC, then connect USB. Thunderbolt is not supported.

The DSP has 94 physical inputs and outputs at single speed, including MADI; fewer digital
channels are available at higher rates. USB audio is separate: the interface offers 12- and
24-channel alternate settings. The virtual Openface playback device links selected channels
when the corresponding USB audio ports are available.

The USB control protocol does not provide complete routing readback. On startup and reconnect,
Openface Mixer writes its saved mix (or its default direct playback mix) and channel settings
to the hardware; its display is not a readback of routes set elsewhere. Don't run another mixer
at the same time. Input FX sends, output FX returns and global Reverb/Delay are available;
playback FX sends, channel EQ/Dynamics and Room EQ are not yet exposed for UFX+.

This implementation has not been tested with a physical UFX+. Start with monitor levels low
and confirm port selection, routing, settings, meters and reconnect behavior before relying on it.

### Fireface UFX and UFX II over USB

The original UFX and UFX II work over USB in Class Compliant mode; choose **RME Fireface UFX**
or **RME Fireface UFX II** under **Device**, or run `openface-mixer --device ufx` and
`openface-mixer --device ufx2`. The engine uses each model's own USB MIDI control port and
register map. At single speed their DSP mixer has 30 hardware inputs and outputs, while USB
playback exposes 22 channels; available ADAT channels decrease at higher rates.

These mappings follow the public [oscmix device implementations](https://github.com/huddx01/oscmix)
and the UFX II's published USB descriptors. They have not yet been verified with Openface Mixer
on physical units. Start with monitoring levels reduced and confirm routing, gain, faders, meters
and reconnect behavior before relying on them.

### Fireface UFX over FireWire

For FireWire, select **RME Fireface UFX (FireWire)** or run
`openface-mixer --device ufxfw`. The Linux `snd-fireface` driver streams 30, 22 or 14 channels
per direction as the sample rate increases; the mixer uses the same later-family FireWire
protocol as the 802. The FireWire settings panel exposes the clock, AES input, Optical 2 output,
AES output status and word-clock rate; Optical 1 output selection remains USB-only.

Initial FireWire UFX startup and preliminary tests were promising, but thorough testing remains
pending. Start with monitoring levels low and confirm routing, levels and effects before relying
on them.

### Fireface 800

The 800 works the same way: connect it over **FireWire**, pick **RME Fireface 800** under
**Device** (or run `openface-mixer --device ff800`). Its engine starts when the app opens.
All 28 inputs (AN 1–10, S/PDIF, ADAT 1 and 2), 28
playback channels and 28 outputs (AN 1–8, phones PH 9/10, S/PDIF, ADAT 1 and 2) are in the mix.

The 800's settings can't be read back, except the clock source and the S/PDIF and optical
options. Openface Mixer shows those as the 800 reports them and changes nothing on the unit
until you change a setting. That first change sends all of them: the clock the 800 reported,
and for the rest (line levels, input jacks, 48V, instrument options) what the panel shows,
which starts at Lo Gain in, Hi Gain out, front jacks and 48V off. From then on Openface Mixer
sends its own copy on every connect, as TotalMix does. Don't run `snd-fireface-ctl-service`
alongside it either.

The **Fireface 400** (`openface-mixer --device ff400`, engine `openface-mixer-engine@ff400`)
works exactly like the 800 and needs the same udev rule. All 18 inputs (AN 1–8, S/PDIF, ADAT),
18 playback channels and 18 outputs (AN 1–6, phones PH 7/8, S/PDIF, ADAT) are in the mix. Its
input gains are set from the ⚙ on AN 1–4 (the front knobs' last settings can't be read back, so
they start at 0 dB). The output faders also drive the 400's analog output amplifiers, as
snd-firewire-ctl-services does.

### HDSPe RayDAT, AIO, AIO Pro and AES

Pick the card under **Device** (or run `openface-mixer --device raydat`, `aio`, `aiopro` or
`aes`); its engine starts when the app opens. Everything below about the RayDAT applies to all
four; their channels are:

- **RayDAT:** 36 channels, see below.
- **AIO and AIO Pro:** analog AN 1/2, phones PH L/R (outputs), AES, S/PDIF and ADAT (8, 4 or 2
  channels by speed). The optional AI4S/AO4S extension boards (analog 3–6) aren't in the mix
  yet. The first playback pair is AN 1/2.
- **AES:** AES 1–16 at every speed. The first playback pair is AES 1/2.

On the RayDAT, pick **RME HDSPe RayDAT** under **Device** (or run `openface-mixer --device raydat`).
Its engine starts when the app opens. All 36 inputs, 36 playback
channels and 36 outputs are in the mix, in the card's own order as in TotalMix: AES, S/PDIF,
then ADAT 1–4 (`A1 1` … `A4 8`; 20 channels at 88.2/96 kHz, 12 at 176.4/192 kHz). Both drivers
start with the mixer silent, so nothing plays until Openface Mixer (or another mixer) has set
it up.

Which driver the card needs depends on its age:

- Cards from before 2022 run on the kernel's own `snd-hdspm`; nothing to install.
- Cards from 2022 on need [snd-hdspe](https://github.com/Schroedingers-Cat/snd-hdspe) (its
  `develop` branch). The kernel's `snd-hdspm` still claims them but doesn't run them properly,
  so Openface Mixer leaves such a card alone and says so. Which cards those are is a guess (see
  [Status and limitations](#status-and-limitations)): if yours works with `snd-hdspm`, choose **Use
  anyway** in the settings panel. Otherwise install snd-hdspe with DKMS as its README
  describes (`make install`) and blacklist the old driver:

      echo "blacklist snd-hdspm" | sudo tee /etc/modprobe.d/hdspe.conf

  snd-hdspe works on older cards too. With it, the settings panel also offers the S/PDIF input,
  optical S/PDIF out, the internal ADAT boards (AEB/TEB) and track marker options that its
  configuration tool, hdspeconf, has.

The driver's first two playback channels are ADAT 1 channels 1/2 (`A1 1/2`), not AES. The card
has no output faders of its own, so
the output masters are folded into every send, as TotalMix does on this card. A send and its
output's level can add up to +6 dB at most; a fader held there shows its level in red. The clock and
S/PDIF settings are the driver's ALSA controls, which Openface Mixer reads and writes live; they
aren't stored with the mix. Don't run `hdspmixer` alongside it: the last one to write wins.
With two cards of the same model, the settings panel lets you pick which one to mix.

### Fireface UFX family

Select **RME Fireface UFX**, **UFX II**, **UFX III**, or **UFX+** for USB Class Compliant mode.
The original UFX also supports FireWire via **RME Fireface UFX (FireWire)** (`ufxfw`). The USB
engine keys are `ufx`, `ufx2`, `ufx3`, and `ufxplus`. The UFX+ does not support Thunderbolt.

UFX and UFX II have 30 hardware inputs and outputs at single speed, with 22 USB playback
channels. UFX III has 94 channels in each direction at single speed, 54 at double speed, and 34
at quad speed. UFX+ has 94 hardware inputs and outputs at single speed, including MADI, but its
Desktop Audio is limited to the first 12 USB channels because the selected USB
alternate setting cannot yet be detected. Playback strips 13–24 require the 24-channel setting.

The original UFX provides 802-style effects controls. UFX II, III and + channel effects and
global effects controls are not exposed. The engine restores its saved or default routing on
startup and reconnect; it does not read the full hardware mixer. Don't run another mixer at the
same time.

The USB mappings have not been verified on physical UFX family hardware. Initial UFX FireWire
testing was promising but incomplete. Start with monitoring levels low and confirm routing,
settings, meters and reconnect behavior before relying on them. See [hardware notes](docs/HARDWARE.md).

## Files

| Path | Contents |
| --- | --- |
| `~/.config/openface-mixer/state.json` | Current mix and UI state (Digiface) |
| `~/.config/openface-mixer/state.json.bak` | The save before the current one, loaded if `state.json` can't be read (Digiface) |
| `~/.config/openface-mixer/presets.json` | The 8 preset slots (Digiface) |
| `~/.config/openface-mixer/presets.json.bak` | Only after a `presets.json` that could not be read in full: that file as it was, kept when the presets are next saved (Digiface) |
| `~/.config/openface-mixer/channel-fx-presets.json` | Named EQ and Dynamics presets shared by supported interfaces |
| `~/.config/openface-mixer/previous-mix.json` | The mix as it was before the last recall, import, reset or workspace load, for *Restore previous mix* (Digiface) |
| `~/.config/openface-mixer/matrix.bin` | Flattened gain matrix that the engine loads at startup (Digiface) |
| `~/.config/openface-mixer/sinks.conf` | Selected ports for the single virtual Desktop Audio device |
| `~/.config/openface-mixer/ff802/` | The same files for the Fireface 802 (its clock, AES and channel settings are saved in its `state.json` and `matrix.bin`) |
| `~/.config/openface-mixer/ff802usb/` | The same for the Fireface 802 over USB |
| `~/.config/openface-mixer/ff800/` | The same for the Fireface 800 |
| `~/.config/openface-mixer/ucx2/`, `ff400/` | The same for the Fireface UCX II and 400 |
| `~/.config/openface-mixer/ufx/`, `ufxfw/`, `ufx2/`, `ufx3/`, `ufxplus/` | The same for each UFX model and connection |
| `~/.config/openface-mixer/raydat/`, `aio/`, `aiopro/`, `aes/` | The same for the HDSPe cards |
| `~/.config/openface-mixer/device` | The device the GUI opened last |
| `~/.config/openface-mixer/ui.json` | Window (UI) scale and size, the Updates choices, the meter options, the ARC USB keys and the Tray icon setting, shared by all devices |
| `~/.cache/openface-mixer/engine-<device>.log` | Engine log (only when started without systemd) |

## Development

```sh
make          # build the engine
make test     # unit tests (no hardware or display needed)
make lint     # byte-compile and pyflakes
make run      # run the GUI from the source tree
make help     # list all targets
```

Read [CONTRIBUTING.md](CONTRIBUTING.md) and [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md) first.
Hardware notes are in [docs/HARDWARE.md](docs/HARDWARE.md).

### Standalone routing prototype

The earlier standalone prototype is separate from the integrated engine routing block. It
requires JACK development files and a running JACK server, such as PipeWire's JACK
compatibility layer. The isolated test also needs `pipewire`, `wireplumber`, `dbus-daemon`,
and `pw-cat`. Build and run it from the checkout:

```sh
make routing-prototype
./engine/openface-routing-prototype        # two capture and playback channels
./engine/openface-routing-prototype 8      # eight channels in each direction
make test-routing-prototype               # isolated PipeWire signal-path test
```

In qpwgraph, `ofm-routing-prototype` is one block with separate capture and playback paths.
For each numbered channel, connect:

- Hardware capture output → `hardware_capture_in_N` → `capture_out_N` → application input.
- Application output → `playback_in_N` → `hardware_playback_out_N` → hardware playback input.

The prototype forwards each pair internally. It starts with no connections and does not
change the hardware mixer or existing Desktop Audio devices. Connections are manual and
disappear when it exits; it does not yet expose GNOME devices, restore routes, or integrate
with Openface's settings. Avoid wiring an output back into its own input, which can create
feedback. Stop it with Ctrl-C.

## Status and limitations

- The Digiface USB is only tested at 48 kHz (single speed). The UI is designed to adapt to
  2x/4x channel counts, but that path is untested.
- Fireface 802 support follows the protocol documented by snd-firewire-ctl-services and has
  not been checked on a unit yet (see [docs/HARDWARE.md](docs/HARDWARE.md#not-verified-on-hardware-yet)).
  The TotalMix FX effects (on the 802, original UFX and the UCX II) follow the same sources and haven't been
  heard on a unit yet either; see [docs/HARDWARE.md](docs/HARDWARE.md#totalmix-fx-effects).
  They are not part of presets, and the dynamics and auto level gain-reduction meters aren't
  shown. Over USB the 802 follows the Class Compliant protocol documented by oscmix,
  also not yet checked with Openface Mixer on a unit. The ARC USB's two phones keys select PH 9/10 and
  PH 11/12 once both are ticked under *Phones* in the Control Room box (PH 9/10 alone by default).
- Fireface 800 support also comes from snd-firewire-ctl-services and the kernel driver and has
  not been checked on a unit yet (see [docs/HARDWARE.md](docs/HARDWARE.md#fireface-800-not-verified-on-hardware-yet)).
- Fireface UCX II support follows oscmix's register documentation, Fireface 400 support
  snd-firewire-ctl-services; neither has been checked on a unit yet.
- HDSPe RayDAT, AIO, AIO Pro and AES support is built on the kernel's `snd-hdspm` driver, the
  `snd-hdspe` driver, hdspeconf and alsa-tools' hdspmixer, and has not been checked on a card yet
  (see [docs/HARDWARE.md](docs/HARDWARE.md#raydat-not-verified-on-hardware-yet)).
  The driver only accepts mixer changes while playback and recording are opened by the same
  program (PipeWire or JACK normally do that). No TCO or pitch settings. A card counts as
  2022-or-later (snd-hdspe only) when its PCI vendor ID is RME's own, `1d18`; that rule is not
  confirmed, so it only warns. With the kernel driver an AIO Pro shows up as an AIO, and on an
  AIO at 88.2 kHz and above the ADAT channels may not line up with their strips
  ([docs/HARDWARE.md](docs/HARDWARE.md#aio-aio-pro-and-aes)).
- The Digiface's hardware mixer allows 2048 active routes; the settings panel warns if a mix
  needs more.
- The mixer needs USB access to the Digiface and FireWire access to the Firefaces (the udev rules
  `make install` installs, which need sudo once). Without them nothing is mixed, and the
  settings panel says why.
- Meters come from the interface itself: inputs, playback and the hardware outputs (post mix).
- Solo has no PFL / live mode or exclusive mode yet.
- No EQ, dynamics or reverb on the Digiface: its DSP has no effects.
- The network remote is checked against TotalMix FX's published OSC addresses and a Q-SYS
  plugin, not against TotalMix itself; controllers that only speak TotalMix's older bank-based OSC
  (before version 2.1) are not supported.
- ARC USB: the footswitch is not supported (it sent nothing in testing).

### Interfaces not supported yet

These TotalMix interfaces are left out for now:

| Interface | Why |
| --- | --- |
| HDSPe MADI, MADI FX, MADIface USB/XT/Pro | Not implemented yet; the MADI FX also has no Linux mixer driver |
| Fireface 802 FS | Its Class Compliant mixer protocol is only partially documented |
| Fireface UCX (original) | Its FireWire mic channel DSP protocol isn't documented for Linux |
| Babyface Pro FS | The kernel exposes its mixer but no meters; a candidate for later |
| Babyface, Babyface Pro, Fireface UC | No Linux access to their mixers |
| HDSP 9632/9652, Multiface, Digiface (PCI), RPM | The older `snd-hdsp` driver: firmware loading and a different mixer; the RPM has no mixer |
| Digiface Dante, AVB and Ravenna interfaces | Network audio with no Linux control path |

## Acknowledgements

- **Asahi Lina** wrote the Digiface USB support in the Linux kernel and
  [rmectl](https://github.com/hoshinolina/rmectl). The USB protocol for the hardware mixer comes
  from those two; the level-meter format was decoded for this project
  (see [docs/HARDWARE.md](docs/HARDWARE.md)).
- **Takashi Sakamoto** wrote the kernel's `snd-fireface` driver and
  [snd-firewire-ctl-services](https://github.com/alsa-project/snd-firewire-ctl-services), whose
  Fireface 802, 800 and 400 protocol code is where their register and DSP layouts come
  from.
- [oscmix](https://github.com/michaelforney/oscmix) by Michael Forney does the same job for the
  Fireface UCX II and was the model for controlling the interface's own mixer instead of mixing
  in software. Its documentation of the Class Compliant SysEx protocol and of the Fireface 802's
  registers (on its wiki, with contributions from its users) is what the 802's and UCX II's
  USB support is built on. None of its code is used here, and it does not support the Digiface.
- The [oscmix device mappings](https://github.com/huddx01/oscmix) by its contributors provided
  protocol details for the UFX, UFX II and UFX III. Apart from preliminary UFX FireWire testing,
  these mappings have not been verified on physical units with Openface Mixer.

## License

MIT. See [LICENSE](LICENSE). The bundled fonts (Sora, JetBrains Mono, Michroma, in
`openface_mixer/fonts/`) are under the SIL Open Font License; see the OFL files next to them. Not affiliated with RME (Audio AG). "TotalMix", "Digiface" and
"Fireface" are trademarks of their respective owners.
