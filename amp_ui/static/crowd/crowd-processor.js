class CrowdProcessor extends AudioWorkletProcessor {
  constructor() {
    super();
    this.drive = 0.35;
    this.tone = 0.62;
    this.octave = 0;
    this.scratchOn = false;
    this.scratchAmt = 0.72;
    this.spin = 0;
    this.sustain = false;
    this.forceCapture = false;

    const sec = (s) => Math.floor(sampleRate * s);
    this.octLen = sec(0.2);
    this.octBuf = new Float32Array(this.octLen);
    this.octW = 0;
    this.octPhase = 0;

    this.scLen = sec(0.28);
    this.scBuf = new Float32Array(this.scLen);
    this.scW = 0;
    this.scPhase = 0;
    this.crackle = 0;

    this.loopLen = sec(0.09);
    this.loop = new Float32Array(this.loopLen);
    this.pending = new Float32Array(this.loopLen);
    this.loopPos = 0;
    this.capLeft = 0;
    this.haveLoop = false;
    this.pitchArm = 0;
    this.xfade = 0;
    this.prevLoop = new Float32Array(this.loopLen);

    this.lp = 0;
    this.cab = 0;
    this.dcX = 0;
    this.dcY = 0;

    this.pdN = 2048;
    this.pd = new Float32Array(this.pdN);
    this.pdI = 0;
    this.env = 0;
    this.fast = 0;
    this.pendingAttack = false;
    this.frozenPitch = 0;
    this.humPhase = 0;

    this.voices = [];
    this.frame = 0;
    this.meter = 0;

    this.port.onmessage = (event) => {
      const data = event.data || {};
      if (data.type === "params") {
        if (data.drive != null) this.drive = data.drive;
        if (data.tone != null) this.tone = data.tone;
        if (data.octave != null) this.octave = data.octave | 0;
        if (data.scratchOn != null) this.scratchOn = !!data.scratchOn;
        if (data.scratchAmt != null) this.scratchAmt = data.scratchAmt;
        if (data.sustain != null) {
          const next = !!data.sustain;
          if (next && !this.sustain) this.forceCapture = true;
          if (!next) this.haveLoop = false;
          this.sustain = next;
        }
      } else if (data.type === "spin") {
        this.spin += data.delta || 0;
        this.scratchOn = true;
      } else if (data.type === "pluck") {
        this.pluck(data.freq, data.vel || 0.8);
        if (this.sustain) this.forceCapture = true;
      }
    };
  }

  pluck(freq, vel) {
    const n = Math.max(8, Math.round(sampleRate / Math.max(40, freq)));
    const buf = new Float32Array(n);
    let last = 0;
    for (let i = 0; i < n; i++) {
      const noise = Math.random() * 2 - 1;
      last = last * 0.65 + noise * 0.35;
      buf[i] = last * vel;
    }
    this.voices.push({ buf, idx: 0, damp: 0.9965 });
    if (this.voices.length > 6) this.voices.shift();
  }

  synth() {
    let y = 0;
    for (let v = 0; v < this.voices.length; v++) {
      const voice = this.voices[v];
      const a = voice.buf[voice.idx];
      const b = voice.buf[(voice.idx + 1) % voice.buf.length];
      voice.buf[voice.idx] = (a + b) * 0.5 * voice.damp;
      voice.idx = (voice.idx + 1) % voice.buf.length;
      y += a;
    }
    return y;
  }

  readFrac(buf, len, index) {
    while (index < 0) index += len;
    index %= len;
    const i0 = index | 0;
    const i1 = (i0 + 1) % len;
    const f = index - i0;
    return buf[i0] * (1 - f) + buf[i1] * f;
  }

  pitchOf(buf) {
    let energy = 0;
    for (let i = 0; i < this.pdN; i += 2) energy += buf[i] * buf[i];
    energy = Math.sqrt((energy * 2) / this.pdN);
    if (energy < 0.02) return { hz: 0, rms: energy };
    const minLag = Math.floor(sampleRate / 1100);
    const maxLag = Math.floor(sampleRate / 70);
    let bestLag = 0;
    let best = 0;
    for (let lag = minLag; lag <= maxLag; lag += 2) {
      let corr = 0;
      for (let i = 0; i < this.pdN - lag; i += 4) corr += buf[i] * buf[i + lag];
      if (corr > best) {
        best = corr;
        bestLag = lag;
      }
    }
    if (!bestLag || best < energy * energy * this.pdN * 0.04) return { hz: 0, rms: energy };
    return { hz: sampleRate / bestLag, rms: energy };
  }

  shiftOctave(sample) {
    this.octBuf[this.octW] = sample;
    if (this.octave <= 0) {
      this.octW = (this.octW + 1) % this.octLen;
      return sample;
    }
    const rate = 2 ** this.octave;
    const win = Math.min(this.octLen * 0.45, Math.floor(sampleRate * 0.03));
    this.octPhase += rate;
    if (this.octPhase >= win) this.octPhase -= win;
    const behind = 8 + (win - this.octPhase);
    const behindB = behind + win * 0.5;
    const a = this.readFrac(this.octBuf, this.octLen, this.octW - behind);
    const b = this.readFrac(this.octBuf, this.octLen, this.octW - behindB);
    const t = this.octPhase / win;
    const fade = 0.5 - 0.5 * Math.cos(2 * Math.PI * t);
    this.octW = (this.octW + 1) % this.octLen;
    return a * (1 - fade) + b * fade;
  }

  scratch(sample) {
    this.scBuf[this.scW] = sample;
    if (!this.scratchOn && Math.abs(this.spin) < 0.001) {
      this.scW = (this.scW + 1) % this.scLen;
      return sample;
    }
    const speed = 1.6 + this.scratchAmt * 5.5;
    this.scPhase += speed / sampleRate;
    if (this.scPhase >= 1) this.scPhase -= 1;
    const p = this.scPhase;
    let pos;
    if (p < 0.58) pos = 0.25 + 0.7 * (p / 0.58);
    else if (p < 0.78) pos = 0.95 - ((p - 0.58) / 0.2) * 1.25;
    else pos = -0.3 + ((p - 0.78) / 0.22) * 0.55;
    pos += this.spin;
    this.spin *= 0.9992;
    const clamped = Math.max(-0.05, Math.min(1, pos));
    const back = (1 - clamped) * this.scLen * 0.92;
    let y = this.readFrac(this.scBuf, this.scLen, this.scW - back);
    if (Math.random() < 0.0015 + this.scratchAmt * 0.004) {
      this.crackle = (Math.random() * 2 - 1) * (0.25 + this.scratchAmt * 0.55);
    }
    this.crackle *= 0.94;
    y = y * (0.82 + this.scratchAmt * 0.25) + this.crackle;
    const wet = this.scratchOn ? 0.35 + this.scratchAmt * 0.65 : Math.min(1, Math.abs(this.spin) * 4);
    this.scW = (this.scW + 1) % this.scLen;
    return sample * (1 - wet) + y * wet;
  }

  startCapture() {
    this.capLeft = this.loopLen;
    this.forceCapture = false;
    this.attackHold = 0;
  }

  hold(sample, pitchHz) {
    if (!this.sustain) return sample;
    const abs = sample < 0 ? -sample : sample;
    const prev = this.fast;
    this.fast += (abs - this.fast) * 0.03;
    if (abs > 0.16 && abs > prev * 2.4) this.pendingAttack = true;
    if ((this.forceCapture || this.pendingAttack) && this.capLeft === 0) {
      this.pendingAttack = false;
      this.startCapture();
      if (pitchHz > 0) this.frozenPitch = pitchHz;
    }
    if (!this.haveLoop && this.capLeft === 0 && abs > 0.05) this.startCapture();

    if (this.capLeft > 0) {
      const idx = this.loopLen - this.capLeft;
      this.pending[idx] = sample;
      this.capLeft -= 1;
      if (this.capLeft === 0) {
        this.prevLoop.set(this.loop);
        this.loop.set(this.pending);
        const fade = Math.min(400, (this.loopLen / 4) | 0);
        for (let i = 0; i < fade; i++) {
          const t = i / fade;
          this.loop[i] = this.loop[i] * t + this.loop[this.loopLen - fade + i] * (1 - t);
        }
        this.haveLoop = true;
        this.pitchArm = Math.floor(sampleRate * 0.35);
        this.xfade = Math.floor(sampleRate * 0.03);
        this.loopPos = 0;
        if (pitchHz > 0) this.frozenPitch = pitchHz;
      }
    }

    if (this.pitchArm > 0) {
      this.pitchArm -= 1;
      if (pitchHz > 0) this.frozenPitch = pitchHz;
    }
    if (!this.haveLoop) return sample;
    const i = this.loopPos | 0;
    let frozen = this.loop[i];
    if (this.xfade > 0 && this.prevLoop.length === this.loopLen) {
      const t = 1 - this.xfade / Math.floor(sampleRate * 0.03);
      frozen = this.prevLoop[i] * (1 - t) + frozen * t;
      this.xfade -= 1;
    }
    this.loopPos += 1;
    if (this.loopPos >= this.loopLen) this.loopPos = 0;
    if (this.frozenPitch > 40) {
      this.humPhase += (2 * Math.PI * this.frozenPitch) / sampleRate;
      frozen += Math.sin(this.humPhase) * 0.045;
    }
    return frozen;
  }

  process(inputs, outputs) {
    const input = inputs[0];
    const output = outputs[0];
    const channel = input[0];
    const left = output[0];
    const right = output[1] || output[0];
    const n = left ? left.length : 128;
    let peak = 0;
    let lastPitch = this.frozenPitch;
    let lastRms = this.env;

    for (let i = 0; i < n; i++) {
      const mic = channel ? channel[i] || 0 : 0;
      let x = mic + this.synth();
      this.dcY = x - this.dcX + 0.995 * this.dcY;
      this.dcX = x;
      x = this.dcY;

      this.pd[this.pdI] = x;
      this.pdI += 1;
      if (this.pdI >= this.pdN) {
        this.pdI = 0;
        const found = this.pitchOf(this.pd);
        lastPitch = found.hz;
        lastRms = found.rms;
        if (!this.sustain && found.hz) this.frozenPitch = found.hz;
      }

      x = this.shiftOctave(x);
      const g = 1 + this.drive * 26;
      let y = Math.tanh(x * g * 1.4);
      y = Math.tanh(y + Math.abs(x) * this.drive * 0.2);
      const cutoff = 500 + this.tone * 6800;
      const a = 1 - Math.exp((-2 * Math.PI * cutoff) / sampleRate);
      this.lp += a * (y - this.lp);
      y = this.lp * (1 - this.tone * 0.85) + y * (0.15 + this.tone * 0.85);
      const cabA = 1 - Math.exp((-2 * Math.PI * 4200) / sampleRate);
      this.cab += cabA * (y - this.cab);
      y = this.cab;

      y = this.hold(y, lastPitch);
      y = this.scratch(y);
      if (y > 0.98) y = 0.98;
      if (y < -0.98) y = -0.98;
      left[i] = y;
      if (right && right !== left) right[i] = y;
      const abs = y < 0 ? -y : y;
      if (abs > peak) peak = abs;
    }

    this.meter = this.meter * 0.8 + peak * 0.2;
    this.frame += n;
    if (this.frame >= sampleRate / 12) {
      this.frame = 0;
      this.port.postMessage({
        meter: this.meter,
        pitch: this.sustain ? this.frozenPitch : lastPitch,
        sustain: this.sustain,
        scratch: this.scratchOn,
      });
    }
    return true;
  }
}

registerProcessor("crowd-fx", CrowdProcessor);
