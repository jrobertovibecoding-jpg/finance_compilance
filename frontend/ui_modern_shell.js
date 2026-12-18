(function () {
  "use strict";

  const SVG_ICONS = {
    plus: '<svg width="15" height="15" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.2" stroke-linecap="round" stroke-linejoin="round"><line x1="12" y1="5" x2="12" y2="19"></line><line x1="5" y1="12" x2="19" y2="12"></line></svg>',
    pay: '<svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round"><rect x="2" y="5" width="20" height="14" rx="2"></rect><line x1="2" y1="10" x2="22" y2="10"></line></svg>',
    receive: '<svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round"><line x1="12" y1="1" x2="12" y2="23"></line><path d="M17 5H9.5a3.5 3.5 0 0 0 0 7h5a3.5 3.5 0 0 1 0 7H6"></path></svg>',
    cashflow: '<svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round"><polyline points="22 7 13.5 15.5 8.5 10.5 2 17"></polyline><polyline points="16 7 22 7 22 13"></polyline></svg>',
    bank: '<svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round"><line x1="3" y1="22" x2="21" y2="22"></line><line x1="6" y1="18" x2="6" y2="11"></line><line x1="10" y1="18" x2="10" y2="11"></line><line x1="14" y1="18" x2="14" y2="11"></line><line x1="18" y1="18" x2="18" y2="11"></line><polygon points="12 2 20 7 4 7"></polygon></svg>',
    repeat: '<svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round"><polyline points="17 1 21 5 17 9"></polyline><path d="M3 11V9a4 4 0 0 1 4-4h14"></path><polyline points="7 23 3 19 7 15"></polyline><path d="M21 13v2a4 4 0 0 1-4 4H3"></path></svg>',
    budget: '<svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round"><rect x="2" y="7" width="20" height="14" rx="2" ry="2"></rect><path d="M16 21V5a2 2 0 0 0-2-2h-4a2 2 0 0 0-2 2v16"></path></svg>',
    dre: '<svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round"><line x1="18" y1="20" x2="18" y2="10"></line><line x1="12" y1="20" x2="12" y2="4"></line><line x1="6" y1="20" x2="6" y2="14"></line></svg>',
    report: '<svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round"><path d="M14 2H6a2 2 0 0 0-2 2v16a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2V8z"></path><polyline points="14 2 14 8 20 8"></polyline><line x1="16" y1="13" x2="8" y2="13"></line><line x1="16" y1="17" x2="8" y2="17"></line></svg>',
    tax: '<svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round"><path d="M4 2v20l2-1 2 1 2-1 2 1 2-1 2 1 2-1 2 1V2l-2 1-2-1-2 1-2-1-2 1-2-1-2 1z"></path><path d="M16 8h-6a2 2 0 1 0 0 4h4a2 2 0 1 1 0 4H8"></path><path d="M12 17.5v-11"></path></svg>',
    shield: '<svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round"><path d="M12 22s8-4 8-10V5l-8-3-8 3v7c0 6 8 10 8 10z"></path><polyline points="9 12 11 14 15 10"></polyline></svg>',
    clipboard: '<svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round"><path d="M16 4h2a2 2 0 0 1 2 2v14a2 2 0 0 1-2 2H6a2 2 0 0 1-2-2V6a2 2 0 0 1 2-2h2"></path><rect x="8" y="2" width="8" height="4" rx="1" ry="1"></rect></svg>',
    users: '<svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round"><path d="M17 21v-2a4 4 0 0 0-4-4H5a4 4 0 0 0-4 4v2"></path><circle cx="9" cy="7" r="4"></circle><path d="M23 21v-2a4 4 0 0 0-3-3.87"></path><path d="M16 3.13a4 4 0 0 1 0 7.75"></path></svg>',
    cart: '<svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round"><circle cx="9" cy="21" r="1"></circle><circle cx="20" cy="21" r="1"></circle><path d="M1 1h4l2.68 13.39a2 2 0 0 0 2 1.61h9.72a2 2 0 0 0 2-1.61L23 6H6"></path></svg>',
    mail: '<svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round"><path d="M4 4h16c1.1 0 2 .9 2 2v12c0 1.1-.9 2-2 2H4c-1.1 0-2-.9-2-2V6c0-1.1.9-2 2-2z"></path><polyline points="22,6 12,13 2,6"></polyline></svg>',
    settings: '<svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round"><circle cx="12" cy="12" r="3"></circle><path d="M19.4 15a1.65 1.65 0 0 0 .33 1.82l.06.06a2 2 0 0 1-2.83 2.83l-.06-.06a1.65 1.65 0 0 0-1.82-.33 1.65 1.65 0 0 0-1 1.51V21a2 2 0 0 1-4 0v-.09A1.65 1.65 0 0 0 9 19.4a1.65 1.65 0 0 0-1.82.33l-.06.06a2 2 0 0 1-2.83-2.83l.06-.06a1.65 1.65 0 0 0 .33-1.82 1.65 1.65 0 0 0-1.51-1H3a2 2 0 0 1 0-4h.09A1.65 1.65 0 0 0 4.6 9a1.65 1.65 0 0 0-.33-1.82l-.06-.06a2 2 0 0 1 2.83-2.83l.06.06a1.65 1.65 0 0 0 1.82.33H9a1.65 1.65 0 0 0 1-1.51V3a2 2 0 0 1 4 0v.09a1.65 1.65 0 0 0 1 1.51 1.65 1.65 0 0 0 1.82-.33l.06-.06a2 2 0 0 1 2.83 2.83l-.06.06a1.65 1.65 0 0 0-.33 1.82V9a1.65 1.65 0 0 0 1.51 1H21a2 2 0 0 1 0 4h-.09a1.65 1.65 0 0 0-1.51 1z"></path></svg>',
    chevLeft: '<svg width="15" height="15" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.1" stroke-linecap="round" stroke-linejoin="round"><polyline points="11 17 6 12 11 7"></polyline><polyline points="18 17 13 12 18 7"></polyline></svg>',
    chevRight: '<svg width="15" height="15" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.1" stroke-linecap="round" stroke-linejoin="round"><polyline points="13 17 18 12 13 7"></polyline><polyline points="6 17 11 12 6 7"></polyline></svg>',
  };

  function injetarTemaModerno() {
    if (document.getElementById("jr-modern-saas-theme")) return;
    const style = document.createElement("style");
    style.id = "jr-modern-saas-theme";
    style.textContent = `
      :root {
        --jr-sidebar-w: 216px;
        --jr-sidebar-collapsed-w: 62px;
        --jr-bg: #f8fafc;
        --jr-surface: #ffffff;
        --jr-border: #e2e8f0;
        --jr-text: #0f172a;
        --jr-muted: #64748b;
        --jr-emerald: #059669;
        --jr-emerald-dark: #065f46;
        --jr-slate: #0f172a;
        --alterdata-blue: #065f46 !important;
        --alterdata-dark: #0f172a !important;
        --alterdata-border: #e2e8f0 !important;
        --bg-window: #f8fafc !important;
      }

      body.jr-modern-active {
        background: var(--jr-bg) !important;
        font-family: Inter, -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, sans-serif !important;
      }

      body.jr-modern-active .window-frame {
        display: flex !important;
        flex-direction: row !important;
        background: var(--jr-bg) !important;
      }

      /* SIDEBAR ESCURA PREMIUM RECOLHÍVEL */
      #jr-modern-sidebar {
        width: var(--jr-sidebar-w);
        min-width: var(--jr-sidebar-w);
        height: 100vh;
        background: #0f172a;
        color: #cbd5e1;
        display: flex;
        flex-direction: column;
        border-right: 1px solid #1e293b;
        z-index: 40;
        user-select: none;
        transition: width 0.18s ease, min-width 0.18s ease;
        overflow: hidden;
      }
      body.jr-sidebar-collapsed #jr-modern-sidebar {
        width: var(--jr-sidebar-collapsed-w);
        min-width: var(--jr-sidebar-collapsed-w);
      }

      .jrs-brand {
        padding: 11px 12px 10px 12px;
        border-bottom: 1px solid rgba(148, 163, 184, 0.12);
        display: flex;
        align-items: center;
        justify-content: space-between;
        gap: 8px;
        min-height: 50px;
      }
      .jrs-brand-left {
        display: flex;
        align-items: center;
        gap: 9px;
        min-width: 0;
      }
      .jrs-logo-mark {
        width: 30px;
        height: 30px;
        border-radius: 8px;
        background: linear-gradient(135deg, #10b981, #047857);
        display: flex;
        align-items: center;
        justify-content: center;
        font-weight: 900;
        font-size: 12px;
        color: #ffffff;
        box-shadow: 0 3px 10px rgba(16, 185, 129, 0.28);
        flex-shrink: 0;
        cursor: pointer;
      }
      .jrs-brand-title {
        font-size: 13.5px;
        font-weight: 800;
        color: #ffffff;
        letter-spacing: -0.2px;
        line-height: 1.15;
        white-space: nowrap;
      }
      .jrs-brand-sub {
        font-size: 9.5px;
        color: #94a3b8;
        font-weight: 500;
        white-space: nowrap;
      }
      #jr-sidebar-toggle {
        width: 26px;
        height: 26px;
        border-radius: 7px;
        border: 1px solid rgba(148, 163, 184, 0.22);
        background: rgba(255, 255, 255, 0.05);
        color: #cbd5e1;
        display: inline-flex;
        align-items: center;
        justify-content: center;
        cursor: pointer;
        flex-shrink: 0;
        transition: background 0.14s, color 0.14s, border-color 0.14s;
      }
      #jr-sidebar-toggle:hover {
        background: rgba(16, 185, 129, 0.18);
        border-color: rgba(16, 185, 129, 0.5);
        color: #ffffff;
      }
      body.jr-sidebar-collapsed .jrs-brand {
        flex-direction: column;
        justify-content: center;
        padding: 10px 6px 8px 6px;
        gap: 6px;
      }
      body.jr-sidebar-collapsed .jrs-brand-info,
      body.jr-sidebar-collapsed .jrs-sec,
      body.jr-sidebar-collapsed .jrs-txt {
        display: none !important;
      }
      body.jr-sidebar-collapsed .jrs-nav {
        padding: 8px 7px 10px 7px;
      }
      body.jr-sidebar-collapsed .jrs-item {
        justify-content: center;
        padding: 8px 6px;
      }
      body.jr-sidebar-collapsed .jrs-item-cta {
        padding: 8px 6px;
      }
      body.jr-sidebar-collapsed .jrs-footer {
        padding: 8px 7px;
      }

      .jrs-nav {
        flex: 1;
        overflow-y: auto;
        padding: 8px 9px 10px 9px;
        scrollbar-width: thin;
        scrollbar-color: #334155 transparent;
      }
      .jrs-sec {
        font-size: 9px;
        font-weight: 700;
        color: #64748b;
        text-transform: uppercase;
        letter-spacing: 0.75px;
        padding: 9px 9px 4px 9px;
      }
      .jrs-item {
        width: 100%;
        display: flex;
        align-items: center;
        gap: 9px;
        padding: 6.5px 9px;
        margin-bottom: 1.5px;
        border: none;
        border-radius: 7px;
        background: transparent;
        color: #94a3b8;
        font-size: 12px;
        font-weight: 500;
        text-align: left;
        cursor: pointer;
        white-space: nowrap;
        transition: all 0.14s ease;
      }
      .jrs-item:hover {
        background: rgba(255, 255, 255, 0.06);
        color: #f8fafc;
      }
      .jrs-item.ativo {
        background: rgba(16, 185, 129, 0.14);
        color: #ffffff;
        font-weight: 600;
        box-shadow: inset 3px 0 0 #10b981;
      }
      .jrs-item.ativo .jrs-ico {
        color: #34d399;
      }
      .jrs-item .jrs-ico {
        display: inline-flex;
        align-items: center;
        justify-content: center;
        width: 18px;
        height: 18px;
        color: #64748b;
        flex-shrink: 0;
        transition: color 0.14s;
      }
      .jrs-item:hover .jrs-ico {
        color: #e2e8f0;
      }
      .jrs-item-cta {
        background: #059669;
        color: #ffffff !important;
        font-weight: 700;
        justify-content: center;
        margin: 4px 0 10px 0;
        padding: 9px 12px;
        box-shadow: 0 4px 12px rgba(5, 150, 105, 0.28);
      }
      .jrs-item-cta .jrs-ico {
        color: #ffffff !important;
      }
      .jrs-item-cta:hover {
        background: #047857;
      }

      .jrs-footer {
        padding: 10px 12px;
        border-top: 1px solid rgba(148, 163, 184, 0.12);
        background: rgba(2, 6, 23, 0.35);
      }

      /* COLUNA PRINCIPAL */
      #jr-modern-main {
        flex: 1;
        min-width: 0;
        height: 100vh;
        display: flex;
        flex-direction: column;
        overflow: hidden;
        background: var(--jr-bg);
      }

      /* ESCONDE ABAS HORIZONTAIS ANTIGAS E BOTÃO REDUNDANTE DE MÓDULOS NO TOPO */
      body.jr-modern-active .tabs-bar,
      body.jr-modern-active #btn-menu-modulos-launcher {
        display: none !important;
      }

      /* TOPBAR ULTRA-LIMPA & COMPACTA */
      body.jr-modern-active .top-toolbar {
        background: #ffffff !important;
        border-bottom: 1px solid #e2e8f0 !important;
        padding: 7px 18px !important;
        min-height: 50px !important;
        box-shadow: 0 1px 2px rgba(15, 23, 42, 0.03) !important;
      }
      body.jr-modern-active .system-logo,
      body.jr-modern-active .system-title {
        display: none !important;
      }
      body.jr-modern-active #saas-workspace-wrap {
        background: #f8fafc !important;
        border: 1px solid #e2e8f0 !important;
        border-radius: 8px !important;
        height: 31px !important;
        padding: 0 9px !important;
        gap: 6px !important;
      }
      body.jr-modern-active #saas-workspace-select {
        max-width: 240px !important;
      }
      body.jr-modern-active #saas-workspace-wrap > span {
        color: #64748b !important;
        font-size: 9.5px !important;
        letter-spacing: 0.4px !important;
      }
      body.jr-modern-active #saas-workspace-wrap button {
        border-radius: 6px !important;
        border-color: #cbd5e1 !important;
        color: #0f172a !important;
        font-weight: 700 !important;
      }
      body.jr-modern-active #status-conexao-db {
        background: #ecfdf5 !important;
        border: 1px solid #a7f3d0 !important;
        color: #065f46 !important;
        border-radius: 999px !important;
        height: 30px !important;
        padding: 0 11px !important;
        font-size: 10.5px !important;
      }
      body.jr-modern-active #user-session-bar {
        background: #f8fafc !important;
        border: 1px solid #e2e8f0 !important;
        border-radius: 999px !important;
        height: 31px !important;
        padding: 0 8px 0 11px !important;
      }
      body.jr-modern-active #user-session-bar > span {
        color: #0f172a !important;
      }
      body.jr-modern-active #user-session-bar > span svg {
        color: #475569 !important;
      }

      #jr-page-heading {
        display: flex;
        flex-direction: column;
        margin-right: 12px;
      }
      #jr-page-heading h2 {
        font-size: 16px;
        font-weight: 800;
        color: #0f172a;
        letter-spacing: -0.35px;
        line-height: 1.15;
      }
      #jr-page-heading span {
        font-size: 10.5px;
        color: #64748b;
        font-weight: 500;
        margin-top: 1px;
      }

      /* ÁREA DE CONTEÚDO OTIMIZADA */
      body.jr-modern-active .content-area {
        background: #f1f5f9 !important;
        padding: 12px 18px 18px 18px !important;
      }

      /* CONTAS A PAGAR SEM CAIXÃO EXTERNO BIMER (CARDS FLUTUANTES + TABELA CARD) */
      body.jr-modern-active #aba-financeiro > fieldset {
        background: transparent !important;
        border: none !important;
        box-shadow: none !important;
        padding: 0 !important;
        margin: 0 !important;
      }
      body.jr-modern-active #aba-financeiro > fieldset > legend {
        display: none !important;
      }

      /* FIELDSETS DAS DEMAIS ABAS -> CARDS SAAS MODERNOS (SEM BORDA CORTADA POR LEGEND) */
      body.jr-modern-active fieldset {
        background: #ffffff !important;
        border: 1px solid #e2e8f0 !important;
        border-radius: 14px !important;
        padding: 20px 22px !important;
        margin-bottom: 16px !important;
        box-shadow: 0 1px 3px rgba(15, 23, 42, 0.05) !important;
      }
      body.jr-modern-active fieldset > legend {
        float: left !important;
        width: 100% !important;
        background: transparent !important;
        color: #0f172a !important;
        border: none !important;
        border-bottom: 1px solid #f1f5f9 !important;
        padding: 0 0 10px 0 !important;
        margin: 0 0 14px 0 !important;
        font-size: 12.5px !important;
        font-weight: 800 !important;
        letter-spacing: -0.1px !important;
        text-transform: none !important;
      }
      body.jr-modern-active fieldset > legend + * {
        clear: both !important;
      }

      /* KPI CARDS DA AGENDA -> COMPACTOS E EXECUTIVOS */
      body.jr-modern-active #agenda-card-vencidos,
      body.jr-modern-active #agenda-card-hoje,
      body.jr-modern-active #agenda-card-semana,
      body.jr-modern-active #agenda-card-mes {
        background: #ffffff !important;
        border: 1px solid #e2e8f0 !important;
        border-radius: 11px !important;
        padding: 10px 14px !important;
        box-shadow: 0 1px 2px rgba(15, 23, 42, 0.04) !important;
        transition: transform 0.15s ease, box-shadow 0.15s ease, border-color 0.15s ease !important;
      }
      body.jr-modern-active #agenda-card-vencidos:hover,
      body.jr-modern-active #agenda-card-hoje:hover,
      body.jr-modern-active #agenda-card-semana:hover,
      body.jr-modern-active #agenda-card-mes:hover {
        transform: translateY(-1px);
        box-shadow: 0 6px 14px rgba(15, 23, 42, 0.07) !important;
      }
      body.jr-modern-active #agenda-card-vencidos { border-left: 4px solid #dc2626 !important; }
      body.jr-modern-active #agenda-card-hoje { border-left: 4px solid #f59e0b !important; }
      body.jr-modern-active #agenda-card-semana { border-left: 4px solid #2563eb !important; }
      body.jr-modern-active #agenda-card-mes { border-left: 4px solid #059669 !important; }

      body.jr-modern-active #agenda-tot-vencidos,
      body.jr-modern-active #agenda-tot-hoje,
      body.jr-modern-active #agenda-tot-semana,
      body.jr-modern-active #agenda-tot-mes {
        font-size: 18px !important;
        font-weight: 800 !important;
        letter-spacing: -0.5px !important;
        font-variant-numeric: tabular-nums !important;
        margin: 3px 0 2px 0 !important;
        line-height: 1.15 !important;
      }
      body.jr-modern-active #agenda-tot-vencidos { color: #dc2626 !important; }
      body.jr-modern-active #agenda-tot-hoje { color: #d97706 !important; }
      body.jr-modern-active #agenda-tot-semana { color: #0f172a !important; }
      body.jr-modern-active #agenda-tot-mes { color: #0f172a !important; }

      body.jr-modern-active #agenda-qtd-vencidos,
      body.jr-modern-active #agenda-qtd-hoje,
      body.jr-modern-active #agenda-qtd-semana,
      body.jr-modern-active #agenda-qtd-mes {
        font-size: 10.5px !important;
        color: #64748b !important;
        font-weight: 500 !important;
      }

      /* BARRA DE COMANDOS & SUB-ABAS DO CONTAS A PAGAR */
      body.jr-modern-active #aba-financeiro > fieldset > div:nth-of-type(1) {
        gap: 10px !important;
        margin-bottom: 10px !important;
      }
      body.jr-modern-active #aba-financeiro > fieldset > div:nth-of-type(2) {
        background: #ffffff !important;
        border: 1px solid #e2e8f0 !important;
        border-radius: 11px !important;
        padding: 8px 12px !important;
        margin-bottom: 8px !important;
        box-shadow: 0 1px 2px rgba(15, 23, 42, 0.03) !important;
        gap: 8px !important;
      }
      body.jr-modern-active #subtabs-status-titulos {
        background: #f1f5f9 !important;
        padding: 2px !important;
        border-radius: 8px !important;
      }
      body.jr-modern-active #subtabs-status-titulos button {
        border-radius: 7px !important;
        padding: 5px 11px !important;
        font-size: 11.5px !important;
      }
      body.jr-modern-active #campo-busca-titulos {
        height: 32px !important;
        padding: 4px 28px 4px 30px !important;
        border: 1px solid #e2e8f0 !important;
        border-radius: 8px !important;
        background: #f8fafc !important;
        font-size: 12px !important;
      }
      body.jr-modern-active #campo-busca-titulos:focus {
        background: #ffffff !important;
        border-color: #059669 !important;
        box-shadow: 0 0 0 3px rgba(16, 185, 129, 0.14) !important;
      }
      body.jr-modern-active #aba-financeiro > fieldset > div:nth-of-type(3) {
        background: #ffffff !important;
        border: 1px solid #e2e8f0 !important;
        border-radius: 10px !important;
        padding: 7px 12px !important;
        margin-bottom: 10px !important;
        box-shadow: 0 1px 2px rgba(15, 23, 42, 0.03) !important;
      }
      body.jr-modern-active #filtro-meio-pgto-titulos,
      body.jr-modern-active #select-classificar-titulos,
      body.jr-modern-active #filtro-venc-ini-titulos,
      body.jr-modern-active #filtro-venc-fim-titulos {
        height: 29px !important;
        border: 1px solid #e2e8f0 !important;
        border-radius: 7px !important;
        padding: 3px 8px !important;
        font-size: 11px !important;
        color: #0f172a !important;
        background: #f8fafc !important;
      }
      body.jr-modern-active #info-contagem-filtrada {
        background: #f1f5f9 !important;
        color: #475569 !important;
        border: 1px solid #e2e8f0 !important;
        border-radius: 999px !important;
        padding: 4px 11px !important;
        font-size: 11px !important;
        font-weight: 600 !important;
      }

      /* INPUTS, SELECTS E LOOKUPS SEM CARA DE DESKTOP BIMER */
      body.jr-modern-active .form-field label {
        font-size: 11.5px !important;
        font-weight: 600 !important;
        color: #475569 !important;
        margin-bottom: 5px !important;
      }
      body.jr-modern-active .form-field input:not([type="checkbox"]):not([type="radio"]),
      body.jr-modern-active .form-field select,
      body.jr-modern-active .form-field textarea {
        min-height: 36px !important;
        padding: 7px 11px !important;
        border: 1px solid #cbd5e1 !important;
        border-radius: 9px !important;
        font-size: 12.5px !important;
        color: #0f172a !important;
        background: #ffffff !important;
        transition: border-color 0.15s, box-shadow 0.15s !important;
      }
      body.jr-modern-active .form-field input:focus,
      body.jr-modern-active .form-field select:focus,
      body.jr-modern-active .form-field textarea:focus {
        outline: none !important;
        border-color: #059669 !important;
        box-shadow: 0 0 0 3px rgba(16, 185, 129, 0.16) !important;
      }
      body.jr-modern-active .bimer-lookup-btn {
        background: #f8fafc !important;
        border: 1px solid #cbd5e1 !important;
        border-left: none !important;
        border-radius: 0 9px 9px 0 !important;
        color: #475569 !important;
        padding: 0 10px !important;
      }
      body.jr-modern-active .bimer-lookup-btn:hover {
        background: #f1f5f9 !important;
        color: #0f172a !important;
      }

      /* BOTÕES MODERNOS */
      body.jr-modern-active .tool-btn {
        border-radius: 8px !important;
        padding: 5.5px 11px !important;
        font-size: 11.5px !important;
        font-weight: 600 !important;
        border-color: #e2e8f0 !important;
        transition: all 0.14s ease !important;
      }
      body.jr-modern-active .tool-btn:hover {
        box-shadow: 0 2px 8px rgba(15, 23, 42, 0.08);
      }
      body.jr-modern-active .tool-btn.primary {
        background: #065f46 !important;
        border-color: #065f46 !important;
        color: #ffffff !important;
      }
      body.jr-modern-active .tool-btn.primary:hover {
        background: #047857 !important;
      }

      /* TABELAS ESTILO STRIPE / LINEAR COMPACTAS */
      body.jr-modern-active .alterdata-grid {
        border: 1px solid #e2e8f0 !important;
        border-radius: 12px !important;
        overflow: hidden !important;
        background: #ffffff !important;
        box-shadow: 0 1px 3px rgba(15, 23, 42, 0.05) !important;
      }
      body.jr-modern-active .alterdata-grid thead th {
        background: #f8fafc !important;
        color: #64748b !important;
        border-bottom: 1px solid #e2e8f0 !important;
        border-right: none !important;
        border-left: none !important;
        font-size: 10px !important;
        font-weight: 700 !important;
        text-transform: uppercase !important;
        letter-spacing: 0.45px !important;
        padding: 9px 11px !important;
      }
      body.jr-modern-active .alterdata-grid tbody td {
        border-right: none !important;
        border-left: none !important;
        border-bottom: 1px solid #f1f5f9 !important;
        padding: 9px 11px !important;
        font-size: 12px !important;
        vertical-align: middle !important;
      }
      body.jr-modern-active .alterdata-grid tbody tr:hover {
        background: #f8fafc !important;
      }

      body.jr-modern-active #subbarra-central-lancamentos {
        border-radius: 10px !important;
        border: 1px solid #e2e8f0 !important;
        padding: 7px 12px !important;
        margin-bottom: 10px !important;
        box-shadow: 0 1px 2px rgba(15, 23, 42, 0.04) !important;
      }
      body.jr-modern-active #box-importar-xml-nf {
        background: linear-gradient(90deg, #f0fdf4, #ffffff) !important;
        border: 1.5px dashed #86efac !important;
        border-radius: 11px !important;
        padding: 10px 14px !important;
        margin-bottom: 12px !important;
      }
      body.jr-modern-active .bottom-bar {
        background: rgba(255, 255, 255, 0.96) !important;
        backdrop-filter: blur(10px) !important;
        border-top: 1px solid #e2e8f0 !important;
        padding: 7px 20px !important;
        box-shadow: 0 -2px 10px rgba(15, 23, 42, 0.03) !important;
      }

      @media (max-width: 980px) {
        #jr-modern-sidebar { width: 62px; min-width: 62px; }
        #jr-modern-sidebar .jrs-txt, #jr-modern-sidebar .jrs-brand-info, #jr-modern-sidebar .jrs-sec { display: none; }
        #jr-modern-sidebar .jrs-item { justify-content: center; padding: 8px 6px; }
      }
    `;
    document.head.appendChild(style);
  }

  const TITULOS_ABAS = {
    "aba-financeiro": ["Contas a Pagar", "Agenda de vencimentos, aprovações, baixas e remessas CNAB"],
    "aba-geral": ["Lançar Despesa / NF", "Importação de XML, boletos, retenções e rateios"],
    "aba-previsoes": ["Despesas Fixas & Recorrências", "Contratos mensais e projeção de custos fixos"],
    "aba-adiantamentos": ["Adiantamentos & Prestação", "Controle de caixinha e prestação de contas"],
    "aba-conciliacao": ["Bancos & Conciliação OFX", "Extrato bancário, baixa automática e folha de conferência"],
    "aba-relatorios": ["Relatórios & BI", "Raio-X de despesas, facção, pessoal e dossiês"],
  };

  function atualizarCabecalho(abaId) {
    const info = TITULOS_ABAS[abaId] || ["JR FinCloud", "Gestão Financeira"];
    const h2 = document.getElementById("jr-page-title");
    const sp = document.getElementById("jr-page-sub");
    if (h2) h2.textContent = info[0];
    if (sp) sp.textContent = info[1];

    document.querySelectorAll("#jr-modern-sidebar .jrs-item[data-aba]").forEach((btn) => {
      btn.classList.toggle("ativo", btn.getAttribute("data-aba") === abaId);
    });

    const ehForm = abaId === "aba-geral";
    const acts = document.querySelector(".toolbar-actions");
    if (acts) {
      acts.querySelectorAll("button").forEach((b) => {
        const oc = b.getAttribute("onclick") || "";
        if (oc.includes("gravarDocumento") || oc.includes("novoDocumento") || oc.includes("limparCamposFormulario")) {
          b.style.display = ehForm ? "inline-flex" : "none";
        }
      });
    }
  }

  function montarShellModerno() {
    const frame = document.querySelector(".window-frame");
    if (!frame || document.getElementById("jr-modern-sidebar")) return;

    injetarTemaModerno();
    document.body.classList.add("jr-modern-active");

    const mainCol = document.createElement("div");
    mainCol.id = "jr-modern-main";
    while (frame.firstChild) {
      mainCol.appendChild(frame.firstChild);
    }

    const I = SVG_ICONS;
    const isCollapsedInit = (() => {
      try {
        return localStorage.getItem("jr_sidebar_collapsed") === "1";
      } catch (e) {
        return false;
      }
    })();
    if (isCollapsedInit) {
      document.body.classList.add("jr-sidebar-collapsed");
    }

    const sidebar = document.createElement("aside");
    sidebar.id = "jr-modern-sidebar";
    sidebar.innerHTML = `
      <div class="jrs-brand">
        <div class="jrs-brand-left">
          <div class="jrs-logo-mark" onclick="alternarSidebarModerno()" title="Recolher / expandir barra lateral">JR</div>
          <div class="jrs-brand-info">
            <div class="jrs-brand-title">JR FinCloud</div>
            <div class="jrs-brand-sub">Pagar • Receber • CFO</div>
          </div>
        </div>
        <button type="button" id="jr-sidebar-toggle" onclick="alternarSidebarModerno()" title="${isCollapsedInit ? "Expandir barra lateral" : "Recolher barra lateral"}">
          ${isCollapsedInit ? I.chevRight : I.chevLeft}
        </button>
      </div>

      <nav class="jrs-nav">
        <button type="button" class="jrs-item jrs-item-cta" data-aba="aba-geral" onclick="trocarAba('aba-geral')">
          <span class="jrs-ico">${I.plus}</span><span class="jrs-txt">Lançar Despesa / NF</span>
        </button>

        <div class="jrs-sec">Financeiro</div>
        <button type="button" class="jrs-item ativo" data-aba="aba-financeiro" onclick="trocarAba('aba-financeiro')">
          <span class="jrs-ico">${I.pay}</span><span class="jrs-txt">Contas a Pagar</span>
        </button>
        <button type="button" class="jrs-item" onclick="abrirModalContasAReceber('receber')">
          <span class="jrs-ico">${I.receive}</span><span class="jrs-txt">Contas a Receber</span>
        </button>
        <button type="button" class="jrs-item" onclick="abrirModalContasAReceber('fluxo')">
          <span class="jrs-ico">${I.cashflow}</span><span class="jrs-txt">Fluxo de Caixa Diário</span>
        </button>
        <button type="button" class="jrs-item" data-aba="aba-conciliacao" onclick="trocarAba('aba-conciliacao')">
          <span class="jrs-ico">${I.bank}</span><span class="jrs-txt">Bancos &amp; OFX</span>
        </button>
        <button type="button" class="jrs-item" data-aba="aba-previsoes" onclick="trocarAba('aba-previsoes')">
          <span class="jrs-ico">${I.repeat}</span><span class="jrs-txt">Fixas &amp; Recorrências</span>
        </button>

        <div class="jrs-sec">Controladoria &amp; BI</div>
        <button type="button" class="jrs-item" onclick="abrirModalOrcamentoExecutivo()">
          <span class="jrs-ico">${I.budget}</span><span class="jrs-txt">Orçamento por Gestor</span>
        </button>
        <button type="button" class="jrs-item" onclick="abrirModalDreGerencial()">
          <span class="jrs-ico">${I.dre}</span><span class="jrs-txt">DRE Gerencial (CFO)</span>
        </button>
        <button type="button" class="jrs-item" data-aba="aba-relatorios" onclick="trocarAba('aba-relatorios')">
          <span class="jrs-ico">${I.report}</span><span class="jrs-txt">Relatórios &amp; BI</span>
        </button>

        <div class="jrs-sec">Especializados</div>
        <button type="button" class="jrs-item" onclick="abrirModalGnreEmissao()">
          <span class="jrs-ico">${I.tax}</span><span class="jrs-txt">GNRE / DUA / SP</span>
        </button>
        <button type="button" class="jrs-item" onclick="abrirModalAssociarGuiasRetencao()">
          <span class="jrs-ico">${I.shield}</span><span class="jrs-txt">Guias Retenções</span>
        </button>
        <button type="button" class="jrs-item" onclick="abrirModalEncargosFolha()">
          <span class="jrs-ico">${I.clipboard}</span><span class="jrs-txt">Encargos Folha</span>
        </button>
        <button type="button" class="jrs-item" onclick="abrirModalDespesasPessoal()">
          <span class="jrs-ico">${I.users}</span><span class="jrs-txt">Pessoal &amp; Domingos</span>
        </button>
        <button type="button" class="jrs-item" onclick="abrirModalVndaAuditoria()">
          <span class="jrs-ico">${I.cart}</span><span class="jrs-txt">Auditoria Olist Vnda</span>
        </button>
        <button type="button" class="jrs-item" onclick="abrirModalMarketingInbox()">
          <span class="jrs-ico">${I.mail}</span><span class="jrs-txt">Marketing &amp; E-mails</span>
        </button>
      </nav>

      <div class="jrs-footer">
        <button type="button" class="jrs-item" style="margin:0;padding:6px 8px;" onclick="abrirCentralSaasV2()">
          <span class="jrs-ico">${I.settings}</span><span class="jrs-txt">Configurações &amp; Auditoria</span>
        </button>
      </div>
    `;

    frame.appendChild(sidebar);
    frame.appendChild(mainCol);

    sidebar.querySelectorAll(".jrs-item").forEach((btn) => {
      const txt = btn.querySelector(".jrs-txt")?.textContent?.trim();
      if (txt && !btn.getAttribute("title")) btn.setAttribute("title", txt);
    });

    window.alternarSidebarModerno = function (forcar) {
      const collapsed = typeof forcar === "boolean"
        ? forcar
        : !document.body.classList.contains("jr-sidebar-collapsed");
      document.body.classList.toggle("jr-sidebar-collapsed", collapsed);
      try {
        localStorage.setItem("jr_sidebar_collapsed", collapsed ? "1" : "0");
      } catch (e) {}
      const tog = document.getElementById("jr-sidebar-toggle");
      if (tog) {
        tog.innerHTML = collapsed ? SVG_ICONS.chevRight : SVG_ICONS.chevLeft;
        tog.title = collapsed ? "Expandir barra lateral" : "Recolher barra lateral";
      }
    };

    const badge = mainCol.querySelector(".system-badge");
    if (badge && !document.getElementById("jr-page-heading")) {
      const heading = document.createElement("div");
      heading.id = "jr-page-heading";
      heading.innerHTML = `<h2 id="jr-page-title">Contas a Pagar</h2><span id="jr-page-sub">Agenda de vencimentos, aprovações, baixas e remessas CNAB</span>`;
      badge.insertBefore(heading, badge.firstChild);
    }

    if (typeof window.trocarAba === "function" && !window.__jrTrocarAbaWrapped) {
      const origTrocar = window.trocarAba;
      window.trocarAba = function (abaId, btn) {
        const res = origTrocar.apply(this, arguments);
        try {
          atualizarCabecalho(abaId);
        } catch (e) {}
        return res;
      };
      window.__jrTrocarAbaWrapped = true;
    }

    if (typeof window.trocarAba === "function") {
      window.trocarAba("aba-financeiro");
    } else {
      atualizarCabecalho("aba-geral");
    }
    document.documentElement.classList.remove("jr-booting");
    const bootShell = document.getElementById("jr-boot-shell");
    if (bootShell) bootShell.remove();
  }

  if (document.readyState === "loading") {
    document.addEventListener("DOMContentLoaded", montarShellModerno);
  } else {
    montarShellModerno();
  }
})();
