/**
 * LogoCut Workbench Main Controller (II)
 * - Cohesive LogoCAD family UI & 3-theme tokens (parchment / vellum-light / walnut-night)
 * - Direct folder media import + left collapsible Media Drawer + IME stem hints
 * - Real-time Canvas/WebAudio monitor + interactive mini waveform timeline
 * - Bidirectional sync: code line -> seek monitor; monitor drag -> write pos=(); timeline C/M -> write OMIT/MARK
 * - Async FFmpeg render progress polling + Premiere Pro XML / SRT / ASS export + AI Bridge (/api/ai/poll)
 */

import { COMMAND_CATALOG } from './catalog.js?v=2.1';
import { CodeEditor } from './editor.js?v=2.1';
import { MediaDrawer } from './media_drawer.js?v=2.1';
import { PreviewEngine } from './preview_engine.js?v=2.1';
import { MiniTimeline } from './timeline_mini.js?v=2.1';

function stripEmojiStr(str) {
  if (!str) return '';
  return String(str).replace(/[\u{1F300}-\u{1FAFF}\u{2600}-\u{27BF}\u{FE0F}]/gu, '');
}

function formatTimecode(sec) {
  const s = Math.max(0, Number(sec) || 0);
  const m = Math.floor(s / 60);
  const rem = (s - m * 60).toFixed(2).padStart(5, '0');
  return `${String(m).padStart(2, '0')}:${rem}`;
}

class LogoCutApp {
  constructor() {
    this.lastResult = null;
    this.compileTimer = null;
    this.isCompiling = false;
    this.pendingCompile = false;

    this.templatesCatalog = [];
    this.demoPresets = [];
    this.activeTplCat = '全部';
    this.activeCheatMod = 'all';
    this.cheatQuery = '';
    this.aiGuideText = '';
    this.aiRev = 0;

    this.projectPath = null;
    this.projectName = '未命名工程.lcut';
    this.savedSource = '';
    this.isDirty = false;
    this.nativeDialogAvailable = true;
    this.recentProjects = [];
    this.folioSplitPct = 60;
    this.timelineHeightPx = 226;
    this._unsavedResolver = null;
    this._dragDepth = 0;

    this.activeRenderJobId = null;
    this._renderPollTimer = null;
    this._playbackRates = [1.0, 1.5, 2.0, 0.5];
    this._rateIdx = 0;

    this._initElements();
    this._initEngines();
    this._initEditor();
    this._initSplitters();
    this._renderCheatsheet();
    this._bindUI();
    this._updateProjectBadge();
    this._loadInitialData();
    this._startAiPoll();
  }

  _initElements() {
    this.el = {
      btnProjNew: document.getElementById('btnProjNew'),
      btnProjOpen: document.getElementById('btnProjOpen'),
      btnProjRecent: document.getElementById('btnProjRecent'),
      btnProjSave: document.getElementById('btnProjSave'),
      btnProjSaveAs: document.getElementById('btnProjSaveAs'),
      recentMenu: document.getElementById('recentMenu'),
      fileInputLcut: document.getElementById('fileInputLcut'),

      btnPickFolder: document.getElementById('btnPickFolder'),
      btnToggleDrawer: document.getElementById('btnToggleDrawer'),
      btnCloseMediaDrawer: document.getElementById('btnCloseMediaDrawer'),
      btnImportTemplate: document.getElementById('btnImportTemplate'),
      btnRun: document.getElementById('btnRun'),
      btnAiModal: document.getElementById('btnAiModal'),
      statusPill: document.getElementById('statusPill'),
      statusText: document.getElementById('statusText'),
      btnExportMenuToggle: document.getElementById('btnExportMenuToggle'),
      exportMenu: document.getElementById('exportMenu'),
      btnExportMp4: document.getElementById('btnExportMp4'),
      btnExportMov: document.getElementById('btnExportMov'),
      btnExportXml: document.getElementById('btnExportXml'),
      btnExportSrt: document.getElementById('btnExportSrt'),
      btnExportAss: document.getElementById('btnExportAss'),
      btnExportWav: document.getElementById('btnExportWav'),
      themeSeg: document.getElementById('themeSeg'),
      projectFileBadge: document.getElementById('projectFileBadge'),

      stageColumn: document.getElementById('stageColumn'),
      splitter: document.getElementById('folioSplitter'),
      timelineVsplit: document.getElementById('timelineVsplit'),
      timelinePane: document.getElementById('timelinePane'),

      mediaDrawer: document.getElementById('mediaDrawer'),
      mediaCats: document.getElementById('mediaCats'),
      mediaList: document.getElementById('mediaList'),
      btnInsertFoldersCode: document.getElementById('btnInsertFoldersCode'),

      monitorCanvas: document.getElementById('monitorCanvas'),
      btnSafeZones: document.getElementById('btnSafeZones'),
      btnRateToggle: document.getElementById('btnRateToggle'),
      btnLoopToggle: document.getElementById('btnLoopToggle'),
      btnMutePreview: document.getElementById('btnMutePreview'),
      vuFill: document.getElementById('vuFill'),
      hudTimelineSpecs: document.getElementById('hudTimelineSpecs'),
      hudSelectedDrag: document.getElementById('hudSelectedDrag'),

      renderBar: document.getElementById('renderBar'),
      renderMsg: document.getElementById('renderMsg'),
      renderFill: document.getElementById('renderFill'),
      btnCancelRender: document.getElementById('btnCancelRender'),

      btnPlayPause: document.getElementById('btnPlayPause'),
      btnPrevFrame: document.getElementById('btnPrevFrame'),
      btnNextFrame: document.getElementById('btnNextFrame'),
      tcReadout: document.getElementById('tcReadout'),
      btnCopyTime: document.getElementById('btnCopyTime'),
      btnInsertTime: document.getElementById('btnInsertTime'),
      btnSetIn: document.getElementById('btnSetIn'),
      btnSetOut: document.getElementById('btnSetOut'),
      btnCutAtPlayhead: document.getElementById('btnCutAtPlayhead'),
      btnAddMark: document.getElementById('btnAddMark'),
      tlZoomSlider: document.getElementById('tlZoomSlider'),
      timelineCanvas: document.getElementById('timelineCanvas'),
      tlHoverPreview: document.getElementById('tlHoverPreview'),
      tlHoverCanvas: document.getElementById('tlHoverCanvas'),
      tlHoverTime: document.getElementById('tlHoverTime'),

      codeEditor: document.getElementById('codeEditor'),
      editorGutter: document.getElementById('editorGutter'),
      editorScrollWrap: document.getElementById('editorScrollWrap'),
      activeLineBand: document.getElementById('activeLineBand'),
      imePopup: document.getElementById('imePopup'),
      btnUndo: document.getElementById('btnUndo'),
      btnRedo: document.getElementById('btnRedo'),
      btnClearCode: document.getElementById('btnClearCode'),
      editorLineInfo: document.getElementById('editorLineInfo'),
      errorBanner: document.getElementById('errorBanner'),

      drawerToggle: document.getElementById('drawerToggle'),
      drawerBody: document.getElementById('drawerBody'),
      cheatTabs: document.getElementById('cheatTabs'),
      cheatSearch: document.getElementById('cheatSearch'),
      cheatCountBadge: document.getElementById('cheatCountBadge'),
      cheatsheetGrid: document.getElementById('cheatsheetGrid'),

      templatesModal: document.getElementById('templatesModal'),
      btnCloseTemplatesModal: document.getElementById('btnCloseTemplatesModal'),
      templatesCatTabs: document.getElementById('templatesCatTabs'),
      templatesGrid: document.getElementById('templatesGrid'),

      aiModal: document.getElementById('aiModal'),
      btnCloseAiModal: document.getElementById('btnCloseAiModal'),
      btnCopyAiGuide: document.getElementById('btnCopyAiGuide'),
      aiCopyFeedback: document.getElementById('aiCopyFeedback'),
      aiSpecPreview: document.getElementById('aiSpecPreview'),

      dragOverlay: document.getElementById('dragOverlay'),
      unsavedModal: document.getElementById('unsavedModal'),
      unsavedModalMsg: document.getElementById('unsavedModalMsg'),
      btnUnsavedSave: document.getElementById('btnUnsavedSave'),
      btnUnsavedDiscard: document.getElementById('btnUnsavedDiscard'),
      btnUnsavedCancel: document.getElementById('btnUnsavedCancel'),
    };
  }

