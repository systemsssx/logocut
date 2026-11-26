/**
 * LogoCut Line-numbered Code Editor:
 * - 120-step Undo / Redo snapshot stack (Ctrl+Z / Ctrl+Y)
 * - IME-style floating autocomplete for commands AND imported media stems
 * - Real-time cursor line tracking + bidirectional code write-back helpers (pos / OMIT / MARK)
 */

import { COMMAND_CATALOG } from './catalog.js?v=2.1';

function formatSecShort(sec) {
  const s = Math.max(0, Number(sec) || 0);
  const m = Math.floor(s / 60);
  const rem = (s - m * 60).toFixed(2).padStart(5, '0');
  return `${m}:${rem}`;
}

export class CodeEditor {
  constructor(textareaEl, gutterEl, scrollWrapEl, activeBandEl, imePopupEl, callbacks = {}) {
    this.textarea = textareaEl;
    this.gutter = gutterEl;
    this.scrollWrap = scrollWrapEl;
    this.activeBand = activeBandEl;
    this.imePopup = imePopupEl;

    this.onCursorLine = callbacks.onCursorLine || null;
    this.onChange = callbacks.onChange || null;
    this.onHistoryChange = callbacks.onHistoryChange || null;

    this.activeLine = 1;
    this.errorLine = 0;
    this.lineHeight = 22;

    this.undoStack = [{ value: '', start: 0, end: 0 }];
    this.redoStack = [];
    this.maxHistory = 120;
    this.typingDebounceTimer = null;

    this.mediaHints = [];
    this.imeVisible = false;
    this.imeMatches = [];
    this.imeIndex = 0;
    this.imePrefixStart = 0;
    this.imeInQuotes = false;

    this._createMirror();
    this._bindEvents();
    this.syncGutter();
    this._emitHistoryState();
  }

  setMediaHints(items) {
    this.mediaHints = (items || []).map((it) => ({
      cmd: it.stem || it.name,
      mod: 'media',
      sig: `"${it.stem || it.name}"`,
      insert: `"${it.stem || it.name}"`,
      desc: `${it.kind || 'media'} · ${Number(it.duration || 0).toFixed(1)}s (${it.name})`,
    }));
  }

  _createMirror() {
    this.mirror = document.createElement('div');
    this.mirror.className = 'ime-mirror';
    this.scrollWrap.appendChild(this.mirror);
  }

  _bindEvents() {
    this.textarea.addEventListener('input', () => {
      this._autoResizeHeight();
      this.syncGutter();
      this._emitLine();
      this._scheduleHistorySnapshot();
      this._updateImeSuggestions();
      if (this.onChange) this.onChange(this.getValue());
    });

    this.textarea.addEventListener('click', () => {
      this._emitLine();
      this.hideIme();
    });

    this.textarea.addEventListener('keyup', (e) => {
      if (['ArrowUp', 'ArrowDown', 'Enter', 'Tab', 'Escape'].includes(e.key)) return;
      this._emitLine();
    });

    this.textarea.addEventListener('focus', () => this._emitLine());

    this.textarea.addEventListener('blur', () => {
      setTimeout(() => {
        if (document.activeElement !== this.textarea) {
          this.hideIme();
        }
      }, 150);
    });

    this.scrollWrap.addEventListener('scroll', () => {
      this.gutter.scrollTop = this.scrollWrap.scrollTop;
      if (this.imeVisible) this._positionImePopup();
    });

    this.textarea.addEventListener('keydown', (e) => {
      if (this.imeVisible && this.imeMatches.length > 0) {
        if (e.key === 'ArrowDown') {
          e.preventDefault();
          e.stopPropagation();
          this.imeIndex = (this.imeIndex + 1) % this.imeMatches.length;
          this._renderImeList();
          return;
        }
        if (e.key === 'ArrowUp') {
          e.preventDefault();
          e.stopPropagation();
          this.imeIndex = (this.imeIndex - 1 + this.imeMatches.length) % this.imeMatches.length;
          this._renderImeList();
          return;
        }
        if (e.key === 'Enter' || e.key === 'Tab') {
          e.preventDefault();
          e.stopPropagation();
          this._acceptImeCandidate(this.imeIndex);
          return;
        }
        if (e.key === 'Escape') {
          e.preventDefault();
          e.stopPropagation();
          this.hideIme();
          return;
        }
      }

      if ((e.ctrlKey || e.metaKey) && !e.altKey) {
        const k = e.key.toLowerCase();
        if (k === 'z' && !e.shiftKey) {
          e.preventDefault();
          this.undo();
          return;
        }
        if (k === 'y' || (k === 'z' && e.shiftKey)) {
          e.preventDefault();
          this.redo();
          return;
        }
      }

      if (e.key === 'Tab') {
        e.preventDefault();
        this.pushHistoryNow();
        const start = this.textarea.selectionStart;
        const end = this.textarea.selectionEnd;
        const val = this.textarea.value;
        this.textarea.value = val.slice(0, start) + '  ' + val.slice(end);
        this.textarea.selectionStart = this.textarea.selectionEnd = start + 2;
        this._afterProgrammaticEdit();
      }
    });

    if (this.imePopup) {
      this.imePopup.addEventListener('mousedown', (e) => e.preventDefault());
      this.imePopup.addEventListener('click', (e) => {
        const item = e.target.closest('.ime-item');
        if (!item) return;
        const idx = Number(item.getAttribute('data-idx'));
        if (!Number.isNaN(idx)) {
          this._acceptImeCandidate(idx);
          this.textarea.focus();
        }
      });
    }
  }

