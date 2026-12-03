#!/usr/bin/env python3
"""Exercise the prototype on a private PipeWire server, without hardware."""

import json
import os
from pathlib import Path
import select
import shlex
import signal
import struct
import subprocess
import tempfile
import time


ROOT = Path(__file__).resolve().parent.parent
PROTOTYPE = ROOT / "engine" / "openface-routing-prototype"


def stop(process):
    if process.poll() is None:
        process.terminate()
        try:
            process.wait(timeout=5)
        except subprocess.TimeoutExpired:
            process.kill()
            process.wait(timeout=5)


def graph(env):
    return json.loads(subprocess.check_output(["pw-dump"], env=env))


def prototype_nodes(objects):
    return [
        obj for obj in objects
        if obj.get("type") == "PipeWire:Interface:Node"
        and obj.get("info", {}).get("props", {}).get("node.name")
        == "ofm-routing-prototype"
    ]


def wait_for_ports(process, env, channels):
    deadline = time.monotonic() + 10
    while time.monotonic() < deadline:
        if process.poll() is not None:
            raise RuntimeError("Prototype exited before exposing its ports")
        objects = graph(env)
        nodes = prototype_nodes(objects)
        if len(nodes) == 1:
            ports = [
                obj["info"]["props"] for obj in objects
                if obj.get("type") == "PipeWire:Interface:Port"
                and obj.get("info", {}).get("props", {}).get("node.id") == nodes[0]["id"]
            ]
            expected = {
                (f"{name}_{channel}", direction)
                for channel in range(1, channels + 1)
                for name, direction in (
                    ("hardware_capture_in", "in"), ("capture_out", "out"),
                    ("playback_in", "in"), ("hardware_playback_out", "out"),
                )
            }
            actual = {(port["port.name"], port["port.direction"]) for port in ports}
            if len(ports) == len(expected) and actual == expected:
                return objects
        time.sleep(0.05)
    raise RuntimeError(f"Expected one prototype node with {channels * 4} named ports")


def wait_for_engine_node(process, env, port_count):
    deadline = time.monotonic() + 10
    while time.monotonic() < deadline:
        if process.poll() is not None:
            raise RuntimeError("Test engine exited unexpectedly")
        objects = graph(env)
        nodes = [
            obj for obj in objects
            if obj.get("type") == "PipeWire:Interface:Node"
            and obj.get("info", {}).get("props", {}).get("node.name") == "ofm-mixer-selftest"
        ]
        if port_count == 0 and not nodes:
            return None
        if len(nodes) == 1:
            ports = [
                obj for obj in objects
                if obj.get("type") == "PipeWire:Interface:Port"
                and obj.get("info", {}).get("props", {}).get("node.id") == nodes[0]["id"]
            ]
            if len(ports) == port_count:
                return nodes[0]["info"]["props"]["object.serial"]
        time.sleep(0.05)
    raise RuntimeError(f"Expected integrated routing node with {port_count} ports")


def wait_for_desktop_devices(process, env, expected):
    deadline = time.monotonic() + 10
    while time.monotonic() < deadline:
        if process.poll() is not None:
            raise RuntimeError("Test engine exited unexpectedly")
        objects = graph(env)
        devices = {
            (props.get("node.name"), props.get("media.class"))
            for obj in objects if obj.get("type") == "PipeWire:Interface:Node"
            for props in [obj.get("info", {}).get("props", {})]
            if props.get("node.name") in {"ofm", "test_input"}
        }
        if devices == expected:
            return
        time.sleep(0.05)
    raise RuntimeError(f"Desktop devices {devices!r}, expected {expected!r}")


def hardware_link_serials(env):
    objects = graph(env)
    names = {
        obj["id"]: obj.get("info", {}).get("props", {}).get("node.name", "")
        for obj in objects if obj.get("type") == "PipeWire:Interface:Node"
    }
    return {
        obj["info"]["props"]["object.serial"]
        for obj in objects if obj.get("type") == "PipeWire:Interface:Link"
        for props in [obj.get("info", {}).get("props", {})]
        if (names.get(props.get("link.output.node"), "").startswith("alsa_input.ofmtest")
            and names.get(props.get("link.input.node")) == "ofm-mixer-selftest")
        or (names.get(props.get("link.input.node"), "").startswith("alsa_output.ofmtest")
            and names.get(props.get("link.output.node")) in ("ofm-mixer-selftest", "ofm"))
    }


