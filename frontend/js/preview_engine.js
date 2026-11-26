/**
 * Real-time Canvas 2D + HTML5 Media Pool + Web Audio Preview Engine for LogoCut.
 * Supports:
 * - Multi-layer video/image/solid compositing with A->B keyframes & easing
 * - Live color filters, vignette, letterbox, blend modes, rounded/circle masks & green-screen chromakey
 * - Bundled serif subtitle/title rendering with fade_up / slide_left / typewriter animations
 * - Interactive canvas drag-to-reposition with code write-back
 */

function easeValue(u, mode) {
  const t = Math.max(0, Math.min(1, u));
  if (mode === 'in') return t * t;
  if (mode === 'out') return 1 - (1 - t) * (1 - t);
  if (mode === 'inout') return t < 0.5 ? 2 * t * t : 1 - Math.pow(-2 * t + 2, 2) / 2;
  return t;
}

function evalScalarProp(prop, u, fallback = 1) {
  if (prop == null) return fallback;
  if (typeof prop === 'number') return prop;
  if (typeof prop === 'object' && Array.isArray(prop.kf)) {
    const kf = prop.kf;
    const t = easeValue(u, prop.ease || 'linear');
    if (kf.length === 0) return fallback;
    if (t <= kf[0][0]) return Number(kf[0][1]);
    if (t >= kf[kf.length - 1][0]) return Number(kf[kf.length - 1][1]);
    for (let i = 0; i < kf.length - 1; i++) {
      const [t0, v0] = kf[i];
      const [t1, v1] = kf[i + 1];
      if (t >= t0 && t <= t1) {
        const seg = (t - t0) / Math.max(1e-5, t1 - t0);
        return Number(v0) + (Number(v1) - Number(v0)) * seg;
      }
    }
    return Number(kf[kf.length - 1][1]);
  }
  return fallback;
}

function evalPosProp(prop, u) {
  if (!prop) return [0.5, 0.5];
  if (Array.isArray(prop)) return [Number(prop[0]) || 0.5, Number(prop[1]) || 0.5];
  if (typeof prop === 'object' && Array.isArray(prop.kf)) {
    const kf = prop.kf;
    const t = easeValue(u, prop.ease || 'linear');
    if (kf.length === 0) return [0.5, 0.5];
    if (t <= kf[0][0]) return [Number(kf[0][1][0]), Number(kf[0][1][1])];
    if (t >= kf[kf.length - 1][0]) {
      const last = kf[kf.length - 1][1];
      return [Number(last[0]), Number(last[1])];
    }
    for (let i = 0; i < kf.length - 1; i++) {
      const [t0, p0] = kf[i];
      const [t1, p1] = kf[i + 1];
      if (t >= t0 && t <= t1) {
        const seg = (t - t0) / Math.max(1e-5, t1 - t0);
        return [
          Number(p0[0]) + (Number(p1[0]) - Number(p0[0])) * seg,
          Number(p0[1]) + (Number(p1[1]) - Number(p0[1])) * seg,
        ];
      }
    }
  }
  return [0.5, 0.5];
}

function hexToRgb(hex) {
  const s = (hex || '#00B140').replace('#', '');
  if (s.length < 6) return [0, 177, 64];
  return [
    parseInt(s.slice(0, 2), 16) || 0,
    parseInt(s.slice(2, 4), 16) || 177,
    parseInt(s.slice(4, 6), 16) || 64,
  ];
}

export class PreviewEngine {
  constructor(canvasEl, callbacks = {}) {
    this.canvas = canvasEl;
    this.ctx = canvasEl.getContext('2d');
    this.onTimeUpdate = callbacks.onTimeUpdate || null;
    this.onPlayStateChange = callbacks.onPlayStateChange || null;
    this.onDragPosition = callbacks.onDragPosition || null;
    this.onSelectClipLine = callbacks.onSelectClipLine || null;
    this.onDragHoverText = callbacks.onDragHoverText || null;
    this.onVuLevel = callbacks.onVuLevel || null;
    this.onProxyReady = callbacks.onProxyReady || null;

    this.ir = null;
    this.currentTime = 0;
    this.duration = 0;
    this.isPlaying = false;
    this.playbackRate = 1.0;
    this.loop = false;
    this.muted = false;
    this.safeZones = false;

    this.videoPool = new Map(); // clip_id -> HTMLVideoElement
    this.imagePool = new Map(); // media_id -> HTMLImageElement
    this.audioPool = new Map(); // clip_id -> HTMLAudioElement
    this._proxyWatchers = new Map(); // media_id -> { label, ready, sawNotReady, timer, disposed }
    this.chromaCanvas = document.createElement('canvas');
    this.chromaCtx = this.chromaCanvas.getContext('2d', { willReadFrequently: true });

    this.hitTargets = [];
    this.selectedTarget = null;
    this.dragState = null;

    this._rafId = null;
    this._lastTickMs = 0;
    this._bindCanvasInteraction();
  }