  _initEngines() {
    this.preview = new PreviewEngine(this.el.monitorCanvas, {
      onTimeUpdate: (cur, dur) => {
        this.timeline.setTime(cur);
        this.el.tcReadout.textContent = `${formatTimecode(cur)} / ${formatTimecode(dur)}`;
      },
      onPlayStateChange: (playing) => {
        this.el.btnPlayPause.textContent = playing ? '暂停' : '播放';
        this.el.btnPlayPause.classList.toggle('is-active', playing);
      },
      onDragPosition: (line, xPct, yPct) => {
        if (this.editor.updatePosInLine(line, xPct, yPct)) {
          this._refreshDirtyState();
          this._setStatus('is-ok', `已回写位置 (${xPct.toFixed(1)}%, ${yPct.toFixed(1)}%)`);
        }
      },
      onSelectClipLine: (line) => {
        if (line) this.editor.setCursorLine(line, true);
      },
      onDragHoverText: (msg) => {
        this.el.hudSelectedDrag.textContent = stripEmojiStr(msg);
      },
      onVuLevel: (lv) => {
        this.el.vuFill.style.width = `${Math.round(Math.max(0, Math.min(1, lv)) * 100)}%`;
      },
      onProxyReady: (name) => {
        this._setStatus('is-ok', `已切换 720p 流畅预览代理: ${stripEmojiStr(name)}`);
      },
    });

    this.timeline = new MiniTimeline(this.el.timelineCanvas, {
      onSeek: (t) => {
        this.preview.seekTo(t);
        this.el.tcReadout.textContent = `${formatTimecode(t)} / ${formatTimecode(this.preview.duration)}`;
      },
      onSelectClip: (clip) => {
        if (clip?.source_line) {
          this.editor.setCursorLine(clip.source_line, true);
        }
      },
      onHoverFrame: (info) => this._updateHoverPreview(info),
      onZoomChange: (zoomVal) => {
        this.el.tlZoomSlider.value = String(Math.max(1, Math.min(240, zoomVal)));
      },
    });

    this.mediaDrawer = new MediaDrawer(this.el.mediaList, this.el.mediaCats, {
      onInsertSnippet: (snip) => {
        this.editor.insertSnippet(snip);
        this._refreshDirtyState();
      },
    });
  }

  _initEditor() {
    this.editor = new CodeEditor(
      this.el.codeEditor,
      this.el.editorGutter,
      this.el.editorScrollWrap,
      this.el.activeLineBand,
      this.el.imePopup,
      {
        onCursorLine: (line, programmatic = false) => this._onCursorLineChange(line, programmatic),
        onChange: (_val, immediate = false) => {
          this._refreshDirtyState();
          if (immediate) this.compileNow();
          else this._scheduleCompile();
        },
        onHistoryChange: ({ canUndo, canRedo }) => {
          this.el.btnUndo.disabled = !canUndo;
          this.el.btnRedo.disabled = !canRedo;
        },
      }
    );
  }

  _initSplitters() {
    // Horizontal folio splitter
    let draggingX = false;
    const workspace = document.querySelector('.folio-workspace');
    this.el.splitter.addEventListener('pointerdown', (e) => {
      draggingX = true;
      document.body.classList.add('is-dragging-folio');
      this.el.splitter.setPointerCapture(e.pointerId);
    });
    window.addEventListener('pointermove', (e) => {
      if (!draggingX) return;
      const rect = workspace.getBoundingClientRect();
      const x = e.clientX - rect.left;
      const pct = Math.max(34, Math.min(76, (x / Math.max(1, rect.width)) * 100));
      this.folioSplitPct = pct;
      this.el.stageColumn.style.flex = `0 0 ${pct.toFixed(2)}%`;
      this.timeline.resize();
    });
    const stopX = () => {
      if (!draggingX) return;
      draggingX = false;
      document.body.classList.remove('is-dragging-folio');
      this.timeline.resize();
    };
    window.addEventListener('pointerup', stopX);
    window.addEventListener('pointercancel', stopX);

    // Vertical timeline height splitter
    let draggingY = false;
    this.el.timelineVsplit.addEventListener('pointerdown', (e) => {
      draggingY = true;
      document.body.classList.add('is-dragging-vsplit');
      this.el.timelineVsplit.setPointerCapture(e.pointerId);
    });
    window.addEventListener('pointermove', (e) => {
      if (!draggingY) return;
      const rect = this.el.stageColumn.getBoundingClientRect();
      const h = Math.max(156, Math.min(380, rect.bottom - e.clientY));
      this.timelineHeightPx = h;
      this.el.timelinePane.style.flex = `0 0 ${Math.round(h)}px`;
      this.timeline.resize();
    });
    const stopY = () => {
      if (!draggingY) return;
      draggingY = false;
      document.body.classList.remove('is-dragging-vsplit');
      this.timeline.resize();
    };
    window.addEventListener('pointerup', stopY);
    window.addEventListener('pointercancel', stopY);
  }

