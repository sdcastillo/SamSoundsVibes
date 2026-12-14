
#trim3
def resolve_pipewire_source(query):
    result = subprocess.run(["pactl", "list", "short", "sources"], capture_output=True, text=True, check=False)
    names = []
    for line in result.stdout.splitlines():
        parts = line.split()
        if len(parts) >= 2:
            names.append(parts[1])
    for name in names:
        if name == query:
            return name
    query_l = query.lower()
    matches = [name for name in names if query_l in name.lower()]
    return matches[0] if matches else None


def ensure_processed_guitar_sink():
    listed = subprocess.run(["pactl", "list", "short", "sinks"], capture_output=True, text=True, check=False)
    if any(line.split()[1:2] == ["processed_guitar"] for line in listed.stdout.splitlines()):
        return
    subprocess.run(
        [
            "pactl",
            "load-module",
            "module-null-sink",
            "sink_name=processed_guitar",
            "sink_properties=device.description=ProcessedGuitar",
            "rate=48000",
            "channels=2",
        ],
        capture_output=True,
        check=False,
    )


def _drain_stderr(proc):
    if proc.stderr is None:
        return
    for raw in iter(proc.stderr.readline, b""):
        line = raw.decode(errors="replace").rstrip()
        if line:
            print(line, file=sys.stderr, flush=True)


def validate_params(
    feedback,
    mix,
    volume,
    wah_mix=None,
    wah_q=None,
    wah_freq=None,
    bass=None,
    mid=None,
    treble=None,
    presence=None,
    ir_mix=None,
    low_cut=None,
    high_cut=None,
    octave_down=None,
    autowah=None,
    aw_sens=None,
    aw_range=None,
    aw_q=None,
    aw_mix=None,
    crowd_scratch=None,
    crowd_octave=None,
    crowd_sustain=None,
    volume_swell=None,
    noise_gate=None,
    harmonize_scale=None,
    harmonize_root=None,
    harmonize_mix=None,
    chorus_mix=None,
    phaser_mix=None,
):
    if not 0.0 <= feedback <= 0.9 or not 0.0 <= mix <= 1.0 or not 0.0 <= volume <= 4.0:
        raise ValueError("feedback must be 0-0.9; mix must be 0-1; volume must be 0-4")
    if wah_mix is not None and not 0.0 <= float(wah_mix) <= 1.0:
        raise ValueError("wah_mix must be 0-1")
    if wah_q is not None and not 0.4 <= float(wah_q) <= 16.0:
        raise ValueError("wah_q must be 0.4-16")
    if wah_freq is not None and not 120.0 <= float(wah_freq) <= 12000.0:
        raise ValueError("wah_freq must be 120-12000 Hz")
    for name, value in (
        ("bass", bass),
        ("mid", mid),
        ("treble", treble),
        ("presence", presence),
        ("ir_mix", ir_mix),
        ("octave_down", octave_down),
        ("autowah", autowah),
        ("aw_sens", aw_sens),
        ("aw_range", aw_range),
        ("aw_mix", aw_mix),
    ):
        if value is not None and not 0.0 <= float(value) <= 1.0:
            raise ValueError(f"{name} must be 0-1")
    if aw_q is not None and not 1.0 <= float(aw_q) <= 12.0:
        raise ValueError("aw_q must be 1-12")
    if low_cut is not None and not 20.0 <= float(low_cut) <= 800.0:
        raise ValueError("low_cut must be 20-800 Hz")
    if high_cut is not None and not 1000.0 <= float(high_cut) <= 20000.0:
        raise ValueError("high_cut must be 1000-20000 Hz")
    if crowd_scratch is not None and not 0.0 <= float(crowd_scratch) <= 1.0:
        raise ValueError("crowd_scratch must be 0-1")
    if crowd_octave is not None:
        octave = float(crowd_octave)
        if octave != int(octave) or not 0 <= int(octave) <= 4:
            raise ValueError("crowd_octave must be an integer 0-4")
    if crowd_sustain is not None and float(crowd_sustain) not in (0.0, 1.0):
        raise ValueError("crowd_sustain must be 0 or 1")
    if volume_swell is not None and not 0.0 <= float(volume_swell) <= 1.0:
        raise ValueError("volume_swell must be 0-1")
    if noise_gate is not None and not 0.0 <= float(noise_gate) <= 1.0:
        raise ValueError("noise_gate must be 0-1")
    if harmonize_scale is not None:
        scale = str(harmonize_scale).strip().lower()
        if scale not in HARMONIZE_SCALES:
            raise ValueError("harmonize_scale must be off or a supported scale name")
    if harmonize_root is not None:
        root = int(harmonize_root)
        if root != float(harmonize_root) or not 0 <= root <= 11:
            raise ValueError("harmonize_root must be an integer 0-11")
    if harmonize_mix is not None and not 0.0 <= float(harmonize_mix) <= 1.0:
        raise ValueError("harmonize_mix must be 0-1")
    if chorus_mix is not None and not 0.0 <= float(chorus_mix) <= 1.0:
        raise ValueError("chorus_mix must be 0-1")
    if phaser_mix is not None and not 0.0 <= float(phaser_mix) <= 1.0:
        raise ValueError("phaser_mix must be 0-1")


