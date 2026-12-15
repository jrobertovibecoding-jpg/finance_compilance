(function () {
  "use strict";

  const REC_API = "/api/v2/receber";
  let _abaAtiva = "receber"; // receber | fluxo
  let _filtroStatus = "ABERTO";
  let _recebiveis = [];
  let _ccs = [];
  let _selecionados = new Set();
  let _fluxoAtual = null;

  // ====== MENU POPOVER ⊞ MÓDULOS ======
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
      "display:none;position:fixed;inset:0;z-index:10055;background:rgba(15,23,42,0.68);backdrop-filter:blur(2px);align-items:center;justify-content:center;padding:12px;font-family:Inter,-apple-system,BlinkMacSystemFont,'Segoe UI',Roboto,sans-serif;";

    const hoje = new Date().toISOString().slice(0, 10);

    modal.innerHTML = `
      <div style="background:#f8fafc;width:min(1400px,98vw);height:min(93vh,920px);border-radius:8px;display:flex;flex-direction:column;overflow:hidden;box-shadow:0 24px 60px rgba(0,0,0,0.42);border:1px solid #cbd5e1;">
        <!-- CABEÇALHO JR FINCLOUD -->
        <div style="background:linear-gradient(135deg,#0f172a 0%,#065f46 100%);color:#ffffff;padding:12px 18px;display:flex;justify-content:space-between;align-items:center;gap:12px;flex-wrap:wrap;">
          <div style="display:flex;align-items:center;gap:10px;">
            <span style="background:rgba(16,185,129,0.22);border:1px solid rgba(16,185,129,0.55);color:#a7f3d0;font-weight:800;font-size:10px;padding:4px 8px;border-radius:4px;">JR FINCLOUD</span>
            <div>
              <div style="font-size:15px;font-weight:800;">💰 Contas a Receber &amp; Fluxo de Caixa Diário</div>
              <div style="font-size:11px;opacity:0.88;">Agenda de Recebíveis (Getnet / Pagar.me / PIX / Boletos / Lojas), Antecipação de Cartão e Projeção Diária de Caixa (Entradas × Saídas)</div>
            </div>
          </div>
          <div style="display:flex;gap:8px;align-items:center;">
            <button type="button" id="rec-tab-btn-receber" style="background:#10b981;color:#fff;border:none;border-radius:5px;padding:6px 12px;font-size:11.5px;font-weight:700;cursor:pointer;">💰 Contas a Receber</button>
            <button type="button" id="rec-tab-btn-fluxo" style="background:rgba(255,255,255,0.16);color:#fff;border:1px solid rgba(255,255,255,0.28);border-radius:5px;padding:6px 12px;font-size:11.5px;font-weight:700;cursor:pointer;">📈 Fluxo de Caixa Diário</button>
            <button type="button" id="rec-btn-fechar" style="background:rgba(255,255,255,0.18);color:#fff;border:none;border-radius:5px;padding:6px 10px;font-weight:700;cursor:pointer;">✕</button>
          </div>
        </div>

        <!-- CORPO -->
        <div id="rec-body" style="flex:1;min-height:0;overflow-y:auto;padding:14px 16px;">
          <!-- PAINEL RECEBER -->
          <div id="rec-painel-receber">
            <div id="rec-kpis" style="display:grid;grid-template-columns:repeat(auto-fit,minmax(190px,1fr));gap:10px;margin-bottom:12px;"></div>

            <!-- BARRA DE AÇÕES -->
            <div style="background:#ffffff;border:1px solid #cbd5e1;border-radius:6px;padding:9px 12px;margin-bottom:10px;display:flex;justify-content:space-between;align-items:center;gap:8px;flex-wrap:wrap;">
              <div style="display:flex;gap:6px;align-items:center;flex-wrap:wrap;">
                <button type="button" class="rec-st-btn" data-st="ABERTO" style="padding:5px 10px;border-radius:5px;border:1px solid #065f46;background:#065f46;color:#fff;font-size:11px;font-weight:700;cursor:pointer;">Em Aberto</button>
                <button type="button" class="rec-st-btn" data-st="PAGO" style="padding:5px 10px;border-radius:5px;border:1px solid #cbd5e1;background:#fff;color:#334155;font-size:11px;font-weight:700;cursor:pointer;">Recebidos</button>
                <button type="button" class="rec-st-btn" data-st="TODOS" style="padding:5px 10px;border-radius:5px;border:1px solid #cbd5e1;background:#fff;color:#334155;font-size:11px;font-weight:700;cursor:pointer;">Todos</button>
                <input type="text" id="rec-busca" placeholder="Buscar cliente, adquirente, doc..." style="padding:5px 9px;border:1px solid #cbd5e1;border-radius:5px;font-size:11.5px;width:220px;">
              </div>
              <div style="display:flex;gap:6px;align-items:center;flex-wrap:wrap;">
                <button type="button" id="rec-btn-toggle-novo" style="background:#065f46;color:#fff;border:none;border-radius:5px;padding:6px 12px;font-size:11.5px;font-weight:700;cursor:pointer;">+ Nova Receita / Parcelado</button>
                <button type="button" id="rec-btn-antecipar" style="background:#0f172a;color:#fff;border:none;border-radius:5px;padding:6px 12px;font-size:11.5px;font-weight:700;cursor:pointer;">⚡ Antecipar Selecionados</button>
              </div>
            </div>

            <!-- FORMULÁRIO RÁPIDO NOVO RECEBÍVEL -->
            <div id="rec-form-novo" style="display:none;background:#ffffff;border:1.5px solid #059669;border-radius:6px;padding:12px 14px;margin-bottom:12px;">
              <div style="font-size:12px;font-weight:800;color:#065f46;margin-bottom:8px;">+ Lançar Recebível (À Vista ou Parcelado com Taxa MDR)</div>
              <div style="display:grid;grid-template-columns:2fr 1fr 1fr 1fr 1fr;gap:8px;margin-bottom:8px;">
                <div>
                  <label style="display:block;font-size:10px;font-weight:700;color:#475569;">Cliente / Adquirente *</label>
                  <input type="text" id="rec-n-cliente" placeholder="Ex.: Getnet Vendas Barra / Cliente Atacado" style="width:100%;padding:5px 7px;border:1px solid #cbd5e1;border-radius:4px;font-size:11.5px;">
                </div>
                <div>
                  <label style="display:block;font-size:10px;font-weight:700;color:#475569;">Canal / Origem</label>
                  <select id="rec-n-canal" style="width:100%;padding:5px 7px;border:1px solid #cbd5e1;border-radius:4px;font-size:11.5px;">
                    <option value="GETNET">Getnet (Cartões)</option>
                    <option value="PAGARME">Pagar.me (E-commerce)</option>
                    <option value="LOJA">Loja Física (PIX/Dinheiro)</option>
                    <option value="ECOMMERCE">Olist Vnda / Site</option>
                    <option value="ATACADO">Atacado / B2B</option>
                  </select>
                </div>
                <div>
                  <label style="display:block;font-size:10px;font-weight:700;color:#475569;">Forma</label>
                  <select id="rec-n-forma" style="width:100%;padding:5px 7px;border:1px solid #cbd5e1;border-radius:4px;font-size:11.5px;">
                    <option value="CARTAO_CREDITO">Cartão Crédito</option>
                    <option value="CARTAO_DEBITO">Cartão Débito</option>
                    <option value="PIX">PIX</option>
                    <option value="BOLETO">Boleto</option>
                    <option value="DINHEIRO">Dinheiro</option>
                  </select>
                </div>
                <div>
                  <label style="display:block;font-size:10px;font-weight:700;color:#475569;">Unidade / Loja</label>
                  <select id="rec-n-cc" style="width:100%;padding:5px 7px;border:1px solid #cbd5e1;border-radius:4px;font-size:11.5px;"><option value="">Geral</option></select>
                </div>
                <div>
                  <label style="display:block;font-size:10px;font-weight:700;color:#475569;">Nº Doc / NSU</label>
                  <input type="text" id="rec-n-doc" placeholder="Opcional" style="width:100%;padding:5px 7px;border:1px solid #cbd5e1;border-radius:4px;font-size:11.5px;">
                </div>
              </div>
              <div style="display:grid;grid-template-columns:1fr 1fr 0.8fr 1fr 1.5fr auto;gap:8px;align-items:end;">
                <div>
                  <label style="display:block;font-size:10px;font-weight:700;color:#475569;">Valor Bruto (R$) *</label>
                  <input type="number" step="0.01" id="rec-n-bruto" placeholder="0.00" style="width:100%;padding:5px 7px;border:1px solid #cbd5e1;border-radius:4px;font-size:12px;font-weight:700;text-align:right;">
                </div>
                <div>
                  <label style="display:block;font-size:10px;font-weight:700;color:#475569;">Taxa MDR (%)</label>
                  <input type="number" step="0.01" id="rec-n-mdr" value="0.00" style="width:100%;padding:5px 7px;border:1px solid #cbd5e1;border-radius:4px;font-size:12px;text-align:right;">
                </div>
                <div>
                  <label style="display:block;font-size:10px;font-weight:700;color:#475569;">Parcelas</label>
                  <input type="number" min="1" max="24" id="rec-n-parc" value="1" style="width:100%;padding:5px 7px;border:1px solid #cbd5e1;border-radius:4px;font-size:12px;text-align:center;">
                </div>
                <div>
                  <label style="display:block;font-size:10px;font-weight:700;color:#475569;">1º Vencimento *</label>
                  <input type="date" id="rec-n-venc" value="${hoje}" style="width:100%;padding:5px 7px;border:1px solid #cbd5e1;border-radius:4px;font-size:11.5px;">
                </div>
                <div>
                  <label style="display:block;font-size:10px;font-weight:700;color:#475569;">Descrição</label>
                  <input type="text" id="rec-n-desc" placeholder="Ex.: Vendas Semana 2 Dezembro" style="width:100%;padding:5px 7px;border:1px solid #cbd5e1;border-radius:4px;font-size:11.5px;">
                </div>
                <button type="button" id="rec-btn-salvar-novo" style="background:#065f46;color:#fff;border:none;border-radius:5px;padding:7px 14px;font-size:12px;font-weight:800;cursor:pointer;">💾 Gravar</button>
              </div>
            </div>

            <!-- TABELA RECEBÍVEIS -->
            <div style="background:#ffffff;border:1px solid #cbd5e1;border-radius:6px;overflow:auto;max-height:54vh;">
              <table style="width:100%;border-collapse:collapse;font-size:11.5px;font-variant-numeric:tabular-nums;">
                <thead>
                  <tr style="background:#0f172a;color:#ffffff;">
                    <th style="padding:7px 8px;width:28px;"><input type="checkbox" id="rec-chk-all"></th>
                    <th style="padding:7px 8px;text-align:left;">Vencimento</th>
                    <th style="padding:7px 8px;text-align:left;">Cliente / Adquirente</th>
                    <th style="padding:7px 8px;text-align:left;">Canal / Forma</th>
                    <th style="padding:7px 8px;text-align:left;">Loja / Doc</th>
                    <th style="padding:7px 8px;text-align:right;">Bruto</th>
                    <th style="padding:7px 8px;text-align:right;">Taxa MDR</th>
                    <th style="padding:7px 8px;text-align:right;">Líquido</th>
                    <th style="padding:7px 8px;text-align:center;">Status</th>
                    <th style="padding:7px 8px;text-align:center;">Ações</th>
                  </tr>
                </thead>
                <tbody id="rec-tbody"></tbody>
              </table>
            </div>
          </div>

          <!-- PAINEL FLUXO DE CAIXA DIÁRIO -->
          <div id="rec-painel-fluxo" style="display:none;">
            <div style="background:#ffffff;border:1px solid #cbd5e1;border-radius:6px;padding:10px 14px;margin-bottom:12px;display:flex;justify-content:space-between;align-items:flex-end;gap:12px;flex-wrap:wrap;">
              <div style="display:flex;gap:12px;align-items:flex-end;flex-wrap:wrap;">
                <div>
                  <label style="display:block;font-size:9.5px;font-weight:800;color:#475569;text-transform:uppercase;">Horizonte</label>
                  <select id="dfc-dias" style="padding:5px 8px;border:1px solid #cbd5e1;border-radius:4px;font-size:12px;font-weight:700;">
                    <option value="15">Próximos 15 dias</option>
                    <option value="30" selected>Próximos 30 dias</option>
                    <option value="60">Próximos 60 dias</option>
                    <option value="90">Próximos 90 dias</option>
                  </select>
                </div>
                <div>
                  <label style="display:block;font-size:9.5px;font-weight:800;color:#475569;text-transform:uppercase;">Saldo Inicial em Banco (R$)</label>
                  <input type="number" step="0.01" id="dfc-saldo-ini" placeholder="Automático (Contas)" style="width:160px;padding:5px 8px;border:1px solid #cbd5e1;border-radius:4px;font-size:12px;font-weight:700;text-align:right;">
                </div>
                <button type="button" id="dfc-btn-atualizar" style="background:#065f46;color:#fff;border:none;border-radius:5px;padding:6px 13px;font-size:11.5px;font-weight:700;cursor:pointer;">🔄 Recalcular Fluxo</button>
              </div>
              <button type="button" id="dfc-btn-imprimir" style="background:#0f172a;color:#fff;border:none;border-radius:5px;padding:6px 13px;font-size:11.5px;font-weight:700;cursor:pointer;">🖨️ Imprimir Fluxo (A4)</button>
            </div>

            <div id="dfc-kpis" style="display:grid;grid-template-columns:repeat(auto-fit,minmax(200px,1fr));gap:10px;margin-bottom:12px;"></div>
            <div id="dfc-alerta" style="display:none;margin-bottom:10px;"></div>

            <div style="background:#ffffff;border:1px solid #cbd5e1;border-radius:6px;overflow:auto;max-height:54vh;">
              <table style="width:100%;border-collapse:collapse;font-size:11.5px;font-variant-numeric:tabular-nums;">
                <thead>
                  <tr style="background:#0f172a;color:#ffffff;">
                    <th style="padding:8px 10px;text-align:left;">Data</th>
                    <th style="padding:8px 10px;text-align:right;background:#065f46;">(+) Entradas (A Receber)</th>
                    <th style="padding:8px 10px;text-align:right;background:#7f1d1d;">(-) Saídas (A Pagar)</th>
                    <th style="padding:8px 10px;text-align:right;">Resultado do Dia</th>
                    <th style="padding:8px 10px;text-align:right;background:#1e293b;">Saldo Acumulado</th>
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

    document.getElementById("rec-btn-fechar").addEventListener("click", fecharModalContasAReceber);
    document.getElementById("rec-tab-btn-receber").addEventListener("click", () => trocarAbaRec("receber"));
    document.getElementById("rec-tab-btn-fluxo").addEventListener("click", () => trocarAbaRec("fluxo"));
    document.getElementById("rec-btn-toggle-novo").addEventListener("click", () => {
      const f = document.getElementById("rec-form-novo");
      f.style.display = f.style.display === "none" ? "block" : "none";
    });
    document.getElementById("rec-btn-salvar-novo").addEventListener("click", salvarNovoRecebivel);
    document.getElementById("rec-btn-antecipar").addEventListener("click", anteciparSelecionados);
    document.getElementById("rec-busca").addEventListener("input", carregarRecebiveis);
    document.getElementById("rec-chk-all").addEventListener("change", (e) => {
      _selecionados.clear();
      if (e.target.checked) _recebiveis.filter((r) => r.status !== "RECEBIDO").forEach((r) => _selecionados.add(r.id));
      renderTabelaRecebiveis();
    });
    modal.querySelectorAll(".rec-st-btn").forEach((btn) => {
      btn.addEventListener("click", () => {
        _filtroStatus = btn.getAttribute("data-st");
        modal.querySelectorAll(".rec-st-btn").forEach((b) => {
          const ativo = b.getAttribute("data-st") === _filtroStatus;
          b.style.background = ativo ? "#065f46" : "#fff";
          b.style.color = ativo ? "#fff" : "#334155";
          b.style.borderColor = ativo ? "#065f46" : "#cbd5e1";
        });
        carregarRecebiveis();
      });
    });

    document.getElementById("dfc-btn-atualizar").addEventListener("click", carregarFluxoDiario);
    document.getElementById("dfc-dias").addEventListener("change", carregarFluxoDiario);
    document.getElementById("dfc-btn-imprimir").addEventListener("click", imprimirFluxoDiario);
  }

  function trocarAbaRec(aba) {
    _abaAtiva = aba;
    document.getElementById("rec-painel-receber").style.display = aba === "receber" ? "block" : "none";
    document.getElementById("rec-painel-fluxo").style.display = aba === "fluxo" ? "block" : "none";
    const bR = document.getElementById("rec-tab-btn-receber");
    const bF = document.getElementById("rec-tab-btn-fluxo");
    bR.style.background = aba === "receber" ? "#10b981" : "rgba(255,255,255,0.16)";
    bF.style.background = aba === "fluxo" ? "#10b981" : "rgba(255,255,255,0.16)";
    if (aba === "receber") carregarRecebiveis();
    else carregarFluxoDiario();
  }

  async function carregarRecebiveis() {
    const busca = (document.getElementById("rec-busca")?.value || "").trim();
    const qs = new URLSearchParams({ status: _filtroStatus });
    if (busca) qs.set("busca", busca);

    try {
      const resp = await reqAuth(`${REC_API}/titulos?${qs.toString()}`);
      const data = await resp.json();
      if (!resp.ok || !data.success) throw new Error(data.detail || "Erro ao carregar recebíveis");
      _recebiveis = data.titulos || [];
      _ccs = data.centros_custo || [];
      const selCc = document.getElementById("rec-n-cc");
      if (selCc && selCc.options.length <= 1 && _ccs.length) {
        selCc.innerHTML = '<option value="">Geral</option>' + _ccs.map((c) => `<option value="${esc(c.id)}">${esc(c.nome)}</option>`).join("");
      }

      const k = data.kpis || {};
      document.getElementById("rec-kpis").innerHTML = `
        <div style="background:#fff;border:1px solid #cbd5e1;border-left:4px solid #dc2626;border-radius:6px;padding:9px 12px;">
          <div style="font-size:9.5px;font-weight:800;color:#64748b;text-transform:uppercase;">Atrasados</div>
          <div style="font-size:17px;font-weight:800;color:#dc2626;">${brl(k.atrasados)}</div>
          <div style="font-size:10.5px;color:#475569;">${k.qtd_atrasados || 0} título(s)</div>
        </div>
        <div style="background:#fff;border:1px solid #cbd5e1;border-left:4px solid #d97706;border-radius:6px;padding:9px 12px;">
          <div style="font-size:9.5px;font-weight:800;color:#64748b;text-transform:uppercase;">Recebe Hoje</div>
          <div style="font-size:17px;font-weight:800;color:#b45309;">${brl(k.hoje)}</div>
          <div style="font-size:10.5px;color:#475569;">${k.qtd_hoje || 0} título(s)</div>
        </div>
        <div style="background:#fff;border:1px solid #cbd5e1;border-left:4px solid #0f172a;border-radius:6px;padding:9px 12px;">
          <div style="font-size:9.5px;font-weight:800;color:#64748b;text-transform:uppercase;">Próx. 7 Dias</div>
          <div style="font-size:17px;font-weight:800;color:#0f172a;">${brl(k.prox_7d)}</div>
          <div style="font-size:10.5px;color:#475569;">Mês: ${brl(k.mes)}</div>
        </div>
        <div style="background:#fff;border:1px solid #cbd5e1;border-left:4px solid #059669;border-radius:6px;padding:9px 12px;">
          <div style="font-size:9.5px;font-weight:800;color:#64748b;text-transform:uppercase;">Recebido no Mês</div>
          <div style="font-size:17px;font-weight:800;color:#065f46;">${brl(k.recebidos_mes)}</div>
          <div style="font-size:10.5px;color:#475569;">Em aberto total: ${brl(k.total_aberto)}</div>
        </div>
        <div style="background:#fff;border:1px solid #cbd5e1;border-left:4px solid #64748b;border-radius:6px;padding:9px 12px;">
          <div style="font-size:9.5px;font-weight:800;color:#64748b;text-transform:uppercase;">Taxas MDR / Antecip.</div>
          <div style="font-size:17px;font-weight:800;color:#475569;">${brl(k.total_taxas)}</div>
          <div style="font-size:10.5px;color:#64748b;">Desconto adquirentes</div>
        </div>
      `;
      renderTabelaRecebiveis();
    } catch (err) {
      toast("Erro ao carregar Contas a Receber: " + err.message, "erro");
    }
  }

  function renderTabelaRecebiveis() {
    const tbody = document.getElementById("rec-tbody");
    if (!_recebiveis.length) {
      tbody.innerHTML = `<tr><td colspan="10" style="text-align:center;padding:28px;color:#64748b;">Nenhum recebível encontrado. Clique em <b>+ Nova Receita / Parcelado</b> para começar.</td></tr>`;
      return;
    }
    tbody.innerHTML = _recebiveis
      .map((r) => {
        const pago = r.status === "RECEBIDO";
        const atraso = r.status === "ATRASADO";
        const badge = pago
          ? `<span style="background:#dcfce7;color:#065f46;padding:2px 7px;border-radius:4px;font-size:10px;font-weight:800;">RECEBIDO</span>`
          : atraso
          ? `<span style="background:#fee2e2;color:#b91c1c;padding:2px 7px;border-radius:4px;font-size:10px;font-weight:800;">ATRASADO</span>`
          : `<span style="background:#fef3c7;color:#92400e;padding:2px 7px;border-radius:4px;font-size:10px;font-weight:800;">A RECEBER</span>`;
        return `
          <tr style="border-bottom:1px solid #e2e8f0;">
            <td style="padding:6px 8px;">${pago ? "" : `<input type="checkbox" class="rec-chk-row" data-id="${esc(r.id)}" ${_selecionados.has(r.id) ? "checked" : ""}>`}</td>
            <td style="padding:6px 8px;white-space:nowrap;font-weight:700;">${esc(r.dt_vencimento)}</td>
            <td style="padding:6px 8px;font-weight:700;color:#0f172a;">${esc(r.cliente_nome)}<div style="font-size:10px;color:#64748b;font-weight:400;">${esc(r.descricao)}</div></td>
            <td style="padding:6px 8px;"><span style="font-weight:700;color:#065f46;">${esc(r.canal_origem)}</span><div style="font-size:10px;color:#64748b;">${esc(r.forma_pgto)}</div></td>
            <td style="padding:6px 8px;font-size:11px;color:#475569;">${esc(r.centro_custo)}<div style="font-family:monospace;font-size:10px;">${esc(r.numero_documento)}</div></td>
            <td style="padding:6px 8px;text-align:right;">${brl(r.valor_bruto)}</td>
            <td style="padding:6px 8px;text-align:right;color:#b91c1c;">${r.desconto_taxa > 0 ? "- " + brl(r.desconto_taxa) : "-"}</td>
            <td style="padding:6px 8px;text-align:right;font-weight:800;color:#065f46;">${brl(r.valor_liquido)}</td>
            <td style="padding:6px 8px;text-align:center;">${badge}</td>
            <td style="padding:6px 8px;text-align:center;white-space:nowrap;">
              ${!pago ? `<button type="button" class="rec-act-baixar" data-id="${esc(r.id)}" style="background:#ecfdf5;border:1px solid #86efac;color:#065f46;border-radius:4px;padding:3px 7px;font-size:10.5px;font-weight:700;cursor:pointer;">✓ Baixar</button>` : ""}
              <button type="button" class="rec-act-del" data-id="${esc(r.id)}" style="background:#fef2f2;border:1px solid #fecaca;color:#b91c1c;border-radius:4px;padding:3px 6px;font-size:10.5px;cursor:pointer;margin-left:3px;">🗑</button>
            </td>
          </tr>`;
      })
      .join("");

    tbody.querySelectorAll(".rec-chk-row").forEach((c) => {
      c.addEventListener("change", () => {
        const id = c.getAttribute("data-id");
        if (c.checked) _selecionados.add(id);
        else _selecionados.delete(id);
      });
    });
    tbody.querySelectorAll(".rec-act-baixar").forEach((btn) => {
      btn.addEventListener("click", async () => {
        const id = btn.getAttribute("data-id");
        const resp = await reqAuth(`${REC_API}/${id}/baixar`, {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({}),
        });
        if (resp.ok) {
          toast("Recebimento baixado com sucesso!", "sucesso");
          carregarRecebiveis();
        }
      });
    });
    tbody.querySelectorAll(".rec-act-del").forEach((btn) => {
      btn.addEventListener("click", async () => {
        if (!confirm("Excluir este recebível?")) return;
        const id = btn.getAttribute("data-id");
        const resp = await reqAuth(`${REC_API}/${id}`, { method: "DELETE" });
        if (resp.ok) {
          toast("Recebível excluído.", "info");
          carregarRecebiveis();
        }
      });
    });
  }

  async function salvarNovoRecebivel() {
    const cliente = (document.getElementById("rec-n-cliente")?.value || "").trim();
    const bruto = parseFloat(document.getElementById("rec-n-bruto")?.value || "0");
    const venc = (document.getElementById("rec-n-venc")?.value || "").trim();
    if (!cliente || bruto <= 0 || !venc) {
      toast("Preencha Cliente, Valor Bruto e 1º Vencimento.", "erro");
      return;
    }
    const payload = {
      cliente_nome: cliente,
      numero_documento: (document.getElementById("rec-n-doc")?.value || "").trim(),
      canal_origem: document.getElementById("rec-n-canal")?.value || "LOJA",
      forma_pgto: document.getElementById("rec-n-forma")?.value || "PIX",
      centro_custo_id: document.getElementById("rec-n-cc")?.value || null,
      valor_bruto: bruto,
      taxa_mdr_pct: parseFloat(document.getElementById("rec-n-mdr")?.value || "0") || 0,
      parcelas: parseInt(document.getElementById("rec-n-parc")?.value || "1", 10) || 1,
      dt_primeiro_vencimento: venc,
      descricao: (document.getElementById("rec-n-desc")?.value || "").trim(),
    };
    try {
      const resp = await reqAuth(`${REC_API}/lancar`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(payload),
      });
      const data = await resp.json();
      if (!resp.ok || !data.success) throw new Error(data.detail || "Falha ao lançar recebível");
      toast(`${data.qtd_criados} parcela(s) lançada(s) no Contas a Receber!`, "sucesso");
      document.getElementById("rec-form-novo").style.display = "none";
      document.getElementById("rec-n-bruto").value = "";
      carregarRecebiveis();
    } catch (err) {
      toast("Erro: " + err.message, "erro");
    }
  }

  async function anteciparSelecionados() {
    const ids = Array.from(_selecionados);
    if (!ids.length) {
      toast("Marque ao menos 1 recebível em aberto na tabela para antecipar.", "erro");
      return;
    }
    const taxaStr = prompt(`Antecipar ${ids.length} recebível(is).\nInforme a taxa de antecipação/deságio (%):`, "2.50");
    if (taxaStr === null) return;
    const taxa = parseFloat(taxaStr.replace(",", "."));
    if (isNaN(taxa) || taxa < 0) {
      toast("Taxa inválida.", "erro");
      return;
    }
    const dtCred = prompt("Data do crédito em conta (AAAA-MM-DD):", new Date().toISOString().slice(0, 10));
    if (!dtCred) return;
    try {
      const resp = await reqAuth(`${REC_API}/antecipar`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ titulo_ids: ids, data_credito: dtCred, taxa_antecipacao_pct: taxa }),
      });
      const data = await resp.json();
      if (!resp.ok || !data.success) throw new Error(data.detail || "Erro ao antecipar");
      _selecionados.clear();
      toast(`Antecipação concluída: ${brl(data.total_liquido_creditar)} em ${data.data_credito} (deságio ${brl(data.total_desagio)})!`, "sucesso");
      carregarRecebiveis();
    } catch (err) {
      toast("Erro: " + err.message, "erro");
    }
  }

  async function carregarFluxoDiario() {
    const dias = document.getElementById("dfc-dias")?.value || "30";
    const sIni = (document.getElementById("dfc-saldo-ini")?.value || "").trim();
    const qs = new URLSearchParams({ dias });
    if (sIni !== "") qs.set("saldo_inicial", sIni);

    try {
      const resp = await reqAuth(`${REC_API}/fluxo-caixa-diario?${qs.toString()}`);
      const data = await resp.json();
      if (!resp.ok || !data.success) throw new Error(data.detail || "Erro ao calcular fluxo");
      _fluxoAtual = data;
      const r = data.resumo || {};
      document.getElementById("dfc-kpis").innerHTML = `
        <div style="background:#fff;border:1px solid #cbd5e1;border-left:4px solid #0f172a;border-radius:6px;padding:9px 12px;">
          <div style="font-size:9.5px;font-weight:800;color:#64748b;text-transform:uppercase;">Saldo Inicial</div>
          <div style="font-size:17px;font-weight:800;color:#0f172a;">${brl(r.saldo_inicial)}</div>
        </div>
        <div style="background:#fff;border:1px solid #cbd5e1;border-left:4px solid #059669;border-radius:6px;padding:9px 12px;">
          <div style="font-size:9.5px;font-weight:800;color:#64748b;text-transform:uppercase;">(+) Entradas (${dias}d)</div>
          <div style="font-size:17px;font-weight:800;color:#065f46;">${brl(r.total_entradas)}</div>
        </div>
        <div style="background:#fff;border:1px solid #cbd5e1;border-left:4px solid #dc2626;border-radius:6px;padding:9px 12px;">
          <div style="font-size:9.5px;font-weight:800;color:#64748b;text-transform:uppercase;">(-) Saídas (${dias}d)</div>
          <div style="font-size:17px;font-weight:800;color:#b91c1c;">${brl(r.total_saidas)}</div>
        </div>
        <div style="background:#fff;border:1px solid #cbd5e1;border-left:4px solid ${r.saldo_final_projetado < 0 ? "#dc2626" : "#065f46"};border-radius:6px;padding:9px 12px;">
          <div style="font-size:9.5px;font-weight:800;color:#64748b;text-transform:uppercase;">Saldo Final Projetado</div>
          <div style="font-size:17px;font-weight:800;color:${r.saldo_final_projetado < 0 ? "#dc2626" : "#065f46"};">${brl(r.saldo_final_projetado)}</div>
          <div style="font-size:10.5px;color:#475569;">Menor saldo: ${brl(r.menor_saldo)}</div>
        </div>
      `;

      const alerta = document.getElementById("dfc-alerta");
      if (r.dias_negativos > 0) {
        alerta.style.display = "block";
        alerta.innerHTML = `<div style="background:#fef2f2;border:1px solid #fecaca;border-left:4px solid #dc2626;border-radius:6px;padding:9px 14px;font-size:12px;color:#991b1b;">🚨 <strong>Alerta de Furo de Caixa:</strong> projeção indica <strong>${r.dias_negativos} dia(s) negativo(s)</strong> (pior saldo: <strong>${brl(r.menor_saldo)}</strong>). Avalie antecipar recebíveis ou reprogramar vencimentos.</div>`;
      } else {
        alerta.style.display = "none";
      }

      const tbody = document.getElementById("dfc-tbody");
      tbody.innerHTML = (data.linhas || [])
        .map((ln) => {
          const neg = ln.saldo_acumulado < 0;
          return `
            <tr style="border-bottom:1px solid #e2e8f0;background:${neg ? "#fef2f2" : "#ffffff"};">
              <td style="padding:6px 10px;font-weight:700;">${esc(ln.data)}</td>
              <td style="padding:6px 10px;text-align:right;color:#065f46;font-weight:700;">${ln.entradas > 0 ? brl(ln.entradas) : "-"}</td>
              <td style="padding:6px 10px;text-align:right;color:#b91c1c;font-weight:700;">${ln.saidas > 0 ? brl(ln.saidas) : "-"}</td>
              <td style="padding:6px 10px;text-align:right;font-weight:700;color:${ln.resultado_dia < 0 ? "#b91c1c" : "#065f46"};">${brl(ln.resultado_dia)}</td>
              <td style="padding:6px 10px;text-align:right;font-weight:800;color:${neg ? "#dc2626" : "#0f172a"};">${brl(ln.saldo_acumulado)}</td>
            </tr>`;
        })
        .join("");
    } catch (err) {
      toast("Erro no Fluxo Diário: " + err.message, "erro");
    }
  }

  function imprimirFluxoDiario() {
    if (!_fluxoAtual) return;
    const r = _fluxoAtual.resumo;
    const w = window.open("", "_blank", "width=960,height=740");
    if (!w) return;
    w.document.write(`<!DOCTYPE html><html lang="pt-BR"><head><meta charset="utf-8"><title>JR FinCloud — Fluxo de Caixa Diário</title>
      <style>
        @page { size: A4 portrait; margin: 12mm; }
        body { font-family: Inter, Arial, sans-serif; color: #0f172a; font-size: 10.5px; margin: 0; }
        .top { background: #0f172a; color: #fff; padding: 10px 14px; border-bottom: 3px solid #059669; margin-bottom: 10px; }
        table { width: 100%; border-collapse: collapse; }
        th, td { border-bottom: 1px solid #e2e8f0; padding: 5px 7px; text-align: right; }
        th:first-child, td:first-child { text-align: left; }
        th { background: #0f172a; color: #fff; }
      </style></head><body>
      <div class="top">
        <h2 style="margin:0;">JR FinCloud — Projeção de Fluxo de Caixa Diário (${_fluxoAtual.periodo.dias} dias)</h2>
        <div>Saldo Inicial: <b>${brl(r.saldo_inicial)}</b> • Entradas: <b>${brl(r.total_entradas)}</b> • Saídas: <b>${brl(r.total_saidas)}</b> • Saldo Final: <b>${brl(r.saldo_final_projetado)}</b></div>
      </div>
      <table>
        <thead><tr><th>Data</th><th>Entradas</th><th>Saídas</th><th>Resultado Dia</th><th>Saldo Acumulado</th></tr></thead>
        <tbody>${(_fluxoAtual.linhas || []).map((ln) => `<tr style="background:${ln.saldo_acumulado < 0 ? "#fef2f2" : "#fff"};"><td>${esc(ln.data)}</td><td>${brl(ln.entradas)}</td><td>${brl(ln.saidas)}</td><td>${brl(ln.resultado_dia)}</td><td><b>${brl(ln.saldo_acumulado)}</b></td></tr>`).join("")}</tbody>
      </table>
      <script>window.onload = () => setTimeout(() => window.print(), 250);</script>
    </body></html>`);
    w.document.close();
  }

  function abrirModalContasAReceber(abaInicial) {
    ensureDom();
    const m = document.getElementById("modal-contas-a-receber");
    if (m) m.style.display = "flex";
    trocarAbaRec(abaInicial || "receber");
  }

  function fecharModalContasAReceber() {
    const m = document.getElementById("modal-contas-a-receber");
    if (m) m.style.display = "none";
  }

  window.abrirModalContasAReceber = abrirModalContasAReceber;
  window.fecharModalContasAReceber = fecharModalContasAReceber;
})();
