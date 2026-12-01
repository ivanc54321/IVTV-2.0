/* ==========================================================================
   IVTV 2.0 — G10S AIR MOUSE & VOICE REMOTE 2D SPATIAL NAVIGATION ENGINE
   - Seamless D-Pad <-> Gyro Air-Mouse pointer handoff
   - Full-app 2D spatial focus (Homepage, Quick Surf, Side Guide, Menus, Modals)
   - Fast PAGE ^ / PAGE v list & carousel jumping
   - Inline Voice-to-Text Dictation Mic on Search Inputs
   - Visual G10S Remote Cheat-Sheet Modal
   ========================================================================== */

(function () {
  const SEARCH_INPUT_IDS = [
    'nav-search-input',
    'smart-ai-input',
    'yt-search-input',
    'theater-surf-search',
    'side-guide-search-input',
    'radio-search-input'
  ];

  class IVTVRemoteNavigator {
    constructor() {
      this.dpadMode = false;
      this.lastPointerX = null;
      this.lastPointerY = null;
      this.dictationRec = null;
      this.dictatingInput = null;
      this.dictatingBtn = null;
      this.initialized = false;
    }

    init() {
      if (this.initialized) return;
      this.initialized = true;

      this.injectRemoteGuideModal();
      this.injectSearchMicButtons();
      this.observeDynamicCards();
      this.bindModeHandoff();
      this.bindGlobalKeys();
      this.bindMenuTriggers();
    }

    enableDpadMode() {
      if (!this.dpadMode) {
        this.dpadMode = true;
        document.body.classList.add('remote-dpad-active');
      }
    }

    disableDpadMode() {
      if (this.dpadMode) {
        this.dpadMode = false;
        document.body.classList.remove('remote-dpad-active');
      }
    }

    bindModeHandoff() {
      window.addEventListener('pointermove', (e) => {
        if (this.lastPointerX === null) {
          this.lastPointerX = e.clientX;
          this.lastPointerY = e.clientY;
          return;
        }
        const dist = Math.hypot(e.clientX - this.lastPointerX, e.clientY - this.lastPointerY);
        if (dist > 7) {
          this.lastPointerX = e.clientX;
          this.lastPointerY = e.clientY;
          this.disableDpadMode();
        }
      }, { passive: true });

      window.addEventListener('mousedown', () => {
        this.disableDpadMode();
      }, { passive: true });
    }

    /* ========================================================================
       DYNAMIC CARD FOCUSABILITY (TABINDEX="0" ON ALL INTERACTIVE CARDS)
       ======================================================================== */
    tagFocusableCards(root = document) {
      const cardSelectors = [
        '.channel-card',
        '.top-ranked-card',
        '.yt-video-card',
        '.local-media-card',
        '.radio-station-card',
        '.surf-channel-item',
        '.side-guide-card',
        '.epg-program-block',
        '.epg-channel-info'
      ].join(',');

      root.querySelectorAll(cardSelectors).forEach((el) => {
        if (!el.hasAttribute('tabindex')) {
          el.setAttribute('tabindex', '0');
        }
      });
    }

    observeDynamicCards() {
      this.tagFocusableCards(document);
      let rafPending = false;
      const obs = new MutationObserver(() => {
        if (rafPending) return;
        rafPending = true;
        requestAnimationFrame(() => {
          rafPending = false;
          this.tagFocusableCards(document);
        });
      });
      obs.observe(document.body, { childList: true, subtree: true });
    }

    /* ========================================================================
       ACTIVE NAVIGATION SCOPE RESOLVER
       ======================================================================== */
    isVisible(el) {
      if (!el || !el.isConnected) return false;
      if (el.disabled || el.getAttribute('aria-hidden') === 'true' || el.classList.contains('hidden')) return false;
      const style = window.getComputedStyle(el);
      if (style.display === 'none' || style.visibility === 'hidden') {
        return false;
      }
      const rect = el.getBoundingClientRect();
      return rect.width > 2 && rect.height > 2;
    }

    getActiveScope() {
      const remoteModal = document.getElementById('remote-guide-modal');
      if (remoteModal && remoteModal.classList.contains('active')) {
        return { id: 'remote-guide', root: remoteModal };
      }

      const accountModal = document.getElementById('account-modal-overlay');
      if (accountModal && accountModal.classList.contains('active')) {
        return { id: 'account-modal', root: accountModal };
      }

      const epgDetails = document.getElementById('epg-details-modal');
      if (epgDetails && epgDetails.classList.contains('active')) {
        return { id: 'epg-details', root: epgDetails };
      }

      const tvGuideModal = document.getElementById('tv-guide-modal');
      if (tvGuideModal && tvGuideModal.classList.contains('active')) {
        return { id: 'tv-guide-modal', root: tvGuideModal };
      }

      const radioModal = document.getElementById('radio-studio-modal');
      if (radioModal && radioModal.classList.contains('active')) {
        return { id: 'radio-studio', root: radioModal };
      }

      const voiceHud = document.getElementById('theater-voice-hud');
      if (voiceHud && !voiceHud.classList.contains('hidden')) {
        if (
          voiceHud.classList.contains('cmd-open') ||
          voiceHud.classList.contains('key-open') ||
          voiceHud.contains(document.activeElement)
        ) {
          return { id: 'voice-hud', root: voiceHud };
        }
      }

      const theaterModal = document.getElementById('theater-modal');
      if (theaterModal && theaterModal.classList.contains('active')) {
        const moreMenuWrapper = document.getElementById('theater-more-menu-wrapper');
        const moreMenuDropdown = document.getElementById('theater-more-menu-dropdown');
        if (moreMenuWrapper && moreMenuWrapper.classList.contains('open') && moreMenuDropdown) {
          return { id: 'theater-menu', root: moreMenuDropdown };
        }

        const surfDrawer = document.getElementById('theater-surf-drawer');
        if (surfDrawer && !surfDrawer.classList.contains('collapsed')) {
          return { id: 'quick-surf', root: surfDrawer };
        }

        const sideGuide = document.getElementById('theater-side-guide');
        if (sideGuide && sideGuide.classList.contains('open')) {
          return { id: 'side-guide', root: sideGuide };
        }

        const errOverlay = document.getElementById('theater-error-overlay');
        if (errOverlay && !errOverlay.classList.contains('hidden')) {
          return { id: 'theater-error', root: errOverlay };
        }

        return { id: 'theater-live', root: document.getElementById('theater-modal-container') || theaterModal };
      }

      const burgerDropdown = document.getElementById('nav-burger-dropdown');
      if (burgerDropdown && this.isVisible(burgerDropdown)) {
        return { id: 'home-burger', root: burgerDropdown };
      }

      return { id: 'homepage', root: document.body };
    }

    getFocusablesIn(root) {
      if (!root) return [];
      this.tagFocusableCards(root);
      const selector = [
        'button:not([disabled])',
        'a[href]',
        'input:not([disabled]):not([type="hidden"]):not([type="file"]):not([type="range"])',
        '[tabindex="0"]'
      ].join(',');

      return [...root.querySelectorAll(selector)].filter((el) => {
        // Skip decorative carousel scroll chevrons & nested hover-only star badges so D-pad lands directly on full cards
        if (
          el.classList.contains('carousel-nav-btn') ||
          el.classList.contains('surf-nav-btn') ||
          el.classList.contains('card-fav-btn') ||
          el.classList.contains('yt-card-save-btn') ||
          el.classList.contains('yt-fav-btn') ||
          el.classList.contains('yt-ext-open-btn') ||
          el.classList.contains('surf-ytm-ext-btn') ||
          el.classList.contains('hero-arrow-btn') ||
          el.id === 'side-guide-edge-close-tab'
        ) {
          return false;
        }
        // Skip elements inside inactive modals when scanning homepage
        if (root === document.body) {
          if (
            el.closest('#theater-modal') ||
            el.closest('#tv-guide-modal') ||
            el.closest('#epg-details-modal') ||
            el.closest('#account-modal-overlay') ||
            el.closest('#radio-studio-modal') ||
            el.closest('#remote-guide-modal') ||
            el.closest('#theater-voice-hud.hidden')
          ) {
            return false;
          }
        }
        return this.isVisible(el);
      });
    }

    focusAndReveal(el, inlineAlign = 'nearest') {
      if (!el) return false;
      this.enableDpadMode();
      try {
        el.focus({ preventScroll: true });
      } catch (e) {
        el.focus();
      }
      try {
        el.scrollIntoView({ behavior: 'smooth', block: 'nearest', inline: inlineAlign });
      } catch (e) {}
      return true;
    }

    /* ========================================================================
       SCOPE-TAILORED NAVIGATION HANDLERS
       ======================================================================== */
    navigateVerticalList(items, step) {
      if (!items.length) return false;
      const idx = items.indexOf(document.activeElement);
      const nextIdx = idx === -1
        ? (step > 0 ? 0 : items.length - 1)
        : (idx + step + items.length) % items.length;
      return this.focusAndReveal(items[nextIdx]);
    }

    navigateQuickSurf(dir) {
      const drawer = document.getElementById('theater-surf-drawer');
      if (!drawer) return false;

      const headerEls = this.getFocusablesIn(drawer.querySelector('.surf-header-top'));
      const catEls = [...drawer.querySelectorAll('.surf-cat-pill')].filter((el) => this.isVisible(el));
      const cardEls = [...drawer.querySelectorAll('.surf-channel-item, .surf-empty-action-btn')].filter((el) => this.isVisible(el));

      const active = document.activeElement;
      const inHeader = headerEls.includes(active);
      const inCats = catEls.includes(active);
      const inCards = cardEls.includes(active);

      if (!inHeader && !inCats && !inCards) {
        const currentCard = cardEls.find((c) => c.classList.contains('active')) || cardEls[0] || catEls[0];
        return this.focusAndReveal(currentCard, 'center');
      }

      if (dir === 'left' || dir === 'right') {
        const step = dir === 'right' ? 1 : -1;
        const list = inHeader ? headerEls : (inCats ? catEls : cardEls);
        const idx = list.indexOf(active);
        const nextIdx = Math.max(0, Math.min(list.length - 1, idx + step));
        return this.focusAndReveal(list[nextIdx], 'center');
      }

      if (dir === 'up') {
        if (inCards) {
          const activeCat = catEls.find((p) => p.classList.contains('active')) || catEls[0];
          return this.focusAndReveal(activeCat, 'center');
        }
        if (inCats && headerEls.length) {
          const searchToggle = document.getElementById('theater-surf-search-toggle');
          return this.focusAndReveal(
            (searchToggle && headerEls.includes(searchToggle) ? searchToggle : headerEls[0]),
            'nearest'
          );
        }
        return true;
      }

      if (dir === 'down') {
        if (inHeader) {
          const activeCat = catEls.find((p) => p.classList.contains('active')) || catEls[0];
          return this.focusAndReveal(activeCat, 'center');
        }
        if (inCats && cardEls.length) {
          const currentCard = cardEls.find((c) => c.classList.contains('active')) || cardEls[0];
          return this.focusAndReveal(currentCard, 'center');
        }
        return true;
      }

      return false;
    }

    navigateSideGuide(dir) {
      const guide = document.getElementById('theater-side-guide');
      if (!guide) return false;
      this.tagFocusableCards(guide);

      const headerBtns = this.getFocusablesIn(guide.querySelector('.side-guide-title-row'));
      const searchInput = document.getElementById('side-guide-search-input');
      const searchEls = (searchInput && this.isVisible(searchInput)) ? [searchInput] : [];
      const catEls = [...guide.querySelectorAll('.side-guide-cat-btn')].filter((el) => this.isVisible(el));
      const rowEls = [...guide.querySelectorAll('.side-guide-card')].filter((el) => this.isVisible(el));

      const active = document.activeElement;
      const inHeader = headerBtns.includes(active);
      const inSearch = searchEls.includes(active);
      const inCats = catEls.includes(active);
      const inRows = rowEls.includes(active);
      const parentRow = !inRows ? active?.closest?.('.side-guide-card') : null;

      if (!inHeader && !inSearch && !inCats && !inRows && !parentRow) {
        const activeRow = rowEls.find((r) => r.classList.contains('is-active')) || rowEls[0] || catEls[0];
        return this.focusAndReveal(activeRow);
      }

      if (dir === 'up') {
        if (inRows || parentRow) {
          const row = inRows ? active : parentRow;
          const idx = rowEls.indexOf(row);
          if (idx > 0) return this.focusAndReveal(rowEls[idx - 1]);
          const activeCat = catEls.find((c) => c.classList.contains('active')) || catEls[0];
          return this.focusAndReveal(activeCat, 'center');
        }
        if (inCats) {
          if (searchEls.length) return this.focusAndReveal(searchEls[0]);
          if (headerBtns.length) return this.focusAndReveal(headerBtns[0]);
        }
        if (inSearch && headerBtns.length) {
          return this.focusAndReveal(headerBtns[0]);
        }
        return true;
      }

      if (dir === 'down') {
        if (inHeader) {
          if (searchEls.length) return this.focusAndReveal(searchEls[0]);
          const activeCat = catEls.find((c) => c.classList.contains('active')) || catEls[0];
          return this.focusAndReveal(activeCat, 'center');
        }
        if (inSearch) {
          const activeCat = catEls.find((c) => c.classList.contains('active')) || catEls[0];
          return this.focusAndReveal(activeCat, 'center');
        }
        if (inCats && rowEls.length) {
          const activeRow = rowEls.find((r) => r.classList.contains('is-active')) || rowEls[0];
          return this.focusAndReveal(activeRow);
        }
        if (inRows || parentRow) {
          const row = inRows ? active : parentRow;
          const idx = rowEls.indexOf(row);
          if (idx < rowEls.length - 1) return this.focusAndReveal(rowEls[idx + 1]);
        }
        return true;
      }

      if (dir === 'left' || dir === 'right') {
        const step = dir === 'right' ? 1 : -1;
        if (inCats) {
          const idx = catEls.indexOf(active);
          if (idx === 0 && dir === 'left') {
            window.ivtvPlayer?.toggleSideGuide(false);
            return true;
          }
          const nextIdx = Math.max(0, Math.min(catEls.length - 1, idx + step));
          return this.focusAndReveal(catEls[nextIdx], 'center');
        }
        if (inHeader) {
          const idx = headerBtns.indexOf(active);
          const nextIdx = Math.max(0, Math.min(headerBtns.length - 1, idx + step));
          return this.focusAndReveal(headerBtns[nextIdx]);
        }
        if (inRows && dir === 'right') {
          const subBtn = active.querySelector('.side-guide-expand-btn, .side-guide-fav-btn');
          if (subBtn && this.isVisible(subBtn)) return this.focusAndReveal(subBtn);
          return true;
        }
        if (parentRow && dir === 'left') {
          return this.focusAndReveal(parentRow);
        }
        if (inRows && dir === 'left') {
          // Pressing Left on a channel row closes the split-screen TV Guide back to full video
          window.ivtvPlayer?.toggleSideGuide(false);
          return true;
        }
      }

      return false;
    }

    /* ========================================================================
       GENERAL 2D SPATIAL GEOMETRY (HOMEPAGE, MODALS, RADIO STUDIO, EPG)
       ======================================================================== */
    navigateSpatial(root, dir) {
      const candidates = this.getFocusablesIn(root);
      if (!candidates.length) return false;

      const active = document.activeElement;
      if (!active || !candidates.includes(active)) {
        // Default entry point on Homepage is the shiny Watch Live button or first visible item
        const preferred =
          (root === document.body && document.getElementById('hero-play-btn')) ||
          candidates[0];
        return this.focusAndReveal(preferred && this.isVisible(preferred) ? preferred : candidates[0]);
      }

      // Fast-path for horizontal carousels & pill strips so offscreen overflow items are always reachable
      const horizontalTrack = active.closest(
        '.carousel-track, .nav-pills, .smart-ai-tabs, #smart-ai-presets, #yt-quick-topics, .yt-tabs-row, .epg-category-filters, .radio-genre-pills, .radio-stage-mode-pills, .radio-eq-group'
      );
      if (horizontalTrack && (dir === 'left' || dir === 'right')) {
        const trackItems = this.getFocusablesIn(horizontalTrack);
        const idx = trackItems.indexOf(active);
        if (idx !== -1) {
          const nextIdx = idx + (dir === 'right' ? 1 : -1);
          if (nextIdx >= 0 && nextIdx < trackItems.length) {
            return this.focusAndReveal(trackItems[nextIdx], 'center');
          }
          // At edge of carousel track, stay cleanly at boundary instead of jumping unpredictably
          return true;
        }
      }

      const curRect = active.getBoundingClientRect();
      const curCx = curRect.left + curRect.width / 2;
      const curCy = curRect.top + curRect.height / 2;

      let best = null;
      let bestScore = Infinity;

      for (const el of candidates) {
        if (el === active) continue;
        const r = el.getBoundingClientRect();
        const cx = r.left + r.width / 2;
        const cy = r.top + r.height / 2;
        const dx = cx - curCx;
        const dy = cy - curCy;

        if (dir === 'left' || dir === 'right') {
          if (dir === 'right' && dx <= 4) continue;
          if (dir === 'left' && dx >= -4) continue;
          const overlapY = Math.min(curRect.bottom, r.bottom) - Math.max(curRect.top, r.top);
          const sameRow = overlapY > Math.min(curRect.height, r.height) * 0.25 || Math.abs(dy) < 42;
          if (!sameRow) continue;
          const score = Math.abs(dx) + Math.abs(dy) * 3.5;
          if (score < bestScore) {
            bestScore = score;
            best = el;
          }
        } else {
          if (dir === 'down' && dy <= 18) continue;
          if (dir === 'up' && dy >= -18) continue;
          // Strongly prefer the nearest vertical row first, then closest horizontal alignment
          const score = Math.abs(dy) * 2.6 + Math.abs(dx) * 0.65;
          if (score < bestScore) {
            bestScore = score;
            best = el;
          }
        }
      }

      if (best) {
        // Scroll page smoothly if moving up/down on Homepage
        this.enableDpadMode();
        try {
          best.focus({ preventScroll: true });
        } catch (e) {
          best.focus();
        }
        try {
          best.scrollIntoView({ behavior: 'smooth', block: 'center', inline: 'nearest' });
        } catch (e) {}
        return true;
      }

      // If pressing Down/Up on Homepage and next section is currently below/above viewport fold, scroll viewport
      if (root === document.body && (dir === 'down' || dir === 'up')) {
        window.scrollBy({ top: dir === 'down' ? 380 : -380, behavior: 'smooth' });
        return true;
      }

      return false;
    }

    /* ========================================================================
       FAST PAGE ^ / PAGE v HANDLER FOR OPEN LISTS & HOMEPAGE
       ======================================================================== */
    handlePageKey(scope, step) {
      // step: -1 for PageUp (^), +1 for PageDown (v)
      if (scope.id === 'quick-surf') {
        const drawer = scope.root;
        const cards = [...drawer.querySelectorAll('.surf-channel-item')].filter((el) => this.isVisible(el));
        if (!cards.length) return true;
        let idx = cards.indexOf(document.activeElement);
        if (idx === -1) idx = cards.findIndex((c) => c.classList.contains('active'));
        if (idx === -1) idx = 0;
        const nextIdx = Math.max(0, Math.min(cards.length - 1, idx + step * 5));
        return this.focusAndReveal(cards[nextIdx], 'center');
      }

      if (scope.id === 'side-guide') {
        const rows = [...scope.root.querySelectorAll('.side-guide-card')].filter((el) => this.isVisible(el));
        if (!rows.length) return true;
        let idx = rows.indexOf(document.activeElement);
        if (idx === -1) idx = rows.findIndex((r) => r.classList.contains('is-active'));
        if (idx === -1) idx = 0;
        const nextIdx = Math.max(0, Math.min(rows.length - 1, idx + step * 6));
        return this.focusAndReveal(rows[nextIdx]);
      }

      if (scope.id === 'tv-guide-modal') {
        const scroller = document.getElementById('epg-scroll-window');
        if (scroller) scroller.scrollBy({ top: step * Math.round(scroller.clientHeight * 0.78), behavior: 'smooth' });
        return true;
      }

      if (scope.id === 'radio-studio') {
        const grid = document.getElementById('radio-station-grid');
        if (grid) grid.scrollBy({ top: step * 320, behavior: 'smooth' });
        return true;
      }

      if (scope.id === 'homepage') {
        window.scrollBy({ top: step * Math.round(window.innerHeight * 0.78), behavior: 'smooth' });
        setTimeout(() => {
          const candidates = this.getFocusablesIn(document.body).filter((el) => {
            const r = el.getBoundingClientRect();
            return r.top >= 80 && r.bottom <= window.innerHeight - 40;
          });
          if (candidates.length) {
            this.enableDpadMode();
            try { candidates[0].focus({ preventScroll: true }); } catch (e) {}
          }
        }, 260);
        return true;
      }

      return false;
    }

    /* ========================================================================
       VOICE-TO-TEXT DICTATION FOR SEARCH INPUTS
       ======================================================================== */
    unlockInputForRemote(input) {
      if (!input) return;
      input.readOnly = false;
      input.dataset.userTouched = '1';
      if (input.id === 'theater-surf-search' && window.ivtvPlayer) {
        window.ivtvPlayer.surfSearchUnlocked = true;
        document.getElementById('theater-surf-search-wrap')?.classList.add('expanded');
      }
      if (input.id === 'side-guide-search-input' && window.ivtvPlayer) {
        window.ivtvPlayer.sideGuideSearchUnlocked = true;
        document.getElementById('theater-side-guide')?.classList.add('search-open');
      }
    }

    injectSearchMicButtons() {
      const micSvg = `
        <svg width="13" height="13" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">
          <path d="M12 2a3 3 0 0 0-3 3v7a3 3 0 0 0 6 0V5a3 3 0 0 0-3-3Z"/>
          <path d="M19 10v2a7 7 0 0 1-14 0v-2"/>
          <line x1="12" y1="19" x2="12" y2="22"/>
        </svg>
      `;

      SEARCH_INPUT_IDS.forEach((id) => {
        const input = document.getElementById(id);
        if (!input || !input.parentElement) return;
        if (input.parentElement.querySelector(`.ivtv-input-mic-btn[data-target-input="${id}"]`)) return;

        const btn = document.createElement('button');
        btn.type = 'button';
        btn.className = 'ivtv-input-mic-btn';
        btn.dataset.targetInput = id;
        btn.title = 'Voice-to-Text Search (Speak with G10S Remote Mic)';
        btn.setAttribute('aria-label', 'Dictate search with voice');
        btn.innerHTML = micSvg;

        btn.addEventListener('click', (e) => {
          e.preventDefault();
          e.stopPropagation();
          this.startInputDictation(input, btn);
        });

        input.insertAdjacentElement('afterend', btn);
      });
    }

    startInputDictation(input, btnEl = null) {
      if (!input) return false;
      const SpeechRec = window.SpeechRecognition || window.webkitSpeechRecognition;
      if (!SpeechRec) {
        this.unlockInputForRemote(input);
        input.focus();
        if (window.showToast) window.showToast('Voice dictation is not supported in this browser — type directly', 'info');
        return true;
      }

      if (this.dictationRec && this.dictatingInput === input) {
        this.stopInputDictation();
        return true;
      }

      this.stopInputDictation();
      if (window.ivtvGeminiVoice && window.ivtvGeminiVoice.isListening) {
        window.ivtvGeminiVoice.stopRecognition();
      }

      const btn = btnEl || document.querySelector(`.ivtv-input-mic-btn[data-target-input="${input.id}"]`);
      this.unlockInputForRemote(input);
      input.focus();

      try {
        const rec = new SpeechRec();
        rec.lang = 'en-GB';
        rec.interimResults = true;
        rec.continuous = false;
        rec.maxAlternatives = 1;

        this.dictationRec = rec;
        this.dictatingInput = input;
        this.dictatingBtn = btn;
        if (btn) btn.classList.add('is-dictating');
        if (window.showToast) window.showToast('🎙️ Speak now to fill search…', 'info');

        rec.onresult = (event) => {
          let text = '';
          let isFinal = false;
          for (let i = 0; i < event.results.length; i++) {
            text += event.results[i][0].transcript;
            if (event.results[i].isFinal) isFinal = true;
          }
          const cleaned = text.trim();
          input.value = cleaned;
          input.dispatchEvent(new Event('input', { bubbles: true }));

          if (isFinal && cleaned) {
            const form = input.closest('form');
            if (form) {
              form.dispatchEvent(new Event('submit', { bubbles: true, cancelable: true }));
            }
          }
        };

        rec.onerror = () => {
          this.stopInputDictation();
        };

        rec.onend = () => {
          this.stopInputDictation();
        };

        rec.start();
      } catch (e) {
        this.stopInputDictation();
      }
      return true;
    }

    stopInputDictation() {
      if (this.dictatingBtn) {
        this.dictatingBtn.classList.remove('is-dictating');
      }
      if (this.dictationRec) {
        try {
          this.dictationRec.onend = null;
          this.dictationRec.stop();
        } catch (e) {}
      }
      this.dictationRec = null;
      this.dictatingInput = null;
      this.dictatingBtn = null;
    }

    /* ========================================================================
       GLOBAL G10S KEY ROUTER (OUTSIDE RAW WATCH-LIVE CLOSED STATE)
       ======================================================================== */
    bindGlobalKeys() {
      window.addEventListener('keydown', (e) => {
        const active = document.activeElement;
        const isInput = active && (active.tagName === 'INPUT' || active.tagName === 'TEXTAREA' || active.isContentEditable);
        const isLockedInput = isInput && active.readOnly;

        // 1. G10S Physical Voice Mic Button (BrowserSearch / LaunchAssistant / F3 / AudioInput / VK_SEARCH 170)
        const isVoiceHardwareKey =
          e.key === 'BrowserSearch' ||
          e.key === 'LaunchAssistant' ||
          e.key === 'AudioInput' ||
          e.key === 'F3' ||
          e.keyCode === 170;

        if (isVoiceHardwareKey) {
          e.preventDefault();
          e.stopPropagation();
          if (isInput && SEARCH_INPUT_IDS.includes(active.id)) {
            this.startInputDictation(active);
          } else if (window.ivtvGeminiVoice) {
            window.ivtvGeminiVoice.togglePushToTalk();
          }
          return;
        }

        // 2. Question-mark (?) shortcut toggles G10S Remote Cheat-Sheet when not typing
        if (e.key === '?' && (!isInput || isLockedInput)) {
          e.preventDefault();
          this.toggleRemoteGuide();
          return;
        }

        // 3. When focused on a readonly-guarded search input in D-pad mode:
        //    - Enter (OK) unlocks it so user can type or dictate
        //    - Arrow keys navigate away cleanly without getting trapped!
        if (isLockedInput && (e.key === 'Enter' || e.key === 'NumpadEnter')) {
          e.preventDefault();
          this.unlockInputForRemote(active);
          if (window.showToast) {
            window.showToast('Search ready — type or press 🎙️ on your remote to speak', 'info');
          }
          return;
        }

        // If user is actively typing inside an unlocked input:
        // Escape blurs back to D-pad mode; ArrowDown exits single-line search bar into results!
        if (isInput && !isLockedInput) {
          if (e.key === 'Escape' || e.key === 'BrowserBack') {
            e.preventDefault();
            active.blur();
            this.enableDpadMode();
            return;
          }
          if (e.key === 'ArrowDown' || e.key === 'ArrowUp') {
            const scope = this.getActiveScope();
            active.blur();
            e.preventDefault();
            this.dispatchDirection(scope, e.key === 'ArrowDown' ? 'down' : 'up');
          }
          return;
        }

        // 4. G10S Menu Button (ContextMenu / keyCode 93) on Homepage or Modals
        if (e.key === 'ContextMenu' || e.keyCode === 93) {
          const scope = this.getActiveScope();
          if (scope.id === 'homepage' || scope.id === 'home-burger') {
            e.preventDefault();
            e.stopPropagation();
            const nav = document.getElementById('navbar-glass');
            const expandBtn = document.getElementById('nav-expand-btn');
            const minBtn = document.getElementById('nav-minimize-btn');
            if (nav && nav.classList.contains('minimized')) {
              expandBtn?.click();
              setTimeout(() => {
                const firstPill = document.querySelector('#header-nav-pills .nav-pill-btn');
                this.focusAndReveal(firstPill || minBtn);
              }, 80);
            } else {
              minBtn?.click();
              setTimeout(() => this.focusAndReveal(expandBtn), 60);
            }
            return;
          }
        }

        // 5. Enter / OK on focused non-button cards (channel cards, Side Guide rows, Radio cards, YouTube cards)
        if (e.key === 'Enter' || e.key === 'NumpadEnter') {
          if (
            active &&
            active !== document.body &&
            active.tagName !== 'BUTTON' &&
            active.tagName !== 'A' &&
            active.tagName !== 'INPUT' &&
            active.hasAttribute('tabindex')
          ) {
            e.preventDefault();
            e.stopPropagation();
            active.click();
            return;
          }
        }

        const scope = this.getActiveScope();

        // 6. Fast PAGE ^ / PAGE v in any non-live-closed scope
        if (e.key === 'PageUp' || e.key === 'PageDown') {
          if (scope.id !== 'theater-live') {
            const handled = this.handlePageKey(scope, e.key === 'PageUp' ? -1 : 1);
            if (handled) {
              e.preventDefault();
              e.stopPropagation();
              return;
            }
          }
        }

        // 7. 5-Way D-Pad Arrows across all open scopes except closed Watch-Live (handled by player.js Smart TV Hub)
        const dirMap = {
          ArrowUp: 'up',
          ArrowDown: 'down',
          ArrowLeft: 'left',
          ArrowRight: 'right'
        };
        const dir = dirMap[e.key];
        if (!dir) return;

        // When in Watch Live with drawers closed:
        // If focus is currently inside bottom Theater Controls Bar or Header, let Left/Right navigate controls
        // and Up/Down return cleanly to player Smart Hub; otherwise let player.js handle Smart TV Hub!
        if (scope.id === 'theater-live') {
          const bottomBar = document.getElementById('theater-bottom-overlay');
          const headerBar = document.querySelector('#theater-modal .theater-header');
          const inHudControls =
            (bottomBar && bottomBar.contains(active)) ||
            (headerBar && headerBar.contains(active));

          if (!inHudControls) {
            // Let player.js Smart TV Hub handle raw ▲ ▼ ◀ ▶ on video
            this.enableDpadMode();
            return;
          }

          // Focus IS on a Theater HUD button:
          e.preventDefault();
          e.stopPropagation();
          window.ivtvPlayer?.resetControlsTimer?.(4500);

          if (dir === 'left' || dir === 'right') {
            const barBtns = this.getFocusablesIn(bottomBar?.contains(active) ? bottomBar : headerBar);
            const idx = barBtns.indexOf(active);
            if (idx !== -1 && barBtns.length) {
              const step = dir === 'right' ? 1 : -1;
              const nextIdx = (idx + step + barBtns.length) % barBtns.length;
              this.focusAndReveal(barBtns[nextIdx]);
            }
            return;
          }
          if (dir === 'up') {
            if (bottomBar && bottomBar.contains(active)) {
              // Jump up to Quick Channel Surf and focus active channel card!
              window.ivtvPlayer?.toggleSurfDrawer?.(true);
              setTimeout(() => {
                const activeCard =
                  document.querySelector('#theater-surf-list .surf-channel-item.active') ||
                  document.querySelector('#theater-surf-list .surf-channel-item');
                this.focusAndReveal(activeCard, 'center');
              }, 80);
            }
            return;
          }
          if (dir === 'down') {
            if (headerBar && headerBar.contains(active) && bottomBar) {
              const playBtn = document.getElementById('theater-play-pause-btn');
              this.focusAndReveal(playBtn || this.getFocusablesIn(bottomBar)[0]);
            } else {
              // Hide HUD controls back to clean full-bleed video
              active.blur();
              document.getElementById('theater-modal-container')?.classList.add('controls-hidden');
            }
            return;
          }
        }

        // All other scopes (Homepage, Quick Surf, Side Guide, Theater Menu, Radio, EPG, Account, Remote Guide)
        const handled = this.dispatchDirection(scope, dir);
        if (handled) {
          e.preventDefault();
          e.stopPropagation();
        }
      }, true); // Capture phase so D-pad spatial engine coordinates cleanly before legacy handlers
    }

    dispatchDirection(scope, dir) {
      switch (scope.id) {
        case 'theater-menu':
        case 'home-burger': {
          if (dir === 'up' || dir === 'down') {
            const items = this.getFocusablesIn(scope.root);
            return this.navigateVerticalList(items, dir === 'down' ? 1 : -1);
          }
          if (dir === 'left' && scope.id === 'theater-menu') {
            document.getElementById('theater-more-menu-wrapper')?.classList.remove('open');
            this.focusAndReveal(document.getElementById('theater-more-menu-btn'));
            return true;
          }
          return true;
        }
        case 'quick-surf':
          return this.navigateQuickSurf(dir);
        case 'side-guide':
          return this.navigateSideGuide(dir);
        default:
          return this.navigateSpatial(scope.root, dir);
      }
    }

    /* ========================================================================
       VISUAL G10S REMOTE CHEAT-SHEET MODAL
       ======================================================================== */
    injectRemoteGuideModal() {
      if (document.getElementById('remote-guide-modal')) return;
      const modal = document.createElement('div');
      modal.id = 'remote-guide-modal';
      modal.className = 'remote-guide-overlay';
      modal.setAttribute('role', 'dialog');
      modal.setAttribute('aria-modal', 'true');
      modal.setAttribute('aria-labelledby', 'remote-guide-title');

      modal.innerHTML = `
        <div class="remote-guide-card">
          <div class="remote-guide-header">
            <div class="remote-guide-title-wrap">
              <span class="remote-guide-icon-orb" aria-hidden="true">
                <svg width="20" height="20" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.1" stroke-linecap="round" stroke-linejoin="round">
                  <rect x="6" y="2" width="12" height="20" rx="5"/>
                  <circle cx="12" cy="9" r="2.5"/>
                  <line x1="10" y1="15" x2="14" y2="15"/>
                  <line x1="10" y1="18" x2="14" y2="18"/>
                </svg>
              </span>
              <div>
                <h3 class="remote-guide-title" id="remote-guide-title">G10S Remote &amp; Voice Control Guide</h3>
                <p class="remote-guide-subtitle">Optimized for D-Pad Ring + Gyro Air-Mouse + Voice Mic on Windows &amp; XGODY TV</p>
              </div>
            </div>
            <button type="button" class="theater-close-btn" id="remote-guide-close-btn" title="Close Remote Guide (Esc)" aria-label="Close Remote Guide">
              <svg width="13" height="13" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.5" stroke-linecap="round" stroke-linejoin="round">
                <line x1="18" y1="6" x2="6" y2="18"></line>
                <line x1="6" y1="6" x2="18" y2="18"></line>
              </svg>
            </button>
          </div>

          <div class="remote-guide-body">
            <!-- Left: Exact Physical G10S Remote Layout -->
            <div class="g10s-hardware-diagram" aria-hidden="true">
              <div class="g10s-row">
                <div class="g10s-key" style="color:#f87171;">⏻<small>Power</small></div>
                <div class="g10s-key" style="opacity:0.45;">•<small>IR LED</small></div>
              </div>
              <div class="g10s-row">
                <div class="g10s-key">⏯<small>Play/Pause</small></div>
                <div class="g10s-key">🖱️<small>Air Mouse</small></div>
              </div>
              <div class="g10s-dpad-ring">
                <span class="g10s-dpad-dir up">▲</span>
                <span class="g10s-dpad-dir left">◀</span>
                <div class="g10s-dpad-ok">OK</div>
                <span class="g10s-dpad-dir right">▶</span>
                <span class="g10s-dpad-dir down">▼</span>
              </div>
              <div class="g10s-row">
                <div class="g10s-key">🏠 ↩<small>Back / Home</small></div>
                <div class="g10s-key">☰ 💡<small>Menu</small></div>
              </div>
              <div class="g10s-rocker-row">
                <div class="g10s-key">∧<br><small>PAGE</small><br>∨</div>
                <div class="g10s-mic-circle">🎙️</div>
                <div class="g10s-key">+<br><small>VOL</small><br>−</div>
              </div>
              <div class="g10s-row">
                <div class="g10s-key" style="color:#fde68a;">DEL<small>Recall</small></div>
                <div class="g10s-key">🔇<small>Mute</small></div>
              </div>
            </div>

            <!-- Right: Watch Live + Everywhere Button Actions -->
            <div class="remote-guide-sections">
              <div>
                <h4 class="remote-guide-group-title">Watch Live (Full-Screen Video)</h4>
                <div class="remote-guide-grid">
                  <div class="remote-guide-row">
                    <span class="remote-guide-key-label">▲ Up</span>
                    <span class="remote-guide-desc">Open Quick Channel Surf</span>
                  </div>
                  <div class="remote-guide-row">
                    <span class="remote-guide-key-label">▶ Right</span>
                    <span class="remote-guide-desc">Open Split-Screen Side TV Guide</span>
                  </div>
                  <div class="remote-guide-row">
                    <span class="remote-guide-key-label">▼ Down</span>
                    <span class="remote-guide-desc">Wake Controls &amp; What's Playing Info</span>
                  </div>
                  <div class="remote-guide-row">
                    <span class="remote-guide-key-label">◀ Left</span>
                    <span class="remote-guide-desc">Instant Zap to Previous Channel</span>
                  </div>
                  <div class="remote-guide-row">
                    <span class="remote-guide-key-label">OK</span>
                    <span class="remote-guide-desc">Wake HUD (press OK again for Quick Surf)</span>
                  </div>
                  <div class="remote-guide-row">
                    <span class="remote-guide-key-label">PAGE ∧ / ∨</span>
                    <span class="remote-guide-desc">Channel Up / Down (fast-jumps open lists)</span>
                  </div>
                </div>
              </div>

              <div>
                <h4 class="remote-guide-group-title">Dedicated Power Buttons (Everywhere)</h4>
                <div class="remote-guide-grid">
                  <div class="remote-guide-row">
                    <span class="remote-guide-key-label">🎙️ Mic</span>
                    <span class="remote-guide-desc">Gemini Voice anywhere (or dictate search)</span>
                  </div>
                  <div class="remote-guide-row">
                    <span class="remote-guide-key-label">DEL</span>
                    <span class="remote-guide-desc">Last-Watched Channel Recall (or Backspace)</span>
                  </div>
                  <div class="remote-guide-row">
                    <span class="remote-guide-key-label">☰ Menu</span>
                    <span class="remote-guide-desc">Theater Menu in TV • Top Navbar on Home</span>
                  </div>
                  <div class="remote-guide-row">
                    <span class="remote-guide-key-label">🏠↩ Back</span>
                    <span class="remote-guide-desc">Tap: Close drawer/back • Hold: Home ↔ TV</span>
                  </div>
                  <div class="remote-guide-row">
                    <span class="remote-guide-key-label">⏯ Play</span>
                    <span class="remote-guide-desc">Play/Pause TV • Launch focused card on Home</span>
                  </div>
                  <div class="remote-guide-row">
                    <span class="remote-guide-key-label">🖱️ Cursor</span>
                    <span class="remote-guide-desc">Switch Gyro Air-Mouse ↔ D-Pad Halo</span>
                  </div>
                </div>
              </div>
            </div>
          </div>
        </div>
      `;

      document.body.appendChild(modal);

      const closeBtn = document.getElementById('remote-guide-close-btn');
      if (closeBtn) {
        closeBtn.addEventListener('click', () => this.closeRemoteGuide());
      }
      modal.addEventListener('click', (e) => {
        if (e.target === modal) this.closeRemoteGuide();
      });
    }

    bindMenuTriggers() {
      const theaterBtn = document.getElementById('theater-remote-guide-btn');
      if (theaterBtn) {
        theaterBtn.addEventListener('click', (e) => {
          e.preventDefault();
          e.stopPropagation();
          document.getElementById('theater-more-menu-wrapper')?.classList.remove('open');
          this.openRemoteGuide();
        });
      }
      const burgerBtn = document.getElementById('burger-remote-guide-btn');
      if (burgerBtn) {
        burgerBtn.addEventListener('click', (e) => {
          e.preventDefault();
          e.stopPropagation();
          this.openRemoteGuide();
        });
      }
    }

    openRemoteGuide() {
      const modal = document.getElementById('remote-guide-modal');
      if (!modal) return;
      modal.classList.add('active');
      const closeBtn = document.getElementById('remote-guide-close-btn');
      setTimeout(() => this.focusAndReveal(closeBtn), 50);
    }

    closeRemoteGuide() {
      const modal = document.getElementById('remote-guide-modal');
      if (!modal) return;
      modal.classList.remove('active');
    }

    toggleRemoteGuide() {
      const modal = document.getElementById('remote-guide-modal');
      if (!modal) return;
      if (modal.classList.contains('active')) this.closeRemoteGuide();
      else this.openRemoteGuide();
    }
  }

  window.ivtvRemoteNav = new IVTVRemoteNavigator();
  document.addEventListener('DOMContentLoaded', () => {
    setTimeout(() => window.ivtvRemoteNav.init(), 180);
  });
})();