  _bindCanvasInteraction() {
    const getCanvasNorm = (e) => {
      const rect = this.canvas.getBoundingClientRect();
      const nx = Math.max(0, Math.min(1, (e.clientX - rect.left) / Math.max(1, rect.width)));
      const ny = Math.max(0, Math.min(1, (e.clientY - rect.top) / Math.max(1, rect.height)));
      return [nx, ny];
    };

    this.canvas.addEventListener('pointerdown', (e) => {
      const [nx, ny] = getCanvasNorm(e);
      const px = nx * this.canvas.width;
      const py = ny * this.canvas.height;

      let hit = null;
      for (let i = this.hitTargets.length - 1; i >= 0; i--) {
        const h = this.hitTargets[i];
        if (px >= h.x && px <= h.x + h.w && py >= h.y && py <= h.y + h.h) {
          hit = h;
          break;
        }
      }

      if (!hit) {
        this.selectedTarget = null;
        if (this.onDragHoverText) this.onDragHoverText('');
        this.renderFrame(this.currentTime);
        return;
      }

      this.selectedTarget = { id: hit.id, kind: hit.kind, line: hit.line };
      if (this.onSelectClipLine && hit.line) this.onSelectClipLine(hit.line);
      this.dragState = {
        target: hit,
        startNx: nx,
        startNy: ny,
        origPosX: hit.posX,
        origPosY: hit.posY,
        curPosX: hit.posX,
        curPosY: hit.posY,
        moved: false,
      };
      this.canvas.setPointerCapture(e.pointerId);
      this.renderFrame(this.currentTime);
    });

    this.canvas.addEventListener('pointermove', (e) => {
      if (!this.dragState) return;
      const [nx, ny] = getCanvasNorm(e);
      const dx = nx - this.dragState.startNx;
      const dy = ny - this.dragState.startNy;
      if (Math.abs(dx) > 0.004 || Math.abs(dy) > 0.004) {
        this.dragState.moved = true;
      }
      this.dragState.curPosX = Math.max(0.04, Math.min(0.96, this.dragState.origPosX + dx));
      this.dragState.curPosY = Math.max(0.04, Math.min(0.96, this.dragState.origPosY + dy));
      if (this.onDragHoverText) {
        this.onDragHoverText(`拖拽定位 (${(this.dragState.curPosX * 100).toFixed(1)}%, ${(this.dragState.curPosY * 100).toFixed(1)}%)`);
      }
      this.renderFrame(this.currentTime);
    });

    const endDrag = () => {
      if (!this.dragState) return;
      const ds = this.dragState;
      this.dragState = null;
      if (ds.moved && ds.target.line && this.onDragPosition) {
        this.onDragPosition(ds.target.line, ds.curPosX * 100, ds.curPosY * 100);
      }
      if (this.onDragHoverText) this.onDragHoverText('');
    };
    this.canvas.addEventListener('pointerup', endDrag);
    this.canvas.addEventListener('pointercancel', endDrag);
  }

  setTimeline(ir) {
    this.ir = ir;
    this.duration = Number(ir?.duration || 0);
    if (this.currentTime > this.duration) {
      this.currentTime = Math.max(0, this.duration);
    }

    const projW = Number(ir?.project?.width || 1920);
    const projH = Number(ir?.project?.height || 1080);
    // Keep preview canvas sharp yet fast (~960px width scaled proportionally)
    const scaleDown = Math.min(1.0, 960 / Math.max(1, projW));
    this.canvas.width = Math.max(320, Math.round(projW * scaleDown));
    this.canvas.height = Math.max(180, Math.round(projH * scaleDown));

    this._syncMediaPools(ir);
    this.renderFrame(this.currentTime);
  }

