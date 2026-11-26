/**
 * Interactive HiDPI Mini Timeline with Visual Filmstrip Thumbnails & Audio Waveforms.
 * - Draws continuous filmstrip frame thumbnails along V1/V2 video tracks (look at frames to cut!)
 * - Hover anywhere on timeline to preview the matching filmstrip frame + exact timecode
 * - Supports 1..240 px/s zoom (fits 9-minute 4K footage effortlessly), BPM ticks, diamond MARK pins
 * - Click clip -> jump code editor to source_line; I/O/C/M/T shortcuts -> write/copy timestamps
 */

function readThemeVar(name, fallback) {
  const val = getComputedStyle(document.documentElement).getPropertyValue(name).trim();
  return val || fallback;
}

export function formatShortTime(sec) {
  const s = Math.max(0, Number(sec) || 0);
  const m = Math.floor(s / 60);
  const rem = (s - m * 60).toFixed(2).padStart(5, '0');
  return `${m}:${rem}`;
}

export class MiniTimeline {
  constructor(canvasEl, callbacks = {}) {
    this.canvas = canvasEl;
    this.ctx = canvasEl.getContext('2d');
    this.onSeek = callbacks.onSeek || null;
    this.onSelectClip = callbacks.onSelectClip || null;
    this.onHoverFrame = callbacks.onHoverFrame || null;
    this.onZoomChange = callbacks.onZoomChange || null;

    this.ir = null;
    this.currentTime = 0;
    this.duration = 10;
    this.pxPerSec = 45;
    this.scrollX = 0;
    this._lastDurationFitted = 0;

    this.inPoint = null;
    this.outPoint = null;
    this.selectedClipId = null;

    this.waveformCache = new Map();  // media_id -> peaks[]
    this.filmstripCache = new Map(); // media_id -> { img, loaded, dur }
    this.mediaDurMap = new Map();    // media_id -> duration
    this.clipBoxes = [];
    this.scrubbing = false;
    this.hoverX = null;

    this._resizeObserver = new ResizeObserver(() => this.resize());
    this._resizeObserver.observe(this.canvas.parentElement || this.canvas);
    this._bindEvents();
    this.resize();
  }

  resize() {
    const host = this.canvas.parentElement;
    if (!host) return;
    const dpr = Math.min(2, window.devicePixelRatio || 1);
    const w = Math.max(200, host.clientWidth);
    const h = Math.max(100, host.clientHeight);
    this.canvas.width = Math.round(w * dpr);
    this.canvas.height = Math.round(h * dpr);
    this.ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
    this.draw();
  }

  setZoom(pxPerSec) {
    this.pxPerSec = Math.max(1, Math.min(280, Number(pxPerSec) || 45));
    this.draw();
  }

  setTimeline(ir) {
    this.ir = ir;
    const newDur = Math.max(1.0, Number(ir?.duration || 0));
    this.duration = newDur;

    this.mediaDurMap.clear();
    for (const m of ir?.media_used || []) {
      if (m.id) this.mediaDurMap.set(m.id, Number(m.duration || 0));
    }

    // Auto-fit zoom cleanly when duration jumps dramatically (e.g., loading a 9-minute clip)
    if (ir && Math.abs(newDur - this._lastDurationFitted) > Math.max(15, this._lastDurationFitted * 0.6)) {
      const availW = Math.max(260, (this.canvas.clientWidth || 700) - 68);
      const fitPx = Math.max(1.2, Math.min(90, availW / Math.max(2, newDur)));
      this.pxPerSec = fitPx;
      this.scrollX = 0;
      this._lastDurationFitted = newDur;
      if (this.onZoomChange) this.onZoomChange(Math.round(fitPx));
    }

    this._prefetchWaveforms(ir);
    this._prefetchFilmstrips(ir);
    this.draw();
  }

  setTime(t) {
    this.currentTime = Math.max(0, Number(t) || 0);
    const w = this.canvas.clientWidth || 600;
    const padLeft = 48;
    const px = padLeft + this.currentTime * this.pxPerSec - this.scrollX;
    if (px > w - 26) {
      this.scrollX = Math.max(0, this.currentTime * this.pxPerSec - (w - padLeft) * 0.7);
    } else if (px < padLeft && this.scrollX > 0) {
      this.scrollX = Math.max(0, this.currentTime * this.pxPerSec - 40);
    }
    this.draw();
  }