  // ==================== Cheatsheet & Templates Modal ====================

  _renderCheatsheet() {
    const q = this.cheatQuery.trim().toUpperCase();
    const list = COMMAND_CATALOG.filter((item) => {
      if (this.activeCheatMod !== 'all' && item.mod !== this.activeCheatMod) return false;
      if (!q) return true;
      return item.cmd.includes(q) || item.sig.toUpperCase().includes(q) || item.desc.toUpperCase().includes(q);
    });

    this.el.cheatCountBadge.textContent = `${list.length} / ${COMMAND_CATALOG.length} 条指令`;
    this.el.cheatsheetGrid.innerHTML = list
      .map(
        (item) => `
      <div class="cheat-item" data-insert="${item.insert.replace(/"/g, '&quot;')}">
        <span class="cheat-cmd">${stripEmojiStr(item.sig)}</span>
        <span class="cheat-desc">${stripEmojiStr(item.desc)}</span>
      </div>`
      )
      .join('');
  }

  _renderTemplatesModal() {
    const cats = ['全部', ...Array.from(new Set(this.templatesCatalog.map((p) => p.category)))];
    this.el.templatesCatTabs.innerHTML = cats
      .map(
        (c) => `<button type="button" data-cat="${c}" class="${c === this.activeTplCat ? 'is-active' : ''}">${c}</button>`
      )
      .join('');

    const filtered = this.templatesCatalog.filter(
      (p) => this.activeTplCat === '全部' || p.category === this.activeTplCat
    );
    this.el.templatesGrid.innerHTML = filtered
      .map(
        (p) => `
      <div class="part-card" data-tpl-id="${p.id}">
        <div class="part-card-top">
          <span class="part-name">${stripEmojiStr(p.name)}</span>
          <span class="part-cat">${stripEmojiStr(p.category)}</span>
        </div>
        <div class="part-summary">${stripEmojiStr(p.summary)}</div>
        <div class="part-params">${stripEmojiStr(p.params)}</div>
      </div>`
      )
      .join('');
  }

  // ==================== UI Event Bindings ====================