def source_application_graph(env, name):
    objects = graph(env)
    node = next(obj for obj in objects if obj.get("type") == "PipeWire:Interface:Node"
                and obj.get("info", {}).get("props", {}).get("node.name") == name)
    node_id = node["id"]
    ports = {obj["info"]["props"]["object.serial"] for obj in objects
             if obj.get("type") == "PipeWire:Interface:Port"
             and obj.get("info", {}).get("props", {}).get("node.id") == node_id}
    links = {obj["info"]["props"]["object.serial"] for obj in objects
             if obj.get("type") == "PipeWire:Interface:Link"
             and obj.get("info", {}).get("props", {}).get("link.output.node") == node_id}
    return node["info"]["props"]["object.serial"], ports, links


def check_unchanged_hardware_links(env, audio_tester, engine):
    hardware = subprocess.Popen([str(audio_tester), "--hardware"], env=env,
                                stdout=subprocess.PIPE, text=True)
    try:
        if not select.select([hardware.stdout], [], [], 10)[0]:
            raise RuntimeError("Fake hardware timed out")
        if hardware.stdout.readline().strip() != "hardware ready":
            raise RuntimeError("Fake hardware did not start")
        deadline = time.monotonic() + 10
        while time.monotonic() < deadline:
            before = hardware_link_serials(env)
            if len(before) >= 5:
                break
            time.sleep(0.05)
        else:
            raise RuntimeError(f"Expected at least five hardware links, got {len(before)}")
        engine.send_signal(signal.SIGUSR2)
        time.sleep(0.5)
        after = hardware_link_serials(env)
        if before != after:
            raise RuntimeError(f"Unchanged selection replaced hardware links: {before} -> {after}")
    finally:
        stop(hardware)