  setInPoint(t) {
    this.inPoint = Math.max(0, Number(t ?? this.currentTime));
    if (this.outPoint !== null && this.outPoint < this.inPoint) {
      this.outPoint = null;
    }
    this.draw();
  }

  setOutPoint(t) {
    this.outPoint = Math.max(0, Number(t ?? this.currentTime));
    if (this.inPoint !== null && this.outPoint < this.inPoint) {
      const tmp = this.inPoint;
      this.inPoint = this.outPoint;
      this.outPoint = tmp;
    }
    this.draw();
  }

  clearInOut() {
    this.inPoint = null;
    this.outPoint = null;
    this.draw();
  }

  /** Return `in..out` if both In/Out are set, otherwise single `M:SS.ss` timecode */
  getSmartTimeText(fallbackTime) {
    if (this.inPoint !== null && this.outPoint !== null && this.outPoint > this.inPoint + 0.01) {
      return `${formatShortTime(this.inPoint)}..${formatShortTime(this.outPoint)}`;
    }
    return formatShortTime(fallbackTime ?? this.currentTime);
  }

  getCutMapping() {
    if (!this.ir || !this.ir.video_clips?.length) return null;
    const t0 = this.inPoint !== null && this.outPoint !== null ? this.inPoint : this.currentTime;
    const t1 = this.inPoint !== null && this.outPoint !== null ? this.outPoint : Math.min(this.duration, this.currentTime + 1.0);
    const mid = (t0 + t1) * 0.5;

    const hit = this.ir.video_clips.find(
      (c) => c.kind === 'media' && c.track === 'V1' && mid >= c.timeline_start && mid <= c.timeline_end
    ) || this.ir.video_clips.find((c) => c.kind === 'media' && mid >= c.timeline_start && mid <= c.timeline_end);

    if (!hit || !hit.source_line) return null;
    const speed = Number(hit.speed || 1.0);
    const clamped0 = Math.max(hit.timeline_start, Math.min(hit.timeline_end, t0));
    const clamped1 = Math.max(clamped0 + 0.1, Math.min(hit.timeline_end, t1));
    const srcStart = hit.src_in + (clamped0 - hit.timeline_start) * speed;
    const srcEnd = hit.src_in + (clamped1 - hit.timeline_start) * speed;
    return {
      line: hit.source_line,
      srcStart,
      srcEnd,
      clipName: hit.name,
    };
  }

  _prefetchFilmstrips(ir) {
    if (!ir?.video_clips) return;
    const seen = new Set();
    for (const vc of ir.video_clips) {
      if (!vc.media_id || vc.kind === 'solid' || seen.has(vc.media_id)) continue;
      seen.add(vc.media_id);
      if (this.filmstripCache.has(vc.media_id)) continue;
      const entry = { img: new Image(), loaded: false };
      this.filmstripCache.set(vc.media_id, entry);
      entry.img.crossOrigin = 'anonymous';
      entry.img.onload = () => {
        entry.loaded = true;
        this.draw();
      };
      entry.img.src = `/api/media/filmstrip/${encodeURIComponent(vc.media_id)}`;
    }
  }

  async _prefetchWaveforms(ir) {
    if (!ir?.audio_clips) return;
    const seen = new Set();
    for (const ac of ir.audio_clips) {
      if (!ac.media_id || seen.has(ac.media_id) || this.waveformCache.has(ac.media_id)) continue;
      seen.add(ac.media_id);
      this.waveformCache.set(ac.media_id, []);
      try {
        const resp = await fetch(`/api/media/waveform/${ac.media_id}?samples=360`);
        if (resp.ok) {
          const data = await resp.json();
          if (Array.isArray(data.peaks)) {
            this.waveformCache.set(ac.media_id, data.peaks);
            this.draw();
          }
        }
      } catch (_) {}
    }
  }

  _findVisualClipAtTime(t) {
    if (!this.ir?.video_clips) return null;
    const hits = this.ir.video_clips
      .filter((c) => c.kind === 'media' && c.media_id && t >= c.timeline_start && t <= c.timeline_end)
      .sort((a, b) => (b.z || 0) - (a.z || 0));
    return hits[0] || null;
  }

