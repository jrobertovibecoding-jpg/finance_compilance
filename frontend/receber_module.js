(function () {
  "use strict";

  const REC_API = "/api/v2/receber";
  let _abaAtiva = "receber"; // receber | adquirentes | aging | fluxo
  let _filtroStatus = "ABERTO";
  let _recebiveis = [];
  let _ccs = [];
  let _selecionados = new Set();
  let _fluxoAtual = null;

  const ICO = {
    money: '<svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><line x1="12" y1="1" x2="12" y2="23"></line><path d="M17 5H9.5a3.5 3.5 0 0 0 0 7h5a3.5 3.5 0 0 1 0 7H6"></path></svg>',
    card: '<svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><rect x="2" y="5" width="20" height="14" rx="2"></rect><line x1="2" y1="10" x2="22" y2="10"></line></svg>',
    alert: '<svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><circle cx="12" cy="12" r="10"></circle><line x1="12" y1="8" x2="12" y2="12"></line><line x1="12" y1="16" x2="12.01" y2="16"></line></svg>',
    trend: '<svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><polyline points="22 7 13.5 15.5 8.5 10.5 2 17"></polyline><polyline points="16 7 22 7 22 13"></polyline></svg>',
    upload: '<svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path d="M21 15v4a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2v-4"></path><polyline points="17 8 12 3 7 8"></polyline><line x1="12" y1="3" x2="12" y2="15"></line></svg>',
    zap: '<svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><polygon points="13 2 3 14 12 14 11 22 21 10 12 10 13 2"></polygon></svg>',
    link: '<svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path d="M10 13a5 5 0 0 0 7.54.54l3-3a5 5 0 0 0-7.07-7.07l-1.72 1.71"></path><path d="M14 11a5 5 0 0 0-7.54-.54l-3 3a5 5 0 0 0 7.07 7.07l1.71-1.71"></path></svg>',
    plus: '<svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.2" stroke-linecap="round" stroke-linejoin="round"><line x1="12" y1="5" x2="12" y2="19"></line><line x1="5" y1="12" x2="19" y2="12"></line></svg>',
    check: '<svg width="13" height="13" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.4" stroke-linecap="round" stroke-linejoin="round"><polyline points="20 6 9 17 4 12"></polyline></svg>',
    trash: '<svg width="13" height="13" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><polyline points="3 6 5 6 21 6"></polyline><path d="M19 6v14a2 2 0 0 1-2 2H7a2 2 0 0 1-2-2V6m3 0V4a2 2 0 0 1 2-2h4a2 2 0 0 1 2 2v2"></path></svg>',
    print: '<svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><polyline points="6 9 6 2 18 2 18 9"></polyline><path d="M6 18H4a2 2 0 0 1-2-2v-5a2 2 0 0 1 2-2h16a2 2 0 0 1 2 2v5a2 2 0 0 1-2 2h-2"></path><rect x="6" y="14" width="12" height="8"></rect></svg>',
    refresh: '<svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><polyline points="23 4 23 10 17 10"></polyline><path d="M20.49 15a9 9 0 1 1-2.12-9.36L23 10"></path></svg>',
  };

  window.toggleMenuModulosJR = function (ev) {
    if (ev) ev.stopPropagation();
    const pop = document.getElementById("jr-modulos-popover");
    if (!pop) return;
    pop.style.display = pop.style.display === "block" ? "none" : "block";
  };

  window.fecharMenuModulosJR = function () {
    const pop = document.getElementById("jr-modulos-popover");
    if (pop) pop.style.display = "none";
  };

  document.addEventListener("click", (e) => {
    const pop = document.getElementById("jr-modulos-popover");
    const btn = document.getElementById("btn-menu-modulos-launcher");
    if (pop && pop.style.display === "block" && !pop.contains(e.target) && (!btn || !btn.contains(e.target))) {
      pop.style.display = "none";
    }
  });

  function esc(v) {
    return String(v == null ? "" : v)
      .replace(/&/g, "&amp;")
      .replace(/</g, "&lt;")
      .replace(/>/g, "&gt;")
      .replace(/"/g, "&quot;")
      .replace(/'/g, "&#39;");
  }

  function brl(v) {
    return Number(v || 0).toLocaleString("pt-BR", { style: "currency", currency: "BRL" });
  }

  function pct(v) {
    return `${Number(v || 0).toFixed(2).replace(".", ",")}%`;
  }

  async function reqAuth(url, options) {
    if (typeof window.apiFetch === "function") return window.apiFetch(url, options || {});
    return fetch(url, Object.assign({ credentials: "include" }, options || {}));
  }

  function toast(msg, tipo) {
    if (typeof window.mostrarToast === "function") window.mostrarToast(msg, tipo || "info");
    else alert(msg);
  }

  function ensureDom() {
    if (document.getElementById("modal-contas-a-receber")) return;
    const modal = document.createElement("div");
    modal.id = "modal-contas-a-receber";
    modal.style.cssText =
      "display:none;position:fixed;inset:0;z-index:10055;background:rgba(15,23,42,0.72);backdrop-filter:blur(3px);align-items:center;justify-content:center;padding:12px;font-family:Inter,-apple-system,BlinkMacSystemFont,'Segoe UI',Roboto,sans-serif;";

    const hoje = new Date().toISOString().slice(0, 10);

    modal.innerHTML = `
      <div style="background:#f1f5f9;width:min(1440px,98vw);height:min(94vh,930px);border-radius:14px;display:flex;flex-direction:column;overflow:hidden;box-shadow:0 24px 60px rgba(0,0,0,0.42);border:1px solid #cbd5e1;">
        <!-- CABEÇALHO JR FINCLOUD -->
        <div style="background:linear-gradient(135deg,#0f172a 0%,#065f46 100%);color:#ffffff;padding:14px 20px;display:flex;justify-content:space-between;align-items:center;gap:12px;flex-wrap:wrap;">
          <div style="display:flex;align-items:center;gap:12px;">
            <span style="background:rgba(16,185,129,0.22);border:1px solid rgba(16,185,129,0.55);color:#a7f3d0;font-weight:800;font-size:10px;padding:4px 9px;border-radius:6px;letter-spacing:0.4px;">JR FINCLOUD</span>
            <div>
              <div style="font-size:16px;font-weight:800;letter-spacing:-0.3px;">Contas a Receber, Adquirentes &amp; Fluxo de Caixa</div>
              <div style="font-size:11.5px;opacity:0.86;">Agenda Getnet/Pagar.me/Stone/Lojas, Auditoria de MDR, Simulador CET Antecipação, Aging/PDD e Projeção Diária</div>
            </div>
          </div>
          <div style="display:flex;gap:6px;align-items:center;flex-wrap:wrap;">
            <button type="button" class="rec-main-tab" data-tab="receber" style="display:inline-flex;align-items:center;gap:6px;background:#10b981;color:#fff;border:none;border-radius:8px;padding:7px 12px;font-size:12px;font-weight:700;cursor:pointer;">${ICO.money} Agenda</button>
            <button type="button" class="rec-main-tab" data-tab="adquirentes" style="display:inline-flex;align-items:center;gap:6px;background:rgba(255,255,255,0.14);color:#fff;border:1px solid rgba(255,255,255,0.22);border-radius:8px;padding:7px 12px;font-size:12px;font-weight:700;cursor:pointer;">${ICO.card} Adquirentes &amp; MDR</button>
            <button type="button" class="rec-main-tab" data-tab="aging" style="display:inline-flex;align-items:center;gap:6px;background:rgba(255,255,255,0.14);color:#fff;border:1px solid rgba(255,255,255,0.22);border-radius:8px;padding:7px 12px;font-size:12px;font-weight:700;cursor:pointer;">${ICO.alert} Aging &amp; PDD</button>
            <button type="button" class="rec-main-tab" data-tab="fluxo" style="display:inline-flex;align-items:center;gap:6px;background:rgba(255,255,255,0.14);color:#fff;border:1px solid rgba(255,255,255,0.22);border-radius:8px;padding:7px 12px;font-size:12px;font-weight:700;cursor:pointer;">${ICO.trend} Fluxo Diário</button>
            <button type="button" id="rec-btn-fechar" style="background:rgba(255,255,255,0.18);color:#fff;border:none;border-radius:8px;padding:7px 11px;font-weight:700;cursor:pointer;margin-left:4px;">✕</button>
          </div>
        </div>

        <!-- CORPO -->
        <div id="rec-body" style="flex:1;min-height:0;overflow-y:auto;padding:16px 20px;">
          <!-- 1. PAINEL AGENDA DE RECEBÍVEIS -->
          <div id="rec-painel-receber">
            <div id="rec-kpis" style="display:grid;grid-template-columns:repeat(auto-fit,minmax(200px,1fr));gap:12px;margin-bottom:14px;"></div>

            <!-- BARRA DE AÇÕES -->
            <div style="background:#ffffff;border:1px solid #e2e8f0;border-radius:12px;padding:10px 14px;margin-bottom:12px;display:flex;justify-content:space-between;align-items:center;gap:10px;flex-wrap:wrap;box-shadow:0 1px 2px rgba(15,23,42,0.04);">
              <div style="display:flex;gap:6px;align-items:center;flex-wrap:wrap;">
                <div style="display:inline-flex;gap:3px;background:#f1f5f9;padding:3px;border-radius:9px;">
                  <button type="button" class="rec-st-btn" data-st="ABERTO" style="padding:6px 12px;border-radius:7px;border:none;background:#0f172a;color:#fff;font-size:11.5px;font-weight:700;cursor:pointer;">Em Aberto</button>
                  <button type="button" class="rec-st-btn" data-st="PAGO" style="padding:6px 12px;border-radius:7px;border:none;background:transparent;color:#475569;font-size:11.5px;font-weight:600;cursor:pointer;">Recebidos</button>
                  <button type="button" class="rec-st-btn" data-st="TODOS" style="padding:6px 12px;border-radius:7px;border:none;background:transparent;color:#475569;font-size:11.5px;font-weight:600;cursor:pointer;">Todos</button>
                </div>
                <input type="text" id="rec-busca" placeholder="Buscar cliente, adquirente, NSU..." style="padding:7px 11px;border:1px solid #e2e8f0;border-radius:8px;font-size:12px;width:230px;background:#f8fafc;">
              </div>
              <div style="display:flex;gap:6px;align-items:center;flex-wrap:wrap;">
                <button type="button" id="rec-btn-toggle-novo" style="display:inline-flex;align-items:center;gap:6px;background:#065f46;color:#fff;border:none;border-radius:8px;padding:7px 13px;font-size:12px;font-weight:700;cursor:pointer;">${ICO.plus} Nova Receita</button>
                <button type="button" id="rec-btn-toggle-imp" style="display:inline-flex;align-items:center;gap:6px;background:#ffffff;color:#0f172a;border:1px solid #cbd5e1;border-radius:8px;padding:7px 12px;font-size:12px;font-weight:600;cursor:pointer;">${ICO.upload} Importar Adquirente</button>
                <button type="button" id="rec-btn-conciliar-ofx" style="display:inline-flex;align-items:center;gap:6px;background:#ffffff;color:#065f46;border:1px solid #a7f3d0;border-radius:8px;padding:7px 12px;font-size:12px;font-weight:600;cursor:pointer;">${ICO.link} Conciliar OFX</button>
                <button type="button" id="rec-btn-antecipar" style="display:inline-flex;align-items:center;gap:6px;background:#0f172a;color:#fff;border:none;border-radius:8px;padding:7px 12px;font-size:12px;font-weight:700;cursor:pointer;">${ICO.zap} Simular / Antecipar</button>
              </div>
            </div>

            <!-- BOX IMPORTAR EXTRATO ADQUIRENTE (CSV/EXCEL) -->
            <div id="rec-box-importar" style="display:none;background:#ffffff;border:1.5px dashed #059669;border-radius:12px;padding:14px 16px;margin-bottom:12px;">
              <div style="font-size:13px;font-weight:800;color:#065f46;margin-bottom:8px;">Importar Agenda / Extrato de Adquirente (CSV ou Excel .xlsx)</div>
              <div style="font-size:11.5px;color:#475569;margin-bottom:10px;">Compatível com planilhas exportadas da Getnet, Pagar.me, Stone, Rede, Cielo e Olist/Vnda. Detecção automática de colunas e proteção contra duplicidade.</div>
              <div style="display:flex;gap:10px;align-items:flex-end;flex-wrap:wrap;">
                <div>
                  <label style="display:block;font-size:10.5px;font-weight:700;color:#475569;margin-bottom:3px;">Adquirente / Canal</label>
                  <select id="rec-imp-canal" style="padding:7px 10px;border:1px solid #cbd5e1;border-radius:8px;font-size:12px;">
                    <option value="GETNET">Getnet</option>
                    <option value="PAGARME">Pagar.me</option>
                    <option value="STONE">Stone</option>
                    <option value="REDE">Rede</option>
                    <option value="CIELO">Cielo</option>
                    <option value="ECOMMERCE">Olist / Vnda</option>
                  </select>
                </div>
                <div>
                  <label style="display:block;font-size:10.5px;font-weight:700;color:#475569;margin-bottom:3px;">Arquivo (.csv ou .xlsx)</label>
                  <input type="file" id="rec-imp-file" accept=".csv,.xlsx,.xlsm" style="font-size:12px;padding:5px;border:1px solid #cbd5e1;border-radius:8px;background:#f8fafc;">
                </div>
                <button type="button" id="rec-btn-exec-imp" style="display:inline-flex;align-items:center;gap:6px;background:#065f46;color:#fff;border:none;border-radius:8px;padding:8px 16px;font-size:12px;font-weight:700;cursor:pointer;">${ICO.upload} Processar Planilha</button>
              </div>
            </div>

            <!-- FORMULÁRIO RÁPIDO NOVO RECEBÍVEL -->
            <div id="rec-form-novo" style="display:none;background:#ffffff;border:1.5px solid #059669;border-radius:12px;padding:14px 16px;margin-bottom:12px;">
              <div style="font-size:13px;font-weight:800;color:#065f46;margin-bottom:10px;">Lançar Recebível (À Vista ou Parcelado com Taxa MDR)</div>
              <div style="display:grid;grid-template-columns:2fr 1fr 1fr 1fr 1fr;gap:10px;margin-bottom:10px;">
                <div>
                  <label style="display:block;font-size:10.5px;font-weight:700;color:#475569;margin-bottom:3px;">Cliente / Adquirente *</label>
                  <input type="text" id="rec-n-cliente" placeholder="Ex.: Getnet Vendas Barra / Cliente Atacado" style="width:100%;padding:7px 9px;border:1px solid #cbd5e1;border-radius:8px;font-size:12px;">
                </div>
                <div>
                  <label style="display:block;font-size:10.5px;font-weight:700;color:#475569;margin-bottom:3px;">Canal / Adquirente</label>
                  <select id="rec-n-canal" style="width:100%;padding:7px 9px;border:1px solid #cbd5e1;border-radius:8px;font-size:12px;">
                    <option value="GETNET">Getnet (Cartões)</option>
                    <option value="PAGARME">Pagar.me (E-commerce)</option>
                    <option value="STONE">Stone</option>
                    <option value="REDE">Rede</option>
                    <option value="CIELO">Cielo</option>
                    <option value="LOJA">Loja Física (PIX/Dinheiro)</option>
                    <option value="ECOMMERCE">Olist Vnda / Site</option>
                    <option value="ATACADO">Atacado / B2B</option>
                  </select>
                </div>
                <div>
                  <label style="display:block;font-size:10.5px;font-weight:700;color:#475569;margin-bottom:3px;">Forma</label>
                  <select id="rec-n-forma" style="width:100%;padding:7px 9px;border:1px solid #cbd5e1;border-radius:8px;font-size:12px;">
                    <option value="CARTAO_CREDITO">Cartão Crédito</option>
                    <option value="CARTAO_DEBITO">Cartão Débito</option>
                    <option value="PIX">PIX</option>
                    <option value="BOLETO">Boleto</option>
                    <option value="DINHEIRO">Dinheiro</option>
                  </select>
                </div>
                <div>
                  <label style="display:block;font-size:10.5px;font-weight:700;color:#475569;margin-bottom:3px;">Unidade / Loja</label>
                  <select id="rec-n-cc" style="width:100%;padding:7px 9px;border:1px solid #cbd5e1;border-radius:8px;font-size:12px;"><option value="">Geral</option></select>
                </div>
                <div>
                  <label style="display:block;font-size:10.5px;font-weight:700;color:#475569;margin-bottom:3px;">Nº Doc / NSU</label>
                  <input type="text" id="rec-n-doc" placeholder="Opcional" style="width:100%;padding:7px 9px;border:1px solid #cbd5e1;border-radius:8px;font-size:12px;">
                </div>
              </div>
              <div style="display:grid;grid-template-columns:1fr 1fr 0.8fr 1fr 1.5fr auto;gap:10px;align-items:end;">
                <div>
                  <label style="display:block;font-size:10.5px;font-weight:700;color:#475569;margin-bottom:3px;">Valor Bruto (R$) *</label>
                  <input type="number" step="0.01" id="rec-n-bruto" placeholder="0.00" style="width:100%;padding:7px 9px;border:1px solid #cbd5e1;border-radius:8px;font-size:12.5px;font-weight:700;text-align:right;">
                </div>
                <div>
                  <label style="display:block;font-size:10.5px;font-weight:700;color:#475569;margin-bottom:3px;">Taxa MDR (%)</label>
                  <input type="number" step="0.01" id="rec-n-mdr" value="0.00" style="width:100%;padding:7px 9px;border:1px solid #cbd5e1;border-radius:8px;font-size:12.5px;text-align:right;">
                </div>
                <div>
                  <label style="display:block;font-size:10.5px;font-weight:700;color:#475569;margin-bottom:3px;">Parcelas</label>
                  <input type="number" min="1" max="24" id="rec-n-parc" value="1" style="width:100%;padding:7px 9px;border:1px solid #cbd5e1;border-radius:8px;font-size:12.5px;text-align:center;">
                </div>
                <div>
                  <label style="display:block;font-size:10.5px;font-weight:700;color:#475569;margin-bottom:3px;">1º Vencimento *</label>
                  <input type="date" id="rec-n-venc" value="${hoje}" style="width:100%;padding:7px 9px;border:1px solid #cbd5e1;border-radius:8px;font-size:12px;">
                </div>
                <div>
                  <label style="display:block;font-size:10.5px;font-weight:700;color:#475569;margin-bottom:3px;">Descrição</label>
                  <input type="text" id="rec-n-desc" placeholder="Ex.: Vendas Semana 2 Dezembro" style="width:100%;padding:7px 9px;border:1px solid #cbd5e1;border-radius:8px;font-size:12px;">
                </div>
                <button type="button" id="rec-btn-salvar-novo" style="background:#065f46;color:#fff;border:none;border-radius:8px;padding:8px 16px;font-size:12px;font-weight:700;cursor:pointer;">Gravar</button>
              </div>
            </div>

            <!-- TABELA RECEBÍVEIS -->
            <div style="background:#ffffff;border:1px solid #e2e8f0;border-radius:12px;overflow:auto;max-height:54vh;box-shadow:0 1px 3px rgba(15,23,42,0.04);">
              <table style="width:100%;border-collapse:collapse;font-size:12px;font-variant-numeric:tabular-nums;">
                <thead>
                  <tr style="background:#f8fafc;color:#64748b;border-bottom:1px solid #e2e8f0;font-size:10.5px;text-transform:uppercase;letter-spacing:0.4px;">
                    <th style="padding:10px 10px;width:30px;"><input type="checkbox" id="rec-chk-all"></th>
                    <th style="padding:10px 10px;text-align:left;">Vencimento</th>
                    <th style="padding:10px 10px;text-align:left;">Cliente / Adquirente</th>
                    <th style="padding:10px 10px;text-align:left;">Canal / Forma</th>
                    <th style="padding:10px 10px;text-align:left;">Loja / Doc</th>
                    <th style="padding:10px 10px;text-align:right;">Bruto</th>
                    <th style="padding:10px 10px;text-align:right;">Taxa MDR</th>
                    <th style="padding:10px 10px;text-align:right;">Líquido</th>
                    <th style="padding:10px 10px;text-align:center;">Status</th>
                    <th style="padding:10px 10px;text-align:center;">Ações</th>
                  </tr>
                </thead>
                <tbody id="rec-tbody"></tbody>
              </table>
            </div>
          </div>

          <!-- 2. PAINEL ADQUIRENTES & AUDITORIA MDR -->
          <div id="rec-painel-adquirentes" style="display:none;">
            <div id="rec-adq-kpis" style="display:grid;grid-template-columns:repeat(auto-fit,minmax(200px,1fr));gap:12px;margin-bottom:14px;"></div>
            <div style="background:#ffffff;border:1px solid #e2e8f0;border-radius:12px;overflow:auto;box-shadow:0 1px 3px rgba(15,23,42,0.04);">
              <div style="padding:12px 16px;border-bottom:1px solid #e2e8f0;display:flex;justify-content:space-between;align-items:center;">
                <div>
                  <div style="font-size:13.5px;font-weight:800;color:#0f172a;">Auditoria de Taxas (MDR Efetivo × Contratado)</div>
                  <div style="font-size:11px;color:#64748b;">Sinaliza automaticamente qualquer adquirente cobrando acima de +0,15 p.p. da tabela contratada</div>
                </div>
                <button type="button" id="rec-adq-refresh" style="display:inline-flex;align-items:center;gap:6px;background:#f8fafc;border:1px solid #cbd5e1;border-radius:8px;padding:6px 12px;font-size:11.5px;font-weight:600;cursor:pointer;">${ICO.refresh} Atualizar</button>
              </div>
              <table style="width:100%;border-collapse:collapse;font-size:12px;font-variant-numeric:tabular-nums;">
                <thead>
                  <tr style="background:#f8fafc;color:#64748b;border-bottom:1px solid #e2e8f0;font-size:10.5px;text-transform:uppercase;">
                    <th style="padding:10px 12px;text-align:left;">Adquirente / Canal</th>
                    <th style="padding:10px 12px;text-align:left;">Modalidade</th>
                    <th style="padding:10px 12px;text-align:center;">Títulos</th>
                    <th style="padding:10px 12px;text-align:right;">Volume Bruto</th>
                    <th style="padding:10px 12px;text-align:right;">Taxas (R$)</th>
                    <th style="padding:10px 12px;text-align:right;">Taxa Efetiva</th>
                    <th style="padding:10px 12px;text-align:right;">MDR Ref.</th>
                    <th style="padding:10px 12px;text-align:right;">Excesso Est.</th>
                    <th style="padding:10px 12px;text-align:center;">Auditoria</th>
                  </tr>
                </thead>
                <tbody id="rec-adq-tbody"></tbody>
              </table>
            </div>
          </div>

          <!-- 3. PAINEL AGING & PDD -->
          <div id="rec-painel-aging" style="display:none;">
            <div id="rec-aging-kpis" style="display:grid;grid-template-columns:repeat(auto-fit,minmax(200px,1fr));gap:12px;margin-bottom:14px;"></div>
            <div id="rec-aging-faixas" style="display:grid;grid-template-columns:repeat(auto-fit,minmax(200px,1fr));gap:10px;margin-bottom:14px;"></div>
            <div style="background:#ffffff;border:1px solid #e2e8f0;border-radius:12px;overflow:auto;box-shadow:0 1px 3px rgba(15,23,42,0.04);">
              <div style="padding:12px 16px;border-bottom:1px solid #e2e8f0;font-size:13.5px;font-weight:800;color:#0f172a;">Títulos Vencidos (Prioridade de Cobrança)</div>
              <table style="width:100%;border-collapse:collapse;font-size:12px;font-variant-numeric:tabular-nums;">
                <thead>
                  <tr style="background:#f8fafc;color:#64748b;border-bottom:1px solid #e2e8f0;font-size:10.5px;text-transform:uppercase;">
                    <th style="padding:10px 12px;text-align:left;">Cliente</th>
                    <th style="padding:10px 12px;text-align:left;">Documento / Canal</th>
                    <th style="padding:10px 12px;text-align:left;">Vencimento</th>
                    <th style="padding:10px 12px;text-align:center;">Dias Atraso</th>
                    <th style="padding:10px 12px;text-align:right;">Valor Aberto</th>
                    <th style="padding:10px 12px;text-align:right;">PDD Estimada</th>
                  </tr>
                </thead>
                <tbody id="rec-aging-tbody"></tbody>
              </table>
            </div>
          </div>

          <!-- 4. PAINEL FLUXO DE CAIXA DIÁRIO -->
          <div id="rec-painel-fluxo" style="display:none;">
            <div style="background:#ffffff;border:1px solid #e2e8f0;border-radius:12px;padding:12px 16px;margin-bottom:14px;display:flex;justify-content:space-between;align-items:flex-end;gap:12px;flex-wrap:wrap;">
              <div style="display:flex;gap:12px;align-items:flex-end;flex-wrap:wrap;">
                <div>
                  <label style="display:block;font-size:10px;font-weight:700;color:#64748b;text-transform:uppercase;margin-bottom:3px;">Horizonte</label>
                  <select id="dfc-dias" style="padding:7px 10px;border:1px solid #cbd5e1;border-radius:8px;font-size:12px;font-weight:700;">
                    <option value="15">Próximos 15 dias</option>
                    <option value="30" selected>Próximos 30 dias</option>
                    <option value="60">Próximos 60 dias</option>
                    <option value="90">Próximos 90 dias</option>
                  </select>
                </div>
                <div>
                  <label style="display:block;font-size:10px;font-weight:700;color:#64748b;text-transform:uppercase;margin-bottom:3px;">Saldo Inicial em Banco (R$)</label>
                  <input type="number" step="0.01" id="dfc-saldo-ini" placeholder="Automático (Contas)" style="width:170px;padding:7px 10px;border:1px solid #cbd5e1;border-radius:8px;font-size:12px;font-weight:700;text-align:right;">
                </div>
                <button type="button" id="dfc-btn-atualizar" style="display:inline-flex;align-items:center;gap:6px;background:#065f46;color:#fff;border:none;border-radius:8px;padding:8px 14px;font-size:12px;font-weight:700;cursor:pointer;">${ICO.refresh} Recalcular Fluxo</button>
              </div>
              <button type="button" id="dfc-btn-imprimir" style="display:inline-flex;align-items:center;gap:6px;background:#0f172a;color:#fff;border:none;border-radius:8px;padding:8px 14px;font-size:12px;font-weight:700;cursor:pointer;">${ICO.print} Imprimir Fluxo (A4)</button>
            </div>

            <div id="dfc-kpis" style="display:grid;grid-template-columns:repeat(auto-fit,minmax(200px,1fr));gap:12px;margin-bottom:14px;"></div>
            <div id="dfc-alerta" style="display:none;margin-bottom:12px;"></div>

            <div style="background:#ffffff;border:1px solid #e2e8f0;border-radius:12px;overflow:auto;max-height:54vh;box-shadow:0 1px 3px rgba(15,23,42,0.04);">
              <table style="width:100%;border-collapse:collapse;font-size:12px;font-variant-numeric:tabular-nums;">
                <thead>
                  <tr style="background:#0f172a;color:#ffffff;font-size:11px;">
                    <th style="padding:10px 12px;text-align:left;">Data</th>
                    <th style="padding:10px 12px;text-align:right;background:#065f46;">(+) Entradas (A Receber)</th>
                    <th style="padding:10px 12px;text-align:right;background:#7f1d1d;">(-) Saídas (A Pagar)</th>
                    <th style="padding:10px 12px;text-align:right;">Resultado do Dia</th>
                    <th style="padding:10px 12px;text-align:right;background:#1e293b;">Saldo Acumulado</th>
                  </tr>
                </thead>
                <tbody id="dfc-tbody"></tbody>
              </table>
            </div>
          </div>
        </div>
      </div>
    `;

    document.body.appendChild(modal);

    document.getElementById("rec-btn-fechar").onclick = () => (modal.style.display = "none");
    modal.querySelectorAll(".rec-main-tab").forEach((btn) => {
      btn.onclick = () => alternarAba(btn.getAttribute("data-tab"));
    });

    modal.querySelectorAll(".rec-st-btn").forEach((b) => {
      b.onclick = () => {
        _filtroStatus = b.getAttribute("data-st");
        modal.querySelectorAll(".rec-st-btn").forEach((x) => {
          const ativo = x.getAttribute("data-st") === _filtroStatus;
          x.style.background = ativo ? "#0f172a" : "transparent";
          x.style.color = ativo ? "#ffffff" : "#475569";
        });
        carregarRecebiveis();
      };
    });

    let tBusca = null;
    document.getElementById("rec-busca").oninput = () => {
      clearTimeout(tBusca);
      tBusca = setTimeout(carregarRecebiveis, 220);
    };

    document.getElementById("rec-btn-toggle-novo").onclick = () => {
      const f = document.getElementById("rec-form-novo");
      f.style.display = f.style.display === "none" ? "block" : "none";
      document.getElementById("rec-box-importar").style.display = "none";
    };
    document.getElementById("rec-btn-toggle-imp").onclick = () => {
      const f = document.getElementById("rec-box-importar");
      f.style.display = f.style.display === "none" ? "block" : "none";
      document.getElementById("rec-form-novo").style.display = "none";
    };

    document.getElementById("rec-btn-salvar-novo").onclick = gravarNovoRecebivel;
    document.getElementById("rec-btn-exec-imp").onclick = importarPlanilhaAdquirente;
    document.getElementById("rec-btn-antecipar").onclick = simularEAntecipar;
    document.getElementById("rec-btn-conciliar-ofx").onclick = conciliarOfxReceber;
    document.getElementById("rec-adq-refresh").onclick = carregarAuditoriaAdquirentes;
    document.getElementById("dfc-btn-atualizar").onclick = carregarFluxoDiario;
    document.getElementById("dfc-btn-imprimir").onclick = imprimirFluxoA4;

    document.getElementById("rec-chk-all").onchange = (ev) => {
      const marc = ev.target.checked;
      _selecionados.clear();
      document.querySelectorAll(".rec-chk-row").forEach((c) => {
        c.checked = marc;
        if (marc) _selecionados.add(c.value);
      });
    };
  }

  function cardKpi(label, valor, sub, corBorda, corVal) {
    return `
      <div style="background:#ffffff;border:1px solid #e2e8f0;border-left:4px solid ${corBorda};border-radius:12px;padding:14px 16px;box-shadow:0 1px 3px rgba(15,23,42,0.04);">
        <div style="font-size:10.5px;font-weight:700;color:#64748b;text-transform:uppercase;letter-spacing:0.3px;">${esc(label)}</div>
        <div style="font-size:20px;font-weight:800;color:${corVal};margin:5px 0 3px 0;font-variant-numeric:tabular-nums;">${valor}</div>
        <div style="font-size:11px;color:#64748b;">${esc(sub)}</div>
      </div>
    `;
  }

  function alternarAba(aba) {
    _abaAtiva = aba;
    ["receber", "adquirentes", "aging", "fluxo"].forEach((k) => {
      const p = document.getElementById(`rec-painel-${k}`);
      if (p) p.style.display = k === aba ? "block" : "none";
    });
    document.querySelectorAll(".rec-main-tab").forEach((btn) => {
      const ativo = btn.getAttribute("data-tab") === aba;
      btn.style.background = ativo ? "#10b981" : "rgba(255,255,255,0.14)";
      btn.style.border = ativo ? "none" : "1px solid rgba(255,255,255,0.22)";
    });
    if (aba === "receber") carregarRecebiveis();
    else if (aba === "adquirentes") carregarAuditoriaAdquirentes();
    else if (aba === "aging") carregarAgingPdd();
    else if (aba === "fluxo") carregarFluxoDiario();
  }

  async function carregarRecebiveis() {
    const tb = document.getElementById("rec-tbody");
    if (tb) tb.innerHTML = '<tr><td colspan="10" style="padding:22px;text-align:center;color:#64748b;">Carregando agenda de recebíveis...</td></tr>';
    try {
      const busca = (document.getElementById("rec-busca")?.value || "").trim();
      const qs = new URLSearchParams({ status: _filtroStatus });
      if (busca) qs.set("busca", busca);
      const r = await reqAuth(`${REC_API}/titulos?${qs.toString()}`);
      const d = await r.json();
      if (!r.ok) throw new Error(d.detail || "Falha ao carregar recebíveis");
      _recebiveis = d.titulos || [];
      _ccs = d.centros_custo || [];
      _selecionados.clear();

      const selCc = document.getElementById("rec-n-cc");
      if (selCc && selCc.options.length <= 1 && _ccs.length) {
        selCc.innerHTML = '<option value="">Geral</option>' + _ccs.map((c) => `<option value="${esc(c.id)}">${esc(c.nome)}</option>`).join("");
      }

      const k = d.kpis || {};
      document.getElementById("rec-kpis").innerHTML = [
        cardKpi("Em Atraso", brl(k.atrasados), `${k.qtd_atrasados || 0} título(s) vencido(s)`, "#dc2626", "#dc2626"),
        cardKpi("Receber Hoje", brl(k.hoje), `${k.qtd_hoje || 0} título(s) hoje`, "#d97706", "#d97706"),
        cardKpi("Próximos 7 Dias", brl(k.prox_7d), "Previsão semanal líquida", "#2563eb", "#0f172a"),
        cardKpi("Total em Aberto", brl(k.total_aberto), `Taxas MDR acumuladas: ${brl(k.total_taxas)}`, "#0f172a", "#0f172a"),
        cardKpi("Recebido no Mês", brl(k.recebidos_mes), "Entradas liquidadas", "#059669", "#059669"),
      ].join("");

      if (!_recebiveis.length) {
        tb.innerHTML = '<tr><td colspan="10" style="padding:26px;text-align:center;color:#64748b;">Nenhum recebível encontrado. Clique em "+ Nova Receita" ou "Importar Adquirente" (CSV/Excel).</td></tr>';
        return;
      }

      tb.innerHTML = _recebiveis.map((t) => {
        const badge =
          t.status === "RECEBIDO"
            ? '<span style="background:#dcfce7;color:#166534;padding:3px 9px;border-radius:999px;font-size:10.5px;font-weight:700;">RECEBIDO</span>'
            : t.status === "ATRASADO"
            ? '<span style="background:#fee2e2;color:#991b1b;padding:3px 9px;border-radius:999px;font-size:10.5px;font-weight:700;">ATRASADO</span>'
            : '<span style="background:#e0f2fe;color:#0369a1;padding:3px 9px;border-radius:999px;font-size:10.5px;font-weight:700;">A RECEBER</span>';
        const chk = t.status !== "RECEBIDO" ? `<input type="checkbox" class="rec-chk-row" value="${esc(t.id)}">` : "";
        const btnBaixar = t.status !== "RECEBIDO"
          ? `<button type="button" onclick="window._recBaixar('${esc(t.id)}', ${Number(t.valor_liquido)})" style="display:inline-flex;align-items:center;gap:4px;background:#059669;color:#fff;border:none;border-radius:6px;padding:4px 8px;font-size:11px;font-weight:700;cursor:pointer;">${ICO.check} Baixar</button>`
          : "";
        return `
          <tr style="border-bottom:1px solid #f1f5f9;">
            <td style="padding:10px;text-align:center;">${chk}</td>
            <td style="padding:10px;font-weight:700;color:#0f172a;">${esc((t.dt_vencimento || "").split("-").reverse().join("/"))}</td>
            <td style="padding:10px;"><div style="font-weight:700;color:#0f172a;">${esc(t.cliente_nome)}</div><div style="font-size:11px;color:#64748b;">${esc(t.descricao)}</div></td>
            <td style="padding:10px;"><span style="background:#f1f5f9;color:#334155;padding:3px 7px;border-radius:6px;font-size:10.5px;font-weight:700;">${esc(t.canal_origem)}</span><div style="font-size:10.5px;color:#64748b;margin-top:2px;">${esc(t.forma_pgto)}</div></td>
            <td style="padding:10px;"><div style="font-weight:600;color:#334155;">${esc(t.centro_custo)}</div><div style="font-size:10.5px;color:#64748b;">${esc(t.numero_documento)}</div></td>
            <td style="padding:10px;text-align:right;color:#475569;">${brl(t.valor_bruto)}</td>
            <td style="padding:10px;text-align:right;color:#dc2626;">${t.desconto_taxa > 0 ? "- " + brl(t.desconto_taxa) : "—"}</td>
            <td style="padding:10px;text-align:right;font-weight:800;color:#065f46;">${brl(t.valor_liquido)}</td>
            <td style="padding:10px;text-align:center;">${badge}</td>
            <td style="padding:10px;text-align:center;white-space:nowrap;">${btnBaixar} <button type="button" onclick="window._recExcluir('${esc(t.id)}')" style="display:inline-flex;align-items:center;background:#fff;color:#dc2626;border:1px solid #fecaca;border-radius:6px;padding:4px 7px;cursor:pointer;" title="Excluir">${ICO.trash}</button></td>
          </tr>
        `;
      }).join("");

      tb.querySelectorAll(".rec-chk-row").forEach((c) => {
        c.onchange = () => {
          if (c.checked) _selecionados.add(c.value);
          else _selecionados.delete(c.value);
        };
      });
    } catch (err) {
      toast(err.message || "Erro ao carregar recebíveis", "error");
    }
  }

  async function gravarNovoRecebivel() {
    const cliente = (document.getElementById("rec-n-cliente").value || "").trim();
    const bruto = Number(document.getElementById("rec-n-bruto").value || 0);
    const venc = document.getElementById("rec-n-venc").value;
    if (!cliente || bruto <= 0 || !venc) {
      toast("Informe Cliente/Adquirente, Valor Bruto e 1º Vencimento.", "warning");
      return;
    }
    const payload = {
      cliente_nome: cliente,
      canal_origem: document.getElementById("rec-n-canal").value,
      forma_pgto: document.getElementById("rec-n-forma").value,
      centro_custo_id: document.getElementById("rec-n-cc").value || null,
      numero_documento: document.getElementById("rec-n-doc").value.trim(),
      valor_bruto: bruto,
      taxa_mdr_pct: Number(document.getElementById("rec-n-mdr").value || 0),
      parcelas: Number(document.getElementById("rec-n-parc").value || 1),
      dt_primeiro_vencimento: venc,
      descricao: document.getElementById("rec-n-desc").value.trim(),
    };
    try {
      const r = await reqAuth(`${REC_API}/lancar`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(payload),
      });
      const d = await r.json();
      if (!r.ok) throw new Error(d.detail || "Falha ao lançar recebível");
      toast(`${d.qtd_criados} recebível(is) gravado(s) com sucesso!`, "success");
      document.getElementById("rec-n-cliente").value = "";
      document.getElementById("rec-n-bruto").value = "";
      document.getElementById("rec-n-doc").value = "";
      document.getElementById("rec-form-novo").style.display = "none";
      carregarRecebiveis();
    } catch (err) {
      toast(err.message || "Erro ao gravar", "error");
    }
  }

  async function importarPlanilhaAdquirente() {
    const inp = document.getElementById("rec-imp-file");
    const arq = inp && inp.files && inp.files[0];
    if (!arq) {
      toast("Selecione um arquivo CSV ou Excel (.xlsx) do adquirente.", "warning");
      return;
    }
    const fd = new FormData();
    fd.append("arquivo", arq);
    fd.append("canal_padrao", document.getElementById("rec-imp-canal").value || "GETNET");
    try {
      const r = await reqAuth(`${REC_API}/importar-adquirente`, { method: "POST", body: fd });
      const d = await r.json();
      if (!r.ok) throw new Error(d.detail || "Erro ao importar planilha");
      toast(`Importado ${d.canal}: ${d.qtd_importados} recebíveis (${brl(d.total_liquido)} líquido; ${d.qtd_duplicados_ignorados} duplicados ignorados).`, "success");
      inp.value = "";
      document.getElementById("rec-box-importar").style.display = "none";
      carregarRecebiveis();
    } catch (err) {
      toast(err.message || "Erro na importação", "error");
    }
  }

  async function conciliarOfxReceber() {
    try {
      const rPrev = await reqAuth(`${REC_API}/conciliar-ofx`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ aplicar: false }),
      });
      const dPrev = await rPrev.json();
      if (!rPrev.ok) throw new Error(dPrev.detail || "Erro ao buscar créditos OFX");
      if (!dPrev.qtd_matches) {
        toast("Nenhum crédito OFX pendente bateu com recebíveis em aberto (±R$ 0,10 e ±3 dias).", "info");
        return;
      }
      if (!confirm(`Encontrados ${dPrev.qtd_matches} recebível(is) batendo com créditos do extrato OFX (Total: ${brl(dPrev.total_conciliado)}).\n\nDeseja baixar e conciliar todos agora?`)) {
        return;
      }
      const rAp = await reqAuth(`${REC_API}/conciliar-ofx`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ aplicar: true }),
      });
      const dAp = await rAp.json();
      if (!rAp.ok) throw new Error(dAp.detail || "Erro ao aplicar conciliação");
      toast(`${dAp.qtd_matches} recebível(is) conciliado(s) com o OFX (${brl(dAp.total_conciliado)})!`, "success");
      carregarRecebiveis();
    } catch (err) {
      toast(err.message || "Erro na conciliação OFX", "error");
    }
  }

  window._recBaixar = async function (id, valLiq) {
    if (!confirm(`Confirmar o recebimento de ${brl(valLiq)} hoje?`)) return;
    try {
      const r = await reqAuth(`${REC_API}/${encodeURIComponent(id)}/baixar`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ valor_pago: valLiq }),
      });
      const d = await r.json();
      if (!r.ok) throw new Error(d.detail || "Erro ao baixar");
      toast("Recebimento baixado com sucesso!", "success");
      carregarRecebiveis();
    } catch (err) {
      toast(err.message, "error");
    }
  };

  window._recExcluir = async function (id) {
    if (!confirm("Excluir este título de Contas a Receber?")) return;
    try {
      const r = await reqAuth(`${REC_API}/${encodeURIComponent(id)}`, { method: "DELETE" });
      if (!r.ok) throw new Error("Falha ao excluir");
      toast("Recebível excluído.", "info");
      carregarRecebiveis();
    } catch (err) {
      toast(err.message, "error");
    }
  };

  async function simularEAntecipar() {
    const ids = Array.from(_selecionados);
    if (!ids.length) {
      toast("Marque ao menos 1 recebível em aberto na tabela para simular ou antecipar.", "warning");
      return;
    }
    const hoje = new Date().toISOString().slice(0, 10);
    const dtCred = prompt(`Simulação de Antecipação (${ids.length} título(s))\nData de crédito em conta (AAAA-MM-DD):`, hoje);
    if (!dtCred) return;
    const taxaStr = prompt("Taxa de deságio da antecipação (% total sobre o valor):", "2.00");
    if (taxaStr === null) return;
    const taxa = Number(String(taxaStr).replace(",", "."));
    if (isNaN(taxa) || taxa < 0) {
      toast("Taxa inválida.", "warning");
      return;
    }

    try {
      const rSim = await reqAuth(`${REC_API}/simular-antecipacao`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ titulo_ids: ids, data_credito: dtCred, taxa_antecipacao_pct: taxa }),
      });
      const sim = await rSim.json();
      if (!rSim.ok) throw new Error(sim.detail || "Falha na simulação");
      const rs = sim.resumo || {};
      const msg = [
        `SIMULAÇÃO DE ANTECIPAÇÃO (${rs.qtd_titulos} títulos)`,
        `• Valor atual: ${brl(rs.total_atual)}`,
        `• Deságio (${pct(rs.taxa_aplicada_pct)}): - ${brl(rs.total_desagio)}`,
        `• Líquido a creditar em ${rs.data_credito}: ${brl(rs.total_creditar)}`,
        `• Prazo médio antecipado: ${rs.dias_medios_antecipados} dias`,
        `• CET efetivo: ${pct(rs.cet_mensal_pct)} a.m. (${pct(rs.cet_anual_pct)} a.a.)`,
        `• Parecer vs CDI (${pct(rs.cdi_mensal_ref_pct)} a.m.): ${rs.recomendacao}`,
        ``,
        `Deseja EFETIVAR esta antecipação agora?`,
      ].join("\n");
      if (!confirm(msg)) return;

      const r = await reqAuth(`${REC_API}/antecipar`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ titulo_ids: ids, data_credito: dtCred, taxa_antecipacao_pct: taxa }),
      });
      const d = await r.json();
      if (!r.ok) throw new Error(d.detail || "Falha ao antecipar");
      toast(`Antecipação concluída: ${d.qtd_antecipados} títulos | Deságio ${brl(d.total_desagio)} | Líquido ${brl(d.total_liquido_creditar)}.`, "success");
      carregarRecebiveis();
    } catch (err) {
      toast(err.message, "error");
    }
  }

  async function carregarAuditoriaAdquirentes() {
    const tb = document.getElementById("rec-adq-tbody");
    if (tb) tb.innerHTML = '<tr><td colspan="9" style="padding:22px;text-align:center;color:#64748b;">Auditando taxas MDR...</td></tr>';
    try {
      const r = await reqAuth(`${REC_API}/auditoria-adquirentes`);
      const d = await r.json();
      if (!r.ok) throw new Error(d.detail || "Erro na auditoria de adquirentes");
      const rs = d.resumo || {};
      document.getElementById("rec-adq-kpis").innerHTML = [
        cardKpi("Volume Bruto Auditado", brl(rs.volume_bruto_total), `Taxas MDR totais: ${brl(rs.total_taxas_mdr)}`, "#0f172a", "#0f172a"),
        cardKpi("Taxa Efetiva Média", pct(rs.taxa_efetiva_media_pct), "Custo médio ponderado", "#2563eb", "#0f172a"),
        cardKpi("Excesso Cobrado Est.", brl(rs.excesso_total_estimado_rs), `${rs.qtd_alertas_mdr || 0} canal(is) acima da taxa ref.`, rs.qtd_alertas_mdr > 0 ? "#dc2626" : "#059669", rs.qtd_alertas_mdr > 0 ? "#dc2626" : "#059669"),
        cardKpi("PMR / DSO", `${rs.pmr_dias || 0} d / ${rs.dso_estimado_dias || 0} d`, "Prazo médio de recebimento", "#059669", "#065f46"),
      ].join("");

      const rows = d.adquirentes || [];
      if (!rows.length) {
        tb.innerHTML = '<tr><td colspan="9" style="padding:24px;text-align:center;color:#64748b;">Nenhum recebível cadastrado para auditoria de adquirentes.</td></tr>';
        return;
      }
      tb.innerHTML = rows.map((a) => {
        const badge = a.status_auditoria === "ALERTA_TAXA"
          ? '<span style="background:#fee2e2;color:#991b1b;padding:3px 9px;border-radius:999px;font-size:10.5px;font-weight:700;">ALERTA TAXA</span>'
          : '<span style="background:#dcfce7;color:#166534;padding:3px 9px;border-radius:999px;font-size:10.5px;font-weight:700;">OK</span>';
        return `
          <tr style="border-bottom:1px solid #f1f5f9;">
            <td style="padding:10px 12px;font-weight:700;color:#0f172a;">${esc(a.canal)}</td>
            <td style="padding:10px 12px;color:#475569;">${esc(a.forma_pgto)}</td>
            <td style="padding:10px 12px;text-align:center;">${a.qtd_titulos}</td>
            <td style="padding:10px 12px;text-align:right;">${brl(a.volume_bruto)}</td>
            <td style="padding:10px 12px;text-align:right;color:#dc2626;">${brl(a.total_taxas)}</td>
            <td style="padding:10px 12px;text-align:right;font-weight:700;">${pct(a.taxa_efetiva_pct)}</td>
            <td style="padding:10px 12px;text-align:right;color:#64748b;">${pct(a.mdr_contratado_pct)}</td>
            <td style="padding:10px 12px;text-align:right;font-weight:700;color:${a.excesso_cobrado_rs > 0 ? "#dc2626" : "#059669"};">${a.excesso_cobrado_rs > 0 ? brl(a.excesso_cobrado_rs) : "—"}</td>
            <td style="padding:10px 12px;text-align:center;">${badge}</td>
          </tr>
        `;
      }).join("");
    } catch (err) {
      toast(err.message, "error");
    }
  }

  async function carregarAgingPdd() {
    const tb = document.getElementById("rec-aging-tbody");
    if (tb) tb.innerHTML = '<tr><td colspan="6" style="padding:22px;text-align:center;color:#64748b;">Calculando Aging e PDD...</td></tr>';
    try {
      const r = await reqAuth(`${REC_API}/aging-pdd`);
      const d = await r.json();
      if (!r.ok) throw new Error(d.detail || "Erro ao calcular Aging/PDD");
      const rs = d.resumo || {};
      document.getElementById("rec-aging-kpis").innerHTML = [
        cardKpi("Carteira Aberta", brl(rs.carteira_aberta), "Total a receber em aberto", "#0f172a", "#0f172a"),
        cardKpi("Total Vencido", brl(rs.total_vencido), `${rs.qtd_vencidos || 0} título(s) em atraso`, "#dc2626", "#dc2626"),
        cardKpi("Taxa Inadimplência", pct(rs.taxa_inadimplencia_pct), "Vencidos / carteira aberta", rs.taxa_inadimplencia_pct > 5 ? "#dc2626" : "#d97706", "#0f172a"),
        cardKpi("PDD Automática", brl(rs.pdd_total), "Provisão estimada (matriz risco)", "#7c3aed", "#5b21b6"),
      ].join("");

      const coresFaixa = { A_VENCER: "#059669", "1_30": "#eab308", "31_60": "#f97316", "61_90": "#ef4444", "90_MAIS": "#991b1b" };
      document.getElementById("rec-aging-faixas").innerHTML = (d.faixas || []).map((f) => `
        <div style="background:#ffffff;border:1px solid #e2e8f0;border-top:3px solid ${coresFaixa[f.codigo] || "#64748b"};border-radius:10px;padding:11px 13px;">
          <div style="font-size:10.5px;font-weight:700;color:#475569;">${esc(f.label)}</div>
          <div style="font-size:16px;font-weight:800;color:#0f172a;margin:4px 0;">${brl(f.valor)}</div>
          <div style="font-size:10.5px;color:#64748b;">${f.qtd} título(s) • ${pct(f.pct_carteira)} • PDD (${f.aliquota_pdd_pct}%): <strong>${brl(f.pdd)}</strong></div>
        </div>
      `).join("");

      const vencs = d.vencidos || [];
      if (!vencs.length) {
        tb.innerHTML = '<tr><td colspan="6" style="padding:24px;text-align:center;color:#059669;font-weight:600;">Nenhum título vencido em Contas a Receber. Carteira 100% em dia.</td></tr>';
        return;
      }
      tb.innerHTML = vencs.map((v) => `
        <tr style="border-bottom:1px solid #f1f5f9;">
          <td style="padding:10px 12px;font-weight:700;color:#0f172a;">${esc(v.cliente_nome)}</td>
          <td style="padding:10px 12px;color:#475569;">${esc(v.numero_documento)} • ${esc(v.canal_origem)}</td>
          <td style="padding:10px 12px;">${esc((v.dt_vencimento || "").split("-").reverse().join("/"))}</td>
          <td style="padding:10px 12px;text-align:center;"><span style="background:#fee2e2;color:#991b1b;padding:2px 8px;border-radius:999px;font-weight:700;font-size:11px;">${v.dias_atraso} d</span></td>
          <td style="padding:10px 12px;text-align:right;font-weight:700;color:#dc2626;">${brl(v.valor_liquido)}</td>
          <td style="padding:10px 12px;text-align:right;color:#5b21b6;font-weight:600;">${brl(v.pdd_estimada)}</td>
        </tr>
      `).join("");
    } catch (err) {
      toast(err.message, "error");
    }
  }

  async function carregarFluxoDiario() {
    const tb = document.getElementById("dfc-tbody");
    if (tb) tb.innerHTML = '<tr><td colspan="5" style="padding:22px;text-align:center;color:#64748b;">Projetando fluxo de caixa diário...</td></tr>';
    try {
      const dias = document.getElementById("dfc-dias").value || "30";
      const sIni = document.getElementById("dfc-saldo-ini").value.trim();
      const qs = new URLSearchParams({ dias });
      if (sIni !== "") qs.set("saldo_inicial", sIni);
      const r = await reqAuth(`${REC_API}/fluxo-caixa-diario?${qs.toString()}`);
      const d = await r.json();
      if (!r.ok) throw new Error(d.detail || "Falha ao carregar fluxo de caixa");
      _fluxoAtual = d;

      const rs = d.resumo || {};
      document.getElementById("dfc-kpis").innerHTML = [
        cardKpi("Saldo Inicial", brl(rs.saldo_inicial), "Base bancária inicial", "#0f172a", "#0f172a"),
        cardKpi("(+) Entradas Previstas", brl(rs.total_entradas), `Nos próximos ${dias} dias`, "#059669", "#059669"),
        cardKpi("(-) Saídas Previstas", brl(rs.total_saidas), `Contas a Pagar em ${dias} dias`, "#dc2626", "#dc2626"),
        cardKpi("Saldo Final Projetado", brl(rs.saldo_final_projetado), `Menor saldo: ${brl(rs.menor_saldo)}`, rs.saldo_final_projetado < 0 ? "#dc2626" : "#065f46", rs.saldo_final_projetado < 0 ? "#dc2626" : "#065f46"),
      ].join("");

      const al = document.getElementById("dfc-alerta");
      if (rs.dias_negativos > 0) {
        al.style.display = "block";
        al.innerHTML = `<div style="background:#fef2f2;border:1px solid #fca5a5;color:#991b1b;padding:10px 14px;border-radius:10px;font-size:12px;font-weight:700;">Alerta de Caixa: ${rs.dias_negativos} dia(s) com saldo projetado negativo (vale: ${brl(rs.menor_saldo)}). Avalie antecipar recebíveis na aba Agenda.</div>`;
      } else {
        al.style.display = "none";
      }

      tb.innerHTML = (d.linhas || []).map((ln) => {
        const neg = ln.saldo_acumulado < 0;
        const dtBr = (ln.data || "").split("-").reverse().join("/");
        return `
          <tr style="border-bottom:1px solid #f1f5f9;background:${neg ? "#fef2f2" : "#ffffff"};">
            <td style="padding:8px 12px;font-weight:700;color:#0f172a;">${esc(dtBr)}</td>
            <td style="padding:8px 12px;text-align:right;color:#059669;font-weight:600;">${ln.entradas > 0 ? "+ " + brl(ln.entradas) : "—"}</td>
            <td style="padding:8px 12px;text-align:right;color:#dc2626;font-weight:600;">${ln.saidas > 0 ? "- " + brl(ln.saidas) : "—"}</td>
            <td style="padding:8px 12px;text-align:right;font-weight:700;color:${ln.resultado_dia < 0 ? "#dc2626" : "#065f46"};">${brl(ln.resultado_dia)}</td>
            <td style="padding:8px 12px;text-align:right;font-weight:800;color:${neg ? "#991b1b" : "#0f172a"};">${brl(ln.saldo_acumulado)}</td>
          </tr>
        `;
      }).join("");
    } catch (err) {
      toast(err.message, "error");
    }
  }

  function imprimirFluxoA4() {
    if (!_fluxoAtual) return;
    const rs = _fluxoAtual.resumo || {};
    const linhasHtml = (_fluxoAtual.linhas || []).map((ln) => `
      <tr>
        <td>${esc((ln.data || "").split("-").reverse().join("/"))}</td>
        <td style="text-align:right;color:#065f46;">${brl(ln.entradas)}</td>
        <td style="text-align:right;color:#991b1b;">${brl(ln.saidas)}</td>
        <td style="text-align:right;">${brl(ln.resultado_dia)}</td>
        <td style="text-align:right;font-weight:700;color:${ln.saldo_acumulado < 0 ? "#991b1b" : "#0f172a"};">${brl(ln.saldo_acumulado)}</td>
      </tr>
    `).join("");
    const w = window.open("", "_blank");
    if (!w) return;
    w.document.write(`<!DOCTYPE html><html><head><meta charset="utf-8"><title>Fluxo de Caixa Diário — JR FinCloud</title>
      <style>@page{size:A4 portrait;margin:10mm;}body{font-family:Inter,Arial,sans-serif;color:#0f172a;font-size:11px;}
      .hd{border-bottom:2px solid #065f46;padding-bottom:8px;margin-bottom:12px;display:flex;justify-content:space-between;}
      table{width:100%;border-collapse:collapse;}th,td{border:1px solid #cbd5e1;padding:5px 7px;}th{background:#0f172a;color:#fff;}</style></head><body>
      <div class="hd"><div><strong>JR FinCloud — Fluxo de Caixa Diário Projetado</strong><br>Período: ${esc(_fluxoAtual.periodo?.data_ini)} a ${esc(_fluxoAtual.periodo?.data_fim)}</div>
      <div style="text-align:right;">Saldo Inicial: <strong>${brl(rs.saldo_inicial)}</strong><br>Saldo Final: <strong>${brl(rs.saldo_final_projetado)}</strong></div></div>
      <table><thead><tr><th>Data</th><th>Entradas</th><th>Saídas</th><th>Resultado</th><th>Saldo Acumulado</th></tr></thead><tbody>${linhasHtml}</tbody></table>
      <script>window.onload=function(){window.print();}<\/script></body></html>`);
    w.document.close();
  }

  window.abrirModalContasAReceber = function (abaInicial) {
    ensureDom();
    document.getElementById("modal-contas-a-receber").style.display = "flex";
    alternarAba(abaInicial || "receber");
  };
})();