def check_desktop_capture(runtime, env, audio_tester, engine, stereo_gain, config, change=False):
    bus = subprocess.Popen(
        ["dbus-daemon", "--session", "--nofork", "--print-address=1"],
        env=env, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True,
    )
    manager = hardware = None
    try:
        if not select.select([bus.stdout], [], [], 10)[0]:
            raise RuntimeError("Private session bus timed out")
        address = bus.stdout.readline().strip()
        if not address:
            raise RuntimeError("Private session bus failed to start")
        managed_env = {**env, "DBUS_SESSION_BUS_ADDRESS": address}
        with (runtime / "wireplumber.log").open("w+") as log:
            manager = subprocess.Popen(["wireplumber"], env=managed_env, stdout=log, stderr=log)
            hardware = subprocess.Popen([str(audio_tester), "--hardware"], env=managed_env,
                                        stdout=subprocess.PIPE, stderr=log, text=True)
            if not select.select([hardware.stdout], [], [], 10)[0]:
                raise RuntimeError("Fake capture hardware timed out")
            if hardware.stdout.readline().strip() != "hardware ready":
                raise RuntimeError("Fake capture hardware did not start")
            time.sleep(2)
            if manager.poll() is not None:
                log.flush()
                log.seek(0)
                raise RuntimeError(f"Private WirePlumber failed:\n{log.read()}")
            routing = next(obj for obj in graph(managed_env)
                           if obj.get("type") == "PipeWire:Interface:Node"
                           and obj.get("info", {}).get("props", {}).get("node.name")
                           == "ofm-mixer-selftest")
            log.flush()
            log.seek(0)
            warning = f"no usable format found for node {routing['id']}"
            if any(line.rstrip().endswith(warning) for line in log):
                raise RuntimeError("WirePlumber tried to configure the DSP routing node")
            for target, channels, expected in (
                    ("test_input", 2, (0.125 * stereo_gain, 0.25 * stereo_gain)),
                    ("test_mono", 1, (0.03125,))):
                output = runtime / f"{target}.raw"
                recorder = subprocess.Popen(
                    ["pw-cat", "--verbose", "--record", "--target", target, "--channels", str(channels),
                     "--rate", "48000", "--format", "f32", "--raw",
                     str(output)], env=managed_env, stdout=subprocess.DEVNULL, stderr=log,
                )
                try:
                    deadline = time.monotonic() + 15
                    while not output.exists() or output.stat().st_size < 16384 * channels * 4:
                        if recorder.poll() is not None or time.monotonic() >= deadline:
                            log.flush()
                            log.seek(0)
                            raise RuntimeError(f"Recording {target} failed:\n{log.read()}")
                        time.sleep(0.05)
                    if change and target == "test_input":
                        engine.send_signal(signal.SIGRTMIN)
                        deadline = time.monotonic() + 15
                        while output.stat().st_size < 32768 * channels * 4:
                            if recorder.poll() is not None or time.monotonic() >= deadline:
                                raise RuntimeError("Recording stopped during live gain change")
                            time.sleep(0.05)
                        before = source_application_graph(managed_env, target)
                        if len(before[2]) < channels:
                            raise RuntimeError("Recording application links not found")
                        original_config = config.read_text()
                        try:
                            config.write_text(original_config.replace(
                                "source test_input 2 3 6 7", "source test_input 6 7 6 7"))
                            engine.send_signal(signal.SIGUSR2)
                            target_size = output.stat().st_size + 32768 * channels * 4
                            deadline = time.monotonic() + 15
                            while output.stat().st_size < target_size:
                                if recorder.poll() is not None or time.monotonic() >= deadline:
                                    raise RuntimeError("Recording stopped during source remap")
                                time.sleep(0.05)
                            if source_application_graph(managed_env, target) != before:
                                raise RuntimeError("Source remap replaced GNOME application links")
                        finally:
                            config.write_text(original_config)
                            engine.send_signal(signal.SIGUSR2)
                    recorder.kill()
                    code = recorder.wait(timeout=5)
                    if code != -signal.SIGKILL:
                        raise RuntimeError(f"Recording {target} exited with status {code}")
                finally:
                    stop(recorder)
                data = output.read_bytes()
                samples = struct.unpack(f"<{len(data) // 4}f", data)
                matching = sum(
                    all(abs(samples[i + ch] - expected[ch]) < 0.0001 for ch in range(channels))
                    for i in range(0, len(samples) - channels + 1, channels)
                )
                if matching < 2048:
                    raise RuntimeError(f"{target}: only {matching} frames had expected recording gain; "
                                       f"first samples {samples[:20]!r}")
                if change and target == "test_input":
                    changed = sum(
                        abs(samples[i] - 0.03125) < 0.0001 and
                        abs(samples[i + 1] - 0.0625) < 0.0001
                        for i in range(0, len(samples) - 1, 2)
                    )
                    if changed < 2048:
                        raise RuntimeError("Desktop recording did not follow live gain change")
                    remapped = sum(
                        abs(samples[i] - 0.09375) < 0.0001 and
                        abs(samples[i + 1] - 0.125) < 0.0001
                        for i in range(0, len(samples) - 1, 2)
                    )
                    if remapped < 2048:
                        raise RuntimeError("Desktop recording did not follow live source remap")
            print("GNOME recording devices receive the same independent gains")
    finally:
        if hardware:
            stop(hardware)
        if manager:
            stop(manager)
        stop(bus)