  _emitHoverPreview(e) {
    if (!this.onHoverFrame || !this.ir) return;
    const rect = this.canvas.getBoundingClientRect();
    const x = e.clientX - rect.left;
    const padLeft = 48;
    if (x < padLeft || x > rect.width) {
      this.hoverX = null;
      this.onHoverFrame({ show: false });
      return;
    }
    this.hoverX = x;
    const t = Math.max(0, Math.min(this.duration, (x - padLeft + this.scrollX) / this.pxPerSec));
    const vc = this._findVisualClipAtTime(t);
    let filmstripImg = null;
    let srcNorm = 0;
    if (vc) {
      const fs = this.filmstripCache.get(vc.media_id);
      if (fs && fs.loaded) {
        filmstripImg = fs.img;
        const speed = Number(vc.speed || 1.0);
        const srcT = vc.src_in + Math.max(0, t - vc.timeline_start) * speed;
        const mDur = Math.max(0.1, this.mediaDurMap.get(vc.media_id) || vc.src_out || 1);
        srcNorm = Math.max(0, Math.min(0.999, srcT / mDur));
      }
    }
    this.onHoverFrame({
      show: true,
      clientX: e.clientX,
      topY: rect.top,
      time: t,
      timeText: formatShortTime(t),
      img: filmstripImg,
      srcNorm,
    });
    this.draw();
  }

  _bindEvents() {
    const padLeft = 48;
    const xToTime = (clientX) => {
      const rect = this.canvas.getBoundingClientRect();
      const x = clientX - rect.left - padLeft + this.scrollX;
      return Math.max(0, Math.min(this.duration, x / this.pxPerSec));
    };

    this.canvas.addEventListener('pointerdown', (e) => {
      const rect = this.canvas.getBoundingClientRect();
      const x = e.clientX - rect.left;
      const y = e.clientY - rect.top;

      if (y > 24) {
        const hit = this.clipBoxes.find((b) => x >= b.x && x <= b.x + b.w && y >= b.y && y <= b.y + b.h);
        if (hit) {
          this.selectedClipId = hit.clip.id;
          if (this.onSelectClip && hit.clip.source_line) {
            this.onSelectClip(hit.clip);
          }
        }
      }

      this.scrubbing = true;
      this.canvas.setPointerCapture(e.pointerId);
      const t = xToTime(e.clientX);
      this.setTime(t);
      if (this.onSeek) this.onSeek(t);
    });

    this.canvas.addEventListener('pointermove', (e) => {
      this._emitHoverPreview(e);
      if (!this.scrubbing) return;
      const t = xToTime(e.clientX);
      this.setTime(t);
      if (this.onSeek) this.onSeek(t);
    });

    this.canvas.addEventListener('pointerleave', () => {
      this.hoverX = null;
      if (this.onHoverFrame) this.onHoverFrame({ show: false });
      this.draw();
    });

    const stopScrub = () => { this.scrubbing = false; };
    this.canvas.addEventListener('pointerup', stopScrub);
    this.canvas.addEventListener('pointercancel', stopScrub);

    this.canvas.addEventListener('wheel', (e) => {
      e.preventDefault();
      if (e.ctrlKey) {
        const factor = e.deltaY < 0 ? 1.18 : 0.84;
        const next = Math.max(1, Math.min(240, this.pxPerSec * factor));
        this.setZoom(next);
        if (this.onZoomChange) this.onZoomChange(Math.round(next));
      } else {
        const delta = Math.abs(e.deltaX) > Math.abs(e.deltaY) ? e.deltaX : e.deltaY;
        const maxScroll = Math.max(0, this.duration * this.pxPerSec - 200);
        this.scrollX = Math.max(0, Math.min(maxScroll, this.scrollX + delta * 0.7));
        this.draw();
      }
    }, { passive: false });
  }