class AmpSession:
    """Runs the amp in background threads until stop() is called."""

    def __init__(self):
        self._lock = threading.Lock()
        self.amp = None
        self._input_stream = None
        self._threads = []
        self._error = None
        self.config = {}
        self._audio_io = {}

    @property
    def running(self):
        with self._lock:
            return self.amp is not None and self.amp.running

    def status(self):
        idle_audio = {
            "samplerate": self.config.get("rate"),
            "blocksize": self.config.get("blocksize"),
            "input_latency_ms": self._audio_io.get("input_latency_ms"),
            "output_latency_ms": self._audio_io.get("output_latency_ms"),
            "audio_path": self._audio_io.get("audio_path"),
            "total_latency_ms": self._audio_io.get("total_latency_ms"),
            "jitter_target_blocks": self._audio_io.get("jitter_target_blocks"),
            "callback_avg_ms": 0.0,
            "callback_max_ms": 0.0,
            "overruns": 0,
        }
        with self._lock:
            if not self.amp:
                return {
                    "running": False,
                    "error": self._error,
                    "config": self.config,
                    **idle_audio,
                }
            meters = dict(self.amp.meters)
            tuner = dict(self.amp.tuner)
            jitter = self.amp.pending.snapshot()
            rate = int(self.config.get("rate") or self.amp.samplerate or 48000)
            blocksize = int(self.config.get("blocksize") or self.amp.blocksize or 256)
            total_ms = compose_total_latency_ms(
                self.amp.audio_path,
                rate,
                blocksize,
                self._audio_io.get("input_latency_ms") or self.amp.input_latency_ms,
                self._audio_io.get("output_latency_ms") or self.amp.output_latency_ms,
                jitter,
            )
            out = {
                "running": self.amp.running,
                "error": self._error,
                "config": self.config,
                "params": self.amp.params_snapshot(),
                "meters": meters,
                "tuner": tuner,
                "recording": self.amp.recording_status(),
                "audio_path": self.amp.audio_path,
                "total_latency_ms": total_ms,
                "jitter_target_blocks": jitter.get("target_blocks"),
            }
            out.update(self.amp.callback_diagnostics())
            audio_io = dict(self._audio_io)
            audio_io["audio_path"] = self.amp.audio_path
            audio_io["total_latency_ms"] = total_ms
            audio_io["jitter_target_blocks"] = jitter.get("target_blocks")
            audio_io["input_latency_ms"] = audio_io.get("input_latency_ms") or self.amp.input_latency_ms
            audio_io["output_latency_ms"] = audio_io.get("output_latency_ms") or self.amp.output_latency_ms
            out.update(audio_io)
            return out

    def start_take(self, part_id="guitar"):
        with self._lock:
            if not self.amp or not self.amp.running:
                return False
            self.amp.start_recording(part_id)
            return True

    def stop_take(self):
        with self._lock:
            if not self.amp:
                return b"", 0.0, ""
            return self.amp.stop_recording()

    def start_video_take_audio(self) -> bool:
        with self._lock:
            if not self.amp or not self.amp.running:
                return False
            self.amp.start_video_take_recording()
            return True

    def stop_video_take_audio(self):
        with self._lock:
            if not self.amp:
                return b"", 0.0
            return self.amp.stop_video_take_recording()

    def apply_params(self, **kwargs):
        with self._lock:
            if not self.amp:
                raise RuntimeError("Amp is not running.")
            # Treat explicit None as "leave unchanged" (WS/REST often pass all keys).
            feedback = kwargs["feedback"] if kwargs.get("feedback") is not None else self.amp.feedback
            mix = kwargs["mix"] if kwargs.get("mix") is not None else self.amp.mix
            volume = kwargs["volume"] if kwargs.get("volume") is not None else self.amp.volume
            wah_mix = kwargs["wah_mix"] if kwargs.get("wah_mix") is not None else self.amp.wah_mix
            wah_q = kwargs["wah_q"] if kwargs.get("wah_q") is not None else self.amp.wah_q
            wah_freq = kwargs["wah_freq"] if kwargs.get("wah_freq") is not None else self.amp.wah_freq
            bass = kwargs["bass"] if kwargs.get("bass") is not None else self.amp.bass
            mid = kwargs["mid"] if kwargs.get("mid") is not None else self.amp.mid
            treble = kwargs["treble"] if kwargs.get("treble") is not None else self.amp.treble
            presence = kwargs["presence"] if kwargs.get("presence") is not None else self.amp.presence
            ir_mix = kwargs["ir_mix"] if kwargs.get("ir_mix") is not None else self.amp.ir_mix
            low_cut = kwargs["low_cut"] if kwargs.get("low_cut") is not None else self.amp.low_cut
            high_cut = kwargs["high_cut"] if kwargs.get("high_cut") is not None else self.amp.high_cut
            octave_down = kwargs["octave_down"] if kwargs.get("octave_down") is not None else self.amp.octave_down
            autowah = kwargs["autowah"] if kwargs.get("autowah") is not None else self.amp.autowah
            aw_sens = kwargs["aw_sens"] if kwargs.get("aw_sens") is not None else self.amp.aw_sens
            aw_range = kwargs["aw_range"] if kwargs.get("aw_range") is not None else self.amp.aw_range
            aw_q = kwargs["aw_q"] if kwargs.get("aw_q") is not None else self.amp.aw_q
            aw_mix = kwargs["aw_mix"] if kwargs.get("aw_mix") is not None else self.amp.aw_mix
            crowd_scratch = kwargs["crowd_scratch"] if kwargs.get("crowd_scratch") is not None else self.amp.crowd_scratch
            crowd_octave = kwargs["crowd_octave"] if kwargs.get("crowd_octave") is not None else self.amp.crowd_octave
            crowd_sustain = kwargs["crowd_sustain"] if kwargs.get("crowd_sustain") is not None else self.amp.crowd_sustain
            volume_swell = kwargs["volume_swell"] if kwargs.get("volume_swell") is not None else self.amp.volume_swell
            noise_gate = kwargs["noise_gate"] if kwargs.get("noise_gate") is not None else self.amp.noise_gate
            harmonize_scale = (
                kwargs["harmonize_scale"]
                if kwargs.get("harmonize_scale") is not None
                else self.amp.harmonize_scale
            )
            harmonize_root = (
                kwargs["harmonize_root"] if kwargs.get("harmonize_root") is not None else self.amp.harmonize_root
            )
            harmonize_mix = (
                kwargs["harmonize_mix"] if kwargs.get("harmonize_mix") is not None else self.amp.harmonize_mix
            )
            chorus_mix = kwargs["chorus_mix"] if kwargs.get("chorus_mix") is not None else self.amp.chorus_mix
            phaser_mix = kwargs["phaser_mix"] if kwargs.get("phaser_mix") is not None else self.amp.phaser_mix
            validate_params(
                feedback,
                mix,
                volume,
                wah_mix=wah_mix,
                wah_q=wah_q,
                wah_freq=wah_freq,
                bass=bass,
                mid=mid,
                treble=treble,
                presence=presence,
                ir_mix=ir_mix,
                low_cut=low_cut,
                high_cut=high_cut,
                octave_down=octave_down,
                autowah=autowah,
                aw_sens=aw_sens,
                aw_range=aw_range,
                aw_q=aw_q,
                aw_mix=aw_mix,
                crowd_scratch=crowd_scratch,
                crowd_octave=crowd_octave,
                crowd_sustain=crowd_sustain,
                volume_swell=volume_swell,
                noise_gate=noise_gate,
                harmonize_scale=harmonize_scale,
                harmonize_root=harmonize_root,
                harmonize_mix=harmonize_mix,
                chorus_mix=chorus_mix,
                phaser_mix=phaser_mix,
            )
            self.amp.apply_params(**kwargs)

    def start(self, config):
        with self._lock:
            if self.amp and self.amp.running:
                raise RuntimeError("Amp is already running.")
            self._error = None
        validate_params(
            config["feedback"],
            config["mix"],
            config["volume"],
            wah_mix=config.get("wah_mix", 0.0),
            wah_q=config.get("wah_q", 5.0),
            wah_freq=config.get("wah_freq", 900.0),
            bass=config.get("bass", 0.5),
            mid=config.get("mid", 0.5),
            treble=config.get("treble", 0.5),
            presence=config.get("presence", 0.5),
            ir_mix=config.get("ir_mix", 0.0),
            low_cut=config.get("low_cut", 80.0),
            high_cut=config.get("high_cut", 8000.0),
            octave_down=config.get("octave_down", 0.0),
            autowah=config.get("autowah", 0.0),
            aw_sens=config.get("aw_sens", 0.6),
            aw_range=config.get("aw_range", 0.7),
            aw_q=config.get("aw_q", 5.0),
            aw_mix=config.get("aw_mix", 0.8),
            crowd_scratch=config.get("crowd_scratch", 0.0),
            crowd_octave=config.get("crowd_octave", 0),
            crowd_sustain=config.get("crowd_sustain", 0),
            volume_swell=config.get("volume_swell", 0.0),
            noise_gate=config.get("noise_gate", 0.25),
            harmonize_scale=config.get("harmonize_scale", "off"),
            harmonize_root=config.get("harmonize_root", 4),
            harmonize_mix=config.get("harmonize_mix", 0.0),
            chorus_mix=config.get("chorus_mix", 0.0),
            phaser_mix=config.get("phaser_mix", 0.0),
        )
        rate = int(config.get("rate", 48000))
        blocksize = select_session_blocksize(config, rate)
        input_device, output_device, dev_meta = resolve_audio_devices(config)
        pw_sink = dev_meta["pw_sink"]
        input_info = sd.query_devices(input_device)
        input_channels = input_stream_channels(input_info)
        if pw_sink:
            resolved = resolve_pipewire_sink(pw_sink)
            if resolved:
                output_label = f"PipeWire: {resolved}"
            elif _is_auto_pw_sink(pw_sink):
                output_label = "PipeWire: auto (system default / headset)"
            else:
                output_label = f"PipeWire sink matching '{pw_sink}' (fallback if missing)"
            output_channels = 2
            output_device = None
        else:
            output_info = sd.query_devices(output_device)
            output_channels = 2 if output_info["max_output_channels"] >= 2 else 1
            output_label = f"{output_info['name']} ({output_channels} ch)"
        amp = FastAmp(
            rate,
            config["delay_ms"],
            config["feedback"],
            config["mix"],
            config["drive"],
            config["volume"],
            wah_freq=float(config.get("wah_freq", 900.0)),
            wah_q=float(config.get("wah_q", 5.0)),
            wah_mix=float(config.get("wah_mix", 0.0)),
            bass=float(config.get("bass", 0.5)),
            mid=float(config.get("mid", 0.5)),
            treble=float(config.get("treble", 0.5)),
            presence=float(config.get("presence", 0.5)),
            ir=str(config.get("ir") or ""),
            ir_mix=float(config.get("ir_mix", 0.0)),
            low_cut=float(config.get("low_cut", 80.0)),
            high_cut=float(config.get("high_cut", 8000.0)),
            preset=str(config.get("preset") or ""),
            octave_down=float(config.get("octave_down", 0.0)),
            autowah=float(config.get("autowah", 0.0)),
            aw_sens=float(config.get("aw_sens", 0.6)),
            aw_range=float(config.get("aw_range", 0.7)),
            aw_q=float(config.get("aw_q", 5.0)),
            aw_mix=float(config.get("aw_mix", 0.8)),
            crowd_scratch=float(config.get("crowd_scratch", 0.0)),
            crowd_octave=int(round(float(config.get("crowd_octave", 0)))),
            crowd_sustain=int(config.get("crowd_sustain", 0) or 0),
            volume_swell=float(config.get("volume_swell", 0.0) or 0.0),
            noise_gate=float(config.get("noise_gate", 0.25)),
            harmonize_scale=str(config.get("harmonize_scale") or "off"),
            harmonize_root=int(config.get("harmonize_root", 4)),
            harmonize_mix=float(config.get("harmonize_mix", 0.0)),
            chorus_mix=float(config.get("chorus_mix", 0.0)),
            phaser_mix=float(config.get("phaser_mix", 0.0)),
        )
        amp.blocksize = blocksize
        amp.samplerate = rate
        amp.pending.retarget_for_blocksize(blocksize)
        amp.obs_pending.retarget_for_blocksize(blocksize)
        print(f"LASER hold render: {laser_render_backend_label()}", flush=True)
        try:
            warmup_laser_numba(blocksize=blocksize, rate=rate)
        except Exception as error:
            global _LASER_HOLD_FAST
            _LASER_HOLD_FAST = False
            print(
                f"LASER warmup skipped ({type(error).__name__}: {error}); amp will use Python hold.",
                flush=True,
            )
        use_duplex = (
            not _is_windows()
            and pw_sink
            and not config.get("music_source")
            and _pulse_duplex_device_index() is not None
        )
        if config.get("music_source") and pw_sink:
            print(
                "Background music active: skipping PipeWire-native capture "
                "(split capture + pw playback keeps music on channel 2).",
                flush=True,
            )
        stored = {
            "device": dev_meta["device"],
            "auto_detected": dev_meta["auto_detected"],
            "input_device": dev_meta["input_device"],
            "output_device": dev_meta["output_device"],
            "pw_sink": pw_sink,
            "music_source": config.get("music_source"),
            "rate": rate,
            "blocksize": blocksize,
            "input_name": input_info["name"],
            "output_label": output_label,
        }
        stored.update(amp.params_snapshot())

        input_ready = threading.Event()
        input_fail = [None]
        input_query = (
            config.get("input_device")
            or dev_meta.get("input_device")
            or dev_meta.get("device")
        )

        def run_capture():
            nonlocal amp
            gc_was = gc.isenabled()
            try:
                gc.disable()
                if (
                    not _is_windows()
                    and pw_sink
                    and not config.get("music_source")
                    and _pw_cat_capabilities().get("record")
                ):
                    pw_src = resolve_pulse_guitar_source(input_query)
                    if pw_src:
                        try:
                            cap_ch = min(2, int(input_channels))
                            frame_bytes = blocksize * cap_ch * 4
                            amp._native_pw_capture = True
                            amp.audio_path = "pipewire-native"
                            amp.pending.set_initial_target_blocks(JITTER_BLOCKS_MIN)
                            in_ms = round(_pw_quantum_latency_ms(rate), 3)
                            amp.input_latency_ms = in_ms
                            label = f"PipeWire native: {pw_src} ({cap_ch} ch)"
                            print(
                                "Audio path: pipewire-native "
                                "(pw-cat record → DSP → pw-cat playback)",
                                flush=True,
                            )
                            print(
                                f"PipeWire capture: {pw_src} ({_pipewire_latency_spec()})",
                                flush=True,
                            )
                            with self._lock:
                                self.config["input_name"] = label
                                stored["input_name"] = label
                                self._audio_io.update(
                                    {
                                        "input_latency_ms": in_ms,
                                        "audio_path": amp.audio_path,
                                    }
                                )
                            input_ready.set()
                            latency = _pipewire_latency_spec()
                            while amp.running:
                                cmd = _build_pw_cat_record_cmd(pw_src, rate, cap_ch, latency)
                                proc = subprocess.Popen(
                                    cmd,
                                    stdout=subprocess.PIPE,
                                    stderr=subprocess.PIPE,
                                    bufsize=0,
                                    env=_pipewire_child_env(),
                                )
                                threading.Thread(
                                    target=_drain_stderr, args=(proc,), daemon=True
                                ).start()
                                try:
                                    while amp.running and proc.poll() is None:
                                        raw = proc.stdout.read(frame_bytes)
                                        if not raw or len(raw) < frame_bytes:
                                            if not amp.running:
                                                break
                                            continue
                                        flat = np.frombuffer(raw, dtype=np.float32)
                                        if cap_ch == 1:
                                            mono = flat.reshape(-1, 1)
                                            indata = np.column_stack(
                                                (mono[:, 0] * np.float32(0.02), mono[:, 0])
                                            ).astype(np.float32)
                                        else:
                                            indata = flat.reshape(-1, cap_ch).astype(np.float32)
                                        amp.feed_input_block(indata, blocksize)
                                finally:
                                    if proc.poll() is None:
                                        proc.terminate()
                                        try:
                                            proc.wait(timeout=1)
                                        except subprocess.TimeoutExpired:
                                            proc.kill()
                                if amp.running:
                                    print("PipeWire capture stopped; retrying.", flush=True)
                                    time.sleep(0.35)
                            return
                        except Exception as error:
                            amp._native_pw_capture = False
                            amp.audio_path = "unknown"
                            print(
                                f"PipeWire native capture failed ({error}); "
                                "trying next I/O path.",
                                flush=True,
                            )
                    else:
                        print("No PipeWire guitar source resolved; trying next I/O path.", flush=True)
                if use_duplex:
                    try:
                        sink = resolve_pipewire_sink(pw_sink)
                        if sink:
                            os.environ["PULSE_SINK"] = sink
                            print(f"Pulse playback sink: {sink}", flush=True)
                        pw_src = resolve_pulse_guitar_source(input_query)
                        if pw_src:
                            os.environ["PULSE_SOURCE"] = pw_src
                            print(f"Pulse capture source: {pw_src}", flush=True)
                        dev = _pulse_duplex_device_index()
                        dev_info = sd.query_devices(dev)
                        in_ch = min(input_channels, int(dev_info.get("max_input_channels") or 2))
                        out_ch = min(output_channels, int(dev_info.get("max_output_channels") or 2))
                        stream, lat_in, lat_out = _try_open_pulse_duplex_stream(
                            dev,
                            in_ch,
                            out_ch,
                            rate,
                            blocksize,
                            amp.duplex_callback,
                        )
                        amp._duplex_mode = True
                        amp.audio_path = "pulse-duplex"
                        with stream:
                            if lat_in is not None:
                                amp.input_latency_ms = round(float(lat_in) * 1000.0, 3)
                            if lat_out is not None:
                                amp.output_latency_ms = round(float(lat_out) * 1000.0, 3)
                            fill_ms = 1000.0 * blocksize / float(rate)
                            amp.output_latency_ms = round(
                                float(amp.output_latency_ms or 0.0) + fill_ms * 0.5, 3
                            )
                            label = f"Pulse duplex in/out ({in_ch}/{out_ch} ch)"
                            with self._lock:
                                self.config["input_name"] = label
                                stored["input_name"] = label
                                self._audio_io.update(
                                    {
                                        "input_latency_ms": amp.input_latency_ms,
                                        "output_latency_ms": amp.output_latency_ms,
                                        "audio_path": amp.audio_path,
                                    }
                                )
                            print(
                                f"Audio path: pulse-duplex "
                                f"(in={amp.input_latency_ms} ms out≈{amp.output_latency_ms} ms)",
                                flush=True,
                            )
                            input_ready.set()
                            while amp.running:
                                time.sleep(0.2)
                        return
                    except Exception as error:
                        amp._duplex_mode = False
                        print(
                            f"Duplex Pulse failed ({error}); using split capture + PipeWire playback.",
                            flush=True,
                        )
                if _is_windows():
                    stream, input_label, lat_s = _open_windows_input_stream(
                        input_device,
                        input_channels,
                        rate,
                        blocksize,
                        amp.input_callback,
                    )
                    amp.audio_path = "windows-wasapi"
                else:
                    stream, input_label, lat_s = _open_linux_input_stream(
                        input_device,
                        input_channels,
                        rate,
                        blocksize,
                        amp.input_callback,
                        input_query=input_query,
                    )
                    if pw_sink:
                        amp.audio_path = "split-pw"
                    else:
                        amp.audio_path = "alsa-direct"
                with stream:
                    if lat_s is not None:
                        input_ms = round(float(lat_s) * 1000.0, 3)
                        amp.input_latency_ms = input_ms
                        with self._lock:
                            self._audio_io["input_latency_ms"] = input_ms
                    with self._lock:
                        self.config["input_name"] = input_label
                        stored["input_name"] = input_label
                        self._audio_io["audio_path"] = amp.audio_path
                    print(f"Audio path: {amp.audio_path}", flush=True)
                    print(
                        f"Input stream latency: {amp.input_latency_ms} ms (blocksize={blocksize}, rate={rate})",
                        flush=True,
                    )
                    input_ready.set()
                    while amp.running:
                        time.sleep(0.2)
            except Exception as error:
                input_fail[0] = error
                with self._lock:
                    self._error = str(error)
                amp.running = False
                input_ready.set()
            finally:
                if gc_was:
                    gc.enable()

        def run_pipewire_if_needed():
            input_ready.wait(timeout=3.0)
            if not amp.running or amp._duplex_mode:
                return
            amp.pump_pipewire(rate, blocksize, output_channels, pw_sink, music)

        music = None
        threads = []
        if config.get("music_source") and not _is_windows():
            if output_channels < 2:
                raise RuntimeError("Background music needs a stereo headset.")
            music = MusicBus(config["music_source"], rate, blocksize, amp)
            threads.append(threading.Thread(target=music.run, daemon=True))
        if pw_sink:
            threads.append(threading.Thread(target=run_pipewire_if_needed, daemon=True))
        elif output_device is not None:
            threads.append(
                threading.Thread(
                    target=amp.pump_output,
                    args=(output_device, rate, blocksize, output_channels, music),
                    daemon=True,
                )
            )
        if not _is_windows():
            threads.append(threading.Thread(target=amp.pump_obs, args=(rate, blocksize), daemon=True))
        threads.append(threading.Thread(target=run_capture, daemon=True))
        with self._lock:
            self.amp = amp
            self.config = stored
            self._threads = threads
        for thread in threads:
            thread.start()
        if not input_ready.wait(timeout=2.5):
            self.stop()
            raise RuntimeError("Timed out opening audio input.")
        if input_fail[0] is not None:
            self.stop()
            raise RuntimeError(str(input_fail[0]))
        with self._lock:
            input_label = self.config.get("input_name", f"{input_info['name']} ({input_channels} ch)")
        if _is_windows():
            print("Windows WASAPI Guitar Amp (UI session)", flush=True)
        else:
            print("Fast Direct ALSA Guitar Amp (UI session)", flush=True)
        print(f"Input:  {input_label}", flush=True)
        print(f"Output: {output_label}", flush=True)
        with self._lock:
            jitter = self.amp.pending.snapshot() if self.amp else {}
            total_ms = compose_total_latency_ms(
                self.amp.audio_path if self.amp else None,
                rate,
                blocksize,
                self._audio_io.get("input_latency_ms"),
                self._audio_io.get("output_latency_ms"),
                jitter,
            )
            self._audio_io.update(
                {
                    "samplerate": rate,
                    "blocksize": blocksize,
                    "audio_path": self.amp.audio_path if self.amp else None,
                    "total_latency_ms": total_ms,
                    "jitter_target_blocks": jitter.get("target_blocks"),
                }
            )

    def stop(self):
        with self._lock:
            amp = self.amp
            if not amp:
                return
            amp.running = False
            self.amp = None
        for thread in self._threads:
            thread.join(timeout=2.0)
        self._threads = []