def check_desktop_playback_volume(runtime, env, engine, config):
    original = config.read_text()
    bus = subprocess.Popen(
        ["dbus-daemon", "--session", "--nofork", "--print-address=1"],
        env=env, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True,
    )
    manager = pulse = player = None
    try:
        if not select.select([bus.stdout], [], [], 10)[0]:
            raise RuntimeError("Private session bus timed out")
        managed = {**env, "DBUS_SESSION_BUS_ADDRESS": bus.stdout.readline().strip(),
                   "PULSE_SERVER": f"unix:{runtime}/pulse/native",
                   "XDG_STATE_HOME": str(runtime)}
        with (runtime / "playback-volume.log").open("w+") as log:
            manager = subprocess.Popen(["wireplumber"], env=managed, stdout=log, stderr=log)
            pulse = subprocess.Popen(["pipewire-pulse"], env=managed, stdout=log, stderr=log)
            config.write_text(
                "sink-device ofm_sink_studio 5.1 "
                "0 1 0 1 0 1 2 3 2 3 2 3 4 5 4 5 4 5 Studio A\n"
                "sink-device ofm_sink_other stereo 6 7 6 7 6 7 Studio B\n"
            )
            engine.send_signal(signal.SIGUSR2)

            def sink_list():
                result = subprocess.run(["pactl", "-f", "json", "list", "sinks"],
                                        env=managed, capture_output=True, text=True)
                return json.loads(result.stdout) if result.returncode == 0 else []

            deadline = time.monotonic() + 15
            while time.monotonic() < deadline:
                if {"ofm_sink_studio", "ofm_sink_other"} <= {
                        sink["name"] for sink in sink_list()}:
                    break
                time.sleep(0.1)
            else:
                log.flush()
                log.seek(0)
                raise RuntimeError(f"Desktop playback sinks not available:\n{log.read()}")
            source = runtime / "playback-test.raw"
            source.write_bytes(struct.pack("<6f", *(0.25,) * 6) * 48000 * 12)
            player = subprocess.Popen(
                ["pw-cat", "--playback", "--raw", "--target", "ofm_sink_studio",
                 "--channels", "6", "--channel-map", "5.1", "--format", "f32", str(source)],
                env=managed, stdout=log, stderr=log)

            def monitor(label, expected):
                output = runtime / f"playback-{label}.raw"
                recorder = subprocess.Popen(
                    ["pw-cat", "--record", "--raw", "--target", "ofm_sink_studio",
                     "--properties", "{ stream.capture.sink = true }", "--channels", "6",
                     "--channel-map", "5.1", "--format", "f32", str(output)],
                    env=managed, stdout=log, stderr=log)
                try:
                    deadline = time.monotonic() + 10
                    while not output.exists() or output.stat().st_size < 48000 * 6 * 4:
                        if recorder.poll() is not None or time.monotonic() >= deadline:
                            raise RuntimeError(f"Playback monitor {label} failed")
                        time.sleep(0.05)
                finally:
                    stop(recorder)
                data = output.read_bytes()
                samples = struct.unpack(f"<{len(data) // 4}f", data)
                matches = sum(all(abs(samples[i + ch] - expected) < 0.0001 for ch in range(6))
                              for i in range(0, len(samples) - 5, 6))
                if matches < 2048:
                    raise RuntimeError(f"{label}: only {matches} frames had expected volume")

            monitor("full", 0.25)
            subprocess.run(["pactl", "set-sink-volume", "ofm_sink_studio", "32768"],
                           env=managed, check=True, capture_output=True)
            time.sleep(0.4)
            monitor("reduced", 0.03125)
            other = next(s for s in sink_list() if s["name"] == "ofm_sink_other")
            if other["mute"] or any(v["value"] != 65536 for v in other["volume"].values()):
                raise RuntimeError("Changing one desktop device affected another")
            subprocess.run(["pactl", "set-sink-mute", "ofm_sink_studio", "1"],
                           env=managed, check=True, capture_output=True)
            time.sleep(0.4)
            monitor("muted", 0.0)
            time.sleep(2)
            definitions = config.read_text()
            config.write_text("# no desktop devices\n")
            engine.send_signal(signal.SIGUSR2)
            deadline = time.monotonic() + 10
            while any(s["name"] == "ofm_sink_studio" for s in sink_list()):
                if time.monotonic() >= deadline:
                    raise RuntimeError("Desktop playback device did not disappear")
                time.sleep(0.1)
            config.write_text(definitions)
            engine.send_signal(signal.SIGUSR2)
            deadline = time.monotonic() + 10
            while time.monotonic() < deadline:
                studio = next((s for s in sink_list() if s["name"] == "ofm_sink_studio"), None)
                if studio and studio["mute"] and all(
                        v["value"] == 32768 for v in studio["volume"].values()):
                    break
                time.sleep(0.1)
            else:
                raise RuntimeError("Desktop playback volume was not restored on sink recreation")
            print("Verified 5.1 device volume and mute on all monitor channels independently")
            print("Verified desktop playback volume and mute survive sink recreation")
    finally:
        if player:
            stop(player)
        if pulse:
            stop(pulse)
        if manager:
            stop(manager)
        stop(bus)
        config.write_text(original)
        engine.send_signal(signal.SIGUSR2)