  _drawFilmstripInBox(ctx, item, drawX, y0, drawW, boxH, cx0, cx1) {
    const fs = this.filmstripCache.get(item.media_id);
    if (!fs || !fs.loaded || !fs.img.naturalWidth || !fs.img.naturalHeight) return false;
    const img = fs.img;
    const tileAspect = 96 / 54;
    const tileW = Math.max(24, Math.round(boxH * tileAspect));
    const mDur = Math.max(0.1, this.mediaDurMap.get(item.media_id) || item.src_out || 1);
    const clipSpanPx = Math.max(1, cx1 - cx0);
    const speed = Number(item.speed || 1.0);
    const numTilesInImg = Math.max(1, Math.round(img.naturalWidth / 96));
    const imgTileW = img.naturalWidth / numTilesInImg;

    ctx.save();
    ctx.beginPath();
    ctx.roundRect(drawX, y0, drawW, boxH, 3);
    ctx.clip();

    for (let tx = drawX; tx < drawX + drawW; tx += tileW) {
      const tileCenterPx = tx + tileW * 0.5;
      const fracInClip = Math.max(0, Math.min(1, (tileCenterPx - cx0) / clipSpanPx));
      const clipLocalDur = Math.max(0.05, item.timeline_end - item.timeline_start);
      const srcT = item.src_in + fracInClip * clipLocalDur * speed;
      const norm = Math.max(0, Math.min(0.999, srcT / mDur));
      const tileIdx = Math.min(numTilesInImg - 1, Math.floor(norm * numTilesInImg));
      const sx = tileIdx * imgTileW;
      ctx.drawImage(img, sx, 0, imgTileW, img.naturalHeight, tx, y0, tileW + 1, boxH);
    }

    // Subtle dark scrim on bottom strip so clip name remains crystal clear
    ctx.fillStyle = 'rgba(20, 14, 9, 0.52)';
    ctx.fillRect(drawX, y0 + boxH - 16, drawW, 16);
    ctx.restore();
    return true;
  }

