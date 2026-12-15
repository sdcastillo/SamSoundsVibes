
"""Python Schroeder hold (fallback when numba is unavailable)."""
n = source.shape[0]
for i in range(n):
    held = float(loop[pos])
    pos += 1
    if pos >= length:
        pos = 0

    lp_state = lp_state + lp_a * (held - lp_state)
    held = lp_state

    comb_sum = 0.0
    for c in range(4):
        cbuf = comb_bufs[c]
        ci = comb_idx[c]
        delayed = float(cbuf[ci])
        lp = float(comb_lp[c]) + comb_damp * (delayed - float(comb_lp[c]))
        comb_lp[c] = np.float32(lp)
        cbuf[ci] = np.float32(held + comb_fb * lp)
        ci += 1
        if ci >= cbuf.shape[0]:
            ci = 0
        comb_idx[c] = ci
        comb_sum += delayed

    wet = comb_sum * 0.25
    for a in range(2):
        xbuf = ap_x[a]
        ybuf = ap_y[a]
        ai = ap_idx[a]
        wet_out = -ap_g * wet + float(xbuf[ai]) + ap_g * float(ybuf[ai])
        xbuf[ai] = np.float32(wet)
        ybuf[ai] = np.float32(wet_out)
        ai += 1
        if ai >= xbuf.shape[0]:
            ai = 0
        ap_idx[a] = ai
        wet = wet_out

    sample = held + wet_gain * wet

    if release:
        if release_left > 0:
            done = 1.0 - float(release_left) / float(release_total)
            gain = 0.5 * (1.0 + float(np.cos(np.pi * done)))
            release_left -= 1
        else:
            gain = 0.0
        out[i] = np.float32((1.0 - gain) * float(source[i]) + gain * sample)
    elif infade_left > 0:
        done = 1.0 - float(infade_left) / float(infade_total)
        w = done * done * (3.0 - 2.0 * done)
        gain = w
        infade_left -= 1
        out[i] = np.float32((1.0 - w) * float(source[i]) + w * sample * gain)
    else:
        if gain < 1.0:
            gain = min(1.0, gain + 1.0 / float(infade_total))
        out[i] = np.float32(sample * gain)

return pos, lp_state, gain, infade_left, release_left, comb_idx, comb_lp, ap_idx

def _build_laser_hold_numba():
    from numba import njit

    @njit(cache=True)
    def _fast(
        source,
        out,
        loop,
        length,
        pos,
        lp_state,
        lp_a,
        comb_bufs,
        comb_idx,
        comb_lp,
        comb_fb,
        comb_damp,
        ap_x,
        ap_y,
        ap_idx,
        ap_g,
        wet_gain,
        gain,
        infade_left,
        infade_total,
        release_left,
        release_total,
        release,
    ):
        n = source.shape[0]
        for i in range(n):
            held = loop[pos]
            pos += 1
            if pos >= length:
                pos = 0
            lp_state = lp_state + lp_a * (held - lp_state)
            held = lp_state
            comb_sum = 0.0
            for c in range(4):
                cbuf = comb_bufs[c]
                ci = comb_idx[c]
                delayed = cbuf[ci]
                lp = comb_lp[c] + comb_damp * (delayed - comb_lp[c])
                comb_lp[c] = lp
                cbuf[ci] = held + comb_fb * lp
                ci += 1
                if ci >= cbuf.shape[0]:
                    ci = 0
                comb_idx[c] = ci
                comb_sum = comb_sum + delayed
            wet = comb_sum * 0.25
            for a in range(2):
                xbuf = ap_x[a]
                ybuf = ap_y[a]
                ai = ap_idx[a]
                wet_out = -ap_g * wet + xbuf[ai] + ap_g * ybuf[ai]
                xbuf[ai] = wet
                ybuf[ai] = wet_out
                ai += 1
                if ai >= xbuf.shape[0]:
                    ai = 0
                ap_idx[a] = ai
                wet = wet_out
            sample = held + wet_gain * wet
            if release:
                if release_left > 0:
                    done = 1.0 - float(release_left) / float(release_total)
                    gain = 0.5 * (1.0 + np.cos(np.pi * done))
                    release_left -= 1
                else:
                    gain = 0.0
                out[i] = (1.0 - gain) * source[i] + gain * sample
            elif infade_left > 0:
                done = 1.0 - float(infade_left) / float(infade_total)
                w = done * done * (3.0 - 2.0 * done)
                infade_left -= 1
                out[i] = (1.0 - w) * source[i] + w * sample * gain
            else:
                if gain < 1.0:
                    gain = min(1.0, gain + 1.0 / float(infade_total))
                out[i] = sample * gain
        return pos, lp_state, gain, infade_left, release_left, comb_idx, comb_lp, ap_idx

    return _fast


def _laser_hold_core_fast():
    """Return the numba LASER core callable, or None if disabled or unavailable.

    _LASER_HOLD_FAST is tri-state: None (not built yet), False (tried and failed),
    or the compiled function. Never return bare False — bool is not None.
    """
    global _LASER_HOLD_FAST
    if _LASER_NUMBA_DISABLED:
        return None
    if _LASER_HOLD_FAST is False:
        return None
    if callable(_LASER_HOLD_FAST):
        return _LASER_HOLD_FAST
    try:
        built = _build_laser_hold_numba()
    except Exception:
        _LASER_HOLD_FAST = False
        return None
    if not callable(built):
        _LASER_HOLD_FAST = False
        return None
    _LASER_HOLD_FAST = built
    return _LASER_HOLD_FAST


def laser_numba_active():
    return _laser_hold_core_fast() is not None


def laser_render_backend_label():
    if _LASER_NUMBA_DISABLED:
        return "python (SAMS_NO_NUMBA=1)"
    if laser_numba_active():
        return "numba"
    return "python (numba not installed)"


def warmup_laser_numba(blocksize=256, rate=48000):
    """JIT-compile the LASER hold path before the audio callback runs (no-op without numba)."""
    try:
        core = _laser_hold_core_fast()
        if core is None:
            return
        n = max(64, int(blocksize))
        source = np.zeros(n, dtype=np.float32)
        out = np.zeros(n, dtype=np.float32)
        loop = np.ones(512, dtype=np.float32) * np.float32(0.02)
        comb_bufs = [np.zeros(64, dtype=np.float32) for _ in range(4)]
        comb_idx = np.zeros(4, dtype=np.int64)
        comb_lp = np.zeros(4, dtype=np.float32)
        ap_x = [np.zeros(32, dtype=np.float32) for _ in range(2)]
        ap_y = [np.zeros(32, dtype=np.float32) for _ in range(2)]
        ap_idx = np.zeros(2, dtype=np.int64)
        core(
            source,
            out,
            loop,
            512,
            0,
            0.0,
            0.05,
            comb_bufs,
            comb_idx,
            comb_lp,
            0.84,
            0.28,
            ap_x,
            ap_y,
            ap_idx,
            0.5,
            0.55,
            1.0,
            0,
            32,
            0,
            32,
            False,
        )
    except Exception as error:
        global _LASER_HOLD_FAST
        _LASER_HOLD_FAST = False
        print(
            f"LASER numba warmup failed ({type(error).__name__}: {error}); Python fallback for hold.",
            flush=True,
        )

#trim1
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