# Hardware notes

Openface Mixer supports the RME Digiface USB, Fireface 802 (FireWire and USB), Fireface UFX
(FireWire and USB), UCX II, UFX II, UFX III and UFX+ (USB), Fireface 800 and 400 (FireWire), and HDSPe
RayDAT (PCIe), and reads
the RME ARC USB remote.

Openface Mixer controls the interface's hardware mixer. Desktop Audio can optionally expose
multiple separately named playback endpoints in PipeWire. Each endpoint can use Stereo, Quad,
5.1, 6.0 Front, 7.1 or Cube and maps its speaker pairs to hardware playback pairs.

# RME Digiface USB

## Linux driver

Since Linux 6.12, `snd-usb-audio` supports the Digiface USB (USB ID `2a39:3f8c`, plus
`2a39:3fa0`), written by Asahi Lina. The driver:

- binds only USB interface 0 (audio streaming) and leaves the device's DSP to userspace;
- **disables the internal mixer at boot** (pure 1:1 passthrough) and sets all outputs to unity gain;
- streams 32 in / 34 out at 32–48 kHz, 16 / 18 at 64–96 kHz, and 8 / 10 at 128–192 kHz.
  The last two outputs are always the headphones.

### ALSA controls (what `hardware.py` reads and writes)

| Control | Access | Values |
| --- | --- | --- |
| `Sync Source` | rw | Internal, Input 1–4 |
| `Current Sync Source` | r | same items |
| `Current Rate`, `System Rate` | r | Hz |
| `Input N Sync` (N = 1–4) | r | No Lock, Lock, Sync |
| `Input N Format` | r | ADAT, S/PDIF |
| `Input N Rate` | r | Hz |
| `Output N Format` | rw | ADAT, S/PDIF |

Try them with `amixer -c <card> contents`.

## USB protocol (hardware mixer)

The kernel binds only interface 0. Interface 1 carries the DSP mixer, and Openface Mixer's
engine claims it with libusb (`engine/digiface_usb.c`). The protocol below comes from the kernel
quirk and from Asahi Lina's [rmectl](https://github.com/hoshinolina/rmectl).

Vendor control requests (`bmRequestType 0x40`, device recipient; 17 is device-to-host):

| bRequest | Use |
| --- | --- |
| 16 | control register 1 (wValue = bits, wIndex = mask): clock source bits 0–2, rate bits 3–6, speed mode bits 12–14, **bit 10 = mixer off** |
| 17 | read 16 bytes of status; word 1 bits 20–23 = current rate index (32k, 44.1k, 48k, –, 64k, …), word 3 mirrors control register 1 (low half) and 2 (high half) |
| 18 | control register 2: output formats, bit 6 = TMS off, **bit 8 = mixer off** |
| 21 | output fader: wValue = gain, wIndex = `0x100 + output channel` |
| 22 | input loopback: wValue = 1/0, wIndex = `0x100 + channel` |

Mixer commands go to **bulk OUT endpoint 0x0B** as little-endian 32-bit words:

| Word | Meaning |
| --- | --- |
| `(node << 16) \| gain` | set a node's gain |
| `0x40000000 \| (node << 16) \| (dst << 9) \| src` | route a node: `src` = input n or `0x100 + playback n`, `dst` = output channel |
| `0xC000FFFF \| (node << 16)` | reset a node |

There are **2048 nodes** (crosspoints in use at once). Gains: `0x8000` = unity, linear, max
`0x10000` (+6 dB). Values of `0x4000` and up are stored shifted right by 3 with bit 15 set, so
unity is `0x9000`, which is also what the kernel writes to the output faders. The device does
not report the matrix back, so the engine keeps its own copy and rewrites everything when status
word 3 shows the mixer was switched off (the driver does that on every probe).

Interrupt IN endpoint 0x83 is rate feedback.

### Level meters (bulk IN endpoint 0x84)

The device always has a frame ready; each 1024-byte transfer returns one frame of 128
little-endian 64-bit words, and successive frames cycle through three types:

| Words | Content |
| --- | --- |
| 0–33 | RMS per channel: mean square × 2^55, smoothed by the device (falls about 25 dB/s) |
| 64–80 | peak per channel, two per word (even channel in the low 32 bits), full scale = 2^27 |
| 100–127 | end marker `0xFFFFFFFn_FFFFFFFn`, n = type: 0 inputs, 1 playback, 2 outputs |

Measured on a Digiface (firmware in vendor mode, 48 kHz): a −20 dBFS sine on playback 1 reads
peak `0xCCC000` (−20.00 dB) and RMS 10·log10(E) = 142.56, i.e. E = 0.005 × 2^55. Output meters
are post-mixer and post-fader, and matched the expected mix gains within 0.05 dB. The engine
polls all three frame types on a separate thread: every 10 ms while a GUI reads the meters,
once a second otherwise.

Access needs the udev rule in `packaging/70-rme-digiface.rules`.

## Channel naming used in the UI (Digiface)

At single speed, inputs 1–32 are `AD1 1`…`AD4 8` (optical port, channel). Outputs 1–32 are named
the same way; outputs 33/34 are `Phones`. Playback channel *n* is named after output *n*, which
it feeds by default.

## PipeWire profiles (Digiface)

- **Multichannel Output**: output only. Monitoring and meters still work, because both happen
  in the interface, but apps can't record the inputs.
- **Pro Audio**: exposes `pro-input-0` (32 ch) and `pro-output-0` (34 ch), so apps can record
  every input and play to every playback channel. The settings panel offers a button for it.

# RME Fireface 802

The original Fireface 802 (not the 802 FS) has FireWire 400 and USB 2.0. On Linux both reach its
DSP mixer:

- **FireWire:** the kernel's `snd-fireface` driver (Linux 5.x and later, unit version `0x000005`)
  streams 30 in / 30 out at 32–48 kHz, 22 at 64–96 kHz and 14 at 128–192 kHz (no ADAT at quad
  speed on FireWire 400). It leaves the DSP to userspace, and the protocol is known from
  Takashi Sakamoto's [snd-firewire-ctl-services](https://github.com/alsa-project/snd-firewire-ctl-services)
  (`protocols/fireface/src/latter.rs`, `latter/ff802.rs`). Openface Mixer's engine uses it
  (`engine/fireface_fw.c`).
- **USB:** without RME's driver the 802 only works in Class Compliant (CC) mode, where
  `snd-usb-audio` streams 22 channels each way (analog, AES, ADAT 1–8 at 48 kHz) and two USB MIDI
  ports appear. RME's TotalMix FX for iPad controls the DSP through the second one with SysEx;
  Michael Forney's [oscmix](https://github.com/michaelforney/oscmix) documented that protocol
  (wiki pages *Protocol* and *Devices/Fireface-802*). Openface Mixer's engine uses it
  (`engine/fireface_usb.c`, device `ff802usb`). See [Fireface 802 over USB](#fireface-802-over-usb-class-compliant-mode).

Don't run `snd-fireface-ctl-service` at the same time: both would write the DSP.

## FireWire access

The engine opens the 802's node (`/dev/fwN`, found through `/sys/bus/firewire/devices/fwN.M`
with `specifier_id 0x000a35`, `version 0x000005`) and sends asynchronous transactions with the
firewire-core character device ioctls. That needs read/write access to `/dev/fwN`:
`packaging/70-rme-fireface.rules` gives it to the `audio` group and the logged-in user.

A request that fails because the bus was reset (plugging in another FireWire device does that)
is tried again in the new bus generation, up to three times 20 ms apart, as the kernel's
`snd_fw_transaction` does. The engine waits for firewire-core's own 2 s transaction timeout
instead of giving up earlier. Any other failure is logged with the request kind, the register
and the response code, for example `FireWire write at 0xffff0000001c failed: address error
(rcode 0x7)`; a failure that repeats is logged once a minute. A read that returns fewer bytes
than asked for counts as a failure.

A sync sends for at most 10 ms of each 20 ms engine tick and carries the rest over, so the
full send after a connect (about 3,700 writes on the 802) takes a few seconds while the
meters and the engine's heartbeat keep running.

The virtual Openface playback device links selected channels to this unit's PipeWire playback
ports, identified by its FireWire GUID.

## Registers

All values are little-endian quadlets.

