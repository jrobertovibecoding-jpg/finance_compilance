(function () {
  "use strict";

  function injetarTemaModerno() {
    if (document.getElementById("jr-modern-saas-theme")) return;
    const style = document.createElement("style");
    style.id = "jr-modern-saas-theme";
    style.textContent = `
      :root {
        --jr-sidebar-w: 232px;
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

      /* SHELL LATERAL MODERNO (ZERO CARA DE BIMER) */
      body.jr-modern-active {
        background: var(--jr-bg) !important;
        font-family: Inter, -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, sans-serif !important;
      }

      body.jr-modern-active .window-frame {
        display: flex !important;
        flex-direction: row !important;
        background: var(--jr-bg) !important;
      }

      /* SIDEBAR ESCURA PREMIUM */
      #jr-modern-sidebar {
        width: var(--jr-sidebar-w);
        min-width: var(--jr-sidebar-w);
        height: 100vh;
        background: #0f172a;
        color: #e2e8f0;
        display: flex;
        flex-direction: column;
        border-right: 1px solid #1e293b;
        z-index: 40;
        user-select: none;
      }

      .jrs-brand {
        padding: 16px 16px 12px 16px;
        border-bottom: 1px solid rgba(148, 163, 184, 0.14);
        display: flex;
        align-items: center;
        gap: 10px;
      }
      .jrs-logo-mark {
        width: 34px;
        height: 34px;
        border-radius: 9px;
        background: linear-gradient(135deg, #10b981, #047857);
        display: flex;
        align-items: center;
        justify-content: center;
        font-weight: 900;
        font-size: 13px;
        color: #ffffff;
        box-shadow: 0 4px 12px rgba(16, 185, 129, 0.3);
        flex-shrink: 0;
      }
      .jrs-brand-title {
        font-size: 14.5px;
        font-weight: 800;
        color: #ffffff;
        letter-spacing: -0.2px;
        line-height: 1.15;
      }
      .jrs-brand-sub {
        font-size: 10px;
        color: #94a3b8;
        font-weight: 500;
      }

      .jrs-nav {
        flex: 1;
        overflow-y: auto;
        padding: 10px 10px 14px 10px;
        scrollbar-width: thin;
        scrollbar-color: #334155 transparent;
      }
      .jrs-sec {
        font-size: 9.5px;
        font-weight: 800;
        color: #64748b;
        text-transform: uppercase;
        letter-spacing: 0.7px;
        padding: 12px 10px 5px 10px;
      }
      .jrs-item {
        width: 100%;
        display: flex;
        align-items: center;
        gap: 9px;
        padding: 8.5px 11px;
        margin-bottom: 2px;
        border: none;
        border-radius: 8px;
        background: transparent;
        color: #cbd5e1;
        font-size: 12.5px;
        font-weight: 600;
        text-align: left;
        cursor: pointer;
        transition: all 0.14s ease;
      }
      .jrs-item:hover {
        background: rgba(255, 255, 255, 0.07);
        color: #ffffff;
      }
      .jrs-item.ativo {
        background: linear-gradient(90deg, rgba(16, 185, 129, 0.2), rgba(16, 185, 129, 0.06));
        color: #ffffff;
        box-shadow: inset 3px 0 0 #10b981;
      }
      .jrs-item .jrs-ico {
        font-size: 14px;
        width: 18px;
        text-align: center;
        flex-shrink: 0;
      }
      .jrs-item-cta {
        background: #059669;
        color: #ffffff;
        font-weight: 700;
        justify-content: center;
        margin: 4px 0 8px 0;
        padding: 9px 12px;
        box-shadow: 0 4px 12px rgba(5, 150, 105, 0.28);
      }
      .jrs-item-cta:hover {
        background: #047857;
      }

      .jrs-footer {
        padding: 10px 12px;
        border-top: 1px solid rgba(148, 163, 184, 0.14);
        background: rgba(2, 6, 23, 0.35);
        font-size: 11px;
      }

      /* COLUNA PRINCIPAL À DIREITA DA SIDEBAR */
      #jr-modern-main {
        flex: 1;
        min-width: 0;
        height: 100vh;
        display: flex;
        flex-direction: column;
        overflow: hidden;
        background: var(--jr-bg);
      }

      /* ESCONDE A BARRA DE ABAS HORIZONTAL ANTIGA (AGORA É SIDEBAR!) */
      body.jr-modern-active .tabs-bar {
        display: none !important;
      }

      /* TOPBAR ULTRA-LIMPA */
      body.jr-modern-active .top-toolbar {
        background: #ffffff !important;
        border-bottom: 1px solid #e2e8f0 !important;
        padding: 10px 20px !important;
        min-height: 54px !important;
        box-shadow: 0 1px 2px rgba(15, 23, 42, 0.03) !important;
      }
      body.jr-modern-active .system-logo,
      body.jr-modern-active .system-title {
        display: none !important;
      }

      #jr-page-heading {
        display: flex;
        flex-direction: column;
        margin-right: 10px;
      }
      #jr-page-heading h2 {
        font-size: 16px;
        font-weight: 800;
        color: #0f172a;
        letter-spacing: -0.3px;
        line-height: 1.15;
      }
      #jr-page-heading span {
        font-size: 11px;
        color: #64748b;
        font-weight: 500;
      }

      /* ÁREA DE CONTEÚDO COM RESPIRO MODERNO */
      body.jr-modern-active .content-area {
        background: #f8fafc !important;
        padding: 16px 22px 28px 22px !important;
      }

      /* FIELDSETS -> CARDS SAAS MODERNOS (ABOLE CARA DE BIMER!) */
      body.jr-modern-active fieldset {
        background: #ffffff !important;
        border: 1px solid #e2e8f0 !important;
        border-radius: 12px !important;
        padding: 16px 18px 14px 18px !important;
        margin-bottom: 14px !important;
        box-shadow: 0 1px 3px rgba(15, 23, 42, 0.04) !important;
      }
      body.jr-modern-active fieldset > legend {
        background: #f1f5f9 !important;
        color: #0f172a !important;
        border: 1px solid #e2e8f0 !important;
        border-radius: 6px !important;
        padding: 3px 10px !important;
        font-size: 10.5px !important;
        font-weight: 800 !important;
        letter-spacing: 0.4px !important;
        text-transform: uppercase !important;
      }

      /* INPUTS, SELECTS E TEXTAREAS RESPIRÁVEIS */
      body.jr-modern-active .form-field label {
        font-size: 11px !important;
        font-weight: 600 !important;
        color: #475569 !important;
        margin-bottom: 4px !important;
      }
      body.jr-modern-active .form-field input:not([type="checkbox"]):not([type="radio"]),
      body.jr-modern-active .form-field select,
      body.jr-modern-active .form-field textarea {
        min-height: 34px !important;
        padding: 6px 10px !important;
        border: 1px solid #cbd5e1 !important;
        border-radius: 8px !important;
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

      /* BOTÕES MODERNOS */
      body.jr-modern-active .tool-btn {
        border-radius: 8px !important;
        padding: 6px 12px !important;
        font-size: 12px !important;
        font-weight: 600 !important;
        border-color: #cbd5e1 !important;
        transition: all 0.14s ease !important;
      }
      body.jr-modern-active .tool-btn:hover {
        transform: translateY(-0.5px);
        box-shadow: 0 2px 6px rgba(15, 23, 42, 0.08);
      }
      body.jr-modern-active .tool-btn.primary {
        background: #065f46 !important;
        border-color: #065f46 !important;
        color: #ffffff !important;
      }
      body.jr-modern-active .tool-btn.primary:hover {
        background: #047857 !important;
      }

      /* TABELAS ESTILO STRIPE / LINEAR */
      body.jr-modern-active .alterdata-grid {
        border: 1px solid #e2e8f0 !important;
        border-radius: 10px !important;
        overflow: hidden !important;
        background: #ffffff !important;
      }
      body.jr-modern-active .alterdata-grid thead th {
        background: #f8fafc !important;
        color: #475569 !important;
        border-bottom: 1.5px solid #e2e8f0 !important;
        border-right: none !important;
        border-left: none !important;
        font-size: 10.5px !important;
        font-weight: 800 !important;
        text-transform: uppercase !important;
        letter-spacing: 0.4px !important;
        padding: 10px 10px !important;
      }
      body.jr-modern-active .alterdata-grid tbody td {
        border-right: none !important;
        border-left: none !important;
        border-bottom: 1px solid #f1f5f9 !important;
        padding: 9px 10px !important;
        font-size: 12px !important;
      }
      body.jr-modern-active .alterdata-grid tbody tr:hover {
        background: #f8fafc !important;
      }

      /* SUB-BARRA DE LANÇAMENTOS ESTILO PILLS */
      body.jr-modern-active #subbarra-central-lancamentos {
        border-radius: 10px !important;
        border: 1px solid #e2e8f0 !important;
        padding: 7px 12px !important;
        margin-bottom: 12px !important;
        box-shadow: 0 1px 2px rgba(15, 23, 42, 0.03) !important;
      }

      /* BOX XML MODERNO */
      body.jr-modern-active #box-importar-xml-nf {
        background: linear-gradient(90deg, #f0fdf4, #ffffff) !important;
        border: 1.5px dashed #86efac !important;
        border-radius: 10px !important;
        padding: 10px 14px !important;
        margin-bottom: 14px !important;
      }

      /* RODAPÉ GLASS LIMPO */
      body.jr-modern-active .bottom-bar {
        background: rgba(255, 255, 255, 0.94) !important;
        backdrop-filter: blur(8px) !important;
        border-top: 1px solid #e2e8f0 !important;
        padding: 8px 20px !important;
      }

      /* RESPONSIVO MOBILE / TELAS MENORES */
      @media (max-width: 980px) {
        #jr-modern-sidebar {
          width: 66px;
          min-width: 66px;
        }
        #jr-modern-sidebar .jrs-txt,
        #jr-modern-sidebar .jrs-brand-info,
        #jr-modern-sidebar .jrs-sec {
          display: none;
        }
        #jr-modern-sidebar .jrs-item {
          justify-content: center;
          padding: 10px 6px;
        }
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

    // Marca item ativo na sidebar
    document.querySelectorAll("#jr-modern-sidebar .jrs-item[data-aba]").forEach((btn) => {
      btn.classList.toggle("ativo", btn.getAttribute("data-aba") === abaId);
    });

    // Mostra botões de formulário (Gravar/Repetir/Novo/Limpar) SOMENTE quando estiver lançando despesa!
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

    // Cria wrapper da coluna direita e move os filhos atuais do .window-frame para dentro dela
    const mainCol = document.createElement("div");
    mainCol.id = "jr-modern-main";
    while (frame.firstChild) {
      mainCol.appendChild(frame.firstChild);
    }

    // Cria Sidebar Escura
    const sidebar = document.createElement("aside");
    sidebar.id = "jr-modern-sidebar";
    sidebar.innerHTML = `
      <div class="jrs-brand">
        <div class="jrs-logo-mark">JR</div>
        <div class="jrs-brand-info">
          <div class="jrs-brand-title">JR FinCloud</div>
          <div class="jrs-brand-sub">Pagar • Receber • CFO</div>
        </div>
      </div>

      <nav class="jrs-nav">
        <button type="button" class="jrs-item jrs-item-cta" data-aba="aba-geral" onclick="trocarAba('aba-geral')">
          <span class="jrs-ico">＋</span><span class="jrs-txt">Lançar Despesa / NF</span>
        </button>

        <div class="jrs-sec">Financeiro</div>
        <button type="button" class="jrs-item ativo" data-aba="aba-financeiro" onclick="trocarAba('aba-financeiro')">
          <span class="jrs-ico">📤</span><span class="jrs-txt">Contas a Pagar</span>
        </button>
        <button type="button" class="jrs-item" onclick="abrirModalContasAReceber('receber')">
          <span class="jrs-ico">💰</span><span class="jrs-txt">Contas a Receber</span>
        </button>
        <button type="button" class="jrs-item" onclick="abrirModalContasAReceber('fluxo')">
          <span class="jrs-ico">📈</span><span class="jrs-txt">Fluxo de Caixa Diário</span>
        </button>
        <button type="button" class="jrs-item" data-aba="aba-conciliacao" onclick="trocarAba('aba-conciliacao')">
          <span class="jrs-ico">🏦</span><span class="jrs-txt">Bancos &amp; OFX</span>
        </button>
        <button type="button" class="jrs-item" data-aba="aba-previsoes" onclick="trocarAba('aba-previsoes')">
          <span class="jrs-ico">🔁</span><span class="jrs-txt">Fixas &amp; Recorrências</span>
        </button>

        <div class="jrs-sec">Controladoria &amp; BI</div>
        <button type="button" class="jrs-item" onclick="abrirModalOrcamentoExecutivo()">
          <span class="jrs-ico">💼</span><span class="jrs-txt">Orçamento por Gestor</span>
        </button>
        <button type="button" class="jrs-item" onclick="abrirModalDreGerencial()">
          <span class="jrs-ico">📊</span><span class="jrs-txt">DRE Gerencial (CFO)</span>
        </button>
        <button type="button" class="jrs-item" data-aba="aba-relatorios" onclick="trocarAba('aba-relatorios')">
          <span class="jrs-ico">📑</span><span class="jrs-txt">Relatórios &amp; BI</span>
        </button>

        <div class="jrs-sec">Especializados</div>
        <button type="button" class="jrs-item" onclick="abrirModalGnreEmissao()">
          <span class="jrs-ico">🧾</span><span class="jrs-txt">GNRE / DUA / SP</span>
        </button>
        <button type="button" class="jrs-item" onclick="abrirModalAssociarGuiasRetencao()">
          <span class="jrs-ico">🏛️</span><span class="jrs-txt">Guias Retenções</span>
        </button>
        <button type="button" class="jrs-item" onclick="abrirModalEncargosFolha()">
          <span class="jrs-ico">📋</span><span class="jrs-txt">Encargos Folha</span>
        </button>
        <button type="button" class="jrs-item" onclick="abrirModalDespesasPessoal()">
          <span class="jrs-ico">👥</span><span class="jrs-txt">Pessoal &amp; Domingos</span>
        </button>
        <button type="button" class="jrs-item" onclick="abrirModalVndaAuditoria()">
          <span class="jrs-ico">🛒</span><span class="jrs-txt">Auditoria Olist Vnda</span>
        </button>
        <button type="button" class="jrs-item" onclick="abrirModalMarketingInbox()">
          <span class="jrs-ico">📣</span><span class="jrs-txt">Marketing &amp; E-mails</span>
        </button>
      </nav>

      <div class="jrs-footer">
        <div style="color:#94a3b8;font-size:10px;">JR FinCloud v2.0 • SaaS Multi-Tenant</div>
      </div>
    `;

    frame.appendChild(sidebar);
    frame.appendChild(mainCol);

    // Adiciona Título Dinâmico da Página na esquerda da top-toolbar
    const badge = mainCol.querySelector(".system-badge");
    if (badge && !document.getElementById("jr-page-heading")) {
      const heading = document.createElement("div");
      heading.id = "jr-page-heading";
      heading.innerHTML = `<h2 id="jr-page-title">Contas a Pagar</h2><span id="jr-page-sub">Agenda de vencimentos, aprovações, baixas e remessas CNAB</span>`;
      badge.insertBefore(heading, badge.firstChild);
    }

    // Intercepta trocarAba para manter sidebar + título + botões contextuais sempre sincronizados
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

    // Abre por padrão na tela moderna de Contas a Pagar (em vez de um formulário seco)
    setTimeout(() => {
      if (typeof window.trocarAba === "function") {
        window.trocarAba("aba-financeiro");
      } else {
        atualizarCabecalho("aba-geral");
      }
    }, 120);
  }

  if (document.readyState === "loading") {
    document.addEventListener("DOMContentLoaded", montarShellModerno);
  } else {
    montarShellModerno();
  }
})();