def main():
    with tempfile.TemporaryDirectory(prefix="ofm-routing-test-") as directory:
        runtime = Path(directory)
        env = os.environ.copy()
        env.update({
            "XDG_RUNTIME_DIR": directory,
            "PIPEWIRE_RUNTIME_DIR": directory,
            "PIPEWIRE_REMOTE": "pipewire-0",
            "XDG_CONFIG_HOME": directory,
            "DBUS_SESSION_BUS_ADDRESS": f"unix:path={runtime / 'no-session-bus'}",
        })
        env.pop("PIPEWIRE_PROPS", None)
        config = runtime / "openface-mixer" / "selftest" / "sinks.conf"
        config.parent.mkdir(parents=True)
        config.write_text(
            "sink-unlinked test_play 0 1 4 5 -1 -1 ofm:Main\n"
            "source test_input 2 3 6 7 -1 -1 ofm:Test Device Input AN 1/2\n"
            "source test_mono 2 -1 6 -1 -1 -1 ofm:Test Device Input AN 9\n"
        )
        (config.parent / "capture-levels.conf").write_text(
            "test_input 0 0.5\ntest_mono 1 0.25\n"
        )
        for value in ("0", "33", "invalid"):
            result = subprocess.run(
                [str(PROTOTYPE), value], env=env, capture_output=True, text=True
            )
            if result.returncode != 2 or "Channels must be" not in result.stderr:
                raise RuntimeError(f"Prototype accepted invalid channel count {value!r}")
        flags = subprocess.check_output(
            ["pkg-config", "--cflags", "--libs", "jack"], text=True
        )
        tester = runtime / "test-routing"
        subprocess.run(
            shlex.split(os.environ.get("CC", "cc"))
            + ["-std=gnu11", "-Wall", "-Wextra", "-o", str(tester),
               str(ROOT / "tests" / "test_routing_prototype.c")]
            + shlex.split(flags),
            check=True,
        )
        engine_flags = subprocess.check_output(
            ["pkg-config", "--cflags", "--libs", "libpipewire-0.3", "libusb-1.0"], text=True
        )
        test_engine = runtime / "routing-engine"
        subprocess.run(
            shlex.split(os.environ.get("CC", "cc")) + ["-std=gnu11", "-Wall", "-Wextra",
                "-Wno-unused-parameter", "-pthread", "-o", str(test_engine),
                str(ROOT / "tests" / "test_routing_engine.c")]
            + [str(ROOT / "engine" / name) for name in (
                "backend_digiface.c", "digiface_usb.c", "fireface_fw.c", "fireface_usb.c",
                "hdspe.c", "matrix_file.c")]
            + shlex.split(engine_flags) + ["-lm"],
            check=True,
        )
        audio_tester = runtime / "test-routing-audio"
        subprocess.run(
            shlex.split(os.environ.get("CC", "cc"))
            + ["-std=gnu11", "-Wall", "-Wextra", "-o", str(audio_tester),
               str(ROOT / "tests" / "test_routing_audio.c")]
            + shlex.split(flags),
            check=True,
        )
        with (runtime / "pipewire.log").open("w+") as log, \
                (runtime / "engine.log").open("w+") as engine_log:
            server = subprocess.Popen(["pipewire"], env=env, stdout=log, stderr=log)
            prototype = None
            engine = None
            try:
                deadline = time.monotonic() + 10
                while not (runtime / "pipewire-0").exists():
                    if server.poll() is not None or time.monotonic() >= deadline:
                        log.flush()
                        log.seek(0)
                        raise RuntimeError(f"Private PipeWire server did not start:\n{log.read()}")
                    time.sleep(0.05)

                prototype = subprocess.Popen([str(PROTOTYPE)], env=env)
                objects = wait_for_ports(prototype, env, 2)
                links = [obj for obj in objects if obj.get("type") == "PipeWire:Interface:Link"]
                if links:
                    raise RuntimeError("Prototype unexpectedly created automatic links")
                subprocess.run([str(tester)], env=env, check=True, timeout=15)
                subprocess.run([str(tester), "--duplex"], env=env, check=True, timeout=15)
                print("Verified one node, eight ports, and no automatic links")

                stop(prototype)
                deadline = time.monotonic() + 10
                while prototype_nodes(graph(env)):
                    if time.monotonic() >= deadline:
                        raise RuntimeError("Prototype node did not disappear after exit")
                    time.sleep(0.05)
                prototype = subprocess.Popen([str(PROTOTYPE), "32"], env=env)
                wait_for_ports(prototype, env, 32)
                print("Verified all 128 ports at the 32-channel limit")

                stop(prototype)
                prototype = None
                engine = subprocess.Popen([str(test_engine)], env=env, stderr=engine_log)
                node_id = wait_for_engine_node(engine, env, 10)
                wait_for_desktop_devices(engine, env, {("ofm", "Audio/Sink"),
                                                       ("test_input", "Audio/Source")})
                check_unchanged_hardware_links(env, audio_tester, engine)
                engine.send_signal(signal.SIGUSR2)
                time.sleep(0.5)
                if wait_for_engine_node(engine, env, 10) != node_id:
                    raise RuntimeError("Unchanged selection unnecessarily replaced routing node")
                try:
                    subprocess.run([str(audio_tester), str(engine.pid), str(config)], env=env,
                                   check=True, timeout=40)
                except subprocess.CalledProcessError:
                    subprocess.run(["pw-link", "-io"], env=env, check=False)
                    raise
                engine.send_signal(signal.SIGRTMIN + 1)
                wait_for_desktop_devices(engine, env, {("ofm", "Audio/Sink"),
                                                       ("test_input", "Audio/Source")})
                check_desktop_capture(runtime, env, audio_tester, engine, 0.5, config, change=True)
                (config.parent / "capture-levels.conf").write_text(
                    "test_input 0 0.25\ntest_mono 1 0.25\n"
                )
                stop(engine)
                engine = subprocess.Popen([str(test_engine)], env=env, stderr=engine_log)
                node_id = wait_for_engine_node(engine, env, 10)
                wait_for_desktop_devices(engine, env, {("ofm", "Audio/Sink"),
                                                       ("test_input", "Audio/Source")})
                check_desktop_capture(runtime, env, audio_tester, engine, 0.25, config)
                print("Verified recording gains persist after engine restart")
                check_desktop_playback_volume(runtime, env, engine, config)
                engine.send_signal(signal.SIGUSR1)
                time.sleep(0.3)
                config.write_text("source test_input 2 3 6 7 -1 -1 ofm:Input\n")
                engine.send_signal(signal.SIGUSR2)
                if wait_for_engine_node(engine, env, 4) == node_id:
                    raise RuntimeError("Changed selection did not update routing node")
                wait_for_desktop_devices(engine, env, {("test_input", "Audio/Source")})
                config.write_text(
                    "".join(
                        f"sink-unlinked play{i} {2*i} {2*i+1} {2*i} {2*i+1} "
                        f"{2*i} {2*i+1} ofm:Output{i}\n"
                        for i in range(32)
                    )
                    + "".join(
                        f"source capture{i} {2*i} {2*i+1} {2*i} {2*i+1} "
                        f"{2*i} {2*i+1} ofm:Input{i}\n"
                        for i in range(32)
                    )
                )
                engine.send_signal(signal.SIGUSR2)
                wait_for_engine_node(engine, env, 256)
                print("Verified 256 ports for the maximum desktop selection")
                config.write_text("# no Desktop Audio selections\n")
                engine.send_signal(signal.SIGUSR2)
                wait_for_engine_node(engine, env, 0)
                wait_for_desktop_devices(engine, env, set())
                print("Verified unchanged, capture-only and empty selection reloads")

                config.write_text(
                    "sink-unlinked test_play 0 1 4 5 -1 -1 ofm:Main\n"
                    "source test_input 2 3 6 7 -1 -1 ofm:Input\n"
                )
                engine.send_signal(signal.SIGUSR2)
                wait_for_engine_node(engine, env, 8)
                stop(server)
                deadline = time.monotonic() + 10
                while (runtime / "pipewire-0").exists():
                    if time.monotonic() >= deadline:
                        raise RuntimeError("Private PipeWire socket did not disappear")
                    time.sleep(0.05)
                time.sleep(1.2)
                server = subprocess.Popen(["pipewire"], env=env, stdout=log, stderr=log)
                deadline = time.monotonic() + 10
                while not (runtime / "pipewire-0").exists():
                    if server.poll() is not None or time.monotonic() >= deadline:
                        raise RuntimeError("Private PipeWire server did not restart")
                    time.sleep(0.05)
                wait_for_engine_node(engine, env, 8)
                print("Verified routing node returns after PipeWire restarts")
                stop(engine)
                engine = None
                engine_log.flush()
                engine_log.seek(0)
                engine_output = engine_log.read()
                if "link-factory: unknown " in engine_output:
                    raise RuntimeError(f"Link requests raced with disconnect:\n{engine_output}")

                prototype = subprocess.Popen([str(PROTOTYPE)], env=env)
                wait_for_ports(prototype, env, 2)
                stop(server)
                if prototype.wait(timeout=5) != 0:
                    raise RuntimeError("Prototype did not exit cleanly after server shutdown")
                print("Verified shutdown when the private PipeWire server stops")
            finally:
                if prototype is not None:
                    stop(prototype)
                if engine is not None:
                    stop(engine)
                stop(server)


if __name__ == "__main__":
    main()