  _bindUI() {
    this.el.btnProjNew.addEventListener('click', () => this._newProject());
    this.el.btnProjOpen.addEventListener('click', () => this._openProject(null));
    this.el.btnProjRecent.addEventListener('click', (e) => {
      e.stopPropagation();
      this._toggleMenu(this.el.recentMenu, this.el.btnProjOpen, () => this._renderRecentMenu());
    });
    this.el.btnProjSave.addEventListener('click', () => this._saveProject(false));
    this.el.btnProjSaveAs.addEventListener('click', () => this._saveProject(true));

    this.el.fileInputLcut.addEventListener('change', async (e) => {
      const f = e.target.files?.[0];
      e.target.value = '';
      if (f) await this._loadBrowserFile(f);
    });

    this.el.btnPickFolder.addEventListener('click', () => this._pickMediaFolder());
    this.el.btnToggleDrawer.addEventListener('click', () => this._toggleMediaDrawer());
    this.el.btnCloseMediaDrawer.addEventListener('click', () => this._toggleMediaDrawer(false));
    this.el.btnInsertFoldersCode.addEventListener('click', () => {
      const snippet = this.mediaDrawer.buildFoldersCode();
      if (!snippet) {
        this._setStatus('is-warn', '请先导入至少一个素材文件夹');
        return;
      }
      this.editor.prependCode(snippet);
      this._refreshDirtyState();
      this.compileNow();
    });

    this.el.btnUndo.addEventListener('click', () => {
      if (this.editor.undo()) {
        this._refreshDirtyState();
        this.compileNow();
      }
    });
    this.el.btnRedo.addEventListener('click', () => {
      if (this.editor.redo()) {
        this._refreshDirtyState();
        this.compileNow();
      }
    });
    this.el.btnClearCode.addEventListener('click', () => {
      this.editor.setValue('', true);
      this._refreshDirtyState();
      this.compileNow();
    });
    this.el.btnRun.addEventListener('click', () => this.compileNow());

    // Unsaved modal
    this.el.btnUnsavedSave.addEventListener('click', () => this._resolveUnsavedModal('save'));
    this.el.btnUnsavedDiscard.addEventListener('click', () => this._resolveUnsavedModal('discard'));
    this.el.btnUnsavedCancel.addEventListener('click', () => this._resolveUnsavedModal('cancel'));
    this.el.unsavedModal.addEventListener('click', (e) => {
      if (e.target === this.el.unsavedModal) this._resolveUnsavedModal('cancel');
    });

    // Templates modal
    this.el.btnImportTemplate.addEventListener('click', () => {
      this._renderTemplatesModal();
      this.el.templatesModal.removeAttribute('hidden');
    });
    this.el.btnCloseTemplatesModal.addEventListener('click', () => this.el.templatesModal.setAttribute('hidden', ''));
    this.el.templatesModal.addEventListener('click', (e) => {
      if (e.target === this.el.templatesModal) this.el.templatesModal.setAttribute('hidden', '');
    });
    this.el.templatesCatTabs.addEventListener('click', (e) => {
      const btn = e.target.closest('button[data-cat]');
      if (!btn) return;
      this.activeTplCat = btn.getAttribute('data-cat');
      this._renderTemplatesModal();
    });
    this.el.templatesGrid.addEventListener('click', (e) => {
      const card = e.target.closest('.part-card');
      if (!card) return;
      const tid = card.getAttribute('data-tpl-id');
      const tpl = this.templatesCatalog.find((t) => t.id === tid);
      if (!tpl) return;
      this.editor.appendCode(tpl.source);
      this._refreshDirtyState();
      this.el.templatesModal.setAttribute('hidden', '');
      this.compileNow();
    });

    // AI Modal
    this.el.btnAiModal.addEventListener('click', () => {
      this.el.aiCopyFeedback.textContent = '';
      this.el.aiSpecPreview.textContent = stripEmojiStr(this.aiGuideText || '正在读取 AI 剪辑规范...');
      this.el.aiModal.removeAttribute('hidden');
    });
    this.el.btnCloseAiModal.addEventListener('click', () => this.el.aiModal.setAttribute('hidden', ''));
    this.el.aiModal.addEventListener('click', (e) => {
      if (e.target === this.el.aiModal) this.el.aiModal.setAttribute('hidden', '');
    });
    this.el.btnCopyAiGuide.addEventListener('click', async () => {
      try {
        await navigator.clipboard.writeText(this.aiGuideText || '');
        this.el.aiCopyFeedback.textContent = '已复制规范全文到剪贴板';
      } catch (_) {
        this.el.aiCopyFeedback.textContent = '请选中下方文本手动复制';
      }
    });

    // Cheatsheet Drawer
    this.el.drawerToggle.addEventListener('click', () => {
      const isHidden = this.el.drawerBody.hasAttribute('hidden');
      if (isHidden) {
        this.el.drawerBody.removeAttribute('hidden');
        this.el.drawerToggle.querySelector('.drawer-arrow').textContent = '▾';
      } else {
        this.el.drawerBody.setAttribute('hidden', '');
        this.el.drawerToggle.querySelector('.drawer-arrow').textContent = '▸';
      }
    });
    this.el.cheatTabs.addEventListener('click', (e) => {
      const btn = e.target.closest('button[data-mod]');
      if (!btn) return;
      this.activeCheatMod = btn.getAttribute('data-mod');
      this.el.cheatTabs.querySelectorAll('button').forEach((b) => b.classList.remove('is-active'));
      btn.classList.add('is-active');
      this._renderCheatsheet();
    });
    this.el.cheatSearch.addEventListener('input', () => {
      this.cheatQuery = this.el.cheatSearch.value || '';
      this._renderCheatsheet();
    });
    this.el.cheatsheetGrid.addEventListener('click', (e) => {
      const card = e.target.closest('.cheat-item');
      if (!card) return;
      const snip = card.getAttribute('data-insert');
      if (snip) this.editor.insertSnippet(snip);
    });

    // Monitor controls
    this.el.btnSafeZones.addEventListener('click', () => {
      const next = !this.preview.safeZones;
      this.preview.setSafeZones(next);
      this.el.btnSafeZones.classList.toggle('is-active', next);
    });
    this.el.btnRateToggle.addEventListener('click', () => {
      this._rateIdx = (this._rateIdx + 1) % this._playbackRates.length;
      const r = this._playbackRates[this._rateIdx];
      this.preview.setPlaybackRate(r);
      this.el.btnRateToggle.textContent = `${r.toFixed(1)}x`;
    });
    this.el.btnLoopToggle.addEventListener('click', () => {
      const next = !this.preview.loop;
      this.preview.setLoop(next);
      this.el.btnLoopToggle.classList.toggle('is-active', next);
    });
    this.el.btnMutePreview.addEventListener('click', () => {
      const next = !this.preview.muted;
      this.preview.setMuted(next);
      this.el.btnMutePreview.textContent = next ? '已静音' : '声音开';
      this.el.btnMutePreview.classList.toggle('is-active', next);
    });

    // Transport & Timeline shortcuts
    this.el.btnPlayPause.addEventListener('click', () => this.preview.togglePlay());
    this.el.btnPrevFrame.addEventListener('click', () => this._stepFrame(-1));
    this.el.btnNextFrame.addEventListener('click', () => this._stepFrame(1));
    this.el.tcReadout.addEventListener('click', () => this._copyCurrentTime());
    this.el.btnCopyTime.addEventListener('click', () => this._copyCurrentTime());
    this.el.btnInsertTime.addEventListener('click', () => this._insertCurrentTime());
    this.el.btnSetIn.addEventListener('click', () => this.timeline.setInPoint(this.preview.currentTime));
    this.el.btnSetOut.addEventListener('click', () => this.timeline.setOutPoint(this.preview.currentTime));
    this.el.btnCutAtPlayhead.addEventListener('click', () => this._cutAtPlayhead());
    this.el.btnAddMark.addEventListener('click', () => this._addMarkAtPlayhead());
    this.el.tlZoomSlider.addEventListener('input', () => {
      this.timeline.setZoom(Number(this.el.tlZoomSlider.value));
    });

    // Export menu & render cancel
    this.el.btnExportMenuToggle.addEventListener('click', (e) => {
      e.stopPropagation();
      this._toggleMenu(this.el.exportMenu, this.el.btnExportMenuToggle);
    });
    this.el.btnExportMp4.addEventListener('click', () => this._exportFormat('mp4'));
    this.el.btnExportMov.addEventListener('click', () => this._exportFormat('mov'));
    this.el.btnExportXml.addEventListener('click', () => this._exportFormat('xml'));
    this.el.btnExportSrt.addEventListener('click', () => this._exportFormat('srt'));
    this.el.btnExportAss.addEventListener('click', () => this._exportFormat('ass'));
    this.el.btnExportWav.addEventListener('click', () => this._exportFormat('wav'));
    this.el.btnCancelRender.addEventListener('click', () => this._cancelActiveRender());

    // Theme switch
    this.el.themeSeg.addEventListener('click', (e) => {
      const btn = e.target.closest('button[data-theme]');
      if (!btn) return;
      this.applyTheme(btn.getAttribute('data-theme'));
    });

    document.addEventListener('click', () => this._closeAllMenus());
    this._bindDragAndDrop();

    // Global shortcuts
    window.addEventListener('keydown', (e) => {
      const inInput = ['TEXTAREA', 'INPUT'].includes(document.activeElement?.tagName);
      if ((e.ctrlKey || e.metaKey) && e.key === 'Enter') {
        e.preventDefault();
        this.compileNow();
        return;
      }
      if ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === 's') {
        e.preventDefault();
        this._saveProject(e.shiftKey);
        return;
      }
      if ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === 'o') {
        e.preventDefault();
        this._openProject(null);
        return;
      }
      if ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === 'n') {
        e.preventDefault();
        this._newProject();
        return;
      }
      if (e.key === 'Escape') {
        this.el.templatesModal.setAttribute('hidden', '');
        this.el.aiModal.setAttribute('hidden', '');
        this._closeAllMenus();
        return;
      }
      if ((e.ctrlKey || e.metaKey) && e.code === 'Space') {
        e.preventDefault();
        this.preview.togglePlay();
        return;
      }
      if ((e.ctrlKey || e.metaKey) && e.shiftKey && e.key.toLowerCase() === 'c') {
        e.preventDefault();
        this._copyCurrentTime();
        return;
      }
      if (inInput) return;