  _currentSnap() {
    return {
      value: this.textarea.value,
      start: this.textarea.selectionStart || 0,
      end: this.textarea.selectionEnd || 0,
    };
  }

  _scheduleHistorySnapshot() {
    clearTimeout(this.typingDebounceTimer);
    this.typingDebounceTimer = setTimeout(() => {
      this.pushHistoryNow();
    }, 260);
  }

  pushHistoryNow() {
    clearTimeout(this.typingDebounceTimer);
    const snap = this._currentSnap();
    const top = this.undoStack[this.undoStack.length - 1];
    if (top && top.value === snap.value) return;
    this.undoStack.push(snap);
    if (this.undoStack.length > this.maxHistory) {
      this.undoStack.shift();
    }
    this.redoStack = [];
    this._emitHistoryState();
  }

  canUndo() {
    return this.undoStack.length > 1 || (
      this.undoStack.length === 1 && this.textarea.value !== this.undoStack[0].value
    );
  }

  canRedo() {
    return this.redoStack.length > 0;
  }

  undo() {
    clearTimeout(this.typingDebounceTimer);
    const curVal = this.textarea.value;
    const top = this.undoStack[this.undoStack.length - 1];
    if (top && top.value !== curVal) {
      this.redoStack.push(this._currentSnap());
      this._restoreSnap(top);
      return true;
    }
    if (this.undoStack.length <= 1) return false;
    const popped = this.undoStack.pop();
    this.redoStack.push(popped);
    this._restoreSnap(this.undoStack[this.undoStack.length - 1]);
    return true;
  }

  redo() {
    clearTimeout(this.typingDebounceTimer);
    if (this.redoStack.length === 0) return false;
    const next = this.redoStack.pop();
    this.undoStack.push(next);
    this._restoreSnap(next);
    return true;
  }

  _restoreSnap(snap) {
    this.textarea.value = snap.value;
    this.textarea.selectionStart = snap.start;
    this.textarea.selectionEnd = snap.end;
    this.hideIme();
    this._autoResizeHeight();
    this.syncGutter();
    this._emitLine(true, true);
    this._emitHistoryState();
    if (this.onChange) this.onChange(this.getValue(), true);
  }

  _emitHistoryState() {
    if (this.onHistoryChange) {
      this.onHistoryChange({ canUndo: this.canUndo(), canRedo: this.canRedo() });
    }
  }

  getValue() {
    return this.textarea.value;
  }

  setValue(text, recordHistory = true) {
    if (recordHistory) this.pushHistoryNow();
    this.textarea.value = text || '';
    this.errorLine = 0;
    this.hideIme();
    this._autoResizeHeight();
    this.syncGutter();
    this._emitLine(true, true);
    if (recordHistory) this.pushHistoryNow();
  }

  resetHistoryWithValue(text) {
    clearTimeout(this.typingDebounceTimer);
    this.textarea.value = text || '';
    this.textarea.selectionStart = 0;
    this.textarea.selectionEnd = 0;
    this.errorLine = 0;
    this.undoStack = [{ value: this.textarea.value, start: 0, end: 0 }];
    this.redoStack = [];
    this.hideIme();
    this._autoResizeHeight();
    this.syncGutter();
    this._emitLine(true, true);
    this._emitHistoryState();
  }

  setCursorLine(lineNum, programmatic = false) {
    const targetLn = Math.max(1, Number(lineNum) || 1);
    const lines = this.textarea.value.split('\n');
    const clamped = Math.min(targetLn, lines.length);
    let offset = 0;
    for (let i = 0; i < clamped - 1; i++) {
      offset += lines[i].length + 1;
    }
    this.textarea.selectionStart = offset;
    this.textarea.selectionEnd = offset;
    this._emitLine(true, programmatic);
    const targetTop = Math.max(0, (clamped - 4) * this.lineHeight);
    this.scrollWrap.scrollTop = targetTop;
  }