  _syncMediaPools(ir) {
    const wantedVideoIds = new Set();
    const wantedAudioIds = new Set();

    for (const vc of ir?.video_clips || []) {
      if (!vc.media_id || vc.kind === 'solid') continue;
      if (vc.media_kind === 'image') {
        if (!this.imagePool.has(vc.media_id)) {
          const im = new Image();
          im.crossOrigin = 'anonymous';
          im.src = `/api/media/stream/${vc.media_id}`;
          im.onload = () => this.renderFrame(this.currentTime);
          this.imagePool.set(vc.media_id, im);
        }
      } else {
        wantedVideoIds.add(vc.id);
        let vid = this.videoPool.get(vc.id);
        const targetSrc = `/api/media/stream/${vc.media_id}?proxy=1`;
        if (!vid || vid._mediaId !== vc.media_id) {
          vid = document.createElement('video');
          vid._mediaId = vc.media_id;
          vid.src = targetSrc;
          vid.preload = 'auto';
          vid.muted = true; // Audio handled by audioPool cleanly
          vid.playsInline = true;
          vid.addEventListener('loadeddata', () => this.renderFrame(this.currentTime));
          vid.addEventListener('seeked', () => {
            if (!this.isPlaying) this.renderFrame(this.currentTime);
          });
          this.videoPool.set(vc.id, vid);
        }
      }
    }

    for (const [k, vid] of this.videoPool.entries()) {
      if (!wantedVideoIds.has(k)) {
        vid.pause();
        vid.removeAttribute('src');
        this.videoPool.delete(k);
      }
    }

    for (const ac of ir?.audio_clips || []) {
      if (!ac.media_id || ac.mute) continue;
      wantedAudioIds.add(ac.id);
      let aud = this.audioPool.get(ac.id);
      if (!aud || aud._mediaId !== ac.media_id) {
        aud = document.createElement('audio');
        aud._mediaId = ac.media_id;
        aud.src = `/api/media/stream/${ac.media_id}`;
        aud.preload = 'auto';
        aud.loop = Boolean(ac.loop);
        this.audioPool.set(ac.id, aud);
      }
    }

    for (const [k, aud] of this.audioPool.entries()) {
      if (!wantedAudioIds.has(k)) {
        aud.pause();
        aud.removeAttribute('src');
        this.audioPool.delete(k);
      }
    }

    this._syncProxyWatchers(ir);
  }

  _syncProxyWatchers(ir) {
    const activeIds = new Set();
    for (const m of ir?.media_used || []) {
      if (!m || !m.id || m.kind !== 'video') continue;
      const ext = String(m.ext || '').toLowerCase();
      const needs = (Number(m.width || 0) > 1280) || (Number(m.fps || 0) > 61) || !['.mp4', '.webm'].includes(ext);
      if (!needs) continue;
      activeIds.add(m.id);
      if (!this._proxyWatchers.has(m.id)) {
        const entry = {
          label: m.stem || m.name || m.id,
          ready: false,
          sawNotReady: false,
          timer: null,
          disposed: false,
        };
        this._proxyWatchers.set(m.id, entry);
        entry.timer = setTimeout(() => this._pollProxyStatus(m.id, entry), 600);
      }
    }

    for (const [mid, entry] of this._proxyWatchers.entries()) {
      if (!activeIds.has(mid)) {
        entry.disposed = true;
        if (entry.timer) clearTimeout(entry.timer);
        this._proxyWatchers.delete(mid);
      }
    }
  }

  async _pollProxyStatus(mediaId, entry) {
    if (entry.disposed || entry.ready) return;
    try {
      const resp = await fetch(`/api/media/proxy-status/${encodeURIComponent(mediaId)}`);
      if (!resp.ok || entry.disposed) return;
      const data = await resp.json();
      if (!data.needed) {
        entry.ready = true;
        return;
      }
      if (data.ready) {
        entry.ready = true;
        if (entry.sawNotReady) {
          this._hotSwapProxyVideos(mediaId, entry.label);
        }
        return;
      }
      entry.sawNotReady = true;
    } catch (_) {}
    if (!entry.disposed && !entry.ready) {
      entry.timer = setTimeout(() => this._pollProxyStatus(mediaId, entry), 2500);
    }
  }

  _hotSwapProxyVideos(mediaId, label) {
    let swapped = false;
    for (const vid of this.videoPool.values()) {
      if (vid._mediaId !== mediaId || vid._usingProxy) continue;
      vid._usingProxy = true;
      swapped = true;
      const wasPlaying = this.isPlaying;
      vid.pause();
      vid.src = `/api/media/stream/${encodeURIComponent(mediaId)}?proxy=1&p=1`;
      vid.load();
      vid.addEventListener('loadedmetadata', () => {
        this._syncVideoPositions(this.currentTime, true);
        if (wasPlaying && this.isPlaying) {
          this._syncVideoPositions(this.currentTime, false);
        }
        this.renderFrame(this.currentTime);
      }, { once: true });
    }
    if (swapped && this.onProxyReady) {
      this.onProxyReady(label);
    }
  }

