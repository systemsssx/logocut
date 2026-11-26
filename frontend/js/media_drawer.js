/**
 * Left Collapsible Media Pool Drawer for LogoCut.
 * Lists scanned folders & assets categorized by video/audio/image/sub/lut,
 * with 1-click snippet insertion into the script editor.
 */

function stripEmojiStr(str) {
  if (!str) return '';
  return String(str).replace(/[\u{1F300}-\u{1FAFF}\u{2600}-\u{27BF}\u{FE0F}]/gu, '');
}

function escapeAttr(str) {
  return String(str || '').replace(/&/g, '&amp;').replace(/"/g, '&quot;').replace(/</g, '&lt;');
}

export class MediaDrawer {
  constructor(listEl, catsEl, callbacks = {}) {
    this.listEl = listEl;
    this.catsEl = catsEl;
    this.onInsertSnippet = callbacks.onInsertSnippet || null;

    this.items = [];
    this.folders = [];
    this.activeKind = 'all';

    this._bindEvents();
  }

  _bindEvents() {
    if (this.catsEl) {
      this.catsEl.addEventListener('click', (e) => {
        const btn = e.target.closest('button[data-kind]');
        if (!btn) return;
        this.activeKind = btn.getAttribute('data-kind') || 'all';
        this.catsEl.querySelectorAll('button').forEach((b) => b.classList.remove('is-active'));
        btn.classList.add('is-active');
        this.render();
      });
    }

    if (this.listEl) {
      this.listEl.addEventListener('click', (e) => {
        const btn = e.target.closest('button[data-snippet]');
        if (!btn) return;
        const snip = btn.getAttribute('data-snippet');
        if (snip && this.onInsertSnippet) {
          this.onInsertSnippet(snip);
        }
      });
    }
  }

  setData(items, folders) {
    this.items = Array.isArray(items) ? items : [];
    this.folders = Array.isArray(folders) ? folders : [];
    this.render();
  }

  buildFoldersCode() {
    if (!this.folders.length) return '';
    return this.folders
      .map((f) => `FOLDER "${String(f).replace(/\\/g, '/')}"`)
      .join('\n');
  }

  _buttonsForItem(it) {
    const stem = stripEmojiStr(it.stem || it.name);
    if (it.kind === 'video') {
      return `
        <button type="button" class="media-mini-btn" data-snippet="${escapeAttr(`CLIP "${stem}" ALL`)}" title="追加到主时间线">+主轨</button>
        <button type="button" class="media-mini-btn" data-snippet="${escapeAttr(`BROLL "${stem}" 0:00 + 4s AT +0s`)}" title="作为空镜叠层插入">+空镜</button>`;
    }
    if (it.kind === 'image') {
      return `
        <button type="button" class="media-mini-btn" data-snippet="${escapeAttr(`CLIP "${stem}" 4s KENBURNS`)}" title="作为 4 秒静态推进镜头">+镜头</button>
        <button type="button" class="media-mini-btn" data-snippet="${escapeAttr(`PIC "${stem}" pos=top-right scale=0.22`)}" title="作为贴图或角标叠加">+贴图</button>`;
    }
    if (it.kind === 'audio') {
      return `
        <button type="button" class="media-mini-btn" data-snippet="${escapeAttr(`SFX "${stem}" AT +0s`)}" title="插入局部音效">+音效</button>
        <button type="button" class="media-mini-btn" data-snippet="${escapeAttr(`BGM "${stem}" 0:00.. vol=-12dB DUCK fadeout=2s`)}" title="作为全程自动闪避配乐">+配乐</button>`;
    }
    if (it.kind === 'sub') {
      return `<button type="button" class="media-mini-btn" data-snippet="${escapeAttr(`TRACK_SUB "S1" "${stem}"`)}" title="导入整条字幕轨">+导字幕轨</button>`;
    }
    if (it.kind === 'lut') {
      return `<button type="button" class="media-mini-btn" data-snippet="${escapeAttr(`LUT "${stem}" strength=0.75`)}" title="套用 3D LUT 调色">+套用LUT</button>`;
    }
    return '';
  }

  render() {
    if (!this.listEl) return;
    const filtered = this.items.filter((it) => this.activeKind === 'all' || it.kind === this.activeKind);
    if (!filtered.length) {
      this.listEl.innerHTML = `<div class="media-empty">${
        this.items.length === 0
          ? '点击顶栏「导入素材夹」直接选整夹视频/音频/图片/字幕，或把素材文件夹路径写进 FOLDER "..."'
          : '当前分类下暂无素材'
      }</div>`;
      return;
    }

    const kindBadge = { video: 'VID', audio: 'AUD', image: 'IMG', sub: 'SUB', lut: 'LUT' };
    this.listEl.innerHTML = filtered
      .map((it) => {
        const stem = stripEmojiStr(it.stem || it.name);
        const durTxt = it.duration > 0 ? `${Number(it.duration).toFixed(1)}s` : '';
        const dimTxt = it.width > 0 ? `${it.width}x${it.height}` : '';
        const meta = [kindBadge[it.kind] || '', durTxt, dimTxt].filter(Boolean).join(' · ');
        const thumbHtml =
          it.kind === 'video' || it.kind === 'image'
            ? `<img class="media-thumb" src="/api/media/thumb/${encodeURIComponent(it.id)}" loading="lazy" alt="" />`
            : `<div class="media-thumb">${kindBadge[it.kind] || 'FILE'}</div>`;

        return `
          <div class="media-card">
            ${thumbHtml}
            <div class="media-meta">
              <div class="media-name" title="${escapeAttr(it.path || stem)}">${stem}</div>
              <div class="media-sub">${meta}</div>
              <div class="media-card-btns">${this._buttonsForItem(it)}</div>
            </div>
          </div>`;
      })
      .join('');
  }
}