  appendCode(blockText) {
    this.pushHistoryNow();
    const cur = this.textarea.value;
    const trimmed = cur.replace(/\s+$/, '');
    const sep = trimmed.length > 0 ? '\n\n' : '';
    const next = trimmed + sep + blockText.trim() + '\n';
    this.textarea.value = next;
    this.textarea.selectionStart = this.textarea.selectionEnd = next.length;
    this.errorLine = 0;
    this.hideIme();
    this._autoResizeHeight();
    this.syncGutter();
    this._emitLine(true, true);
    this.pushHistoryNow();
    this.scrollWrap.scrollTop = this.scrollWrap.scrollHeight;
  }

  prependCode(blockText) {
    this.pushHistoryNow();
    const cur = this.textarea.value.replace(/^\s+/, '');
    const next = blockText.trim() + (cur ? '\n\n' + cur : '\n');
    this.textarea.value = next;
    this.textarea.selectionStart = this.textarea.selectionEnd = 0;
    this._afterProgrammaticEdit();
  }

  insertSnippet(snippet) {
    this.pushHistoryNow();
    const start = this.textarea.selectionStart ?? this.textarea.value.length;
    const end = this.textarea.selectionEnd ?? start;
    const val = this.textarea.value;
    const prefix = start > 0 && val[start - 1] !== '\n' ? '\n' : '';
    const ins = prefix + snippet + '\n';
    this.textarea.value = val.slice(0, start) + ins + val.slice(end);
    this.textarea.selectionStart = this.textarea.selectionEnd = start + ins.length;
    this._afterProgrammaticEdit();
    this.textarea.focus();
  }

  /** Insert inline text (such as a timestamp or time range) directly at the caret */
  insertTextAtCursor(text) {
    if (!text) return;
    this.pushHistoryNow();
    const start = this.textarea.selectionStart ?? this.textarea.value.length;
    const end = this.textarea.selectionEnd ?? start;
    const val = this.textarea.value;
    this.textarea.value = val.slice(0, start) + text + val.slice(end);
    const nextPos = start + text.length;
    this.textarea.selectionStart = this.textarea.selectionEnd = nextPos;
    this._afterProgrammaticEdit();
    this.textarea.focus();
  }