  setSafeZones(enabled) {
    this.safeZones = Boolean(enabled);
    this.renderFrame(this.currentTime);
  }

  setMuted(muted) {
    this.muted = Boolean(muted);
    this._syncAudioPlayback(this.currentTime, this.isPlaying);
  }

  setPlaybackRate(rate) {
    this.playbackRate = Number(rate) || 1.0;
    this._syncAudioPlayback(this.currentTime, this.isPlaying);
  }

  setLoop(loop) {
    this.loop = Boolean(loop);
  }

  seekTo(t) {
    this.currentTime = Math.max(0, Math.min(this.duration || 0, Number(t) || 0));
    this._syncVideoPositions(this.currentTime, true);
    this._syncAudioPlayback(this.currentTime, this.isPlaying);
    this.renderFrame(this.currentTime);
    if (this.onTimeUpdate) this.onTimeUpdate(this.currentTime, this.duration);
  }

  play() {
    if (this.isPlaying) return;
    if (this.duration <= 0) return;
    if (this.currentTime >= this.duration - 0.02) {
      this.currentTime = 0;
    }
    this.isPlaying = true;
    this._lastTickMs = performance.now();
    if (this.onPlayStateChange) this.onPlayStateChange(true);
    this._syncVideoPositions(this.currentTime, true);
    this._syncAudioPlayback(this.currentTime, true);
    this._loopFrame();
  }

  pause() {
    if (!this.isPlaying) return;
    this.isPlaying = false;
    if (this._rafId) cancelAnimationFrame(this._rafId);
    this._rafId = null;
    for (const vid of this.videoPool.values()) vid.pause();
    for (const aud of this.audioPool.values()) aud.pause();
    if (this.onVuLevel) this.onVuLevel(0);
    if (this.onPlayStateChange) this.onPlayStateChange(false);
    this.renderFrame(this.currentTime);
  }

  togglePlay() {
    if (this.isPlaying) this.pause();
    else this.play();
  }

  _loopFrame() {
    if (!this.isPlaying) return;
    const now = performance.now();
    const dt = Math.min(0.1, (now - this._lastTickMs) / 1000.0) * this.playbackRate;
    this._lastTickMs = now;
    this.currentTime += dt;

    if (this.currentTime >= this.duration) {
      if (this.loop && this.duration > 0) {
        this.currentTime = 0;
        this._syncVideoPositions(0, true);
      } else {
        this.currentTime = this.duration;
        this.renderFrame(this.currentTime);
        if (this.onTimeUpdate) this.onTimeUpdate(this.currentTime, this.duration);
        this.pause();
        return;
      }
    }

    this._syncVideoPositions(this.currentTime, false);
    this._syncAudioPlayback(this.currentTime, true);
    this.renderFrame(this.currentTime);
    if (this.onTimeUpdate) this.onTimeUpdate(this.currentTime, this.duration);
    this._rafId = requestAnimationFrame(() => this._loopFrame());
  }

  _syncVideoPositions(t, forceSeek) {
    if (!this.ir) return;
    for (const vc of this.ir.video_clips || []) {
      const vid = this.videoPool.get(vc.id);
      if (!vid || vid.readyState < 1) continue;
      const active = t >= vc.timeline_start - 0.02 && t <= vc.timeline_end + 0.02;
      if (!active) {
        if (!vid.paused) vid.pause();
        continue;
      }
      const dur = Math.max(0.01, vc.timeline_end - vc.timeline_start);
      const speed = Number(vc.speed || 1.0);
      let targetSrc = vc.src_in + Math.max(0, t - vc.timeline_start) * speed;
      if (vc.reverse) targetSrc = Math.max(0, vc.src_out - (t - vc.timeline_start) * speed);
      if (vc.freeze) targetSrc = vc.src_in;
      targetSrc = Math.max(0, Math.min(vid.duration || targetSrc, targetSrc));

      if (forceSeek || !this.isPlaying || vc.freeze || vc.reverse) {
        if (Math.abs(vid.currentTime - targetSrc) > 0.05) {
          try { vid.currentTime = targetSrc; } catch (_) {}
        }
        if (this.isPlaying && !vc.freeze && !vc.reverse && vid.paused) {
          vid.playbackRate = Math.max(0.25, Math.min(4.0, speed * this.playbackRate));
          vid.play().catch(() => {});
        }
      } else {
        if (Math.abs(vid.currentTime - targetSrc) > 0.22) {
          try { vid.currentTime = targetSrc; } catch (_) {}
        }
        vid.playbackRate = Math.max(0.25, Math.min(4.0, speed * this.playbackRate));
        if (vid.paused) vid.play().catch(() => {});
      }
      void dur;
    }
  }