| Address | Access | Use |
| --- | --- | --- |
| `0xffff'0000'0014` | write | configuration: clock source bits 10–12 (0 internal, `0x400` word clock, `0x800` AES, `0xc00` ADAT A, `0x1000` ADAT B), `0x200` AES in from optical, `0x100` S/PDIF on optical out, `0x40` DSP effects on inputs, `0x20` AES out professional, `0x10` word clock out single speed, `0x2000` MIDI to address offset 0 (the kernel driver's) |
| `0xffff'0000'001c` | write | DSP command (below) |
| `0x0000'801c'0000` | read | sync status: rate bits 28–31, clock source bits 9–11 (`0xe00` internal, `0x200` word, `0x400` AES, `0x600` ADAT A, `0x800` ADAT B), sync bits 4–7 and lock bits 0–3 (word, AES, ADAT A, ADAT B), detected rate per input in bits 12–27 |
| `0xffff'ff00'0000` | read block | meters (below) |

The device can't report its DSP settings back, so the engine keeps its own copy and sends
everything when it connects. The configuration register is the exception, because it holds the
clock source: over FireWire Openface Mixer shows the clock source from the sync status and
leaves the register alone until a clock or option setting is changed in Openface Mixer, so
connecting never changes the unit's clock. From then on the register is the user's and is sent
on every connect, as TotalMix does. Two limits: the status reports the source the unit is
running from, which is Internal while the chosen input has no signal; and the options (AES
input, optical out, AES out format, word clock single speed, effects on inputs) can't be read
at all, so the first change writes what the Options section shows for all of them. The status
codes for ADAT A and ADAT B above are the kernel driver's; snd-firewire-ctl-services'
`ff802.rs` has the two the other way round (the lock bits are the same in both). So an input
is taken as the clock source only while its lock bit is set; otherwise, as for a code that is
not in the list, the clock box stays empty and nothing is written until the unit reports a
source that fits or one is chosen. With both ADAT inputs locked the kernel's codes decide. Rates use RME's codes: 0 = 32k, 1 = 44.1k, 2 = 48k, 4 = 64k,
5 = 88.2k, 6 = 96k, 8 = 128k, 9 = 176.4k, 10 = 192k.

## DSP commands

Each command is one quadlet with **odd parity** in bit 31 (bit 31 set when bits 0–30 have an even
number of ones).

- **Channel settings:** `(channel << 24) | (command << 16) | value`. Channels 0–29 are the
  hardware inputs, 30–59 the hardware outputs, `0x3c` the FX unit.

  | Command | Inputs | Outputs |
  | --- | --- | --- |
  | `0x00` | | volume, dB × 10, −650…60 |
  | `0x01` | FX send, dB × 10 | stereo balance |
  | `0x02` | stereo link | |
  | `0x03` | | FX return, dB × 10 |
  | `0x04` | | stereo link |
  | `0x06` / `0x07` | phase invert / AN 1–8 gain (0–120 = 0–12 dB) | — / phase invert |
  | `0x08` | AN 1–8 level (0 Lo Gain, 1 +4 dBu); AN 9–12 48V | AN 1–8 level (0 −10 dBV, 1 +4 dBu, 2 Hi Gain) |
  | `0x09` | AN 9–12 Inst (Openface Mixer switches 48V off with it and clears the stored 48V, so it stays off when Inst goes off) | |
  | `0x20`–`0x22` | low cut on, frequency, slope | same |
  | `0x40`–`0x4b` | 3-band EQ | same |
  | `0x60`–`0x67` | dynamics | same |
  | `0x80`–`0x83` | auto level | same |

  FX unit: `0x00`–`0x0d` reverb, `0x20`–`0x26` echo (`0x00`/`0x20` switch them on).
- **Mixer:** `0x40000000 | ((0x40 * mixer + source) << 16) | gain`. Mixers 0–29 feed the
  hardware outputs, 30/31 the FX unit. Sources 0–29 are the hardware inputs, 30/31 the FX
  returns, 32–61 playback. Gain: 0 = off, else `0x8000 | linear × 0x1000`, so `0x9000` = unity
  and `0xa000` = +6 dB, the same encoding as the Digiface's gains of −6 dB and up.

Openface Mixer has controls for phase, gain, level, 48V and Inst, and for all of the effects
(see [TotalMix FX effects](#totalmix-fx-effects)). The configuration word, once it is written,
always has `0x40` (effects on inputs) set, as snd-firewire-ctl-services does. Muted outputs get no mixer signal at all, because the volume only goes down to −65 dB.

## Meters

Each block read of 392 bytes at `0xffff'ff00'0000` returns one chunk; successive reads cycle
through five. The last quadlet tags the chunk: `0x11111111` hardware outputs, `0x22222222`
input channel strips, `0x33333333` playback, `0x55555555` FX bus, `0x66666666` hardware
inputs. Bytes 0–255 hold 32 64-bit values, bytes 256–383 32 quadlets, masked with `0x07fffff0`
(full scale). The engine reads all five every 30 ms and uses the quadlets as peaks.

## Channel naming

TotalMix's names: inputs `AN 1`–`AN 12` (9–12 are the front mic/instrument inputs), `AES L/R`,
`A 1`–`A 8` and `B 1`–`B 8` (ADAT ports); outputs `AN 1`–`AN 8`, `PH 9`–`PH 12` (two phones
pairs), `AES`, `A`, `B`. The DSP keeps the same channel numbers at every rate; at 2x speed only
ADAT channels 1–4 of each port exist, at 4x none.

## Fireface UFX over FireWire

The Linux kernel identifies the UFX as latter-family unit version `0x000003` and streams
30/22/14 channels in each direction across single/double/quad speed. The DSP mixer, channel
settings, output faders, status and meters use the same FireWire protocol as the 802, including
the 30 inputs, 30 stream sources, 30 outputs and two internal FX returns.

Choose **RME Fireface UFX (FireWire)** in the device selector (engine key `ufxfw`). The settings
panel follows the running clock until a setting is changed, then writes the shared later-family
configuration word. It exposes clock source, AES input, Optical 2 output, AES output status and
word-clock single speed; Optical 1 output selection is currently available only when using USB.
The UFX also exposes the 802-style Low Cut, EQ, Dynamics, Auto Level, FX sends/returns, Reverb and
Echo controls. Room EQ is not exposed.

On UFX, UFX II and UFX III input and playback strips, the gear next to Mute opens channel settings.
Gain is available on preamp inputs AN 9–12; the II and III also have input gain on AN 1–8.
For linked input or playback pairs, Width blends the
two channels in the mixer crosspoints (1 stereo, 0 mono, −1 swapped), across all submixes. It is
saved with mix presets but does not alter the separate hardware FX send. Stereo changes close the
popup so it can be reopened on the rebuilt strip. Output strips still represent stereo pairs;
independent mono outputs and submixes are not yet supported.
The output button at the bottom of an input or playback strip selects the hardware output
submix for that strip and lists the configured sends. Checking a send restores its last known
level, or starts at −60 dB when no level is known. Output names follow custom channel names;
mirrored outputs share sends. Selecting a global submix resets the individual selections, while
solo continues to operate on the global submix. Desktop Audio ports are not hardware mixer
destinations.

Initial startup and preliminary tests with a FireWire UFX have been reported as promising. This is
not yet full hardware validation; thorough testing on the UFX and UFX III remains pending. Confirm
routing and levels with monitor volumes low before relying on this support.

## Fireface 802 over USB (Class Compliant mode)

SysEx on the 802's second MIDI port (sequencer port 1 of the "Fireface 802 (serial)" client):

    F0 00 20 0D 10 <subid> <payload> F7

The payload is 32-bit words, five 7-bit bytes each, least significant first. Sub ID 0 writes
registers (host) or reports changed ones (device): `(register << 16) | value`, bit 31 set when
the rest has an even number of ones, the same parity as over FireWire. Sub ID 2 with no payload
asks for levels; the device answers with sub IDs 1–5 (inputs post/pre FX are 1/4, playback 2,
outputs pre/post fader 3/5), three words per channel: RMS low, RMS high, peak (bits 4–27).
The engine reads the RMS as the Digiface's, mean square × 2^55 (level = sqrt(ms / 2^55)). oscmix
shows 10·log10(rms / 2^54), which is the same reading with TotalMix's *RMS +3 dB*. The scale is
still to be checked against TotalMix on a sine.

The registers are the FireWire DSP command words above: `(channel << 8) | command` for channel
settings (AN 1 gain `0x0007`, AN 9 48V `0x0808`, AN 1 out volume `0x1e00`), and
`0x4000 + 0x40 * output + source` for the mixer, sources 0–29 inputs and `0x20`–`0x3d` playback.
Mixer values are `0x8000 | L * 0x1000` above −6 dB and `L * 0x8000` below. Instead of the FireWire
configuration register, CC mode has registers for clock and options:

| Register | Meaning |
| --- | --- |
| `0x3d20` | clock source: 0 internal, 1 word clock, 2 AES, 3 ADAT A, 4 ADAT B |
| `0x3d21` | sample rate (reported): 0 32k, 1 44.1k, 2 48k, … 5 96k, … 8 192k |
| `0x3d22` | word clock out always single speed |
| `0x3d40` | optical input 2 carries AES/S/PDIF |
| `0x3d42` | AES out channel status professional |
| `0x3d46` | optical output S/PDIF |
| `0x3f00` | host keep-alive, written with a cycling 0–15 |
| `0x3f99` | `0x0812` asks the device to report every register |

The engine reaches the port through the ALSA sequencer, which shares it with PipeWire's MIDI
bridge. The sequencer drops events that don't fit in the port's MIDI output buffer, so the engine
sends at most what `/proc/asound/cardN/midi0` says is free on each tick and carries the rest
over. A full send (every crosspoint and setting) is about 3,700 register writes, 45 KB.

The engine reports the hardware mixer as active only once the unit has sent a SysEx message of
its own (the register dump it is asked for on connect, or a level packet). Until then the state
is "connected, no reply from the DSP". Once level packets have come, 3 seconds without any
message mean the link is dead: the engine closes the port, opens it again and resends
everything. Silence does not count while a send is still going out, and a unit that has sent no
levels is not reopened, because that would resend the whole mix every few seconds. The engine
also reopens the port when its subscription to it is gone, which is what is left when the port
was removed and came back between two status polls.

## Not verified on hardware yet

Everything above comes from snd-firewire-ctl-services, the kernel driver and oscmix's notes, not
from captures on an 802 with Openface Mixer. Over USB, worth checking first: that the mixer and
settings take effect, the level packets' channel order, the clock option registers (`0x3d40`,
`0x3d46` are oscmix's best guesses), whether the 802 needs the `0x3f00` keep-alive, and that it
answers the register dump and the level requests (if not, the status stays at "connected, no
reply" or the meters stay empty, and the mix is still sent). oscmix's
notes list AN 1–8 input level 0 as +4 dBu, snd-firewire-ctl-services as Lo Gain; Openface Mixer
follows snd-firewire-ctl-services. Worth checking first: the meter chunks (which values are peaks),
the PipeWire node name of the 802's playback device (`alsa_output.firewire-<GUID>…`), which
status code is ADAT A and which ADAT B, mixer and channel numbers at 96/192 kHz, and the
AN 1–8 input gain.

## Fireface UCX II over USB

The UCX II's DSP takes the same SysEx transport in Class Compliant mode, and it is oscmix's own
device, so its registers are the best documented (oscmix wiki, "Protocol"). The engine's USB
backend serves both through a model table (`engine/fireface_usb.c`): the ALSA card and sequencer
client name starts with `Fireface UCX II`, there are 20 inputs and outputs, mixer sources 0–19
are the inputs and `0x20`–`0x33` playback, output volumes are register `0x0500 + 0x40 × output`
(0.1 dB, `-650` = off), the clock is reported in `0x3064` (source) and `0x3065` (rate), and
`0x3e04 = 0x67cd` asks for every register. The GUI's settings (`openface_mixer/ucx2.py`) are
register writes `(channel << 6) | setting`, channels 0–19 inputs and 20–39 outputs: phase `0x07`
(inputs) / `0x08` (outputs), gain `0x08` (0.1 dB; 0–75 dB on AN 1/2, 0–24 dB on AN 3–8), 48V or
level `0x09`, Autoset `0x0a` (AN 1–4), Hi-Z `0x0b`, output level `0x09`; the effects are below
([TotalMix FX effects](#totalmix-fx-effects)). Input and output mute (`0x00`, `0x02`) cleared (input 1's is register 0 = 0, an all-zero word,
which marks an unused command slot; the GUI passes it as `0x80000000`, with the parity bit the
engine adds in any case), and *CC mix* (`0x307b`) set to 0 =
TotalMix so the DSP mixer is used rather than one of the fixed Class Compliant routings. Options:
word clock single speed `0x3067`, optical out S/PDIF `0x3078`, S/PDIF professional `0x3079`.
Not checked on a unit with Openface Mixer yet.

## Fireface UFX and UFX II over USB

Both interfaces use Class Compliant USB mode and an ALSA MIDI port for TotalMix DSP commands.
The third MIDI port (zero-based port 2) is selected for each model. The mapping is based on the
public [oscmix device sources](https://github.com/huddx01/oscmix): `device_ffufx.c` for the
original UFX and `device_ffufxii.c` plus the UFX II's contributed USB descriptor. Neither mapping
has yet been checked with Openface Mixer over USB on a physical unit.

The mixer uses 30 hardware inputs and outputs. USB playback channels are the first 22 at single
speed, 18 at double speed, and 14 at quad speed; ADAT channel counts in the DSP layout also shrink
with sample rate. Analog channels are 1–8 line inputs/outputs and 9–12 mic/phones, followed by
AES L/R and two ADAT banks. UFX and UFX II use separate register layouts:

| Model | Channel settings | Output faders | Mixer crosspoints | Register dump |
| --- | --- | --- | --- | --- |
| UFX | `(channel << 8) \| setting`; output channels start at 30 | `0x1e00 + 0x100 × output` | 802-style `0x4000 + 0x40 × output + source` | `0x3f99 = 0x0812` |
| UFX II | `channel × 0x30 + setting`; output channels start at 30 | `0x05a0 + 0x30 × output` | inputs at `0x4000 + 0x40 × input + output/2`; playback at `0x4780 + 0x40 × playback + output/2` | `0x3e03 = 0x234a` |

Both protocols support per-channel phase, analog input gain/reference, mic options and output
levels. Clock and optical/AES options are sent as register writes. The UFX II mixer uses signed
gain in tenths of a decibel with channel-side and parameter flags, as in the oscmix model.
The UFX original retains the 802-style linear mixer encoding.

The original UFX also uses the 802-style channel-strip and FX-unit register map: Low Cut, 3-band
EQ, Dynamics, Auto Level, FX sends/returns, Reverb and Echo. UFX II and III expose input FX Send
and output FX Return: the registers are `channel × 0x30 + 0x01` for inputs and
`(output offset + channel) × 0x30 + 0x03` for outputs (offset 30 on UFX II, 94 on UFX III),
in tenths of a dB with −650 for off, based on the oscmix mappings. Reverb (`0x3000`–`0x300d`)
and Echo (`0x3014`–`0x301a`) use the same global register layout as UCX II. Each global effect
and each input send/output return is left untouched until set in the app; enabling a global
effect writes its displayed parameters before enabling it. FX presets include both effects and
supported sends and returns, and warn when recalled values were unknown. Playback FX Send and
channel EQ/Dynamics are not exposed on UFX II/III. Only input sends set in the app follow mute
and solo. Editing a linked pair sets both channels' levels. These controls still need hardware
verification.

Confirm the control port, channel counts, settings, routing, meters and reconnect/resend behavior
with monitoring levels reduced on actual UFX and UFX II hardware before relying on this support.

## Fireface UFX III over USB

The UFX III is driven through its fourth ALSA MIDI port (zero-based port 3) in Class Compliant
mode. The mixer uses the standard RME SysEx register transport on that port. This mapping is
based on the public [oscmix UFX III implementation](https://github.com/huddx01/oscmix), including
its 94-channel mixer layout; it has not yet been verified with Openface Mixer on a physical unit.

At 44.1/48 kHz the device exposes 94 channels each way; at 88.2/96 kHz it exposes 54, and at
176.4/192 kHz it exposes 34. The order is analog 1–12, AES L/R, ADAT 1–16 and MADI 1–64. The
outputs begin with analog 1–8 and phones 9–12, followed by AES, ADAT and MADI.

Input/output channel setting registers use a 0x30-byte stride: input `channel × 0x30 + setting`,
output `(94 + channel) × 0x30 + setting`. The engine maps input phase, gain, reference level,
48V, Hi-Z, Autoset and output phase/reference level. Output faders are `0x11a0 + 0x30 × output`,
in tenths of a decibel. Clock source/rate are `0x3064`/`0x3065`, and `0x3e04 = 0x67cd` requests a
register dump.

The mixer uses 0x40-byte source rows. Input sends start at `0x4000`; playback sends at `0x5780`;
the output pair is selected by `output / 2`, with the output side and parameter in bits 15 and 14.
The low 14 bits encode signed gain in tenths of a decibel. These register addresses and value
format follow oscmix's `DEVICE_MIXER_V2` mapping and remain subject to hardware verification.

Test initial operation with monitoring levels reduced: input/output channel counts, routing,
stereo-side selection, master faders, meters and reconnect/resend behavior all need confirmation
on a real UFX III.

## Fireface UFX+ over USB

The UFX+ requires USB Class Compliant mode. Thunderbolt is not supported. The engine selects
the last active ALSA sequencer port of the UFX+ client, provided at least three ports exist and
the last port supports bidirectional subscriptions. Its mapping follows
[oscmix UFX+](https://github.com/charlysound/oscmix-ufxplus-linux), not the UFX III's
channel-setting offsets.

The hardware mixer has 94 inputs and outputs at single speed: 12 analog, AES L/R, two ADAT
banks and 64 MADI channels. At double and quad speed each ADAT bank and MADI have fewer
channels. The [RME manual](https://rme-audio.de/downloads/fface_ufxplus_e.pdf) describes
12- and 24-channel USB audio alternate settings. Selected virtual playback channels link to
the corresponding USB audio ports when available.

Channel blocks have stride `0x30`, with output blocks starting at 94. Input phase/gain/reference
are offsets `0x07`/`0x08`/`0x09`; output phase/reference are `0x07`/`0x08`. Output faders start
at `0x11a0`. Mixer inputs start at `0x4000`, playback at `0x5780`, with source stride `0x40`
and output pair as the register offset. Values use signed tenths of a dB, bit 15 for output
side, bit 14 clear for volume, and -3000 for a muted crosspoint. Global Reverb/Delay and
input/output FX levels are left untouched until changed. Playback FX sends, channel EQ and
Dynamics, Room EQ and unverified hardware options are not exposed.

Class Compliant refresh does not return the full routing matrix. The engine writes the saved
or default mix and channel settings at startup and reconnect, not the hardware's existing
routes. Openface Mixer has not yet been validated on a physical UFX+: test with monitoring
levels reduced.

## TotalMix FX effects

The Fireface 802, original UFX and UCX II have the same TotalMix FX effects, with the parameters
in the same order; the UFX follows the 802 command map. `openface_mixer/fx.py` holds their shared
models. The settings live in `st["hw"]["fx"]` in display units. Each effect's parameters are sent
before its switch, whether the effect is on or off, so an effect never runs with settings another
controller left in the unit. Every value is a signed 16-bit integer.

The effects follow the mix. A muted input or playback channel, and one left out because another
channel is soloed, has its FX send off until the mute or solo ends; the stored send level is
kept. A stereo-linked input pair gets the left channel's Low Cut, EQ, Dynamics, Auto Level and
FX send on both channels; the right channel's own settings stay stored and return when the pair
is unlinked.

| Effect | 802/UFX command (channel 0–29 in, 30–59 out) | UCX II register `(channel << 6) \|` | Parameters, in order |
| --- | --- | --- | --- |
| Low Cut | `0x20`–`0x22` | `0x0c`–`0x0e` | on, frequency 20–500 Hz, slope 0–3 (6/12/18/24 dB/oct) |
| EQ | `0x40`–`0x4b` | `0x0f`–`0x1a` | on, band 1 type, gain (0.1 dB, ±20 dB), frequency (Hz), Q (×10); band 2 gain, frequency, Q; band 3 type, gain, frequency, Q |
| Dynamics | `0x60`–`0x67` | `0x1b`–`0x22` | on, gain (0.1 dB, ±30), attack 0–200 ms, release 100–999 ms, compressor threshold (0.1 dB, −60–0) and ratio (×10, 1–10), expander threshold (0.1 dB, −99.9–−20) and ratio |
| Auto Level | `0x80`–`0x83` | `0x23`–`0x26` | on, max gain (0.1 dB, 0–18), headroom (0.1 dB, 3–12), rise time (0.1 s, 0.1–9.9) |
| FX send (inputs) | `0x01` | `0x01` | 0.1 dB, −650 = off |
| FX return (outputs) | `0x03` | `0x03` | 0.1 dB, −650 = off |
| Reverb | FX channel `0x3c`, `0x00`–`0x0d` | `0x3000`–`0x300d` | on, type, pre-delay (ms), low cut (Hz), room scale (×100), attack, hold, release (ms), high cut (Hz), time (0.1 s), high damp (Hz), smooth (%), volume (0.1 dB), width (×100) |
| Echo | FX channel `0x3c`, `0x20`–`0x26` | `0x3014`–`0x301a` | on, type, delay (802/UFX: 0.01 s, UCX II: ms; 0–2 s), feedback (%), high cut (0 off, 16/12/8/4/2 kHz), volume (0.1 dB), width (×100) |

EQ types: band 1 Peak, Low Shelf, High Pass (UCX II also Low Pass); band 3 Peak, High Shelf, Low
Pass (UCX II also High Pass). Q runs 0.7–5.0 on the 802 and UFX, and 0.4–9.9 on the UCX II.
Reverb types: Small Room, Medium Room, Large Room, Walls, Shorty, Attack, Swagger, Old School,
Echoistic, 8plus9, Grand Wide, Thicker (room scale applies to these), Envelope (attack, hold,
release), Gated (hold, release), Space (time, high damp).

Playback channels reach the FX unit through mixers 30 (left) and 31 (right) of the DSP matrix on
all three devices: register `0x4000 + 0x40 × mixer + 0x20 + playback` (the UCX II's `0x47a0` /
`0x47e0` in oscmix's notes), in the mixer's gain encoding. A stereo-linked playback pair sends its
left channel to the left FX input and its right channel to the right one, both at the left
channel's send level; a mono channel feeds both.

UCX II only: Room EQ per output at `0x3400 + 0x20 × output`: delay (0.1 ms, 0–42.5 ms), on, then
the 9 bands (gain, frequency, Q; bands 1, 8 and 9 first have a type, as the EQ's bands 1 and 3),
and volume calibration in the output's register `0x0b` (0.01 dB, −24–+3 dB). The device reports
Room EQ at `0x35d0 + 0x20 × output`, which is read-only: earlier versions of Openface Mixer wrote
the switch there.

These effect mappings still need thorough hardware verification. Check that the 802/UFX reverb
types are the 15 listed (oscmix's 802 page lists seven older ones: Room 1–4, Envelope, Gated,
Classic), the 802/UFX echo delay unit (0.01 s per oscmix; snd-firewire-ctl-services gives 0–100),
the Room EQ delay unit, playback FX-send gain encoding over FireWire, and whether USB needs an
equivalent of the `0x40` configuration bit to enable effects on inputs.

# RME Fireface 800

The Fireface 800 is FireWire only (FireWire 800 and 400). The kernel's `snd-fireface` driver
(unit version `0x000001`) streams 28 in / 28 out at 32–48 kHz, 20 at 64–96 kHz and 12 at
128–192 kHz, and leaves the mixer to userspace. It belongs to RME's older "former" protocol
family (with the Fireface 400), which is nothing like the 802's DSP commands: the mixer, the
output volumes and the configuration are memory blocks written with block write transactions.
The layout comes from snd-firewire-ctl-services (`protocols/fireface/src/former.rs`,
`former/ff800.rs`) and the kernel's `ff-protocol-former.c`. The engine finds the node the same
way as the 802's (`specifier_id 0x000a35`, `version 0x000001`), with the same udev rule.

## Registers

All values are little-endian quadlets, written as blocks.

| Address | Access | Use |
| --- | --- | --- |
| `0x0000'8008'0000` | write block | mixer: 28 blocks of 64 quadlets, one per output; quadlets 0–27 are the hardware inputs, 32–59 playback |
| `0x0000'8008'1f80` | write block | output volumes, 28 quadlets |
| `0x0000'fc88'f014` | write block | configuration, 3 quadlets (write only, below) |
| `0x0000'801c'0000` | read block | status, 2 quadlets (below) |
| `0x0000'8010'0000` | read block | meters, 1008 bytes: 84 64-bit values, then 84 quadlets (inputs, playback, outputs), full scale `0x7fffff00` |

Gains and volumes are linear × `0x8000`: 0 = off, `0x8000` = unity, `0x10000` = +6 dB. The output
volume reaches silence, so a muted output is simply volume 0.

Channels: inputs 0–9 `AN 1`–`AN 10`, 10/11 `SPDIF L/R`, 12–19 `A1 1`–`A1 8`, 20–27
`A2 1`–`A2 8`; outputs the same with 8/9 the phones (`PH 9/10`). AN 1 is the front instrument
jack or rear line 1, AN 7/8 front mic or rear line, AN 9/10 the rear mic inputs.

## Configuration

| Quadlet | Bits |
| --- | --- |
| 0 | line in level `0x08` Lo Gain, `0x10` +4 dBu, `0x20` −10 dBV; line out level `0x400` Hi Gain, `0x800` +4 dBu, `0x1000` −10 dBV; 48V `0x01` AN 7, `0x80` AN 8, `0x02` AN 9, `0x100` AN 10; AN 1 instrument `0x200` drive, `0x04` speaker emulation |
| 1 | line in level `0x0` Lo Gain, `0x2` +4 dBu, `0x3` −10 dBV; line out level `0x10` Hi Gain, `0x18` +4 dBu, `0x08` −10 dBV; jacks (rear, front) AN 1 (`0x4`, `0x800`), AN 7 (`0x40`, `0x20`), AN 8 (`0x100`, `0x80`), both set = front + rear; `0x200` drive again |
| 2 | clock `0x1` internal, `0x0` ADAT 1, `0x400` ADAT 2, `0xc00` S/PDIF, `0x1400` word clock, `0x1c00` TCO; `0x1e` allow 44.1/48 kHz at all speeds; `0x200` S/PDIF in optical; `0x100` S/PDIF on optical out; `0x20` S/PDIF out professional, `0x40` emphasis, `0x80` non-audio; `0x2000` word clock out single speed; `0x10000` AN 1 limiter; `0x80000000` continue at errors |

## Status

Quadlet 0: lock/sync per input (ADAT 1 `0x1000`/`0x400`, ADAT 2 `0x2000`/`0x800`, S/PDIF
`0x40000`/`0x100000`, word clock `0x20000000`/`0x40000000`), active clock source in bits 22–24,
external rate in bits 25–28, S/PDIF rate in bits 14–17. Quadlet 1 reflects the configuration:
clock source and rate (bits 1–4, which the kernel driver uses as the sample rate), S/PDIF in
optical `0x200`, optical out S/PDIF `0x100`, S/PDIF out emphasis `0x40` and professional
`0x20`, word clock single speed `0x2000`. The clock source there is `0x1` internal (whatever
the other bits say), else bits 10–12: `0x0` ADAT 1, `0x400` ADAT 2, `0xc00` S/PDIF, `0x1000`
word clock, `0x1800` TCO. Word clock and TCO have other codes here than in the configuration.

The configuration is write only and is one block, so writing any of it writes the clock
source and the levels, jacks and phantom power too, which can't be read back. Openface Mixer
therefore shows the clock and the options from quadlet 1 and writes nothing until a setting is
changed in Openface Mixer; that first change sends the whole configuration, with the clock the
unit reported and what the panel shows for the rest. A source code that is not in the list is
never written: the clock box stays empty, and the configuration unsent, until the unit reports
one that is or one is chosen.

## Fireface 800 not verified on hardware yet

Nobody has run Openface Mixer on an 800 yet. Worth checking first: that mixing and output
volumes work at all, the meter layout (snd-firewire-ctl-services uses the last 84 quadlets),
the lock/sync bits (the kernel's `/proc` dump reads some of them the other way round from
snd-firewire-ctl-services, which Openface Mixer follows), and the mixer and playback slots at
2x/4x speed.

# RME Fireface 400

The 400 is the 800's FireWire-400 sibling in the same "former" family (unit version
`0x000002`, `former/ff400.rs` in snd-firewire-ctl-services). The engine runs it with the 800's
backend and a model table: 18 channels, mixer at `0x0000'8008'0000` as 18 blocks of 36
quadlets (inputs 0–17, playback from 18), output volumes at `0x0000'8008'0f80`, configuration at
`0x0000'8010'0514`, status and meters at the 800's addresses (meters 648 bytes: 54 64-bit
values, then 54 quadlets). The kernel streams 18 / 14 / 10 channels (ADAT 8, 4, 0).

Unlike the 800 it has an amplifier register at `0x0000'801c'0180`, written with
`(channel << 16) | level`: channels 0/1 the AN 1/2 mic gain (0–65 dB), 2/3 the AN 3/4 line gain
(0–36 half dB steps), 4–21 the output amplifiers, which the engine sets with each output volume
as `0x3f × (0x10000 − volume) / 0x10000` (`0x3f` = silent). The GUI puts the four input gain
commands in `dev_cmd[3..6]` with bit 31 set.

Configuration differences from the 800: quadlet 0 holds phones level (`0x60000`: `0x40000` Hi
Gain, `0x20000` −10 dBV, 0 +4 dBu), 48V on AN 1/2 (`0x01`, `0x80`), instrument and pad on AN 3
(`0x200`, `0x100`) and AN 4 (`0x04`, `0x02`). The line out levels use the 800's bits. The line
in levels do too, except that two are swapped in quadlet 0: Lo Gain is `0x10` and +4 dBu `0x08`
(`fireface400.IN_LEVELS`; this is how snd-firewire-ctl-services has them, not a typo);
quadlet 2 needs `0x04000000` (MIDI to the low address the kernel driver registered) and has no
ADAT 2 or TCO clock (`0x1000` is word clock, `0x1400` LTC). Status quadlet 0 has one ADAT
lock/sync pair (`0x1000`/`0x400`). In status quadlet 1 the clock source reads `0x1000` word
clock and `0x1400` LTC in snd-firewire-ctl-services; the kernel driver reads LTC as `0x1800`,
and Openface Mixer takes either as LTC. Not checked on a unit yet.

# RME HDSPe RayDAT

The RayDAT is a PCIe card with four ADAT ports, AES and S/PDIF. Two drivers run it: the kernel's
`snd-hdspm` and the out-of-tree [snd-hdspe](https://github.com/Schroedingers-Cat/snd-hdspe)
(`develop` branch), a rewrite that keeps snd-hdspm's mixer control and ioctls for hdspmixer and
adds a fuller settings interface. The kernel's `snd-hdspm` driver
(firmware revision 211) streams 36 in / 36 out at 32–48 kHz, 20 at 64–96 kHz and 12 at
128–192 kHz, and, unlike the USB and FireWire drivers, already exposes the card's hardware
mixer to userspace. That is what alsa-tools' `hdspmixer` uses, and what Openface Mixer's engine
uses too (`engine/hdspe.c`). No low-level protocol and no udev rule are needed: the engine
opens the card's `/dev/snd/controlC<n>` and `/dev/snd/hwC<n>D0`, found by driver name `HDSPM`
or `HDSPe` and short name `RME RayDAT_<serial>`.

With two cards of one model in the computer the first is used, until another is picked in the
settings panel (the choice only shows when there are several). The choice is the card's full
short name, serial included: it is saved with the mix and handed to the engine as a string in
the command slots (`dev_cmd`). Selected Desktop Audio ports link to the card's playback nodes.
Each model still has one mix and one engine: the second card is mixed instead of the first, not
beside it. Two cards whose names carry no serial can't be told apart.

## Which driver

Cards made from 2022 on need snd-hdspe; snd-hdspm still binds to them (its PCI table lists
device `3fc6` under both Xilinx's vendor ID `10ee` and RME's `1d18`) but doesn't run them
properly. Openface Mixer tells them apart by PCI vendor (`/sys/class/sound/card<n>/device/vendor`):
a card with RME's `1d18` under snd-hdspm is left alone at first, and the engine reports
`wrong-driver` instead of writing its mixer. That the vendor ID is what marks the newer cards is
a guess from the drivers' ID tables and user reports, not from RME documentation (snd-hdspe
itself tells the generations apart by firmware build). So it is a warning, not a block: **Use
anyway** in the settings panel stores the choice with the mix (`dev_config` = 1 in shared memory
and `matrix.bin`), and from then on the engine and the settings controls treat the card as any
other.

When no ALSA card is found, the settings panel looks for the PCI device itself
(`/sys/bus/pci/devices`: vendor `10ee` or `1d18`, device `3fc6`, revision 211 for the RayDAT,
212 for the AIO and AIO Pro, 230–234 or 240 for the AES) and says that no driver is running it.

## Mixer

The ALSA control `Mixer` (iface HWDEP) takes three integers: source, destination, gain.

| Value | Meaning |
| --- | --- |
| source | 0–63 hardware input, 64–127 playback 0–63 |
| destination | hardware output 0–63 |
| gain | 0–65535, linear, 32768 = unity (so at most +6 dB) |

The hardware matrix is write only; the driver keeps a copy, which reads of the control return.
Both drivers zero the whole mixer when they load (snd-hdspm in `snd_hdspm_set_defaults`,
snd-hdspe in `hdspe_init_mixer`), so the card is silent until a mixer program sets it up. Both
answer writes with `EBUSY` while playback and capture are open in two different
processes. There are no output faders: like TotalMix and hdspmixer, Openface Mixer multiplies
each send by its output's master level. The product stops at the mixer's +6 dB, so with an
output above 0 dB its loudest sends are held there; the GUI marks those faders' level readouts
(`hdspe.limited()`) and leaves the saved levels alone. The engine writes only changed crosspoints, reads one
output's sends back from the driver every 500 ms, and sends everything again if they differ (the
driver was reloaded, or another program changed the mixer). snd-hdspe also mutes the mixer
channels that don't exist when the speed mode changes; the same read-back catches that and
restores the mix.

## AIO, AIO Pro and AES

The same engine backend (`engine/hdspe.c`) and settings code (`openface_mixer/hdspe.py`) run the
other HDSPe cards with the same `Mixer` control and ioctls; they differ in the card name
(`RME AIO`, `RME AIO Pro`, `RME AES32`, each followed by `_<serial>` when the driver knows it;
`RME AIO` must not match `RME AIO Pro`), the channel count and the controls' names:

- **AIO, AIO Pro:** hardware channels 0/1 analog, 2–5 the optional AI4S/AO4S boards (not in the
  mix yet), 6/7 phones (outputs only), 8/9 AES, 10/11 S/PDIF, ADAT from 12 (8, 4 or 2 channels,
  as in snd-hdspe's channel maps). snd-hdspm names the clock controls `System Clock Mode` and
  `Preferred Sync Reference`, its status `ADAT SyncCheck` and so on, and adds `S/PDIF Input`,
  `Input Level`, `Output Level`, `Phones Level`, `XLR Breakout Cable` and `ADAT internal
  (AEB/TEB)`. snd-hdspe has the RayDAT's controls plus the levels, `XLR Breakout Cable`, `ADAT
  Internal` and `AI4S Present`/`AO4S Present`.
- **AES:** 16 channels at every speed, AES 1–16. snd-hdspm's status controls are `WC Sync Check`,
  `AES1 Sync Check` … `AES8 Sync Check` with `… Frequency`; options `Professional`, `Emphasis`,
  `Non Audio`, `Clear Track Marker`, `Double/Quad Speed Wire Mode`. snd-hdspe: `Double Speed
  Mode`, `Quad Speed Mode`, `Professional`, `Emphasis`, `Non Audio`, `Single Speed WordClk Out`,
  `Clear TMS`. (`Line Out` isn't offered.)

snd-hdspm has no name of its own for the AIO Pro: it calls every revision-212 card `RME AIO`.
So with the kernel driver an AIO Pro is found as **RME HDSPe AIO**, not as AIO Pro (the settings
panel says so when AIO Pro is chosen and an `RME AIO` card is there).

**Open question, AIO at 88.2 kHz and above.** The two drivers disagree on where the ADAT
channels are. snd-hdspm's channel maps put them on hardware channels 12, 14, 16, 18 at double
speed and 12, 16 at quad speed (`channel_map_aio_in_ds`/`_qs` in `sound/pci/rme9652/hdspm.c`);
snd-hdspe's put them on 12–15 and 12–13 (`hdspe_raio.c`). Openface Mixer follows snd-hdspe at
every speed. If snd-hdspm is right for its own streams, then under the kernel driver at double
speed an application's ADAT channel 2 arrives on the strip labelled `A 3`, and ADAT channels 3
and 4 have no strip. Which channels the hardware mixer really uses there can only be settled on
a card: play to each ADAT channel at 96 kHz under snd-hdspm and see which playback meter moves.

The MADI cards (HDSPe MADI, MADIface, MADI FX) use 64 channels and do not yet have device models
in Openface Mixer. The MADI FX also has no Linux mixer driver. None has been checked with Openface
Mixer.

## Channels

The mixer, the meters and Openface Mixer use the card's own channel numbers: 0/1 AES, 2/3
S/PDIF, then ADAT 1–4 from 4 up (8 channels per port at single speed, 4 at double, 2 at quad,
packed together). ALSA's PCM channels are ordered differently (ADAT first, then AES and
S/PDIF), so its first playback pair maps to ADAT 1 channels 1/2. Historical desktop-port code
used the card name and `RayDAT.pcm_channels` table to match those channels. The AIO's PCM order
is analog, AES, S/PDIF, ADAT, then the phones (playback only, `AIO.pcm_channels`); the AI4S/AO4S
channels come after those in the drivers' maps.

## Meters and status

The hwdep ioctl `SNDRV_HDSPM_IOCTL_GET_PEAK_RMS` returns peak and RMS values for 64 inputs,
playback channels and outputs. Peaks: bits 8–30 are the level, full scale `0x7fffff`; bits 0–3
count full-scale samples in a row (the kernel's "full-scale counters"), which *Clip after*
compares with its setting, as hdspmixer's *FS samples for OVR* does. RMS is a 64-bit value that
the engine scales as hdspmixer's `HDSPMixerMeter.cxx` does, level = sqrt(rms / (1125899638407184
× 8191)). It reads RMS for inputs and playback only: hdspmixer draws the outputs of these cards
as peak only. `SNDRV_HDSPM_IOCTL_GET_CONFIG` gives the sample rate. Under snd-hdspm that is the
rate the driver last set, which is not the card's while it follows an input at another rate
(set to 48 kHz and slaved to 44.1 kHz, it says 48 kHz). So there the engine reads the `System
Sample Rate` control, the card's measured clock (47998), and takes the standard rate within
2 % of it. The clock is measured at single speed: the control reads 48000 at 96 and 192 kHz
too, and the driver's own `hdspm_rate_multiplier()` (as snd-hdspe's `hdspe_dds_sample_rate()`)
multiplies it by the speed that was set, because the card can't tell double and quad speed
from its clock. The engine does the same with the speed of the rate from the ioctl, and the
settings panel with the `Internal Clock` control, which holds that rate. So a card
slaved to a 96 kHz source before any stream has run shows 48 kHz: it is in single-speed mode
until a rate of 64 kHz or more is set, and the strips follow that.

The settings are ordinary ALSA controls, which the GUI reads and writes with amixer, addressed
by `numid` (snd-hdspe puts them on the CARD interface, which `amixer cset name=…` alone doesn't
find). snd-hdspm refuses a change with `EBUSY` while playback and capture are open in two
different processes; the GUI says so, as it does when amixer is missing, does not answer or
lists controls it doesn't know. The Clock mode light is on in Master mode, and in AutoSync while
the card follows an input (snd-hdspe: `Current AutoSync Reference` is not `Intern`; snd-hdspm,
which doesn't name the input in use on these cards: some input has lock). Under snd-hdspm:

| Control | Access | Values |
| --- | --- | --- |
| `Clock Mode` | rw | Master, AutoSync |
| `Pref Sync Ref` | rw | Word Clock, ADAT 1–4, AES, SPDIF, (TCO,) Sync In |
| `Internal Clock` | rw | 32 kHz … 192 kHz (the rate as master) |
| `System Sample Rate` | rw | Hz |
| `S/PDIF Out Professional`, `Single Speed WordClock Out` | rw | on/off |
| `WC`, `AES`, `SPDIF`, `ADAT1`–`ADAT4`, `TCO`, `SYNC IN` `SyncCheck` | r | No Lock, Lock, Sync, N/A |
| the same with `Frequency` | r | No Lock, 32 kHz … 192 kHz |

Under snd-hdspe (`hdspe_control.c`; hdspeconf's RayDAT page shows the same):

| Control | Access | Values |
| --- | --- | --- |
| `Clock Mode` | rw | AutoSync, Master |
| `Preferred AutoSync Reference` | rw | WordClk, AES, S/PDIF, ADAT1–4, (TCO,) SyncIn |
| `Current AutoSync Reference` | r | the same, then Intern |
| `AutoSync Status` | r | one value per preferred-reference item: No Lock, Lock, Sync, N/A |
| `AutoSync Frequency` | r | one value per item: "" (no lock), 32 KHz … 192 KHz |
| `Internal Frequency` | rw | 32 KHz … 192 KHz; hdspeconf only offers it while audio isn't running |
| `Raw Sample Rate` (HWDEP) | r | numerator, denominator (64-bit); the rate is their quotient |
| `Running`, `Firmware Build`, `Serial`, `Buffer Size` | r | |
| `S/PDIF In` | rw | Optical, Coaxial, Internal |
| `S/PDIF Out Optical` (on the ADAT 4 port), `S/PDIF Out Professional` | rw | on/off |
| `ADAT1 Internal`, `ADAT2 Internal` (AEB/TEB boards) | rw | on/off |
| `Single Speed WordClk Out`, `Clear TMS` | rw | on/off |

`DDS` (pitch) and the TCO controls aren't offered.

## RayDAT not verified on hardware yet

Nobody has run Openface Mixer on a RayDAT yet. Worth checking first: that the mixer accepts
writes with PipeWire running (the `EBUSY` rule above compares the processes that opened
playback and capture), the PipeWire card name property the engine matches, the meter scale,
the channel layout at 2x/4x speed (on an AIO see the open question above), the driver check on
a 2022-or-later card, the sample rate shown while slaved under snd-hdspm, and picking the
second of two cards.

# RME ARC USB

The ARC USB (`2a39:0101`, "RME ARC") is a class-compliant USB MIDI device. `snd-usb-audio`
makes it an ALSA card named `ARC` with one rawmidi port, `/dev/snd/midiC<card>D0`, which members
of the `audio` group can open. Openface Mixer reads it directly (`openface_mixer/arc.py`).

RME doesn't publish its MIDI messages. Captured from a unit in its default (note) mode:

| Control | Message |
| --- | --- |
| Keys, row by row then Talkback, Speaker B, Dim | Note On ch 1, notes `0x36`–`0x44`, velocity `0x7F` press / `0x00` release |
| Encoder | CC 16 ch 1, relative signed-bit: `0x01`–`0x3F` up, `0x41`–`0x7F` down |
| Idle | nothing (no active sensing) |

Newer firmware can also switch to a SysEx mode (`F0 00 20 0D …`), which TotalMix FX turns on
itself; Openface Mixer never does, so the ARC stays in note mode. Key LEDs are lit by sending the
same note back with velocity `0x7F` and switched off with `0x00` (tested on the unit). They are
on/off only: lower velocities don't give a dimmer level. While nothing drives them, Talkback and
Speaker B glow faintly as the ARC's power and USB indicators, and Dim glows faintly once
TotalMix has connected.

# Selecting and using supported interfaces

This section covers connection choices and known support limitations. Protocol and register
details for these devices are in the sections above.

## Fireface 802

Connect the 802 over **FireWire** or **USB**. Choose **RME Fireface 802** for FireWire
(`openface-mixer --device ff802`) or **RME Fireface 802 (USB)** for USB
(`openface-mixer --device ff802usb`). The two connections keep separate mixes.

Over USB, the 802 must be in **Class Compliant mode** (switch it on at the 802; see its manual).
The mixer is controlled through the second USB MIDI port, so another program must not hold that
port open exclusively (sharing it through PipeWire's MIDI bridge is fine). Class Compliant mode
streams 22 playback channels; all 30 hardware inputs and outputs are in the mix.

Openface Mixer is the source of truth for the 802's DSP: on connect it sends the whole mix and
all settings, including effects, which are off until enabled. Over FireWire the clock source and
options are the exception: the app shows the clock the 802 runs from and does not touch the
settings until one is changed. Don't run `snd-fireface-ctl-service` alongside it.

## Fireface UCX II

The UCX II works over USB in **Class Compliant mode** (see its manual). Choose **RME Fireface
UCX II** or run `openface-mixer --device ucx2`; its engine is
`openface-mixer-engine@ucx2`. All 20 inputs, playback channels and outputs are in the mix.
Openface Mixer sets the UCX II's *CC Mix* option to TotalMix, and sends effects settings as
configured in the app. The 802 MIDI-port rule applies; do not run oscmix alongside it.

## Fireface UFX family

Choose **RME Fireface UFX**, **UFX II**, **UFX III**, or **UFX+** for USB Class Compliant mode.
The original UFX also supports FireWire as **RME Fireface UFX (FireWire)**
(`openface-mixer --device ufxfw`). The USB engine keys are `ufx`, `ufx2`, `ufx3`, and
`ufxplus`. The UFX+ does not support Thunderbolt.

UFX and UFX II have 30 hardware inputs and outputs at single speed, with 22 USB playback
channels. UFX III has 94 channels in each direction at single speed, 54 at double speed, and
34 at quad speed. UFX+ has 94 hardware inputs and outputs at single speed, including MADI, but
its Desktop Audio is limited to the first 12 USB channels because the selected USB alternate
setting cannot yet be detected. Playback strips 13–24 require the 24-channel setting.

In driver-based USB 2.0/FireWire mode, the original UFX exposes all 30 inputs and 30 outputs (12 Analog + 2 AES + 16 ADAT). In CC mode, RME caps the USB Audio 2.0 stream at 22 inputs and 22 outputs (up to 96 kHz) to ensure stability with iOS and generic class-compliant hosts: This drops ADAT B.  (RME Audio)

The original UFX provides 802-style effects controls. UFX II and III channel EQ and Dynamics
are not exposed. UFX+ provides input FX sends, output FX returns and global Reverb/Delay, but
not channel EQ or Dynamics. For the USB models, the engine restores its saved or default routing
on startup and reconnect; it does not read the full hardware mixer. Don't run another mixer at
the same time.

The UFX+ needs USB Class Compliant mode. With the interface disconnected, select
SETUP/REV → Options → Hardware/Diagnosis → Interface Mode → CC, then connect USB. Playback FX
sends, channel EQ/Dynamics and Room EQ are not exposed for UFX+.

The original UFX and UFX II USB mappings follow the public
[oscmix device implementations](https://github.com/huddx01/oscmix) and the UFX II's published
USB descriptors. They have not yet been verified on physical units. The UFX III mapping is based
on the public oscmix mapping and also needs physical verification. The UFX+ implementation has
not been tested on hardware. Start with monitoring levels low and confirm routing, settings,
meters and reconnect behavior before relying on USB support.

### UFX over FireWire

Select **RME Fireface UFX (FireWire)** or run `openface-mixer --device ufxfw`. The Linux
`snd-fireface` driver streams 30, 22 or 14 channels per direction as the sample rate increases;
the mixer uses the same later-family FireWire protocol as the 802. The settings panel exposes
the clock, AES input, Optical 2 output, AES output status and word-clock rate; Optical 1 output
selection remains USB-only. Initial startup and tests were promising, but thorough testing
remains pending.

## Fireface 800 and 400

Connect the Fireface 800 over **FireWire**, choose **RME Fireface 800** or run
`openface-mixer --device ff800`. Its 28 inputs, playback channels and outputs are in the mix.
The 800's settings can't be read back, except the clock source and S/PDIF and optical options.
Openface Mixer shows those as reported and changes nothing until a setting is changed. That
first change sends all settings; thereafter Openface Mixer sends its own copy on every connect,
as TotalMix does. Don't run `snd-fireface-ctl-service` alongside it.

The **Fireface 400** (`openface-mixer --device ff400`) works like the 800 and needs the same
udev rule. Its 18 inputs, playback channels and outputs are in the mix. Input gains are set from
the ⚙ on AN 1–4 (the front knobs' last settings can't be read back, so they start at 0 dB). The
output faders also drive the 400's analog output amplifiers.

## HDSPe RayDAT, AIO, AIO Pro and AES

Choose the card under **Device**, or run `openface-mixer --device raydat`, `aio`, `aiopro` or
`aes`. The RayDAT has 36 inputs, playback channels and outputs, in card order: AES, S/PDIF, then
ADAT 1–4. AIO and AIO Pro have analog AN 1/2, phones PH L/R (outputs), AES, S/PDIF and ADAT;
the optional AI4S/AO4S extension boards are not included. AES has AES 1–16 at every speed.

Cards from before 2022 use the kernel's `snd-hdspm`. Cards from 2022 on need
[snd-hdspe](https://github.com/Schroedingers-Cat/snd-hdspe) (its `develop` branch); the
kernel's `snd-hdspm` may claim these cards without running them properly. This age check is
based on PCI vendor ID `1d18` and is not confirmed, so it only warns. If a newer card works with
`snd-hdspm`, choose **Use anyway** in Settings. Otherwise install snd-hdspe with DKMS as its
README describes and blacklist the old driver:

```sh
echo "blacklist snd-hdspm" | sudo tee /etc/modprobe.d/hdspe.conf
```

With snd-hdspe, Settings also offers the S/PDIF input, optical S/PDIF out, internal ADAT boards
(AEB/TEB) and track marker options. The card's first two playback channels are ADAT 1 channels
1/2, not AES. It has no output faders of its own, so output masters are folded into every send;
a send and its output level can add up to +6 dB. Don't run `hdspmixer` alongside Openface Mixer.
With two cards of the same model, Settings lets you choose which one to mix.

## Hardware controls and effects

The hardware panel shows clock source, ADAT or S/PDIF per optical port, and input lock/sync/rate
status. On the Fireface 802, UCX II and supported UFX models it also exposes AES/S/PDIF and
optical options. On the Fireface 800 and 400 it exposes line levels and S/PDIF, optical and word
clock options. On HDSPe cards it exposes clock mode, preferred sync reference, internal rate,
levels (AIO) and S/PDIF, AES and word clock options.

The Fireface 802's channel settings include phase invert, input level and gain on AN 1–8,
48V and Inst on AN 9–12, and output level on AN 1–8. The UCX II has phase invert on every
channel, gain on AN 1–8, 48V on AN 1/2, level on AN 3–8, Hi-Z on AN 3/4, and output level on
AN 1–6 and the phones.

On the UFX, UFX II and UFX III, input settings include Stereo and FX Send, with Gain, 48V and
Inst on AN 9–12. UFX II and III also have Gain on AN 1–8; those inputs have reference levels
on the original UFX. Linked inputs have Width: 1 is stereo, 0 sums to mono, and −1 swaps sides.
Width affects mixer routing across submixes, not the hardware FX send. Playback settings include
Stereo and linked-pair Width; the original UFX has playback FX Send there. UFX II and III
playback FX Send is not supported. Output settings include phase, analog reference levels and
FX Return. On UFX II and III, input FX Send and output FX Return values are unknown and left
untouched until set in the app. These FX controls still need hardware verification. Output strips
remain stereo pairs; independent mono outputs and submixes are not supported.

At the bottom of each input and playback strip, the output button shows the destination that
strip's fader and pan control. Open it to select a different output or check its sends on and
off. The selected output name is bold and green when its send is enabled. Enabling a send
restores its last level, or starts at −60 dB if no level is known. The list uses custom output
names and includes hidden outputs; mirrored outputs share their source's sends. Selecting an
output in the global submix selector resets all strips to that output. Solo remains in the
globally selected submix.

In the settings' **Global** section, **Mute** and **Solo** indicate active channel or group mutes
and solos. Switch either off to clear those selections temporarily, then on to restore them.
The remembered selections last for the session until the mix is replaced or another active
selection is cleared; solos are restored only on visible channels. **Reverb** and **Delay**
independently switch and indicate the global effects. **FX controls…** opens separate floating
Reverb and Delay windows; closing one leaves the other open. **FX presets** stores or recalls ten
named presets containing both effects and the supported channel FX sends and returns.

The **FX** controls and sends/returns vary by device. UFX II/III playback FX controls are
disabled because their mapping is not established; unknown FX values are left untouched until
set in the app. UFX+ input FX Send and output FX Return are available, but these controls need
hardware verification. Each compact input, playback and output strip also has an **FX** switch
and short send/return fader. Enabling a level restores its last value or starts at −60 dB. On
UFX II/III, **FX?** and the effect windows identify unknown hardware settings; the app leaves
them untouched until set. Enabling an effect sends its displayed parameters. A preset with
unknown values warns on recall and leaves those hardware values unchanged.

On the Fireface 800, the input settings on AN 1 and AN 7–10 include front or rear jack on AN 1,
7 and 8, 48V on AN 7–10, and Drive, Limiter and Speaker Emulation on the AN 1 instrument input.
The Fireface 400 has 48V and gain on AN 1/2, and instrument, pad and gain on AN 3/4.

### TotalMix FX effects

On the Fireface 802, original UFX and UCX II, **EQ** and **D** buttons on hardware input and
output strips open TotalMix's EQ panel (Low Cut and a 3-band parametric EQ) and Dynamics panel
(compressor, expander and Auto Level). Each opens a floating window; multiple windows can be
open at once. The windows have separate expandable preset lists shared across channels and
supported interface models. Each window's **Presets** menu stores, recalls, replaces or deletes
named presets, including effect on/off switches. If a preset uses settings unavailable on the
target model, the app shows the adjustments and asks before applying them. **Reset** restores
that window's model defaults and switches its effects off.

EQ bands 1, 2 and 3 use red, green and blue controls and matching frequency markers on the
overall response curve. In Dynamics, red controls are for compression and green for expansion.
The transfer curve is red above the compressor threshold, green below the expander threshold and
blue between them. A dot follows the channel peak meter along the curve; it is an estimate, not
a dynamics gain-reduction reading. Output meters may be post-fader. UFX II and III channel EQ
and Dynamics are not available because their hardware mappings are unverified.

**FX** in the top bar (Ctrl+E) opens Reverb and Echo at the end of the outputs row on the 802
and UCX II; on the UFX it opens separate windows. Effects are fed by the **FX Send** in each
input and playback channel's settings and heard through each output's **FX Return**. A muted
channel, or one left out by a solo, sends nothing to the reverb and echo, and a stereo pair uses
its left channel's effects on both sides. On the UCX II the outputs also have **Room EQ** (delay,
volume calibration and 9 bands) and inputs AN 1–4 **Autoset**. Right-click a strip → *Copy
effects* / *Paste effects* to reuse settings.

## Status and limitations

- The Digiface USB has only been tested at 48 kHz (single speed); its 2x/4x channel counts are
  untested. Its hardware mixer allows 2048 active routes.
- Fireface 802 support follows the protocol documented by snd-firewire-ctl-services and has
  not been checked on a unit. The USB protocol documented by oscmix has not been checked with
  Openface Mixer on a unit either. The TotalMix FX effects on the 802, original UFX and UCX II
  follow the same sources and have not been heard on a unit; their dynamics and auto-level
  gain-reduction meters are not shown.
- Fireface 800 support comes from snd-firewire-ctl-services and the kernel driver and has not
  been checked on a unit. See [Fireface 800 not verified on hardware yet](#fireface-800-not-verified-on-hardware-yet).
- Fireface UCX II support follows oscmix's register documentation, and Fireface 400 support
  follows snd-firewire-ctl-services; neither has been checked on a unit yet.
- HDSPe RayDAT, AIO, AIO Pro and AES support is built on `snd-hdspm`, `snd-hdspe`, hdspeconf
  and alsa-tools' hdspmixer; it has not been checked on a card yet. The driver only accepts
  mixer changes while playback and recording are opened by the same program (PipeWire or JACK
  normally do that). TCO and pitch settings are not offered. With the kernel driver an AIO Pro
  shows up as an AIO, and on an AIO at 88.2 kHz and above the ADAT channels may not line up with
  their strips; see [AIO, AIO Pro and AES](#aio-aio-pro-and-aes).
- Meters come from the interface itself: inputs, playback and hardware outputs (post mix).
- Solo has no PFL / live mode or exclusive mode yet. The Digiface has no EQ, dynamics or reverb.
- The network remote is checked against TotalMix FX's published OSC addresses and a Q-SYS plugin,
  not against TotalMix itself; controllers that only speak TotalMix's older bank-based OSC
  (before version 2.1) are not supported.
- The ARC USB footswitch is not supported.

### Interfaces not supported yet

| Interface | Why |
| --- | --- |
| HDSPe MADI, MADI FX, MADIface USB/XT/Pro | Not implemented yet; the MADI FX also has no Linux mixer driver |
| Fireface 802 FS | Its Class Compliant mixer protocol is only partially documented |
| Fireface UCX (original) | Its FireWire mic channel DSP protocol isn't documented for Linux |
| Babyface Pro FS | The kernel exposes its mixer but no meters; a candidate for later |
| Babyface, Babyface Pro, Fireface UC | No Linux access to their mixers |
| HDSP 9632/9652, Multiface, Digiface (PCI), RPM | The older `snd-hdsp` driver: firmware loading and a different mixer; the RPM has no mixer |
| Digiface Dante, AVB and Ravenna interfaces | Network audio with no Linux control path |