  /** Write back dragged monitor pos=(x%, y%) onto the target source line */
  updatePosInLine(lineNum, xPct, yPct) {
    const lnIdx = Math.max(0, Number(lineNum) - 1);
    const lines = this.textarea.value.split('\n');
    if (lnIdx >= lines.length) return false;
    this.pushHistoryNow();
    const rawLine = lines[lnIdx];
    const posStr = `pos=(${xPct.toFixed(1)}%, ${yPct.toFixed(1)}%)`;

    // Split off trailing // comment if any
    const cmtIdx = rawLine.indexOf('//');
    let head = cmtIdx >= 0 ? rawLine.slice(0, cmtIdx) : rawLine;
    const tail = cmtIdx >= 0 ? rawLine.slice(cmtIdx) : '';

    const posRegex = /\bpos\s*=\s*(?:\([^)]*\)|[A-Za-z0-9_+-]+)(?:\s*->\s*(?:\([^)]*\)|[A-Za-z0-9_+-]+))?/i;
    if (posRegex.test(head)) {
      head = head.replace(posRegex, posStr);
    } else if (head.trimEnd().endsWith('{')) {
      const bracePos = head.lastIndexOf('{');
      head = head.slice(0, bracePos).trimEnd() + ' ' + posStr + ' ' + head.slice(bracePos);
    } else {
      head = head.trimEnd() + ' ' + posStr;
    }

    lines[lnIdx] = tail ? `${head.trimEnd()}  ${tail}` : head;
    this.textarea.value = lines.join('\n');
    this._afterProgrammaticEdit();
    return true;
  }

  /** Insert OMIT a..b inside a CLIP block (upgrading single-line CLIP into block if needed) */
  insertOmitInClip(clipLine, srcStart, srcEnd) {
    const lnIdx = Math.max(0, Number(clipLine) - 1);
    const lines = this.textarea.value.split('\n');
    if (lnIdx >= lines.length) return false;
    this.pushHistoryNow();

    const omitStmt = `OMIT ${formatSecShort(srcStart)}..${formatSecShort(srcEnd)}`;
    const line = lines[lnIdx];
    const indentMatch = line.match(/^(\s*)/);
    const baseIndent = indentMatch ? indentMatch[1] : '';

    if (line.includes('{')) {
      // Handle single-line `{ ... }` or multi-line `{`
      if (line.includes('}')) {
        const rIdx = line.lastIndexOf('}');
        lines[lnIdx] = line.slice(0, rIdx).trimEnd() + `\n${baseIndent}  ${omitStmt}\n${baseIndent}` + line.slice(rIdx);
      } else {
        lines.splice(lnIdx + 1, 0, `${baseIndent}  ${omitStmt}`);
      }
    } else {
      const cmtIdx = line.indexOf('//');
      const head = (cmtIdx >= 0 ? line.slice(0, cmtIdx) : line).trimEnd();
      const tail = cmtIdx >= 0 ? '  ' + line.slice(cmtIdx) : '';
      lines[lnIdx] = `${head} {${tail}\n${baseIndent}  ${omitStmt}\n${baseIndent}}`;
    }

    this.textarea.value = lines.join('\n');
    this._afterProgrammaticEdit();
    this.setCursorLine(lnIdx + 2, true);
    return true;
  }

  insertMarkNearCursor(markName, timeSec = null) {
    this.pushHistoryNow();
    const lines = this.textarea.value.split('\n');
    const lnIdx = Math.min(lines.length - 1, Math.max(0, this.activeLine - 1));
    const indentMatch = (lines[lnIdx] || '').match(/^(\s*)/);
    const indent = indentMatch ? indentMatch[1] : '';
    const hasTime = typeof timeSec === 'number' && Number.isFinite(timeSec);
    const stmt = hasTime ? `${indent}MARK "${markName}" AT ${formatSecShort(timeSec)}` : `${indent}MARK "${markName}"`;
    lines.splice(lnIdx + 1, 0, stmt);
    this.textarea.value = lines.join('\n');
    this._afterProgrammaticEdit();
    this.setCursorLine(lnIdx + 2, true);
  }

  _afterProgrammaticEdit() {
    this._autoResizeHeight();
    this.syncGutter();
    this._emitLine(true, true);
    this.pushHistoryNow();
    if (this.onChange) this.onChange(this.getValue(), true);
  }

  // ==================== IME Autocomplete Popup ====================

  _updateImeSuggestions() {
    if (!this.imePopup) return;
    const pos = this.textarea.selectionStart || 0;
    const textBefore = this.textarea.value.slice(0, pos);
    const lineStart = textBefore.lastIndexOf('\n') + 1;
    const curLineBefore = textBefore.slice(lineStart);
    if (curLineBefore.includes('//') || curLineBefore.includes('#') || curLineBefore.includes(';')) {
      this.hideIme();
      return;
    }

    // Check if typing inside quotes for media hints
    const quoteCount = (curLineBefore.match(/"/g) || []).length;
    if (quoteCount % 2 === 1 && this.mediaHints.length > 0) {
      const lastQ = curLineBefore.lastIndexOf('"');
      const qPrefix = curLineBefore.slice(lastQ + 1);
      if (qPrefix.length >= 0) {
        const ql = qPrefix.toLowerCase();
        const hits = this.mediaHints.filter((m) => !ql || m.cmd.toLowerCase().includes(ql)).slice(0, 6);
        if (hits.length > 0) {
          this.imePrefixStart = pos - qPrefix.length - 1;
          this.imeMatches = hits;
          this.imeIndex = 0;
          this.imeInQuotes = true;
          this.imeVisible = true;
          this._renderImeList();
          this._positionImePopup();
          this.imePopup.removeAttribute('hidden');
          return;
        }
      }
    }

    this.imeInQuotes = false;
    const match = curLineBefore.match(/([A-Za-z_][A-Za-z0-9_]*)$/);
    if (!match || match[1].length < 1) {
      this.hideIme();
      return;
    }

    const word = match[1];
    const upper = word.toUpperCase();
    this.imePrefixStart = pos - word.length;

    const prefixHits = [];
    const containsHits = [];
    for (const item of COMMAND_CATALOG) {
      const cmdU = item.cmd.toUpperCase();
      if (cmdU === upper) continue;
      if (cmdU.startsWith(upper)) {
        prefixHits.push(item);
      } else if (cmdU.includes(upper) || item.desc.toUpperCase().includes(upper)) {
        containsHits.push(item);
      }
    }

    const merged = prefixHits.concat(containsHits).slice(0, 6);
    if (merged.length === 0) {
      this.hideIme();
      return;
    }

    this.imeMatches = merged;
    this.imeIndex = 0;
    this.imeVisible = true;
    this._renderImeList();
    this._positionImePopup();
    this.imePopup.removeAttribute('hidden');
  }

  _renderImeList() {
    if (!this.imePopup) return;
    const modLabels = { edit: '剪辑', mark: '标记', audio: '音字', fx: '特效', logic: '打包', media: '素材' };
    this.imePopup.innerHTML = this.imeMatches
      .map((item, idx) => {
        const activeCls = idx === this.imeIndex ? ' is-selected' : '';
        return `
          <div class="ime-item${activeCls}" data-idx="${idx}">
            <span class="ime-num">${idx + 1}</span>
            <span class="ime-tag">${modLabels[item.mod] || ''}</span>
            <span class="ime-sig">${item.sig}</span>
            <span class="ime-desc">${item.desc}</span>
          </div>`;
      })
      .join('');
  }

  _positionImePopup() {
    if (!this.imePopup || !this.mirror) return;
    const pos = this.textarea.selectionStart || 0;
    const textBefore = this.textarea.value.slice(0, pos);
    this.mirror.style.width = `${this.textarea.clientWidth}px`;
    this.mirror.textContent = textBefore;
    const marker = document.createElement('span');
    marker.textContent = '\u200b';
    this.mirror.appendChild(marker);

    const caretTop = marker.offsetTop - this.scrollWrap.scrollTop;
    const caretLeft = marker.offsetLeft - this.scrollWrap.scrollLeft;

    const wrapRect = this.scrollWrap.getBoundingClientRect();
    const left = Math.max(8, Math.min(wrapRect.width - 350, caretLeft));
    let top = caretTop + this.lineHeight + 4;
    if (top + 185 > wrapRect.height && caretTop > 170) {
      top = Math.max(6, caretTop - 180);
    }

    this.imePopup.style.left = `${left}px`;
    this.imePopup.style.top = `${top}px`;
  }

  _acceptImeCandidate(idx) {
    const item = this.imeMatches[idx];
    if (!item) return;
    this.pushHistoryNow();

    const pos = this.textarea.selectionStart || 0;
    const val = this.textarea.value;
    let token = item.insert.includes('\n') ? `${item.cmd} ` : item.insert;
    if (this.imeInQuotes) {
      token = item.insert;
    }
    const before = val.slice(0, this.imePrefixStart);
    let after = val.slice(pos);
    if (this.imeInQuotes && after.startsWith('"')) {
      after = after.slice(1);
    }

    this.textarea.value = before + token + after;
    const newCaret = before.length + token.length;
    this.textarea.selectionStart = this.textarea.selectionEnd = newCaret;
    this.hideIme();
    this._afterProgrammaticEdit();
  }

  hideIme() {
    this.imeVisible = false;
    this.imeMatches = [];
    if (this.imePopup) {
      this.imePopup.setAttribute('hidden', '');
    }
  }

  setErrorLine(line) {
    this.errorLine = Number(line) || 0;
    this.syncGutter();
  }

  getCurrentLine() {
    const pos = this.textarea.selectionStart || 0;
    const slice = this.textarea.value.slice(0, pos);
    return slice.split('\n').length;
  }

  _emitLine(force = false, programmatic = false) {
    const line = this.getCurrentLine();
    if (line !== this.activeLine || force) {
      this.activeLine = line;
      this._updateActiveBand();
      this._updateGutterHighlight();
      if (this.onCursorLine) this.onCursorLine(line, programmatic);
    }
  }

  _updateActiveBand() {
    const top = 10 + (this.activeLine - 1) * this.lineHeight;
    this.activeBand.style.top = `${top}px`;
  }

  _autoResizeHeight() {
    const lines = Math.max(24, this.textarea.value.split('\n').length + 4);
    const needed = 20 + lines * this.lineHeight;
    this.textarea.style.height = `${needed}px`;
  }

  syncGutter() {
    const count = Math.max(1, this.textarea.value.split('\n').length);
    let html = '';
    for (let i = 1; i <= count; i++) {
      let cls = 'gutter-line';
      if (i === this.activeLine) cls += ' is-active';
      if (i === this.errorLine) cls += ' is-error';
      html += `<div class="${cls}" data-line="${i}">${i}</div>`;
    }
    this.gutter.innerHTML = html;
    this._updateActiveBand();
  }

  _updateGutterHighlight() {
    const children = this.gutter.children;
    for (let i = 0; i < children.length; i++) {
      const el = children[i];
      const ln = i + 1;
      el.classList.toggle('is-active', ln === this.activeLine);
      el.classList.toggle('is-error', ln === this.errorLine);
    }
  }
}
