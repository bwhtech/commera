(() => {
  if (typeof window === "undefined" || window.__commeraDemoBarMounted) return;
  window.__commeraDemoBarMounted = true;

  const scriptEl = document.currentScript || document.querySelector("script[data-commera-demo-bar]");
  const surface = (scriptEl && scriptEl.dataset.commeraDemoBar) || "storefront";
  const MINIMIZED_KEY = `commera_demo_bar_min_${surface}`;

  const ICONS = {
    palette: `<svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.75" stroke-linecap="round" stroke-linejoin="round"><circle cx="13.5" cy="6.5" r=".5" fill="currentColor"/><circle cx="17.5" cy="10.5" r=".5" fill="currentColor"/><circle cx="8.5" cy="7.5" r=".5" fill="currentColor"/><circle cx="6.5" cy="12.5" r=".5" fill="currentColor"/><path d="M12 2C6.5 2 2 6.5 2 12s4.5 10 10 10c.926 0 1.648-.746 1.648-1.688 0-.437-.18-.835-.437-1.125-.29-.289-.438-.652-.438-1.125a1.64 1.64 0 0 1 1.668-1.668h1.996c3.051 0 5.555-2.503 5.555-5.554C21.965 6.012 17.461 2 12 2z"/></svg>`,
    briefcase: `<svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.75" stroke-linecap="round" stroke-linejoin="round"><rect width="20" height="14" x="2" y="7" rx="2" ry="2"/><path d="M16 21V5a2 2 0 0 0-2-2h-4a2 2 0 0 0-2 2v16"/></svg>`,
    receipt: `<svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.75" stroke-linecap="round" stroke-linejoin="round"><path d="M4 2v20l2-1 2 1 2-1 2 1 2-1 2 1 2-1 2 1V2l-2 1-2-1-2 1-2-1-2 1-2-1-2 1Z"/><path d="M14 8H8"/><path d="M16 12H8"/><path d="M13 16H8"/></svg>`,
    dashboard: `<svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.75" stroke-linecap="round" stroke-linejoin="round"><rect width="7" height="9" x="3" y="3" rx="1"/><rect width="7" height="5" x="14" y="3" rx="1"/><rect width="7" height="9" x="14" y="12" rx="1"/><rect width="7" height="5" x="3" y="16" rx="1"/></svg>`,
    store: `<svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.75" stroke-linecap="round" stroke-linejoin="round"><path d="m2 7 4.41-4.41A2 2 0 0 1 7.83 2h8.34a2 2 0 0 1 1.42.59L22 7"/><path d="M4 12v8a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2v-8"/><path d="M15 22v-4a2 2 0 0 0-2-2h-2a2 2 0 0 0-2 2v4"/><path d="M2 7h20"/></svg>`,
    chevUp: `<svg width="12" height="12" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path d="m18 15-6-6-6 6"/></svg>`,
    arrowUpRight: `<svg width="13" height="13" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path d="M7 7h10v10"/><path d="M7 17 17 7"/></svg>`,
    check: `<svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.2" stroke-linecap="round" stroke-linejoin="round"><path d="M20 6 9 17l-5-5"/></svg>`,
    book: `<svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.75" stroke-linecap="round" stroke-linejoin="round"><circle cx="12" cy="12" r="10"/><path d="M9.09 9a3 3 0 0 1 5.83 1c0 2-3 3-3 3"/><path d="M12 17h.01"/></svg>`,
    minus: `<svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path d="M5 12h14"/></svg>`,
    sliders: `<svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round"><line x1="21" x2="14" y1="4" y2="4"/><line x1="10" x2="3" y1="4" y2="4"/><line x1="21" x2="12" y1="12" y2="12"/><line x1="8" x2="3" y1="12" y2="12"/><line x1="21" x2="16" y1="20" y2="20"/><line x1="12" x2="3" y1="20" y2="20"/><line x1="14" x2="14" y1="2" y2="6"/><line x1="8" x2="8" y1="10" y2="14"/><line x1="16" x2="16" y1="18" y2="22"/></svg>`,
    copy: `<svg width="12" height="12" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round"><rect width="14" height="14" x="8" y="8" rx="2" ry="2"/><path d="M4 16c-1.1 0-2-.9-2-2V4c0-1.1.9-2 2-2h10c1.1 0 2 .9 2 2"/></svg>`,
    builder: `<svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.75" stroke-linecap="round" stroke-linejoin="round"><path d="M12 3H5a2 2 0 0 0-2 2v14a2 2 0 0 0 2 2h14a2 2 0 0 0 2-2v-7"/><path d="M18.375 2.625a1 1 0 0 1 3 3l-9.013 9.014a2 2 0 0 1-.853.505l-2.873.84a.5.5 0 0 1-.62-.62l.84-2.873a2 2 0 0 1 .506-.852z"/></svg>`,
  };

  const STYLES = `
    :host {
      all: initial;
      --bar-bg: rgba(20, 20, 23, 0.94);
      --bar-surface: #1b1b1f;
      --bar-border: rgba(255, 255, 255, 0.12);
      --bar-border-strong: rgba(255, 255, 255, 0.2);
      --bar-text: #f5f4f1;
      --bar-muted: #a6a39d;
      --bar-accent: #e06d4a;
      --bar-green: #4ade80;
      --bar-pill-hover: rgba(255, 255, 255, 0.08);
      --bar-pill-active: rgba(255, 255, 255, 0.14);
      --ease-out: cubic-bezier(0.23, 1, 0.32, 1);
      font-family: Inter, -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, sans-serif;
      color: var(--bar-text);
      -webkit-font-smoothing: antialiased;
    }
    * { box-sizing: border-box; }
    .dock-wrap {
      position: fixed;
      z-index: 2147483000;
      bottom: max(16px, env(safe-area-inset-bottom, 16px));
      left: 50%;
      transform: translateX(-50%);
      max-width: calc(100vw - 24px);
    }
    .dock-wrap.dashboard,
    .dock-wrap.minimized {
      left: auto;
      right: 16px;
      transform: none;
    }
    .dock {
      display: inline-flex;
      align-items: center;
      gap: 4px;
      padding: 5px;
      border-radius: 999px;
      background: var(--bar-bg);
      backdrop-filter: blur(14px);
      -webkit-backdrop-filter: blur(14px);
      border: 1px solid var(--bar-border);
      box-shadow:
        0 18px 40px -12px rgba(0, 0, 0, 0.45),
        0 2px 8px rgba(0, 0, 0, 0.25),
        inset 0 1px 0 rgba(255, 255, 255, 0.08);
      color: var(--bar-text);
      font-size: 13px;
      line-height: 1;
      white-space: nowrap;
      transition: transform 180ms var(--ease-out), opacity 180ms var(--ease-out);
    }
    .status-chip {
      display: inline-flex;
      align-items: center;
      gap: 7px;
      padding: 0 11px 0 12px;
      height: 34px;
      color: var(--bar-muted);
      font-size: 12px;
      font-weight: 500;
      user-select: none;
    }
    .live-dot {
      width: 7px;
      height: 7px;
      border-radius: 999px;
      background: var(--bar-green);
      box-shadow: 0 0 0 3px rgba(74, 222, 128, 0.18);
      flex-shrink: 0;
    }
    .timer {
      font-variant-numeric: tabular-nums;
      color: #d6d3ce;
    }
    .sep {
      width: 1px;
      height: 18px;
      background: var(--bar-border);
      margin: 0 2px;
      flex-shrink: 0;
    }
    .btn {
      appearance: none;
      border: 1px solid transparent;
      background: transparent;
      color: var(--bar-text);
      font: inherit;
      font-size: 12.5px;
      font-weight: 500;
      height: 34px;
      padding: 0 11px;
      border-radius: 999px;
      display: inline-flex;
      align-items: center;
      gap: 6px;
      cursor: pointer;
      text-decoration: none;
      touch-action: manipulation;
      -webkit-tap-highlight-color: transparent;
      transition: background-color 140ms ease, border-color 140ms ease, transform 130ms var(--ease-out), opacity 140ms ease;
    }
    .btn:focus-visible {
      outline: 2px solid #f5f4f1;
      outline-offset: 2px;
    }
    .btn:active {
      transform: scale(0.97);
    }
    @media (hover: hover) and (pointer: fine) {
      .btn:hover {
        background: var(--bar-pill-hover);
      }
    }
    .btn.open,
    .btn.active-flag {
      background: var(--bar-pill-active);
      border-color: var(--bar-border-strong);
    }
    .btn.active-flag .flag-dot {
      background: var(--bar-green);
    }
    .btn-primary {
      background: #f5f4f1;
      color: #141417;
      font-weight: 600;
      padding: 0 14px;
    }
    @media (hover: hover) and (pointer: fine) {
      .btn-primary:hover {
        background: #ffffff;
      }
    }
    .btn-icon {
      width: 34px;
      padding: 0;
      justify-content: center;
      color: var(--bar-muted);
    }
    .btn-icon:hover {
      color: var(--bar-text);
    }
    .btn[disabled] {
      opacity: 0.55;
      cursor: wait;
    }
    .val {
      color: var(--bar-muted);
      font-weight: 400;
    }
    .val strong {
      color: var(--bar-text);
      font-weight: 500;
    }
    .chev {
      color: var(--bar-muted);
      display: inline-flex;
      transition: transform 160ms var(--ease-out);
    }
    .btn.open .chev {
      transform: rotate(180deg);
    }
    .flag-dot {
      width: 6px;
      height: 6px;
      border-radius: 999px;
      background: #6b6863;
      flex-shrink: 0;
    }
    .popover {
      position: absolute;
      bottom: calc(100% + 10px);
      left: 50%;
      width: 320px;
      max-width: calc(100vw - 24px);
      background: var(--bar-surface);
      border: 1px solid var(--bar-border-strong);
      border-radius: 16px;
      padding: 10px;
      box-shadow:
        0 24px 54px -14px rgba(0, 0, 0, 0.58),
        0 4px 12px rgba(0, 0, 0, 0.3);
      transform-origin: bottom center;
      transform: translateX(-50%) scale(0.96) translateY(6px);
      opacity: 0;
      pointer-events: none;
      transition: transform 180ms var(--ease-out), opacity 150ms var(--ease-out);
    }
    .popover.open {
      transform: translateX(-50%) scale(1) translateY(0);
      opacity: 1;
      pointer-events: auto;
    }
    .pop-head {
      padding: 4px 8px 9px;
      display: flex;
      align-items: baseline;
      justify-content: space-between;
      gap: 8px;
      border-bottom: 1px solid var(--bar-border);
      margin-bottom: 6px;
    }
    .pop-title {
      font-size: 12.5px;
      font-weight: 600;
      color: var(--bar-text);
    }
    .pop-sub {
      font-size: 11px;
      color: var(--bar-muted);
    }
    .opt {
      width: 100%;
      appearance: none;
      border: 1px solid transparent;
      background: transparent;
      color: var(--bar-text);
      text-align: left;
      text-decoration: none;
      padding: 9px 10px;
      border-radius: 10px;
      display: flex;
      align-items: center;
      gap: 10px;
      cursor: pointer;
      font: inherit;
      touch-action: manipulation;
      -webkit-tap-highlight-color: transparent;
      transition: background-color 120ms ease, border-color 120ms ease, transform 120ms var(--ease-out);
    }
    .opt:active { transform: scale(0.985); }
    @media (hover: hover) and (pointer: fine) {
      .opt:hover { background: var(--bar-pill-hover); }
    }
    .opt.selected {
      background: rgba(255, 255, 255, 0.09);
      border-color: var(--bar-border-strong);
    }
    .opt-swatch {
      width: 26px;
      height: 26px;
      border-radius: 7px;
      border: 1px solid rgba(255, 255, 255, 0.16);
      flex-shrink: 0;
      display: grid;
      place-items: center;
    }
    .opt-swatch-dot {
      width: 10px;
      height: 10px;
      border-radius: 999px;
    }
    .opt-body {
      flex: 1;
      min-width: 0;
    }
    .opt-name {
      display: flex;
      align-items: center;
      gap: 6px;
      font-size: 13px;
      font-weight: 500;
      color: var(--bar-text);
    }
    .opt-tag {
      font-size: 10px;
      font-weight: 500;
      padding: 2px 6px;
      border-radius: 999px;
      background: rgba(255, 255, 255, 0.08);
      color: #d6d3ce;
    }
    .opt-desc {
      margin-top: 2px;
      font-size: 11.5px;
      color: var(--bar-muted);
      white-space: normal;
      line-height: 1.35;
    }
    .opt-check {
      color: var(--bar-green);
      flex-shrink: 0;
    }
    .pop-foot {
      margin-top: 8px;
      padding-top: 8px;
      border-top: 1px solid var(--bar-border);
      display: flex;
      flex-direction: column;
      gap: 6px;
    }
    .tip {
      font-size: 11.5px;
      line-height: 1.45;
      color: var(--bar-muted);
      padding: 6px 8px;
      background: rgba(255, 255, 255, 0.04);
      border-radius: 8px;
      white-space: normal;
    }
    .tip code {
      font-family: ui-monospace, SFMono-Regular, Menlo, monospace;
      color: var(--bar-text);
      font-size: 11px;
    }
    .foot-links {
      display: flex;
      gap: 6px;
      flex-wrap: wrap;
    }
    .foot-link {
      flex: 1;
      appearance: none;
      border: 1px solid var(--bar-border);
      background: rgba(255, 255, 255, 0.04);
      color: var(--bar-text);
      text-decoration: none;
      font: inherit;
      font-size: 12px;
      font-weight: 500;
      padding: 7px 10px;
      border-radius: 9px;
      display: inline-flex;
      align-items: center;
      justify-content: center;
      gap: 5px;
      cursor: pointer;
      transition: background-color 120ms ease, transform 120ms var(--ease-out);
    }
    .foot-link:active { transform: scale(0.98); }
    @media (hover: hover) and (pointer: fine) {
      .foot-link:hover { background: var(--bar-pill-hover); }
    }
    .toast {
      position: absolute;
      bottom: calc(100% + 10px);
      left: 50%;
      transform: translateX(-50%) translateY(4px);
      background: #141417;
      border: 1px solid var(--bar-border-strong);
      color: var(--bar-text);
      padding: 8px 14px;
      border-radius: 999px;
      font-size: 12.5px;
      font-weight: 500;
      box-shadow: 0 12px 30px rgba(0, 0, 0, 0.4);
      opacity: 0;
      pointer-events: none;
      transition: opacity 150ms ease, transform 150ms var(--ease-out);
      white-space: nowrap;
    }
    .toast.show {
      opacity: 1;
      transform: translateX(-50%) translateY(0);
    }
    .mobile-trigger {
      display: none;
    }
    .desktop-items {
      display: inline-flex;
      align-items: center;
      gap: 4px;
    }
    @media (max-width: 860px) {
      .dock-wrap.storefront:not(.minimized) {
        left: auto;
        right: 12px;
        transform: none;
      }
      .dock-wrap.dashboard {
        left: auto;
        right: 12px;
        bottom: calc(68px + env(safe-area-inset-bottom, 0px));
        transform: none;
      }
      .dock-wrap .desktop-items {
        display: none;
      }
      .dock-wrap .mobile-trigger {
        display: inline-flex;
        align-items: center;
        gap: 4px;
      }
      .dock-wrap .popover {
        left: auto;
        right: 0;
        transform-origin: bottom right;
        transform: scale(0.96) translateY(6px);
        width: min(340px, calc(100vw - 24px));
        max-height: 70vh;
        overflow-y: auto;
      }
      .dock-wrap .popover.open {
        transform: scale(1) translateY(0);
      }
    }
    @media (prefers-reduced-motion: reduce) {
      *, *::before, *::after {
        transition-duration: 0.01ms !important;
      }
    }
  `;

  function getCsrfToken(state) {
    return (
      (state && state.csrf_token) ||
      window.csrf_token ||
      (window.commera_storefront_config && window.commera_storefront_config.csrf_token) ||
      (window.frappe && window.frappe.csrf_token) ||
      ""
    );
  }

  function formatCountdown(seconds) {
    const s = Math.max(0, Math.floor(seconds));
    const h = Math.floor(s / 3600);
    const m = Math.floor((s % 3600) / 60);
    if (h > 0) return `${h}h ${String(m).padStart(2, "0")}m`;
    const remS = s % 60;
    return `${m}m ${String(remS).padStart(2, "0")}s`;
  }

  async function apiGet(method) {
    const res = await fetch(`/api/method/${method}`, {
      credentials: "same-origin",
      headers: { Accept: "application/json" },
    });
    if (!res.ok) throw new Error(`Request failed (${res.status})`);
    const data = await res.json();
    return data.message;
  }

  async function apiPost(method, body, state) {
    const headers = {
      "Content-Type": "application/json",
      Accept: "application/json",
    };
    const token = getCsrfToken(state);
    if (token && token !== "None") {
      headers["X-Frappe-CSRF-Token"] = token;
    }
    const res = await fetch(`/api/method/${method}`, {
      method: "POST",
      credentials: "same-origin",
      headers,
      body: JSON.stringify(body || {}),
    });
    const data = await res.json().catch(() => ({}));
    if (!res.ok) {
      throw new Error(data.exception || `Request failed (${res.status})`);
    }
    return data.message;
  }

  class CommeraDemoBar extends HTMLElement {
    constructor() {
      super();
      this.attachShadow({ mode: "open" });
      this.state = null;
      this.openPanel = null;
      this.busy = false;
      this.toastText = "";
      this.toastTimer = null;
      this.clockTimer = null;
      try {
        this.minimized = sessionStorage.getItem(MINIMIZED_KEY) === "1";
      } catch (_err) {
        this.minimized = false;
      }
    }

    connectedCallback() {
      this._onDocClick = (e) => {
        if (!this.openPanel) return;
        const path = e.composedPath ? e.composedPath() : [];
        if (!path.includes(this)) {
          this.openPanel = null;
          this.render();
        }
      };
      this._onKeyDown = (e) => {
        if (e.key === "Escape" && this.openPanel) {
          this.openPanel = null;
          this.render();
        }
      };
      document.addEventListener("click", this._onDocClick);
      document.addEventListener("keydown", this._onKeyDown);
      this.loadState();
    }

    disconnectedCallback() {
      document.removeEventListener("click", this._onDocClick);
      document.removeEventListener("keydown", this._onKeyDown);
      if (this.clockTimer) clearInterval(this.clockTimer);
    }

    async loadState() {
      try {
        const data = await apiGet("commera.demo.api.get_demo_state");
        if (!data || !data.enabled) return;
        this.state = data;
        this.render();
        this.startClock();
      } catch (_err) {
        // Silently skip if demo mode is off or unreachable.
      }
    }

    startClock() {
      if (this.clockTimer) clearInterval(this.clockTimer);
      this.clockTimer = setInterval(() => {
        const el = this.shadowRoot && this.shadowRoot.querySelector("[data-timer]");
        if (!el || !this.state || !this.state.reset_schedule) return;
        const rem = this.state.reset_schedule.next_reset_epoch - Math.floor(Date.now() / 1000);
        el.textContent = `Resets in ${formatCountdown(rem)}`;
      }, 15000);
    }

    setMinimized(flag) {
      this.minimized = Boolean(flag);
      this.openPanel = null;
      try {
        sessionStorage.setItem(MINIMIZED_KEY, this.minimized ? "1" : "0");
      } catch (_err) {
        /* private mode */
      }
      this.render();
    }

    showToast(msg) {
      this.toastText = msg;
      this.render();
      if (this.toastTimer) clearTimeout(this.toastTimer);
      this.toastTimer = setTimeout(() => {
        this.toastText = "";
        this.render();
      }, 2400);
    }

    async runAction(label, fn) {
      if (this.busy) return;
      this.busy = true;
      this.openPanel = null;
      this.showToast(label);
      try {
        await fn();
      } catch (err) {
        this.busy = false;
        this.showToast(err && err.message ? err.message : "Could not update demo state");
      }
    }

    async switchTheme(themeName) {
      await this.runAction(`Switching to ${themeName}...`, async () => {
        await apiPost("commera.demo.api.set_demo_theme", { theme: themeName }, this.state);
        window.location.reload();
      });
    }

    async setTaxMode(mode, label) {
      await this.runAction(`Applying ${label}...`, async () => {
        await apiPost("commera.demo.api.set_tax_mode", { mode }, this.state);
        window.location.reload();
      });
    }

    async setWholesale(enabled, loginBuyer, label) {
      await this.runAction(label, async () => {
        await apiPost(
          "commera.demo.api.toggle_wholesale_mode",
          { enabled: enabled ? 1 : 0, login_buyer: loginBuyer ? 1 : 0 },
          this.state,
        );
        window.location.reload();
      });
    }

    async openMerchant(dest) {
      await this.runAction("Signing in as Merchant Admin...", async () => {
        const res = await apiPost(
          "commera.demo.api.switch_persona",
          { persona: "merchant", redirect_to: dest || "/commera" },
          this.state,
        );
        window.location.assign((res && res.redirect_to) || dest || "/commera");
      });
    }

    async switchPersona(persona, dest, label) {
      await this.runAction(label, async () => {
        const res = await apiPost(
          "commera.demo.api.switch_persona",
          { persona, redirect_to: dest },
          this.state,
        );
        window.location.assign((res && res.redirect_to) || dest || "/");
      });
    }

    renderPopoverContent() {
      const s = this.state;
      if (this.openPanel === "theme") {
        const activeThemeObj = s.themes.find((t) => t.is_active);
        return `
          <div class="pop-head">
            <span class="pop-title">Storefront Theme</span>
            <span class="pop-sub">Preview is private to your browser</span>
          </div>
          ${s.themes
            .map(
              (t) => `
            <button class="opt ${t.is_active ? "selected" : ""}" data-act="theme" data-val="${t.name}">
              <span class="opt-swatch" style="background:${t.surface}">
                <span class="opt-swatch-dot" style="background:${t.accent}"></span>
              </span>
              <span class="opt-body">
                <span class="opt-name">${t.label} <span class="opt-tag">${t.is_builder ? "Builder" : "Sections"}</span></span>
                <span class="opt-desc">${t.tagline}</span>
              </span>
              ${t.is_active ? `<span class="opt-check">${ICONS.check}</span>` : ""}
            </button>
          `,
            )
            .join("")}
          <div class="pop-foot">
            <div class="foot-links">
              <button class="foot-link" data-act="builder" data-val="${(activeThemeObj && activeThemeObj.builder_url) || s.builder_url}">
                ${ICONS.builder} Edit in Frappe Builder
              </button>
            </div>
          </div>
        `;
      }

      if (this.openPanel === "wholesale") {
        const isBuyer = Boolean(s.is_wholesale_buyer);
        const storeEnabled = Boolean(s.wholesale_enabled);
        return `
          <div class="pop-head">
            <span class="pop-title">Wholesale (B2B) Mode</span>
            <span class="pop-sub">${isBuyer ? "Active · Malabar House" : "Retail view"}</span>
          </div>
          <button class="opt ${!isBuyer ? "selected" : ""}" data-act="wholesale-retail">
            <span class="opt-body">
              <span class="opt-name">Retail Shopper</span>
              <span class="opt-desc">Standard D2C pricing, guest checkout & discount codes.</span>
            </span>
            ${!isBuyer ? `<span class="opt-check">${ICONS.check}</span>` : ""}
          </button>
          <button class="opt ${isBuyer ? "selected" : ""}" data-act="wholesale-buyer">
            <span class="opt-body">
              <span class="opt-name">Wholesale Buyer <span class="opt-tag">Trade Pricing</span></span>
              <span class="opt-desc">Sign in as Malabar House Hospitality for trade prices, PO numbers & quote requests.</span>
            </span>
            ${isBuyer ? `<span class="opt-check">${ICONS.check}</span>` : ""}
          </button>
          <div class="pop-foot">
            <div class="foot-links">
              ${
                isBuyer
                  ? `<a class="foot-link" href="${s.quotes_url}">My Wholesale Quotes ${ICONS.arrowUpRight}</a>`
                  : `<a class="foot-link" href="${s.b2b_apply_url}">Wholesale Application ${ICONS.arrowUpRight}</a>`
              }
              <button class="foot-link" data-act="wholesale-store-toggle" data-val="${storeEnabled ? "0" : "1"}">
                Store B2B: ${storeEnabled ? "On" : "Off"}
              </button>
            </div>
          </div>
        `;
      }

      if (this.openPanel === "tax") {
        const mode = s.tax_mode;
        const taxOptions = [
          {
            id: "gst_exclusive",
            name: "India GST · Tax Exclusive",
            tag: "CGST/SGST + IGST",
            desc: "Adds GST at checkout by state & product HSN (5% / 12% / 18%).",
          },
          {
            id: "gst_inclusive",
            name: "India GST · Tax Inclusive",
            tag: "MRP Inclusive",
            desc: "Catalog prices include GST; invoice breaks out taxable value & GST.",
          },
          {
            id: "off",
            name: "Taxation Off",
            tag: "Unregistered",
            desc: "Disables store taxation so you can compare tax-free checkout.",
          },
        ];
        return `
          <div class="pop-head">
            <span class="pop-title">Taxation & India GST</span>
            <span class="pop-sub">Seller: Karnataka (29)</span>
          </div>
          ${taxOptions
            .map(
              (o) => `
            <button class="opt ${mode === o.id ? "selected" : ""}" data-act="tax" data-val="${o.id}" data-label="${o.name}">
              <span class="opt-body">
                <span class="opt-name">${o.name} <span class="opt-tag">${o.tag}</span></span>
                <span class="opt-desc">${o.desc}</span>
              </span>
              ${mode === o.id ? `<span class="opt-check">${ICONS.check}</span>` : ""}
            </button>
          `,
            )
            .join("")}
          <div class="pop-foot">
            <div class="tip">
              Checkout tip: pick <strong>Karnataka</strong> for CGST + SGST, or <strong>Maharashtra</strong> for IGST. Test buyer GSTIN: <code>${s.sample_buyer_gstin}</code>
            </div>
            <div class="foot-links">
              <button class="foot-link" data-act="copy" data-val="${s.sample_buyer_gstin}">${ICONS.copy} Copy test GSTIN</button>
              <button class="foot-link" data-act="merchant-dest" data-val="/commera/settings/taxes">Tax Settings ${ICONS.arrowUpRight}</button>
            </div>
          </div>
        `;
      }

      if (this.openPanel === "dashboard-mobile") {
        const rem = s.reset_schedule.next_reset_epoch - Math.floor(Date.now() / 1000);
        return `
          <div class="pop-head">
            <span class="pop-title">Commera Demo Sandbox</span>
            <span class="pop-sub" data-timer>Resets in ${formatCountdown(rem)}</span>
          </div>
          <a class="opt" href="${s.storefront_url}">
            <span class="opt-body">
              <span class="opt-name">${ICONS.store} View Storefront</span>
              <span class="opt-desc">Switch themes, India GST & Wholesale mode live</span>
            </span>
            <span>${ICONS.arrowUpRight}</span>
          </a>
          <a class="opt" href="${s.builder_url}">
            <span class="opt-body">
              <span class="opt-name">${ICONS.builder} Edit in Frappe Builder</span>
              <span class="opt-desc">Open visual page editor for Builder themes</span>
            </span>
            <span>${ICONS.arrowUpRight}</span>
          </a>
          <a class="opt" href="${s.demo_page_url}">
            <span class="opt-body">
              <span class="opt-name">${ICONS.book} Demo Guide & Accounts</span>
              <span class="opt-desc">Switch personas, copy coupons & test GSTINs</span>
            </span>
            <span>${ICONS.arrowUpRight}</span>
          </a>
          <div class="pop-foot">
            <div class="foot-links">
              <button class="foot-link" data-act="minimize">${ICONS.minus} Hide demo bar</button>
            </div>
          </div>
        `;
      }

      if (this.openPanel === "mobile") {
        return `
          <div class="pop-head">
            <span class="pop-title">Commera Demo Controls</span>
            <span class="pop-sub" data-timer>Resets in ${formatCountdown(s.reset_schedule.seconds_remaining)}</span>
          </div>
          <button class="opt" data-act="open-panel" data-val="theme">
            <span class="opt-body">
              <span class="opt-name">${ICONS.palette} Theme: ${s.active_theme}</span>
              <span class="opt-desc">Switch between Standard & 3 Builder themes</span>
            </span>
          </button>
          <button class="opt" data-act="open-panel" data-val="wholesale">
            <span class="opt-body">
              <span class="opt-name">${ICONS.briefcase} Wholesale: ${s.is_wholesale_buyer ? "Buyer On" : "Retail"}</span>
              <span class="opt-desc">Toggle B2B trade pricing, PO numbers & quotes</span>
            </span>
          </button>
          <button class="opt" data-act="open-panel" data-val="tax">
            <span class="opt-body">
              <span class="opt-name">${ICONS.receipt} Tax: ${s.tax_label}</span>
              <span class="opt-desc">Switch India GST exclusive, inclusive, or off</span>
            </span>
          </button>
          <div class="pop-foot">
            <div class="foot-links">
              <button class="foot-link" data-act="merchant">${ICONS.dashboard} Merchant Dashboard</button>
              <a class="foot-link" href="${s.demo_page_url}">${ICONS.book} Demo Guide</a>
            </div>
          </div>
        `;
      }

      return "";
    }

    render() {
      if (!this.state) return;
      const s = this.state;
      const rem = s.reset_schedule.next_reset_epoch - Math.floor(Date.now() / 1000);
      const timerText = `Resets in ${formatCountdown(rem)}`;

      let bodyHtml = "";
      if (this.minimized) {
        bodyHtml = `
          <div class="dock-wrap ${surface} minimized">
            <div class="dock">
              <button class="btn" data-act="expand" aria-label="Expand demo controls">
                <span class="live-dot"></span>
                <span>Commera Demo</span>
              </button>
            </div>
          </div>
        `;
      } else if (surface === "dashboard") {
        bodyHtml = `
          <div class="dock-wrap dashboard">
            <div class="toast ${this.toastText ? "show" : ""}">${this.toastText}</div>
            <div class="popover ${this.openPanel ? "open" : ""}" role="dialog" aria-label="Demo sandbox menu">
              ${this.renderPopoverContent()}
            </div>
            <div class="dock" role="region" aria-label="Commera Demo Sandbox Controls">
              <span class="desktop-items">
                <span class="status-chip" title="Demo sandbox resets automatically every ${s.reset_schedule.interval_hours} hours">
                  <span class="live-dot"></span>
                  <span class="timer" data-timer>${timerText}</span>
                </span>
                <span class="sep"></span>
                <a class="btn" href="${s.storefront_url}">
                  ${ICONS.store} <span>Storefront</span>
                </a>
                <a class="btn" href="${s.builder_url}">
                  ${ICONS.builder} <span>Builder</span>
                </a>
                <a class="btn" href="${s.demo_page_url}">
                  ${ICONS.book} <span>Guide</span>
                </a>
                <button class="btn btn-icon" data-act="minimize" title="Minimize demo bar" aria-label="Minimize demo bar">
                  ${ICONS.minus}
                </button>
              </span>
              <span class="mobile-trigger">
                <button class="btn ${this.openPanel === "dashboard-mobile" ? "open" : ""}" data-act="toggle-panel" data-val="dashboard-mobile" aria-expanded="${this.openPanel === "dashboard-mobile"}">
                  <span class="live-dot"></span>
                  <span>Demo</span>
                  <span class="chev">${ICONS.chevUp}</span>
                </button>
                <a class="btn btn-primary" href="${s.storefront_url}">
                  ${ICONS.store}
                  <span>Store</span>
                </a>
              </span>
            </div>
          </div>
        `;
      } else {
        const taxShort =
          s.tax_mode === "off" ? "Off" : s.tax_mode === "gst_inclusive" ? "GST Incl." : "India GST";
        bodyHtml = `
          <div class="dock-wrap storefront">
            <div class="toast ${this.toastText ? "show" : ""}">${this.toastText}</div>
            <div class="popover ${this.openPanel ? "open" : ""}" role="dialog" aria-label="Demo controls menu">
              ${this.renderPopoverContent()}
            </div>
            <div class="dock" role="region" aria-label="Commera Demo Controls">
              <span class="desktop-items">
                <span class="status-chip" title="Public sandbox resets automatically every ${s.reset_schedule.interval_hours} hours">
                  <span class="live-dot"></span>
                  <span class="timer" data-timer>${timerText}</span>
                </span>
                <span class="sep"></span>
                <button class="btn ${this.openPanel === "theme" ? "open" : ""}" data-act="toggle-panel" data-val="theme" aria-expanded="${this.openPanel === "theme"}">
                  ${ICONS.palette}
                  <span class="val">Theme: <strong>${s.active_theme}</strong></span>
                  <span class="chev">${ICONS.chevUp}</span>
                </button>
                <button class="btn ${this.openPanel === "wholesale" ? "open" : ""} ${s.is_wholesale_buyer ? "active-flag" : ""}" data-act="toggle-panel" data-val="wholesale" aria-expanded="${this.openPanel === "wholesale"}">
                  <span class="flag-dot"></span>
                  <span class="val">Wholesale: <strong>${s.is_wholesale_buyer ? "On" : "Off"}</strong></span>
                  <span class="chev">${ICONS.chevUp}</span>
                </button>
                <button class="btn ${this.openPanel === "tax" ? "open" : ""}" data-act="toggle-panel" data-val="tax" aria-expanded="${this.openPanel === "tax"}">
                  ${ICONS.receipt}
                  <span class="val">Tax: <strong>${taxShort}</strong></span>
                  <span class="chev">${ICONS.chevUp}</span>
                </button>
                <span class="sep"></span>
                <button class="btn btn-primary" data-act="merchant" ${this.busy ? "disabled" : ""}>
                  ${ICONS.dashboard}
                  <span>Merchant Dashboard</span>
                  ${ICONS.arrowUpRight}
                </button>
                <a class="btn btn-icon" href="${s.demo_page_url}" title="Open Demo Guide" aria-label="Open Demo Guide">
                  ${ICONS.book}
                </a>
                <button class="btn btn-icon" data-act="minimize" title="Minimize demo bar" aria-label="Minimize demo bar">
                  ${ICONS.minus}
                </button>
              </span>
              <span class="mobile-trigger">
                <button class="btn" data-act="toggle-panel" data-val="mobile" aria-expanded="${Boolean(this.openPanel)}">
                  <span class="live-dot"></span>
                  ${ICONS.sliders}
                  <span>Demo</span>
                </button>
                <button class="btn btn-primary" data-act="merchant" ${this.busy ? "disabled" : ""}>
                  <span>Dashboard</span>
                  ${ICONS.arrowUpRight}
                </button>
              </span>
            </div>
          </div>
        `;
      }

      this.shadowRoot.innerHTML = `<style>${STYLES}</style>${bodyHtml}`;
      this.bindEvents();
    }

    bindEvents() {
      this.shadowRoot.querySelectorAll("[data-act]").forEach((el) => {
        el.addEventListener("click", (e) => {
          e.stopPropagation();
          const act = el.dataset.act;
          const val = el.dataset.val;
          if (act === "minimize") return this.setMinimized(true);
          if (act === "expand") return this.setMinimized(false);
          if (act === "toggle-panel") {
            this.openPanel = this.openPanel === val ? null : val;
            return this.render();
          }
          if (act === "open-panel") {
            this.openPanel = val;
            return this.render();
          }
          if (act === "theme") return this.switchTheme(val);
          if (act === "tax") return this.setTaxMode(val, el.dataset.label || val);
          if (act === "wholesale-buyer") return this.setWholesale(true, true, "Switching to Wholesale Buyer...");
          if (act === "wholesale-retail") return this.setWholesale(false, true, "Switching to Retail Shopper...");
          if (act === "wholesale-store-toggle") {
            const on = val === "1";
            return this.setWholesale(on, false, on ? "Enabling store B2B..." : "Disabling store B2B...");
          }
          if (act === "merchant") return this.openMerchant("/commera");
          if (act === "merchant-dest") return this.openMerchant(val);
          if (act === "builder") return this.openMerchant(val);
          if (act === "copy") {
            if (navigator.clipboard) {
              navigator.clipboard.writeText(val).catch(() => {});
            }
            return this.showToast(`Copied ${val}`);
          }
        });
      });
    }
  }

  if (!customElements.get("commera-demo-bar")) {
    customElements.define("commera-demo-bar", CommeraDemoBar);
  }

  function mount() {
    if (window.location.pathname === "/demo") return;
    if (document.querySelector("commera-demo-bar")) return;
    const bar = document.createElement("commera-demo-bar");
    document.body.appendChild(bar);
  }

  if (document.readyState === "loading") {
    document.addEventListener("DOMContentLoaded", mount, { once: true });
  } else {
    mount();
  }
})();