  _syncAudioPlayback(t, playing) {
    if (!this.ir) return;
    const acs = this.ir.audio_clips || [];
    const hasSolo = acs.some((a) => a.solo);
    const mainSpeaking = acs.some(
      (a) => !a.mute && (a.role === 'main' || a.role === 'voice') && t >= a.timeline_start && t <= a.timeline_end
    );
    let vuAcc = 0;

    for (const ac of acs) {
      const aud = this.audioPool.get(ac.id);
      if (!aud) continue;
      const audible = playing && !this.muted && !ac.mute && (!hasSolo || ac.solo) && t >= ac.timeline_start && t <= ac.timeline_end;
      if (!audible) {
        if (!aud.paused) aud.pause();
        continue;
      }

      const dur = Math.max(0.01, ac.timeline_end - ac.timeline_start);
      const localT = t - ac.timeline_start;
      const u = Math.max(0, Math.min(1, localT / dur));
      let db = Number(ac.vol_db || 0);
      if (Array.isArray(ac.vol_kf) && ac.vol_kf.length > 0) {
        db = evalScalarProp({ kf: ac.vol_kf, ease: 'linear' }, u, db);
      }
      if (ac.duck && mainSpeaking) {
        db += Number(ac.duck_db || -12);
      }
      let gain = Math.min(1.0, Math.pow(10, db / 20.0));
      if (ac.fade_in > 0 && localT < ac.fade_in) {
        gain *= Math.max(0, localT / ac.fade_in);
      }
      if (ac.fade_out > 0 && dur - localT < ac.fade_out) {
        gain *= Math.max(0, (dur - localT) / ac.fade_out);
      }
      aud.volume = Math.max(0, Math.min(1, gain));
      vuAcc = Math.max(vuAcc, aud.volume * 0.85);

      const speed = Number(ac.speed || 1.0);
      let targetSrc = ac.src_in + localT * speed;
      if (ac.loop && aud.duration > 0.1) {
        targetSrc = ac.src_in + ((localT * speed) % Math.max(0.1, aud.duration - ac.src_in));
      }
      if (Math.abs(aud.currentTime - targetSrc) > 0.28) {
        try { aud.currentTime = Math.max(0, targetSrc); } catch (_) {}
      }
      aud.playbackRate = Math.max(0.25, Math.min(4.0, speed * this.playbackRate));
      if (aud.paused) aud.play().catch(() => {});
    }

    if (this.onVuLevel) {
      this.onVuLevel(playing ? vuAcc : 0);
    }
  }

  _drawChromaKeyed(srcEl, w, h, ck) {
    this.chromaCanvas.width = w;
    this.chromaCanvas.height = h;
    this.chromaCtx.clearRect(0, 0, w, h);
    this.chromaCtx.drawImage(srcEl, 0, 0, w, h);
    const img = this.chromaCtx.getImageData(0, 0, w, h);
    const d = img.data;
    const [kr, kg, kb] = hexToRgb(ck.color);
    const sim = (Number(ck.sim || 0.25)) * 255 * 1.45;
    const bld = Math.max(8, (Number(ck.blend || 0.1)) * 255);
    for (let i = 0; i < d.length; i += 4) {
      const dist = Math.hypot(d[i] - kr, d[i + 1] - kg, d[i + 2] - kb);
      if (dist < sim) {
        d[i + 3] = 0;
      } else if (dist < sim + bld) {
        d[i + 3] = Math.round(d[i + 3] * ((dist - sim) / bld));
      }
    }
    this.chromaCtx.putImageData(img, 0, 0);
    return this.chromaCanvas;
  }

