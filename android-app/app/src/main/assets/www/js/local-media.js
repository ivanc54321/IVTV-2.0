/* ==========================================================================
   IVTV 2.0 — DIRECT HARD-DRIVE LOCAL MEDIA PLAYER CONTROLLER
   Streams video & audio files directly off your hard drive via HTTP 206
   byte-range streaming (/api/local/browse + /api/local/stream) with a native
   Windows Explorer folder picker (/api/local/pick-folder) — ZERO browser
   "Upload files to this site?" prompts!
   ========================================================================== */

(function () {
  const LAST_FOLDER_KEY = 'ivtv_local_media_folder_v1';
  const VIDEO_EXTS = new Set([
    'mp4', 'mkv', 'webm', 'mov', 'qt', 'm4v', 'avi', 'ogv', 'ogm',
    'ts', 'mts', 'm2t', 'm2ts', 'vob', 'wmv', 'asf', 'flv',
    'mpg', 'mpeg', 'mpe', 'm1v', 'm2v', '3gp', '3g2',
    'divx', 'mxf', 'rm', 'rmvb'
  ]);
  const AUDIO_EXTS = new Set(['mp3', 'flac', 'wav', 'm4a', 'aac', 'ogg', 'opus', 'wma']);

  class IVTVLocalMedia {
    constructor() {
      this.items = [];
      this.locations = [];
      this.folderLabel = '';
      this.activeFilter = 'all'; // 'all' | 'video' | 'audio'
      this.searchQuery = '';
      this.currentIndex = -1;
      this.objectUrls = [];
      this.isPicking = false;
      this.initialized = false;
    }

    formatSize(bytes) {
      if (!bytes || bytes <= 0) return '';
      if (bytes >= 1024 * 1024 * 1024) return `${(bytes / (1024 * 1024 * 1024)).toFixed(2)} GB`;
      if (bytes >= 1024 * 1024) return `${(bytes / (1024 * 1024)).toFixed(1)} MB`;
      return `${Math.max(1, Math.round(bytes / 1024))} KB`;
    }

    cleanTitle(name) {
      return String(name || 'Local Media')
        .replace(/\.[^/.]+$/, '')
        .replace(/[._]+/g, ' ')
        .replace(/\s+/g, ' ')
        .trim();
    }

    escapeHtml(str) {
      return String(str || '')
        .replace(/&/g, '&amp;')
        .replace(/</g, '&lt;')
        .replace(/>/g, '&gt;')
        .replace(/"/g, '&quot;');
    }

    revokeObjectUrls() {
      this.objectUrls.forEach(u => {
        try { URL.revokeObjectURL(u); } catch (e) {}
      });
      this.objectUrls = [];
    }

    async loadQuickLocations() {
      try {
        const res = await fetch('/api/local/locations');
        const data = await res.json();
        if (data && data.success && Array.isArray(data.locations)) {
          this.locations = data.locations;
          this.renderLocations();
        }
      } catch (e) {}
    }

    renderLocations() {
      const wrap = document.getElementById('local-quick-locations-wrap');
      const chipsEl = document.getElementById('local-quick-locations');
      if (!wrap || !chipsEl) return;

      if (!this.locations.length) {
        wrap.style.display = 'none';
        return;
      }

      wrap.style.display = 'flex';
      const activeNorm = (this.folderLabel || '').toLowerCase();
      chipsEl.innerHTML = this.locations.map((loc, idx) => {
        const isActive = activeNorm && activeNorm === String(loc.path || '').toLowerCase();
        return `<button type="button" class="local-loc-chip ${isActive ? 'active' : ''}" data-loc-idx="${idx}" title="Play directly from ${this.escapeHtml(loc.path)}">${this.escapeHtml(loc.label)}</button>`;
      }).join('');
    }

    async loadFromServerPath(folderPath, silent = false, useSaved = false) {
      const cleaned = (folderPath || '').trim();
      try {
        const qs = useSaved && !cleaned
          ? 'saved=1'
          : `path=${encodeURIComponent(cleaned)}`;
        const res = await fetch(`/api/local/browse?${qs}`);
        const data = await res.json();
        if (!data || !data.success) {
          if (!silent && window.showToast) {
            window.showToast(data?.error || 'Could not open that folder on disk', 'info');
          }
          return false;
        }
        if (!data.folder && (!data.items || !data.items.length)) {
          this.render();
          return false;
        }

        this.revokeObjectUrls();
        this.items = (data.items || []).map(it => ({
          ...it,
          name: this.cleanTitle(it.filename || it.name),
          source: 'disk'
        }));
        this.folderLabel = data.folder || cleaned;
        this.currentIndex = -1;

        try { localStorage.setItem(LAST_FOLDER_KEY, this.folderLabel); } catch (e) {}
        const pathInput = document.getElementById('local-folder-path-input');
        if (pathInput) pathInput.value = this.folderLabel;

        this.renderLocations();
        this.render();

        // Refresh Quick Surf if currently open on Local tab
        if (window.ivtvPlayer && window.ivtvPlayer.surfCategory === 'Local') {
          window.ivtvPlayer.renderInPlayerSurfList();
        }

        if (!silent && window.showToast) {
          window.showToast(
            `Playing directly from ${this.folderLabel} (${this.items.length} media file${this.items.length === 1 ? '' : 's'})`,
            'success'
          );
        }
        return true;
      } catch (err) {
        if (!silent && window.showToast) {
          window.showToast('Could not access local drive path', 'info');
        }
        return false;
      }
    }

    async openFolderPicker() {
      if (this.isPicking) return;
      this.isPicking = true;

      const pickLabel = document.getElementById('local-pick-folder-label');
      const surfPickBtn = document.getElementById('surf-local-pick-btn');
      if (pickLabel) pickLabel.textContent = 'Opening Explorer…';
      if (surfPickBtn) surfPickBtn.textContent = '📂 Opening Explorer…';

      try {
        // 1. Primary: Native Windows Explorer Folder Picker via local Python server (zero "Upload to site?" prompt!)
        const res = await fetch('/api/local/pick-folder', {
          method: 'POST',
          headers: { 'Content-Type': 'application/json' },
          body: '{}'
        });
        const data = await res.json();
        if (data && data.success && data.folder) {
          await this.loadFromServerPath(data.folder, false);
          return;
        }
        if (data && data.cancelled) {
          return;
        }

        // 2. Fallback for non-Windows / Android environments: Read-only File System Access API (no upload prompt)
        if (typeof window.showDirectoryPicker === 'function') {
          const dirHandle = await window.showDirectoryPicker({ mode: 'read' });
          await this.loadFromDirectoryHandle(dirHandle);
        } else if (window.showToast) {
          window.showToast('Type or select a drive/folder path to load media directly', 'info');
        }
      } catch (err) {
        if (err && err.name === 'AbortError') return;
        if (typeof window.showDirectoryPicker === 'function') {
          try {
            const dirHandle = await window.showDirectoryPicker({ mode: 'read' });
            await this.loadFromDirectoryHandle(dirHandle);
          } catch (e) {}
        }
      } finally {
        this.isPicking = false;
        if (pickLabel) pickLabel.textContent = 'Browse Hard Drive';
        if (surfPickBtn) surfPickBtn.textContent = '📂 Browse Hard Drive';
      }
    }

    async loadFromDirectoryHandle(dirHandle) {
      if (!dirHandle) return;
      this.revokeObjectUrls();
      const parsed = [];

      const scanDir = async (handle, prefix = '', depth = 0) => {
        if (depth > 3 || parsed.length >= 400) return;
        for await (const entry of handle.values()) {
          if (parsed.length >= 400) break;
          if (entry.kind === 'file') {
            const ext = (entry.name.split('.').pop() || '').toLowerCase();
            const isVideo = VIDEO_EXTS.has(ext);
            const isAudio = AUDIO_EXTS.has(ext);
            if (!isVideo && !isAudio) continue;
            const file = await entry.getFile();
            const objUrl = URL.createObjectURL(file);
            this.objectUrls.push(objUrl);
            parsed.push({
              id: `fs-${parsed.length}-${entry.name}`,
              name: this.cleanTitle(entry.name),
              filename: entry.name,
              ext: ext.toUpperCase(),
              kind: isVideo ? 'video' : 'audio',
              size: file.size || 0,
              relPath: prefix ? `${prefix}/${entry.name}` : entry.name,
              streamUrl: objUrl,
              source: 'fs-handle'
            });
          } else if (entry.kind === 'directory' && !entry.name.startsWith('.')) {
            await scanDir(entry, prefix ? `${prefix}/${entry.name}` : entry.name, depth + 1);
          }
        }
      };

      await scanDir(dirHandle);
      parsed.sort((a, b) => a.name.localeCompare(b.name));
      this.items = parsed;
      this.folderLabel = dirHandle.name || 'Selected Folder';
      this.currentIndex = -1;
      this.render();
      if (window.ivtvPlayer && window.ivtvPlayer.surfCategory === 'Local') {
        window.ivtvPlayer.renderInPlayerSurfList();
      }
      if (window.showToast) {
        window.showToast(`Opened ${parsed.length} media file${parsed.length === 1 ? '' : 's'} from "${this.folderLabel}"`, 'success');
      }
    }

    getFilteredItems() {
      let list = this.items;
      if (this.activeFilter !== 'all') {
        list = list.filter(it => it.kind === this.activeFilter);
      }
      if (this.searchQuery) {
        const q = this.searchQuery.toLowerCase();
        list = list.filter(it =>
          it.name.toLowerCase().includes(q) ||
          (it.ext || '').toLowerCase().includes(q) ||
          (it.relPath || '').toLowerCase().includes(q)
        );
      }
      return list;
    }

    playItem(item) {
      if (!item || !item.streamUrl) return;
      const idx = this.items.findIndex(i => i.id === item.id);
      this.currentIndex = idx;
      if (window.ivtvPlayer && typeof window.ivtvPlayer.openLocalMedia === 'function') {
        window.ivtvPlayer.openLocalMedia(item, this.folderLabel);
      }
      this.render();
    }

    stepMedia(delta) {
      if (!this.items.length) return false;
      const nextIdx = (this.currentIndex + delta + this.items.length) % this.items.length;
      this.playItem(this.items[nextIdx]);
      return true;
    }

    scrollToHub() {
      if (window.ivtvPlayer && typeof window.ivtvPlayer.closePlayer === 'function') {
        const modal = document.getElementById('theater-modal');
        if (modal && modal.classList.contains('active')) {
          window.ivtvPlayer.closePlayer();
        }
      }
      const sec = document.getElementById('local-media-section');
      if (sec) sec.scrollIntoView({ behavior: 'smooth', block: 'start' });
    }

    render() {
      const track = document.getElementById('local-media-track');
      const countEl = document.getElementById('local-media-counter');
      const folderBadge = document.getElementById('local-media-folder-label');
      const tabsEl = document.getElementById('local-media-tabs');
      if (!track) return;

      if (tabsEl) {
        tabsEl.querySelectorAll('.local-tab-btn').forEach(b => {
          b.classList.toggle('active', b.dataset.localFilter === this.activeFilter);
        });
      }

      const filtered = this.getFilteredItems();
      if (countEl) {
        countEl.textContent = `${filtered.length} ${filtered.length === 1 ? 'File' : 'Files'}`;
      }
      if (folderBadge) {
        folderBadge.textContent = this.folderLabel ? `📁 ${this.folderLabel}` : 'No folder selected';
      }

      if (!filtered.length) {
        track.innerHTML = `
          <div class="local-empty-state">
            <span>${this.items.length ? 'No files match this filter.' : 'Click "Browse Hard Drive" or pick a drive/folder above to play movies, videos, and music directly off your hard drive (zero upload).'}</span>
          </div>
        `;
        return;
      }

      const activeItem = this.currentIndex >= 0 ? this.items[this.currentIndex] : null;
      track.innerHTML = filtered.map((item, idx) => {
        const isPlaying = activeItem && activeItem.id === item.id;
        const iconSvg = item.kind === 'video'
          ? `<svg width="28" height="28" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round"><rect x="2" y="4" width="20" height="16" rx="2"/><polygon points="10 9 15 12 10 15 10 9" fill="currentColor"/></svg>`
          : `<svg width="28" height="28" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round"><path d="M9 18V5l12-2v13"/><circle cx="6" cy="18" r="3"/><circle cx="18" cy="16" r="3"/></svg>`;

        return `
          <div class="local-media-card channel-card ${isPlaying ? 'active' : ''}" data-local-idx="${idx}" tabindex="0" title="${this.escapeHtml(item.filename)}">
            <div class="local-card-top">
              <span class="local-card-icon ${item.kind}">${iconSvg}</span>
              <span class="local-card-meta-right">
                <span class="local-card-ext">${this.escapeHtml(item.ext)}</span>
                ${item.size ? `<span class="local-card-size">${this.formatSize(item.size)}</span>` : ''}
              </span>
            </div>
            <div class="local-card-body">
              <div class="local-card-title">${this.escapeHtml(item.name)}</div>
              <div class="local-card-sub">
                <span>${item.kind === 'video' ? 'Direct Disk Video' : 'Direct Disk Audio'}</span>
                ${isPlaying ? '<span class="local-playing-tag">● PLAYING</span>' : ''}
              </div>
            </div>
          </div>
        `;
      }).join('');

      this._renderedFiltered = filtered;
    }

    init() {
      if (this.initialized) return;
      this.initialized = true;

      document.getElementById('local-pick-folder-btn')?.addEventListener('click', () => {
        this.openFolderPicker();
      });

      const chipsEl = document.getElementById('local-quick-locations');
      if (chipsEl) {
        chipsEl.addEventListener('click', (e) => {
          const chip = e.target.closest('.local-loc-chip');
          if (!chip) return;
          const loc = this.locations[Number(chip.dataset.locIdx)];
          if (loc && loc.path) {
            this.loadFromServerPath(loc.path, false);
          }
        });
      }

      const pathForm = document.getElementById('local-folder-path-form');
      const pathInput = document.getElementById('local-folder-path-input');
      if (pathForm && pathInput) {
        pathForm.addEventListener('submit', (e) => {
          e.preventDefault();
          this.loadFromServerPath(pathInput.value, false);
        });
      }

      const tabsEl = document.getElementById('local-media-tabs');
      if (tabsEl) {
        tabsEl.addEventListener('click', (e) => {
          const btn = e.target.closest('.local-tab-btn');
          if (!btn) return;
          this.activeFilter = btn.dataset.localFilter || 'all';
          this.render();
        });
      }

      const searchInput = document.getElementById('local-media-search');
      if (searchInput) {
        searchInput.addEventListener('input', (e) => {
          this.searchQuery = e.target.value.trim();
          this.render();
        });
      }

      const track = document.getElementById('local-media-track');
      if (track) {
        track.addEventListener('click', (e) => {
          const card = e.target.closest('.local-media-card');
          if (!card || !this._renderedFiltered) return;
          const item = this._renderedFiltered[Number(card.dataset.localIdx)];
          if (item) this.playItem(item);
        });
      }

      // Wire Watch Live Theater Menu -> Open Quick Surf directly on 📁 Local tab!
      const theaterLocalBtn = document.getElementById('theater-local-btn');
      if (theaterLocalBtn) {
        theaterLocalBtn.addEventListener('click', (e) => {
          e.preventDefault();
          e.stopPropagation();
          document.getElementById('theater-more-menu-wrapper')?.classList.remove('open');
          if (window.ivtvPlayer && window.ivtvPlayer.isOpen) {
            window.ivtvPlayer.surfCategory = 'Local';
            document.querySelectorAll('#theater-surf-cats .surf-cat-pill').forEach(p => {
              p.classList.toggle('active', p.dataset.category === 'Local');
            });
            window.ivtvPlayer.toggleSurfDrawer(true);
            window.ivtvPlayer.renderInPlayerSurfList();
          } else {
            this.scrollToHub();
          }
        });
      }

      document.querySelectorAll('[data-nav="local-media"]').forEach(el => {
        el.addEventListener('click', (e) => {
          e.preventDefault();
          this.scrollToHub();
        });
      });

      this.loadQuickLocations();

      // Auto-restore last hard-drive folder silently from localStorage or server disk state
      let savedFolder = '';
      try { savedFolder = localStorage.getItem(LAST_FOLDER_KEY) || ''; } catch (e) {}
      if (savedFolder) {
        this.loadFromServerPath(savedFolder, true, false);
      } else {
        this.loadFromServerPath('', true, true);
      }
    }
  }

  window.ivtvLocalMedia = new IVTVLocalMedia();
  document.addEventListener('DOMContentLoaded', () => {
    setTimeout(() => window.ivtvLocalMedia.init(), 300);
  });
})();