  draw() {
    const ctx = this.ctx;
    const w = this.canvas.clientWidth || 600;
    const h = this.canvas.clientHeight || 160;
    const padLeft = 48;
    const rulerH = 24;

    const wellBg = readThemeVar('--well-bg', '#C6B18D');
    const sheetBg = readThemeVar('--sheet-bg', '#DBCAB0');
    const ruleCol = readThemeVar('--rule-outer', '#9A805A');
    const inkPrimary = readThemeVar('--ink-primary', '#241911');
    const inkMuted = readThemeVar('--ink-muted', '#6B533B');
    const brass = readThemeVar('--brass', '#8E6E3E');
    const brassBright = readThemeVar('--brass-bright', '#C5A267');
    const cV1 = readThemeVar('--track-v1', '#4B3521');
    const cV2 = readThemeVar('--track-v2', '#3B4B2B');
    const cAud = readThemeVar('--track-audio', '#6B4B1E');
    const cSub = readThemeVar('--track-sub', '#6E522A');
    const cAdj = readThemeVar('--track-adj', '#5E3320');

    ctx.clearRect(0, 0, w, h);
    ctx.fillStyle = wellBg;
    ctx.fillRect(0, 0, w, h);

    // Ruler background
    ctx.fillStyle = sheetBg;
    ctx.fillRect(0, 0, w, rulerH);
    ctx.strokeStyle = ruleCol;
    ctx.lineWidth = 1;
    ctx.beginPath();
    ctx.moveTo(0, rulerH);
    ctx.lineTo(w, rulerH);
    ctx.stroke();

    // Adaptive ruler tick intervals (handles 1s short clips AND 10-minute 4K videos!)
    const targetTickPx = 74;
    const rawSec = targetTickPx / Math.max(0.5, this.pxPerSec);
    const niceSteps = [0.2, 0.5, 1, 2, 5, 10, 15, 30, 60, 120, 300];
    const stepSec = niceSteps.find((st) => st >= rawSec) || 300;
    const startSec = Math.max(0, Math.floor(this.scrollX / this.pxPerSec / stepSec) * stepSec);
    const endSec = Math.min(this.duration + stepSec, (this.scrollX + w) / this.pxPerSec + stepSec);

    ctx.font = '500 12px "Cormorant Garamond", "Noto Serif SC", Georgia, serif';
    ctx.textAlign = 'left';
    ctx.textBaseline = 'top';
    for (let s = startSec; s <= endSec; s += stepSec) {
      const x = padLeft + s * this.pxPerSec - this.scrollX;
      if (x < padLeft || x > w) continue;
      ctx.strokeStyle = ruleCol;
      ctx.beginPath();
      ctx.moveTo(x, rulerH - 7);
      ctx.lineTo(x, rulerH);
      ctx.stroke();
      ctx.fillStyle = inkMuted;
      const label = s >= 60
        ? `${Math.floor(s / 60)}:${String(Math.floor(s % 60)).padStart(2, '0')}`
        : `${s.toFixed(stepSec < 1 ? 1 : 0)}s`;
      ctx.fillText(label, x + 3, 4);
    }

    // BPM Beat notches
    const bpm = Number(this.ir?.project?.bpm || 0);
    if (bpm >= 40 && this.pxPerSec >= 24) {
      const beatSec = 60 / bpm;
      const offset = Number(this.ir?.project?.bpm_offset || 0);
      ctx.fillStyle = 'rgba(142, 110, 62, 0.45)';
      for (let bt = offset; bt <= Math.min(this.duration, endSec); bt += beatSec) {
        const bx = padLeft + bt * this.pxPerSec - this.scrollX;
        if (bx < padLeft || bx > w) continue;
        ctx.fillRect(bx - 0.5, rulerH - 3, 1, 3);
      }
    }

    // Weighted lane layout: give V1 a tall filmstrip lane!
    const lanes = [
      { key: 'S1', label: '字幕', color: cSub, weight: 0.14, items: this.ir?.subtitles || [] },
      { key: 'V2', label: '叠画', color: cV2, weight: 0.17, isVideo: true, items: (this.ir?.video_clips || []).filter((c) => c.z > 0) },
      { key: 'V1', label: '主视', color: cV1, weight: 0.36, isVideo: true, items: (this.ir?.video_clips || []).filter((c) => (c.z || 0) === 0) },
      { key: 'A1', label: '主音', color: cAud, weight: 0.19, isAudio: true, items: (this.ir?.audio_clips || []).filter((a) => a.role !== 'bgm') },
      { key: 'BGM', label: '配乐', color: cAdj, weight: 0.14, isAudio: true, items: (this.ir?.audio_clips || []).filter((a) => a.role === 'bgm') },
    ];

    const bodyH = Math.max(80, h - rulerH - 4);
    let curY = rulerH + 2;
    this.clipBoxes = [];

    lanes.forEach((lane) => {
      const laneH = Math.max(16, Math.floor(bodyH * lane.weight));
      const y0 = curY;
      const boxH = Math.max(12, laneH - 4);
      curY += laneH;

      // Left gutter track label
      ctx.fillStyle = sheetBg;
      ctx.fillRect(0, y0 - 1, padLeft, laneH);
      ctx.fillStyle = inkMuted;
      ctx.font = '600 12px "Noto Serif SC", Georgia, serif';
      ctx.textAlign = 'center';
      ctx.textBaseline = 'middle';
      ctx.fillText(lane.label, padLeft / 2, y0 + boxH / 2);

      ctx.strokeStyle = 'rgba(142, 110, 62, 0.2)';
      ctx.beginPath();
      ctx.moveTo(padLeft, y0 + laneH - 1);
      ctx.lineTo(w, y0 + laneH - 1);
      ctx.stroke();

      for (const item of lane.items) {
        const cx0 = padLeft + item.timeline_start * this.pxPerSec - this.scrollX;
        const cx1 = padLeft + item.timeline_end * this.pxPerSec - this.scrollX;
        if (cx1 < padLeft || cx0 > w) continue;
        const drawX = Math.max(padLeft, cx0);
        const drawW = Math.max(4, Math.min(w, cx1) - drawX);

        ctx.save();
        ctx.fillStyle = lane.color;
        ctx.globalAlpha = item.mute ? 0.35 : 0.9;
        ctx.beginPath();
        ctx.roundRect(drawX, y0, drawW, boxH, 3);
        ctx.fill();

        let drewStrip = false;
        if (lane.isVideo && item.kind === 'media' && item.media_id && boxH >= 20 && drawW >= 18) {
          drewStrip = this._drawFilmstripInBox(ctx, item, drawX, y0, drawW, boxH, cx0, cx1);
        }

        if (lane.isAudio && item.media_id && drawW > 14) {
          const peaks = this.waveformCache.get(item.media_id);
          if (peaks && peaks.length > 0) {
            ctx.fillStyle = 'rgba(239, 227, 206, 0.55)';
            const bars = Math.min(peaks.length, Math.floor(drawW / 2));
            for (let b = 0; b < bars; b++) {
              const pk = peaks[Math.floor((b / bars) * peaks.length)] || 0.1;
              const bh = Math.max(2, pk * (boxH - 4));
              ctx.fillRect(drawX + b * 2, y0 + (boxH - bh) / 2, 1.3, bh);
            }
          }
        }

        const isSel = this.selectedClipId === item.id;
        ctx.strokeStyle = isSel ? brassBright : 'rgba(229, 213, 184, 0.42)';
        ctx.lineWidth = isSel ? 1.8 : 0.9;
        ctx.beginPath();
        ctx.roundRect(drawX, y0, drawW, boxH, 3);
        ctx.stroke();

        if (drawW > 28) {
          ctx.fillStyle = '#EFE3CE';
          ctx.font = '500 12px "Cormorant Garamond", "Noto Serif SC", Georgia, serif';
          ctx.textAlign = 'left';
          ctx.textBaseline = drewStrip ? 'bottom' : 'middle';
          const lbl = item.text || item.name || item.kind || '';
          ctx.beginPath();
          ctx.rect(drawX + 3, y0, drawW - 6, boxH);
          ctx.clip();
          ctx.fillText(lbl, drawX + 5, drewStrip ? y0 + boxH - 2 : y0 + boxH / 2);
        }
        ctx.restore();

        this.clipBoxes.push({ clip: item, x: drawX, y: y0, w: drawW, h: boxH });
      }
    });

    // Left gutter vertical divider
    ctx.strokeStyle = ruleCol;
    ctx.beginPath();
    ctx.moveTo(padLeft, 0);
    ctx.lineTo(padLeft, h);
    ctx.stroke();

    // In/Out translucent range overlay
    if (this.inPoint !== null || this.outPoint !== null) {
      const iT = this.inPoint ?? 0;
      const oT = this.outPoint ?? this.duration;
      const ix = Math.max(padLeft, padLeft + Math.min(iT, oT) * this.pxPerSec - this.scrollX);
      const ox = Math.min(w, padLeft + Math.max(iT, oT) * this.pxPerSec - this.scrollX);
      if (ox > ix) {
        ctx.fillStyle = 'rgba(197, 162, 103, 0.24)';
        ctx.fillRect(ix, rulerH, ox - ix, h - rulerH);
        ctx.strokeStyle = brassBright;
        ctx.lineWidth = 1.4;
        ctx.beginPath();
        ctx.moveTo(ix, rulerH); ctx.lineTo(ix, h);
        ctx.moveTo(ox, rulerH); ctx.lineTo(ox, h);
        ctx.stroke();
      }
    }

    // Subtle hover guide hairline
    if (this.hoverX !== null && this.hoverX >= padLeft && this.hoverX <= w) {
      ctx.save();
      ctx.strokeStyle = 'rgba(223, 190, 130, 0.45)';
      ctx.setLineDash([3, 3]);
      ctx.lineWidth = 1;
      ctx.beginPath();
      ctx.moveTo(this.hoverX, rulerH);
      ctx.lineTo(this.hoverX, h);
      ctx.stroke();
      ctx.restore();
    }

    // Diamond MARK pins on ruler
    for (const mk of this.ir?.markers || []) {
      const mx = padLeft + mk.time * this.pxPerSec - this.scrollX;
      if (mx < padLeft || mx > w) continue;
      ctx.save();
      ctx.fillStyle = brassBright;
      ctx.strokeStyle = inkPrimary;
      ctx.lineWidth = 1;
      ctx.beginPath();
      ctx.moveTo(mx, 2);
      ctx.lineTo(mx + 5, 8);
      ctx.lineTo(mx, 14);
      ctx.lineTo(mx - 5, 8);
      ctx.closePath();
      ctx.fill();
      ctx.stroke();
      ctx.fillStyle = inkPrimary;
      ctx.font = '600 12px "Cormorant Garamond", "Noto Serif SC", Georgia, serif';
      ctx.textAlign = 'left';
      ctx.textBaseline = 'middle';
      ctx.fillText(mk.name, mx + 7, 9);
      ctx.restore();
    }

    // Playhead line + brass cap
    const phX = padLeft + this.currentTime * this.pxPerSec - this.scrollX;
    if (phX >= padLeft && phX <= w) {
      ctx.save();
      ctx.strokeStyle = brassBright;
      ctx.lineWidth = 1.8;
      ctx.beginPath();
      ctx.moveTo(phX, 0);
      ctx.lineTo(phX, h);
      ctx.stroke();

      ctx.fillStyle = brass;
      ctx.beginPath();
      ctx.moveTo(phX - 6, 0);
      ctx.lineTo(phX + 6, 0);
      ctx.lineTo(phX, 9);
      ctx.closePath();
      ctx.fill();
      ctx.restore();
    }
  }
}