  renderFrame(t) {
    const ctx = this.ctx;
    const cw = this.canvas.width;
    const ch = this.canvas.height;
    this.hitTargets = [];

    const bgCol = this.ir?.project?.bg || '#140E09';
    ctx.fillStyle = bgCol;
    ctx.fillRect(0, 0, cw, ch);

    if (!this.ir) {
      this._drawEmptyStage(ctx, cw, ch);
      return;
    }

    const activeAdj = (this.ir.adjustments || []).filter((a) => t >= a.timeline_start && t <= a.timeline_end);
    const vclips = (this.ir.video_clips || [])
      .filter((c) => t >= c.timeline_start && t <= c.timeline_end)
      .sort((a, b) => (a.z - b.z) || (a.timeline_start - b.timeline_start));

    for (const vc of vclips) {
      const dur = Math.max(0.01, vc.timeline_end - vc.timeline_start);
      const u = Math.max(0, Math.min(1, (t - vc.timeline_start) / dur));
      let [px, py] = evalPosProp(vc.pos, u);
      if (this.dragState && this.dragState.target.id === vc.id) {
        px = this.dragState.curPosX;
        py = this.dragState.curPosY;
      }
      const sc = evalScalarProp(vc.scale, u, 1.0);
      const rot = evalScalarProp(vc.rot, u, 0.0);
      let op = evalScalarProp(vc.opacity, u, 1.0);

      if (vc.transition_in && vc.transition_in.duration > 0) {
        const localT = t - vc.timeline_start;
        if (localT < vc.transition_in.duration) {
          op *= Math.max(0, Math.min(1, localT / vc.transition_in.duration));
        }
      }

      // Compute combined CSS filter from clip + adjustments
      const col = { ...(vc.color || {}) };
      const ef = { ...(vc.effect || {}) };
      let letterbox = Number(vc.letterbox || 0);
      for (const adj of activeAdj) {
        if (adj.color) {
          col.brightness = (col.brightness || 0) + (adj.color.brightness || 0);
          col.contrast = (col.contrast || 1) * (adj.color.contrast || 1);
          col.sat = (col.sat || 1) * (adj.color.sat || 1);
          col.vignette = Math.max(col.vignette || 0, adj.color.vignette || 0);
        }
        if (adj.effect) {
          ef.blur = Math.max(ef.blur || 0, adj.effect.blur || 0);
          ef.bw = ef.bw || adj.effect.bw;
          ef.invert = ef.invert || adj.effect.invert;
        }
        if (adj.letterbox > 0) letterbox = adj.letterbox;
      }

      const filterParts = [];
      const br = 1 + (col.brightness || 0);
      if (Math.abs(br - 1) > 0.01) filterParts.push(`brightness(${br.toFixed(2)})`);
      if (Math.abs((col.contrast || 1) - 1) > 0.01) filterParts.push(`contrast(${Number(col.contrast).toFixed(2)})`);
      const sat = ef.bw ? 0 : (col.sat ?? 1);
      if (Math.abs(sat - 1) > 0.01) filterParts.push(`saturate(${Number(sat).toFixed(2)})`);
      if ((ef.blur || 0) > 0.1) filterParts.push(`blur(${(ef.blur * (cw / 1920)).toFixed(1)}px)`);
      if (ef.invert) filterParts.push('invert(1)');

      ctx.save();
      ctx.globalAlpha = Math.max(0, Math.min(1, op));
      const blendMap = { normal: 'source-over', screen: 'screen', multiply: 'multiply', overlay: 'overlay', add: 'lighter' };
      ctx.globalCompositeOperation = blendMap[vc.blend] || 'source-over';
      ctx.filter = filterParts.length ? filterParts.join(' ') : 'none';

      let drawW = cw;
      let drawH = ch;
      let srcEl = null;

      if (vc.kind === 'solid') {
        drawW = cw * sc;
        drawH = ch * sc;
      } else if (vc.media_kind === 'image') {
        const im = this.imagePool.get(vc.media_id);
        if (im && im.complete && im.naturalWidth > 0) {
          srcEl = im;
          const fit = Math.min(cw / im.naturalWidth, ch / im.naturalHeight);
          drawW = im.naturalWidth * fit * sc;
          drawH = im.naturalHeight * fit * sc;
        }
      } else {
        const vid = this.videoPool.get(vc.id);
        if (vid && vid.readyState >= 2 && vid.videoWidth > 0) {
          srcEl = vid;
          const fit = Math.min(cw / vid.videoWidth, ch / vid.videoHeight);
          drawW = vid.videoWidth * fit * sc;
          drawH = vid.videoHeight * fit * sc;
        }
      }

      const cx = px * cw;
      const cy = py * ch;
      ctx.translate(cx, cy);
      if (rot) ctx.rotate((rot * Math.PI) / 180);
      ctx.scale(vc.flip_h ? -1 : 1, vc.flip_v ? -1 : 1);

      if (vc.mask) {
        const m = vc.mask;
        ctx.beginPath();
        if (m.shape === 'circle') {
          ctx.arc(0, 0, Math.min(drawW, drawH) * 0.48, 0, Math.PI * 2);
        } else {
          const rad = Math.min(drawW, drawH) * 0.4, r = Math.min(rad, Number(m.radius || 14) * (cw / 1920));
          ctx.roundRect(-drawW / 2, -drawH / 2, drawW, drawH, r);
        }
        ctx.clip();
      }

      if (vc.kind === 'solid') {
        ctx.fillStyle = vc.bg_color || bgCol;
        ctx.fillRect(-drawW / 2, -drawH / 2, drawW, drawH);
      } else if (srcEl) {
        let finalDrawable = srcEl;
        if (vc.chromakey) {
          const ckW = Math.min(480, Math.round(drawW));
          const ckH = Math.max(2, Math.round(ckW * (drawH / Math.max(1, drawW))));
          finalDrawable = this._drawChromaKeyed(srcEl, ckW, ckH, vc.chromakey);
        }
        ctx.drawImage(finalDrawable, -drawW / 2, -drawH / 2, drawW, drawH);
      } else {
        ctx.fillStyle = '#241B13';
        ctx.fillRect(-drawW / 2, -drawH / 2, drawW, drawH);
      }
      ctx.restore();

      if ((col.vignette || 0) > 0.01) {
        const g = ctx.createRadialGradient(cw / 2, ch / 2, cw * 0.25, cw / 2, ch / 2, cw * 0.72);
        g.addColorStop(0, 'rgba(14,10,6,0)');
        g.addColorStop(1, `rgba(14,10,6,${Math.min(0.85, col.vignette * 1.4).toFixed(2)})`);
        ctx.fillStyle = g;
        ctx.fillRect(0, 0, cw, ch);
      }

      if (letterbox > 1.0) {
        const tarH = cw / letterbox;
        if (tarH < ch - 4) {
          const bar = (ch - tarH) / 2;
          ctx.fillStyle = '#0E0A06';
          ctx.fillRect(0, 0, cw, bar);
          ctx.fillRect(0, ch - bar, cw, bar);
        }
      }

      if (vc.z > 0) {
        this.hitTargets.push({
          id: vc.id,
          kind: 'video',
          line: vc.source_line,
          x: cx - drawW / 2,
          y: cy - drawH / 2,
          w: drawW,
          h: drawH,
          posX: px,
          posY: py,
        });
      }
    }

    // Subtitles & Titles
    const subs = (this.ir.subtitles || []).filter((s) => t >= s.timeline_start && t <= s.timeline_end);
    const scaleRatio = cw / Math.max(1, Number(this.ir.project?.width || 1920));
    for (const sub of subs) {
      const dur = Math.max(0.05, sub.timeline_end - sub.timeline_start);
      const localT = t - sub.timeline_start;
      const u = Math.max(0, Math.min(1, localT / dur));
      let [px, py] = evalPosProp(sub.pos, u);
      if (this.dragState && this.dragState.target.id === sub.id) {
        px = this.dragState.curPosX;
        py = this.dragState.curPosY;
      }
      let op = evalScalarProp(sub.opacity, u, 1.0);
      let dyPx = 0;
      let dxPx = 0;
      let txt = String(sub.text || '');

      if (sub.anim === 'fade_up' && localT < 0.28) {
        const p = localT / 0.28;
        op *= p;
        dyPx = (1 - p) * 18 * scaleRatio;
      } else if (sub.anim === 'slide_left' && localT < 0.28) {
        const p = localT / 0.28;
        op *= p;
        dxPx = (1 - p) * 44 * scaleRatio;
      } else if (sub.anim === 'typewriter' && localT < dur * 0.65) {
        const chars = Math.max(1, Math.round(txt.length * (localT / Math.max(0.1, dur * 0.65))));
        txt = txt.slice(0, chars);
      } else if (sub.anim === 'fade' && !sub.opacity?.kf) {
        if (localT < 0.18) op *= localT / 0.18;
        if (dur - localT < 0.15) op *= (dur - localT) / 0.15;
      }

      const fontSize = Math.max(11, Math.round(Number(sub.size || 46) * scaleRatio));
      const fontName = sub.font || 'Noto Serif SC';
      ctx.save();
      ctx.globalAlpha = Math.max(0, Math.min(1, op));
      ctx.font = `600 ${fontSize}px "${fontName}", "Noto Serif SC", Georgia, serif`;
      ctx.textAlign = 'center';
      ctx.textBaseline = 'middle';

      const lines = txt.split('\n');
      const lh = fontSize * 1.28;
      const maxW = Math.max(40, ...lines.map((ln) => ctx.measureText(ln).width));
      const boxW = maxW + fontSize * 0.9;
      const boxH = lines.length * lh + fontSize * 0.45;
      const cx = px * cw + dxPx;
      const cy = py * ch + dyPx;

      const bgStr = String(sub.bg || 'none').trim().toLowerCase();
      if (bgStr && bgStr !== 'none' && bgStr !== 'transparent') {
        ctx.fillStyle = sub.bg;
        ctx.beginPath();
        ctx.roundRect(cx - boxW / 2, cy - boxH / 2, boxW, boxH, 5);
        ctx.fill();
      }

      lines.forEach((ln, idx) => {
        const ly = cy + (idx - (lines.length - 1) / 2) * lh;
        if (Number(sub.stroke || 0) > 0) {
          ctx.lineWidth = Math.max(1, Number(sub.stroke) * scaleRatio * 1.4);
          ctx.strokeStyle = sub.stroke_color || '#140E09';
          ctx.strokeText(ln, cx, ly);
        }
        ctx.fillStyle = sub.color || '#F4EEE1';
        ctx.fillText(ln, cx, ly);
      });
      ctx.restore();

      this.hitTargets.push({
        id: sub.id,
        kind: 'sub',
        line: sub.source_line,
        x: cx - boxW / 2,
        y: cy - boxH / 2,
        w: boxW,
        h: boxH,
        posX: px,
        posY: py,
      });
    }

    // Safe Zones & Selection Box
    if (this.safeZones) {
      ctx.save();
      ctx.strokeStyle = 'rgba(197, 162, 103, 0.32)';
      ctx.lineWidth = 1;
      ctx.setLineDash([5, 5]);
      ctx.strokeRect(cw * 0.05, ch * 0.05, cw * 0.9, ch * 0.9);
      ctx.strokeRect(cw * 0.1, ch * 0.1, cw * 0.8, ch * 0.8);
      ctx.beginPath();
      ctx.moveTo(cw / 3, 0); ctx.lineTo(cw / 3, ch);
      ctx.moveTo((cw * 2) / 3, 0); ctx.lineTo((cw * 2) / 3, ch);
      ctx.moveTo(0, ch / 3); ctx.lineTo(cw, ch / 3);
      ctx.moveTo(0, (ch * 2) / 3); ctx.lineTo(cw, (ch * 2) / 3);
      ctx.stroke();
      ctx.restore();
    }

    if (this.selectedTarget) {
      const hit = this.hitTargets.find((h) => h.id === this.selectedTarget.id);
      if (hit) {
        ctx.save();
        ctx.strokeStyle = '#DFBE82';
        ctx.lineWidth = 1.5;
        ctx.setLineDash([4, 3]);
        ctx.strokeRect(hit.x - 3, hit.y - 3, hit.w + 6, hit.h + 6);
        ctx.restore();
      }
    }
  }

  _drawEmptyStage(ctx, cw, ch) {
    ctx.save();
    ctx.strokeStyle = 'rgba(197, 162, 103, 0.14)';
    ctx.lineWidth = 1;
    ctx.beginPath();
    ctx.arc(cw / 2, ch / 2, Math.min(cw, ch) * 0.24, 0, Math.PI * 2);
    ctx.stroke();
    ctx.fillStyle = 'rgba(215, 195, 158, 0.45)';
    ctx.font = '500 18px "Cinzel", "Noto Serif SC", Georgia, serif';
    ctx.textAlign = 'center';
    ctx.fillText('LOGOCUT · MONITOR', cw / 2, ch / 2 - 8);
    ctx.font = '500 13px "Noto Serif SC", Georgia, serif';
    ctx.fillStyle = 'rgba(215, 195, 158, 0.34)';
    ctx.fillText('导入素材夹或点击「导入模板」开始剪辑', cw / 2, ch / 2 + 18);
    ctx.restore();
  }
}