      if (e.code === 'Space') {
        e.preventDefault();
        this.preview.togglePlay();
      } else if (e.key.toLowerCase() === 't') {
        e.preventDefault();
        this._copyCurrentTime();
      } else if (e.key.toLowerCase() === 'i') {
        this.timeline.setInPoint(this.preview.currentTime);
      } else if (e.key.toLowerCase() === 'o') {
        this.timeline.setOutPoint(this.preview.currentTime);
      } else if (e.key.toLowerCase() === 'c') {
        this._cutAtPlayhead();
      } else if (e.key.toLowerCase() === 'm') {
        this._addMarkAtPlayhead();
      } else if (e.key === 'ArrowLeft') {
        e.preventDefault();
        this._stepFrame(-1);
      } else if (e.key === 'ArrowRight') {
        e.preventDefault();
        this._stepFrame(1);
      }
    });
  }

  _stepFrame(delta) {
    const fps = Number(this.lastResult?.project?.fps || 30);
    this.preview.pause();
    this.preview.seekTo(this.preview.currentTime + delta / fps);
  }

  _cutAtPlayhead() {
    const m = this.timeline.getCutMapping();
    if (!m) {
      this._setStatus('is-err', '当前游标处没有可写入 OMIT 切除的主轨素材');
      return;
    }
    this.editor.insertOmitInClip(m.line, m.srcStart, m.srcEnd);
    this.timeline.clearInOut();
    this._refreshDirtyState();
    this._setStatus('is-ok', `已向 ${m.clipName} 插入 OMIT 切除`);
  }

  async _copyCurrentTime() {
    const txt = this.timeline.getSmartTimeText(this.preview.currentTime);
    let copied = false;
    try {
      if (navigator.clipboard && navigator.clipboard.writeText) {
        await navigator.clipboard.writeText(txt);
        copied = true;
      }
    } catch (_) {}
    if (!copied) {
      const ta = document.createElement('textarea');
      ta.value = txt;
      ta.style.position = 'fixed';
      ta.style.left = '-9999px';
      document.body.appendChild(ta);
      ta.select();
      try {
        copied = document.execCommand('copy');
      } catch (_) {}
      document.body.removeChild(ta);
    }
    const label = txt.includes('..') ? '区间' : '时间';
    this._setStatus(copied ? 'is-ok' : 'is-err', copied ? `已复制${label}: ${txt}` : `复制失败: ${txt}`);
  }

  _insertCurrentTime() {
    const txt = this.timeline.getSmartTimeText(this.preview.currentTime);
    this.editor.insertTextAtCursor(txt);
    this._refreshDirtyState();
    this._setStatus('is-ok', `已插到代码光标处: ${txt}`);
  }

  _updateHoverPreview(info) {
    const box = this.el.tlHoverPreview;
    if (!box) return;
    if (!info || !info.show) {
      box.setAttribute('hidden', '');
      return;
    }
    const cardW = 176;
    const cardH = 122;
    const left = Math.max(10, Math.min(window.innerWidth - cardW - 10, Math.round((info.clientX || 0) - cardW / 2)));
    const top = Math.max(46, Math.round((info.topY || 140) - cardH - 6));
    box.style.left = `${left}px`;
    box.style.top = `${top}px`;
    this.el.tlHoverTime.textContent = info.timeText || '0:00.00';

    const cvs = this.el.tlHoverCanvas;
    const ctx = cvs.getContext('2d');
    const cw = cvs.width;
    const ch = cvs.height;
    ctx.fillStyle = '#1C150F';
    ctx.fillRect(0, 0, cw, ch);

    if (info.img && info.img.naturalWidth >= 96) {
      const tileW = 96;
      const tileH = info.img.naturalHeight || 54;
      const numTiles = Math.max(1, Math.round(info.img.naturalWidth / tileW));
      const idx = Math.max(0, Math.min(numTiles - 1, Math.floor((info.srcNorm || 0) * numTiles)));
      ctx.drawImage(info.img, idx * tileW, 0, tileW, tileH, 0, 0, cw, ch);
    } else {
      ctx.fillStyle = '#C9B99F';
      ctx.font = '500 12px "Noto Serif SC", Georgia, serif';
      ctx.textAlign = 'center';
      ctx.textBaseline = 'middle';
      ctx.fillText('正在抽取胶片缩略帧...', cw / 2, ch / 2);
    }
    box.removeAttribute('hidden');
  }

  _addMarkAtPlayhead() {
    const used = new Set();
    for (const mk of this.lastResult?.markers || []) {
      if (mk?.name) used.add(String(mk.name).toUpperCase());
    }
    const src = this.editor.getValue() || '';
    const re = /\bMARK\s+"([^"]+)"/gi;
    let m;
    while ((m = re.exec(src)) !== null) {
      used.add(m[1].toUpperCase());
    }
    let num = 1;
    while (used.has(`M${num}`)) num += 1;
    const markName = `M${num}`;
    const curT = this.preview.currentTime;
    this.editor.insertMarkNearCursor(markName, curT);
    this._refreshDirtyState();
    this._setStatus('is-ok', `已写入标记 ${markName} @ ${formatTimecode(curT)}`);
  }

  applyTheme(theme) {
    const valid = ['parchment', 'vellum-light', 'walnut-night'].includes(theme) ? theme : 'parchment';
    document.documentElement.setAttribute('data-theme', valid);
    this.el.themeSeg.querySelectorAll('button').forEach((b) => {
      b.classList.toggle('is-active', b.getAttribute('data-theme') === valid);
    });
    this.timeline.draw();
  }

  _toggleMediaDrawer(forceState) {
    const currentlyHidden = this.el.mediaDrawer.hasAttribute('hidden');
    const open = forceState !== undefined ? forceState : currentlyHidden;
    if (open) {
      this.el.mediaDrawer.removeAttribute('hidden');
      this.el.btnToggleDrawer.classList.add('is-active');
    } else {
      this.el.mediaDrawer.setAttribute('hidden', '');
      this.el.btnToggleDrawer.classList.remove('is-active');
    }
    this.timeline.resize();
  }

  async _pickMediaFolder() {
    this._setStatus('is-busy', '正在扫描本地素材夹...');
    try {
      const resp = await fetch('/api/media/pick-folder', { method: 'POST' });
      const data = await resp.json();
      if (!resp.ok || !data.ok) {
        throw new Error(data.error || '扫描素材文件夹失败');
      }
      if (data.cancelled) {
        this._setStatus('is-ok', '已取消导入素材夹');
        return;
      }
      this._applyMediaInventory(data.all_items || data.items || [], data.folders || []);
      this._toggleMediaDrawer(true);
      this._setStatus('is-ok', `已导入 ${data.items?.length || 0} 个素材文件`);
      // If script doesn't yet reference FOLDER, suggest or auto-compile
      if (this.editor.getValue().trim()) {
        this.compileNow();
      }
    } catch (err) {
      this._setStatus('is-err', stripEmojiStr(err.message));
    }
  }

  _applyMediaInventory(items, folders) {
    this.mediaDrawer.setData(items, folders);
    this.editor.setMediaHints(items);
  }

  async _refreshMediaInventory() {
    try {
      const resp = await fetch('/api/media/list');
      if (resp.ok) {
        const data = await resp.json();
        this._applyMediaInventory(data.items || [], data.folders || []);
      }
    } catch (_) {}
  }

  // ==================== Compile & Line Sync ====================

  _scheduleCompile() {
    clearTimeout(this.compileTimer);
    this.compileTimer = setTimeout(() => this.compileNow(), 280);
  }

  async compileNow() {
    if (this.isCompiling) {
      this.pendingCompile = true;
      return;
    }
    const source = this.editor.getValue();
    if (!source.trim()) {
      this.lastResult = null;
      this.editor.setErrorLine(0);
      this.el.errorBanner.textContent = '';
      this.el.hudTimelineSpecs.textContent = '';
      this.preview.pause();
      this.preview.setTimeline(null);
      this.timeline.setTimeline(null);
      this.el.tcReadout.textContent = '00:00.00 / 00:00.00';
      this._setStatus('is-ok', '就绪 · 空白工程');
      return;
    }

    this.isCompiling = true;
    this._setStatus('is-busy', '正在编译时间线...');
    try {
      const projDir = this.projectPath ? this.projectPath.replace(/[\\/][^\\/]+$/, '') : null;
      const resp = await fetch('/api/compile', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ source, project_dir: projDir }),
      });
      const data = await resp.json();
      if (!data.ok) {
        this.editor.setErrorLine(data.line || 1);
        this.el.errorBanner.textContent = stripEmojiStr(data.error || '编译失败');
        this._setStatus('is-err', `第 ${data.line || 1} 行报错`);
      } else {
        this.lastResult = data;
        this.editor.setErrorLine(0);
        this.el.errorBanner.textContent = '';
        this.preview.setTimeline(data);
        this.timeline.setTimeline(data);
        this._updateHudSpecs(data);
        this._setStatus('is-ok', `就绪 · ${data.elapsed_ms} ms`);
        this._refreshMediaInventory();
      }
    } catch (err) {
      this.el.errorBanner.textContent = stripEmojiStr(`连接后台引擎失败: ${err.message}`);
      this._setStatus('is-err', '服务连接异常');
    } finally {
      this.isCompiling = false;
      if (this.pendingCompile) {
        this.pendingCompile = false;
        this.compileNow();
      }
    }
  }

  _updateHudSpecs(ir) {
    if (!ir) {
      this.el.hudTimelineSpecs.textContent = '';
      return;
    }
    const p = ir.project || {};
    const st = ir.stats || {};
    this.el.hudTimelineSpecs.innerHTML =
      `画幅 <span class="hud-val">${p.width}x${p.height} @ ${p.fps}fps</span>` +
      `总长 <span class="hud-val">${Number(ir.duration || 0).toFixed(2)}s</span>` +
      `镜头 <span class="hud-val">${st.video_count || 0}</span>` +
      `字幕 <span class="hud-val">${st.sub_count || 0}</span>` +
      `标记 <span class="hud-val">${st.marker_count || 0}</span>`;
    this.el.tcReadout.textContent = `${formatTimecode(this.preview.currentTime)} / ${formatTimecode(ir.duration || 0)}`;
  }

  _onCursorLineChange(line, programmatic = false) {
    this.el.editorLineInfo.textContent = `第 ${line} 行`;
    if (programmatic || !this.lastResult || this.preview.isPlaying) return;
    const snaps = this.lastResult.line_snapshots || {};
    let snap = snaps[String(line)];
    if (!snap) {
      for (let ln = line; ln >= 1; ln--) {
        if (snaps[String(ln)]) {
          snap = snaps[String(ln)];
          break;
        }
      }
    }
    if (snap && typeof snap.time === 'number') {
      this.preview.seekTo(snap.time);
    }
  }

  // ==================== Export & Async Render Polling ====================

  async _exportFormat(fmt) {
    this._closeAllMenus();
    const src = this.editor.getValue();
    if (!src.trim()) {
      this._setStatus('is-err', '空白工程无可导出内容');
      return;
    }
    const stem = (this.projectName || 'logocut_export').replace(/\.lcut$/i, '') || 'logocut_export';
    const projDir = this.projectPath ? this.projectPath.replace(/[\\/][^\\/]+$/, '') : null;

    this._setStatus('is-busy', `正在准备导出 ${fmt.toUpperCase()}...`);
    try {
      const resp = await fetch('/api/project/export-dialog', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ format: fmt, source: src, suggested_name: stem, use_gpu: true, project_dir: projDir }),
      });
      const data = await resp.json();
      if (!resp.ok || !data.ok) {
        throw new Error(data.error || data.detail || '导出失败');
      }
      if (data.cancelled) {
        this._setStatus('is-ok', '已取消导出');
        return;
      }
      if (data.async && data.job_id) {
        this._startRenderPolling(data.job_id);
      } else {
        this._setStatus('is-ok', `已导出 ${stripEmojiStr(data.name || fmt.toUpperCase())}`);
      }
    } catch (err) {
      this._setStatus('is-err', stripEmojiStr(err.message));
    }
  }

  _startRenderPolling(jobId) {
    clearInterval(this._renderPollTimer);
    this.activeRenderJobId = jobId;
    this.el.renderBar.removeAttribute('hidden');
    this.el.renderFill.style.width = '2%';
    this.el.renderMsg.textContent = '启动 FFmpeg 管线...';

    this._renderPollTimer = setInterval(async () => {
      try {
        const resp = await fetch(`/api/render/status/${jobId}`);
        const st = await resp.json();
        if (!st.ok) return;
        this.el.renderFill.style.width = `${Math.round(st.progress_pct || 0)}%`;
        this.el.renderMsg.textContent = stripEmojiStr(st.message || '正在渲染...');
        if (st.status === 'done') {
          clearInterval(this._renderPollTimer);
          this.activeRenderJobId = null;
          setTimeout(() => this.el.renderBar.setAttribute('hidden', ''), 2200);
          this._setStatus('is-ok', stripEmojiStr(st.message || '导出完成'));
        } else if (st.status === 'error' || st.status === 'cancelled') {
          clearInterval(this._renderPollTimer);
          this.activeRenderJobId = null;
          setTimeout(() => this.el.renderBar.setAttribute('hidden', ''), 2500);
          this._setStatus(st.status === 'error' ? 'is-err' : 'is-ok', stripEmojiStr(st.message || '已停止'));
        }
      } catch (_) {}
    }, 450);
  }

  async _cancelActiveRender() {
    if (!this.activeRenderJobId) return;
    try {
      await fetch(`/api/render/cancel/${this.activeRenderJobId}`, { method: 'POST' });
    } catch (_) {}
  }

  // ==================== Project Lifecycle (.lcut) ====================

  _refreshDirtyState() {
    this.isDirty = this.editor.getValue() !== this.savedSource;
    this._updateProjectBadge();
  }

  _updateProjectBadge() {
    this.el.projectFileBadge.textContent = stripEmojiStr(this.projectName || '未命名工程.lcut');
    this.el.projectFileBadge.classList.toggle('is-dirty', this.isDirty);
    this.el.projectFileBadge.title = this.projectPath || '尚未保存至磁盘的工程';
  }

  _collectWorkspaceMeta() {
    return {
      theme: document.documentElement.getAttribute('data-theme') || 'parchment',
      split_pct: Math.round(this.folioSplitPct * 10) / 10,
      timeline_h: Math.round(this.timelineHeightPx),
      playhead: Math.round(this.preview.currentTime * 1000) / 1000,
    };
  }

  _applyWorkspaceMeta(meta) {
    if (!meta || typeof meta !== 'object') return;
    if (meta.theme) this.applyTheme(meta.theme);
    if (typeof meta.split_pct === 'number') {
      const pct = Math.max(34, Math.min(76, meta.split_pct));
      this.folioSplitPct = pct;
      this.el.stageColumn.style.flex = `0 0 ${pct.toFixed(2)}%`;
    }
    if (typeof meta.timeline_h === 'number') {
      const th = Math.max(156, Math.min(380, meta.timeline_h));
      this.timelineHeightPx = th;
      this.el.timelinePane.style.flex = `0 0 ${Math.round(th)}px`;
    }
    if (typeof meta.playhead === 'number') {
      this.preview.seekTo(meta.playhead);
    }
    this.timeline.resize();
  }

  _confirmUnsaved(actionLabel) {
    if (!this.isDirty) return Promise.resolve('proceed');
    this.el.unsavedModalMsg.textContent = `当前工程「${this.projectName}」有未保存修改，${actionLabel}前是否先存盘？`;
    this.el.unsavedModal.removeAttribute('hidden');
    return new Promise((resolve) => {
      this._unsavedResolver = resolve;
    });
  }

  async _resolveUnsavedModal(choice) {
    this.el.unsavedModal.setAttribute('hidden', '');
    const res = this._unsavedResolver;
    this._unsavedResolver = null;
    if (!res) return;
    if (choice === 'save') {
      const saved = await this._saveProject(false);
      res(saved ? 'proceed' : 'cancel');
    } else if (choice === 'discard') {
      res('proceed');
    } else {
      res('cancel');
    }
  }

  async _newProject() {
    this._closeAllMenus();
    if ((await this._confirmUnsaved('新建工程')) !== 'proceed') return;
    this.projectPath = null;
    this.projectName = '未命名工程.lcut';
    this.savedSource = '';
    this.editor.resetHistoryWithValue('');
    this._refreshDirtyState();
    this.compileNow();
    this._setStatus('is-ok', '已新建空白剪辑工程');
  }

  async _openProject(pathOpt) {
    this._closeAllMenus();
    if ((await this._confirmUnsaved('打开其他工程')) !== 'proceed') return;

    if (!pathOpt && !this.nativeDialogAvailable) {
      this.el.fileInputLcut.click();
      return;
    }

    this._setStatus('is-busy', '正在打开 .lcut 工程...');
    try {
      const resp = await fetch('/api/project/open', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ path: pathOpt || null }),
      });
      const data = await resp.json();
      if (!resp.ok || !data.ok) throw new Error(data.error || '打开工程失败');
      if (data.cancelled) {
        this._setStatus('is-ok', '已取消打开');
        return;
      }
      this._loadProjectResponse(data);
    } catch (err) {
      this._setStatus('is-err', stripEmojiStr(err.message));
    }
  }

  async _loadBrowserFile(file) {
    try {
      const text = await file.text();
      const resp = await fetch('/api/project/parse', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ raw_content: text, filename: file.name || '未命名工程.lcut' }),
      });
      const data = await resp.json();
      if (!resp.ok || !data.ok) throw new Error(data.error || '解析工程失败');
      this._loadProjectResponse(data);
    } catch (err) {
      this._setStatus('is-err', stripEmojiStr(err.message));
    }
  }

  _loadProjectResponse(data) {
    this.projectPath = data.path || null;
    this.projectName = data.name || '未命名工程.lcut';
    this.savedSource = data.source || '';
    this.editor.resetHistoryWithValue(this.savedSource);
    this.isDirty = false;
    this._updateProjectBadge();
    if (Array.isArray(data.recent)) this.recentProjects = data.recent;
    if (Array.isArray(data.media_items)) this._applyMediaInventory(data.media_items, []);

    if (data.meta) this._applyWorkspaceMeta(data.meta);
    if (data.compile_result) {
      if (data.compile_result.ok === false) {
        this.editor.setErrorLine(data.compile_result.line || 1);
        this.el.errorBanner.textContent = stripEmojiStr(data.compile_result.error || '');
      } else {
        this.lastResult = data.compile_result;
        this.preview.setTimeline(data.compile_result);
        this.timeline.setTimeline(data.compile_result);
        this._updateHudSpecs(data.compile_result);
      }
    } else {
      this.compileNow();
    }
    this._setStatus('is-ok', `已打开 ${stripEmojiStr(this.projectName)}`);
  }

  async _saveProject(saveAs = false) {
    this._closeAllMenus();
    const src = this.editor.getValue();
    const meta = this._collectWorkspaceMeta();

    this._setStatus('is-busy', '正在保存工程...');
    try {
      const resp = await fetch('/api/project/save', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({
          path: this.projectPath,
          suggested_name: this.projectName || '未命名工程.lcut',
          source: src,
          meta,
          save_as: saveAs,
        }),
      });
      const data = await resp.json();
      if (!resp.ok || !data.ok) throw new Error(data.error || '保存工程失败');
      if (data.cancelled) {
        this._setStatus('is-ok', '已取消保存');
        return false;
      }
      this.projectPath = data.path;
      this.projectName = data.name;
      this.savedSource = src;
      this.isDirty = false;
      this._updateProjectBadge();
      if (Array.isArray(data.recent)) this.recentProjects = data.recent;
      this._setStatus('is-ok', `已保存 ${stripEmojiStr(this.projectName)}`);
      return true;
    } catch (err) {
      this._setStatus('is-err', stripEmojiStr(err.message));
      return false;
    }
  }

  _toggleMenu(menuEl, anchorEl, beforeOpen = null) {
    const wasHidden = menuEl.hasAttribute('hidden');
    this._closeAllMenus();
    if (!wasHidden) return;
    if (beforeOpen) beforeOpen();
    const rect = anchorEl.getBoundingClientRect();
    menuEl.style.left = `${Math.min(window.innerWidth - 260, Math.max(8, rect.left))}px`;
    menuEl.style.top = `${rect.bottom + 5}px`;
    menuEl.removeAttribute('hidden');
  }

  _closeAllMenus() {
    this.el.recentMenu.setAttribute('hidden', '');
    this.el.exportMenu.setAttribute('hidden', '');
  }

  _renderRecentMenu() {
    let html = '';
    if (this.recentProjects.length > 0) {
      html += this.recentProjects
        .map(
          (r) => `
        <button type="button" class="menu-item" data-recent-path="${String(r.path).replace(/"/g, '&quot;')}">
          <span class="menu-item-title">${stripEmojiStr(r.name)}</span>
          <span class="menu-item-sub">${stripEmojiStr(r.updated_at || r.path)}</span>
        </button>`
        )
        .join('');
    }
    if (this.demoPresets.length > 0) {
      html += `<div style="border-top:1px dashed var(--rule-outer);margin:4px 6px;padding-top:4px;font-size:12px;color:var(--ink-muted);">内置示范工程</div>`;
      html += this.demoPresets
        .map(
          (p) => `
        <button type="button" class="menu-item" data-preset-id="${p.id}">
          <span class="menu-item-title">${stripEmojiStr(p.title)}</span>
          <span class="menu-item-sub">示范脚本 · 点击载入</span>
        </button>`
        )
        .join('');
    }
    if (!html) {
      html = '<div class="menu-empty">暂无最近打开的工程</div>';
    }
    this.el.recentMenu.innerHTML = html;

    this.el.recentMenu.querySelectorAll('[data-recent-path]').forEach((btn) => {
      btn.addEventListener('click', () => {
        const p = btn.getAttribute('data-recent-path');
        if (p) this._openProject(p);
      });
    });
    this.el.recentMenu.querySelectorAll('[data-preset-id]').forEach((btn) => {
      btn.addEventListener('click', async () => {
        const pid = btn.getAttribute('data-preset-id');
        const preset = this.demoPresets.find((x) => x.id === pid);
        if (!preset) return;
        this._closeAllMenus();
        if ((await this._confirmUnsaved('载入示范工程')) !== 'proceed') return;
        this.projectPath = null;
        this.projectName = `${pid}.lcut`;
        this.savedSource = preset.source;
        this.editor.resetHistoryWithValue(preset.source);
        this.isDirty = false;
        this._updateProjectBadge();
        this.compileNow();
      });
    });
  }

  _bindDragAndDrop() {
    const isFileDrag = (e) => e.dataTransfer && Array.from(e.dataTransfer.types || []).includes('Files');
    window.addEventListener('dragenter', (e) => {
      if (!isFileDrag(e)) return;
      e.preventDefault();
      this._dragDepth += 1;
      this.el.dragOverlay.removeAttribute('hidden');
    });
    window.addEventListener('dragover', (e) => {
      if (!isFileDrag(e)) return;
      e.preventDefault();
    });
    window.addEventListener('dragleave', () => {
      if (this._dragDepth > 0) this._dragDepth -= 1;
      if (this._dragDepth === 0) this.el.dragOverlay.setAttribute('hidden', '');
    });
    window.addEventListener('drop', async (e) => {
      if (!isFileDrag(e)) return;
      e.preventDefault();
      this._dragDepth = 0;
      this.el.dragOverlay.setAttribute('hidden', '');
      const f = e.dataTransfer?.files?.[0];
      if (!f) return;
      if (f.name.toLowerCase().endsWith('.lcut') || f.name.toLowerCase().endsWith('.txt')) {
        if ((await this._confirmUnsaved('载入拖入的工程')) !== 'proceed') return;
        await this._loadBrowserFile(f);
      } else {
        this._setStatus('is-warn', '请使用「导入素材夹」整夹扫入音视频素材，或拖入 .lcut 工程文件');
      }
    });
  }

  // ==================== Startup & AI Bridge Polling ====================

  async _loadInitialData() {
    try {
      const [tplRes, preRes, specRes, stateRes] = await Promise.all([
        fetch('/api/templates').then((r) => r.json()).catch(() => ({ templates: [] })),
        fetch('/api/presets').then((r) => r.json()).catch(() => ({ presets: [] })),
        fetch('/api/ai/spec').then((r) => r.json()).catch(() => ({ guide: '' })),
        fetch('/api/project/state').then((r) => r.json()).catch(() => ({})),
      ]);
      this.templatesCatalog = tplRes.templates || [];
      this.demoPresets = preRes.presets || [];
      this.aiGuideText = stripEmojiStr(specRes.guide || '');
      if (typeof stateRes.native_dialog === 'boolean') this.nativeDialogAvailable = stateRes.native_dialog;
      if (Array.isArray(stateRes.recent)) this.recentProjects = stateRes.recent;
      if (Array.isArray(stateRes.media_items) && stateRes.media_items.length > 0) {
        this._applyMediaInventory(stateRes.media_items, []);
      }
      if (stateRes.startup_project) {
        this._loadProjectResponse(stateRes.startup_project);
      }
    } catch (_) {}
  }

  _startAiPoll() {
    setInterval(async () => {
      try {
        const resp = await fetch(`/api/ai/poll?since=${this.aiRev}`);
        if (!resp.ok) return;
        const data = await resp.json();
        if (!data.has_update) return;
        this.aiRev = data.rev;
        this.editor.setValue(data.source || '', true);
        this._refreshDirtyState();
        if (data.compile_result) {
          this.lastResult = data.compile_result;
          this.editor.setErrorLine(0);
          this.el.errorBanner.textContent = '';
          this.preview.setTimeline(data.compile_result);
          this.timeline.setTimeline(data.compile_result);
          this._updateHudSpecs(data.compile_result);
          if (typeof data.seek_time === 'number') {
            this.preview.seekTo(data.seek_time);
          }
          this._setStatus('is-ok', `已接收 AI 推送 (#${data.rev})`);
          this._refreshMediaInventory();
        }
      } catch (_) {}
    }, 900);
  }

  _setStatus(cls, text) {
    this.el.statusPill.classList.remove('is-ok', 'is-busy', 'is-err');
    this.el.statusPill.classList.add(cls);
    this.el.statusText.textContent = stripEmojiStr(text);
  }
}

window.addEventListener('DOMContentLoaded', () => {
  window.__logocut = new LogoCutApp();
});
