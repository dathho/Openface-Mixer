#!/usr/bin/env python3
"""Exercise Desktop Audio sink/source routing on an isolated PipeWire server."""

import os
from collections import Counter
import json
from pathlib import Path
import select
import shlex
import signal
import struct
import subprocess
import tempfile
import time

from tests.run_routing_prototype_test import graph, stop


ROOT = Path(__file__).resolve().parent.parent


def wait_for(predicate, description, timeout=15):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        result = predicate()
        if result:
            return result
        time.sleep(0.1)
    raise RuntimeError(f"Timed out waiting for {description}")


def main():
    with tempfile.TemporaryDirectory(prefix="ofm-split-test-") as directory:
        runtime = Path(directory)
        env = os.environ.copy()
        env.update(XDG_RUNTIME_DIR=directory, PIPEWIRE_RUNTIME_DIR=directory,
                   PIPEWIRE_REMOTE="pipewire-0", XDG_CONFIG_HOME=directory,
                   XDG_STATE_HOME=directory, XDG_DATA_HOME=directory, HOME=directory,
                   DBUS_SESSION_BUS_ADDRESS=f"unix:path={runtime / 'no-session-bus'}")
        env.pop("PIPEWIRE_PROPS", None)
        config = runtime / "openface-mixer" / "selftest" / "sinks.conf"
        config.parent.mkdir(parents=True)
        definitions = ("sink-device ofm_sink_studio stereo 0 1 4 5 -1 -1 Studio\n"
                       "source-device ofm_sink_studio test_mono 2 -1 6 -1 -1 -1 "
                       "ofm:Test Device Input AN 9\n"
                       "source-device ofm_sink_studio test_input 2 3 6 7 -1 -1 "
                       "ofm:Test Device Input AN 1/2\n"
                       "sink-device ofm_sink_booth stereo 4 5 4 5 -1 -1 Booth\n"
                       "source-device ofm_sink_booth test_input2 6 7 6 7 -1 -1 "
                       "ofm:Test Device Input AN 5/6\n")
        config.write_text(definitions)
        (config.parent / "capture-levels.conf").write_text(
            "test_input 0 0.5\ntest_input2 1 0.25\ntest_mono 2 0.25\n")
        pw_flags = shlex.split(subprocess.check_output(
            ["pkg-config", "--cflags", "--libs", "libpipewire-0.3", "libusb-1.0"], text=True))
        jack_flags = shlex.split(subprocess.check_output(
            ["pkg-config", "--cflags", "--libs", "jack"], text=True))
        compiler = shlex.split(os.environ.get("CC", "cc"))
        engine = runtime / "engine"
        hardware = runtime / "hardware"
        subprocess.run(compiler + ["-std=gnu11", "-Wno-unused-parameter", "-pthread",
                       "-o", str(engine), str(ROOT / "tests/test_routing_engine.c")]
                       + [str(ROOT / "engine" / name) for name in (
                           "backend_digiface.c", "digiface_usb.c", "fireface_fw.c",
                           "fireface_usb.c", "hdspe.c", "matrix_file.c")]
                       + pw_flags + ["-lm"], check=True)
        subprocess.run(compiler + ["-std=gnu11", "-o", str(hardware),
                       str(ROOT / "tests/test_routing_audio.c")] + jack_flags, check=True)
        processes = []
        with (runtime / "services.log").open("w+") as log:
            try:
                server = subprocess.Popen(["pipewire"], env=env, stdout=log, stderr=log)
                processes.append(server)
                wait_for(lambda: (runtime / "pipewire-0").exists(), "PipeWire")
                bus = subprocess.Popen(["dbus-daemon", "--session", "--nofork",
                                        "--print-address=1"], env=env, stdout=subprocess.PIPE,
                                       stderr=log, text=True)
                processes.append(bus)
                if not select.select([bus.stdout], [], [], 10)[0]:
                    raise RuntimeError("Private session bus did not start")
                env["DBUS_SESSION_BUS_ADDRESS"] = bus.stdout.readline().strip()
                processes.append(subprocess.Popen(["wireplumber"], env=env, stdout=log, stderr=log))
                processes.append(subprocess.Popen(["pipewire-pulse"], env=env,
                                                  stdout=log, stderr=log))
                fake = subprocess.Popen([str(hardware), "--hardware-report"], env=env,
                                        stdout=subprocess.PIPE, stderr=log, text=True)
                processes.append(fake)
                if not select.select([fake.stdout], [], [], 10)[0] or \
                        fake.stdout.readline().strip() != "hardware ready":
                    raise RuntimeError("Fake hardware did not start")
                mixer = subprocess.Popen([str(engine)], env=env, stdout=log, stderr=log)
                processes.append(mixer)

                def devices():
                    objects = graph(env)
                    return {(p.get("node.name"), p.get("media.class"))
                            for obj in objects if obj.get("type") == "PipeWire:Interface:Node"
                            for p in [obj.get("info", {}).get("props", {})]}

                expected = {("ofm_sink_studio", "Audio/Sink"),
                            ("ofm_sink_studio.capture", "Audio/Source"),
                            ("ofm_sink_booth", "Audio/Sink"),
                            ("ofm_sink_booth.capture", "Audio/Source")}
                wait_for(lambda: expected <= devices(), "matching sink and source")
                wait_for(lambda: b"ofm_sink_studio.capture" in subprocess.run(
                    ["pactl", "list", "short", "sources"], env=env, capture_output=True).stdout,
                    "PulseAudio source")
                wait_for(lambda: b"ofm_sink_studio" in subprocess.run(
                    ["pactl", "list", "short", "sinks"], env=env, capture_output=True).stdout,
                    "PulseAudio sink")

                def pulse_list(kind):
                    result = subprocess.run(["pactl", "-f", "json", "list", kind],
                                            env=env, capture_output=True, check=True)
                    return {item["name"]: item for item in json.loads(result.stdout)}

                sink_list = wait_for(lambda: (items if
                    {"ofm_sink_studio", "ofm_sink_booth"} <= items.keys() else None)
                    if (items := pulse_list("sinks")) else None, "both PulseAudio sinks")
                source_list = wait_for(lambda: (items if
                    {"ofm_sink_studio.capture", "ofm_sink_booth.capture"} <= items.keys()
                    else None) if (items := pulse_list("sources")) else None,
                    "both PulseAudio sources")
                for name in ("studio", "booth"):
                    sink = sink_list[f"ofm_sink_{name}"]
                    source = source_list[f"ofm_sink_{name}.capture"]
                    if sink["description"] != source["description"]:
                        raise RuntimeError(f"Mismatched {name} sink/source descriptions")
                    if (f"ofm_sink_{name}.routing" in sink_list or
                            f"ofm_sink_{name}.routing" in source_list):
                        raise RuntimeError(f"{name} internal routing appeared as a desktop device")
                playback = runtime / "playback.raw"
                playback.write_bytes(struct.pack("<2f", 0.625, 0.75) * 48000 * 10)
                player = subprocess.Popen(["pw-cat", "--playback", "--target",
                    "ofm_sink_studio", "--channels", "2", "--rate", "48000",
                    "--format", "f32", "--raw", str(playback)], env=env,
                    stdout=log, stderr=log)
                processes.append(player)
                if not select.select([fake.stdout], [], [], 15)[0] or \
                        fake.stdout.readline().strip() != "playback received":
                    raise RuntimeError("Playback samples did not reach fake hardware")
                subprocess.run(["pactl", "set-sink-volume", "ofm_sink_studio", "32768"],
                               env=env, check=True, capture_output=True)
                if not select.select([fake.stdout], [], [], 15)[0] or \
                        fake.stdout.readline().strip() != "reduced playback received":
                    raise RuntimeError("Playback volume did not reach fake hardware")
                subprocess.run(["pactl", "set-sink-mute", "ofm_sink_studio", "1"],
                               env=env, check=True, capture_output=True)
                if not select.select([fake.stdout], [], [], 15)[0] or \
                        fake.stdout.readline().strip() != "muted playback received":
                    raise RuntimeError("Playback mute did not reach fake hardware")
                if pulse_list("sinks")["ofm_sink_booth"]["mute"]:
                    raise RuntimeError("Muting one device also muted the other")
                for name, expected_samples, channel_map in (
                        ("studio", (0.03125, 0.0625, 0.125), "FL,FR,FC"),
                        ("booth", (0.09375, 0.125), "FL,FR")):
                    output = runtime / f"capture-{name}.raw"
                    recorder = subprocess.Popen(["pw-cat", "--record", "--target",
                        f"ofm_sink_{name}.capture", "--channels", str(len(expected_samples)),
                        "--channel-map", channel_map, "--rate", "48000",
                        "--format", "f32", "--raw", str(output)], env=env,
                        stdout=log, stderr=log)
                    processes.append(recorder)
                    wait_for(lambda: output.exists() and output.stat().st_size >= 65536,
                             f"{name} capture samples")
                    stop(recorder)
                    samples = struct.unpack(f"<{output.stat().st_size // 4}f", output.read_bytes())
                    channels = len(expected_samples)
                    matches = sum(all(abs(samples[i + ch] - value) < 0.0001
                                      for ch, value in enumerate(expected_samples))
                                  for i in range(0, len(samples) - channels + 1, channels))
                    if matches < 1024:
                        subprocess.run(["pw-link", "-l"], env=env, check=False)
                        observed = Counter(tuple(round(value, 4)
                                                 for value in samples[i:i + channels])
                                           for i in range(0, len(samples) - channels + 1,
                                                          channels))
                        raise RuntimeError(
                            f"Only {matches} frames contained expected {name} capture audio; "
                            f"common frames: {observed.most_common(5)}")
                def studio_source_serial():
                    return next(obj["info"]["props"]["object.serial"] for obj in graph(env)
                                if obj.get("type") == "PipeWire:Interface:Node" and
                                obj.get("info", {}).get("props", {}).get("node.name") ==
                                "ofm_sink_studio.capture")

                serial = studio_source_serial()
                output = runtime / "remapped.raw"
                recorder = subprocess.Popen(["pw-cat", "--record", "--target",
                    "ofm_sink_studio.capture", "--channels", "3", "--channel-map", "FL,FR,FC",
                    "--rate", "48000", "--format", "f32", "--raw", str(output)],
                    env=env, stdout=log, stderr=log)
                processes.append(recorder)
                wait_for(lambda: output.exists() and output.stat().st_size >= 65536,
                         "recording before input remap")
                size = output.stat().st_size
                config.write_text(definitions.replace("test_input 2 3 6 7",
                                                       "test_input 6 7 6 7"))
                mixer.send_signal(signal.SIGUSR2)
                wait_for(lambda: output.stat().st_size >= size + 48000 * 3 * 4 * 2,
                         "recording after input remap")
                if recorder.poll() is not None or studio_source_serial() != serial:
                    raise RuntimeError("Input remap disconnected or replaced the desktop source")
                stop(recorder)
                data = output.read_bytes()
                samples = struct.unpack(f"<{len(data) // 4}f", data)
                remapped = sum(abs(samples[i] - 0.03125) < 0.0001 and
                               abs(samples[i + 1] - 0.1875) < 0.0001 and
                               abs(samples[i + 2] - 0.25) < 0.0001
                               for i in range(0, len(samples) - 2, 3))
                if remapped < 1024:
                    raise RuntimeError("Remapped input did not reach the existing recording")
                config.write_text("# disabled\n")
                mixer.send_signal(signal.SIGUSR2)
                wait_for(lambda: not (expected & devices()), "sink and source removal")
                config.write_text(definitions)
                mixer.send_signal(signal.SIGUSR2)
                wait_for(lambda: expected <= devices(), "sink and source restoration")
                config.write_text("# disabled\n")
                mixer.send_signal(signal.SIGUSR2)
                wait_for(lambda: not (expected & devices()), "device removal before limit test")
                config.write_text(
                    "sink-device ofm_sink_studio stereo 0 1 4 5 -1 -1 Studio\n" +
                    "".join(f"source-device ofm_sink_studio in{i} 2 -1 6 -1 -1 -1 "
                            f"Input {i}\n" for i in range(32)))
                mixer.send_signal(signal.SIGUSR2)
                wait_for(lambda: ("ofm_sink_studio.capture", "Audio/Source") in devices(),
                         "32-channel source")
                positions = ("FL,FR,FC,LFE,RL,RR,SL,SR,FLC,FRC,RC,TC,TFL,TFC,TFR,"
                             "TRL,TRC,TRR,RLC,RRC,FLW,FRW,LFE2,FLH,FCH,FRH,TFLC,"
                             "TFRC,TSL,TSR,LLFE,RLFE")
                output = runtime / "capture-32.raw"
                recorder = subprocess.Popen(["pw-cat", "--record", "--target",
                    "ofm_sink_studio.capture", "--channels", "32", "--channel-map", positions,
                    "--rate", "48000", "--format", "f32", "--raw", str(output)],
                    env=env, stdout=log, stderr=log)
                processes.append(recorder)
                wait_for(lambda: output.exists() and output.stat().st_size >= 32 * 4 * 12000,
                         "32-channel capture samples")
                stop(recorder)
                samples = struct.unpack(f"<{output.stat().st_size // 4}f", output.read_bytes())
                matches = sum(all(abs(samples[i + ch] - 0.125) < 0.0001 for ch in range(32))
                              for i in range(0, len(samples) - 31, 32))
                if matches < 1024:
                    raise RuntimeError(f"Only {matches} frames had all 32 input channels")
                stop(server)
                wait_for(lambda: not (runtime / "pipewire-0").exists(), "PipeWire shutdown")
                server = subprocess.Popen(["pipewire"], env=env, stdout=log, stderr=log)
                processes.append(server)
                wait_for(lambda: (runtime / "pipewire-0").exists(), "PipeWire restart")
                wait_for(lambda: ("ofm_sink_studio.capture", "Audio/Source") in devices() and
                         ("ofm_sink_studio", "Audio/Sink") in devices(),
                         "devices after PipeWire restart")
                if mixer.poll() is not None:
                    raise RuntimeError("Engine exited during PipeWire restart")
                print("Verified sink/source, playback volume and mute, capture audio, "
                      "input remapping, disable/re-enable, 32 capture channels, "
                      "and PipeWire restart")
            except Exception:
                log.flush()
                log.seek(0)
                print(log.read())
                raise
            finally:
                for process in reversed(processes):
                    stop(process)


if __name__ == "__main__":
    main()
