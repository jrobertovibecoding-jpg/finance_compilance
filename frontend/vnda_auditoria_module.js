(function () {
  "use strict";

  const VNDA_API = "/api/v2/vnda";
  let _auditorias = [];
  let _resumo = {};
  let _atual = null;
  let _config = null;

  function escHtml(v) {
    return String(v == null ? "" : v)
      .replace(/&/g, "&amp;")
      .replace(/</g, "&lt;")
      .replace(/>/g, "&gt;")
      .replace(/"/g, "&quot;")
      .replace(/'/g, "&#39;");
  }

  function fmtBRL(v) {
    if (v == null || v === "") return "-";
    return Number(v || 0).toLocaleString("pt-BR", { style: "currency", currency: "BRL" });
  }

  function fmtDifBRL(v) {
    if (v == null || v === "") return "-";
    const n = Number(v || 0);
    const prefix = n > 0 ? "+" : "";
    return prefix + n.toLocaleString("pt-BR", { style: "currency", currency: "BRL" });
  }

  async function reqAuth(url, options) {
    if (typeof window.apiFetch === "function") {
      return window.apiFetch(url, options || {});
    }
    return fetch(url, Object.assign({ credentials: "include" }, options || {}));
  }

  function setStatusMsg(texto, tipo) {
    const el = document.getElementById("vnda-modal-feedback");
    if (!el) return;
    if (!texto) {
      el.style.display = "none";
      el.textContent = "";
      return;
    }
    const cores = {
      ok: { bg: "#ecfdf5", bd: "#86efac", fg: "#065f46" },
      erro: { bg: "#fef2f2", bd: "#fca5a5", fg: "#991b1b" },
      aviso: { bg: "#fffbeb", bd: "#fcd34d", fg: "#92400e" },
      info: { bg: "#eff6ff", bd: "#93c5fd", fg: "#1e40af" },
    };
    const c = cores[tipo] || cores.info;
    el.style.display = "block";
    el.style.background = c.bg;
    el.style.borderColor = c.bd;
    el.style.color = c.fg;
    el.textContent = texto;
  }

  function statusBadgeHtml(st) {
    const map = {
      APROVADO: { bg: "#d1fae5", fg: "#065f46", txt: "APROVADO (NF + Boleto + API)" },
      APROVADO_SEM_API: { bg: "#dbeafe", fg: "#1e40af", txt: "APROVADO (Sem API)" },
      ATENCAO: { bg: "#fef3c7", fg: "#92400e", txt: "ATENÇÃO" },
      DIVERGENTE: { bg: "#fee2e2", fg: "#991b1b", txt: "DIVERGENTE" },
    };
    const cfg = map[st] || { bg: "#f1f5f9", fg: "#334155", txt: st || "PENDENTE" };
    return `<span class="vnda-badge" style="background:${cfg.bg};color:${cfg.fg};">${escHtml(cfg.txt)}</span>`;
  }

  function garantirModalDom() {
    if (document.getElementById("modal-vnda-auditoria")) return;

    const style = document.createElement("style");
    style.id = "vnda-module-styles";
    style.textContent = `
      #modal-vnda-auditoria { display:none; position:fixed; inset:0; z-index:9999; background:rgba(15,23,42,.62); align-items:center; justify-content:center; padding:14px; }
      #modal-vnda-auditoria.aberto { display:flex; }
      #modal-vnda-auditoria .vnda-box { background:#fff; width:min(1220px, 98vw); max-height:93vh; border-radius:8px; box-shadow:0 24px 60px rgba(0,0,0,.35); display:flex; flex-direction:column; overflow:hidden; font-family:inherit; }
      #modal-vnda-auditoria .vnda-head { background:linear-gradient(135deg,#4338ca,#1d4ed8); color:#fff; padding:12px 18px; display:flex; justify-content:space-between; align-items:center; gap:12px; }
      #modal-vnda-auditoria .vnda-body { padding:14px 18px; overflow-y:auto; display:flex; flex-direction:column; gap:12px; background:#f8fafc; }
      #modal-vnda-auditoria .vnda-kpis { display:grid; grid-template-columns:repeat(auto-fit,minmax(175px,1fr)); gap:8px; }
      #modal-vnda-auditoria .vnda-kpi { background:#fff; border:1px solid #cbd5e1; border-radius:6px; padding:8px 10px; }
      #modal-vnda-auditoria .vnda-kpi span { display:block; font-size:10px; font-weight:700; color:#64748b; text-transform:uppercase; }
      #modal-vnda-auditoria .vnda-kpi strong { font-size:15px; color:#0f172a; }
      #modal-vnda-auditoria .vnda-kpi small { display:block; font-size:10px; color:#475569; margin-top:2px; }
      #modal-vnda-auditoria .vnda-card { background:#fff; border:1px solid #cbd5e1; border-radius:6px; padding:11px 13px; display:flex; flex-direction:column; gap:10px; }
      #modal-vnda-auditoria .vnda-row { display:flex; flex-wrap:wrap; gap:10px; align-items:flex-end; }
      #modal-vnda-auditoria .vnda-lbl { display:block; font-size:10px; font-weight:700; color:#475569; margin-bottom:3px; text-transform:uppercase; }
      #modal-vnda-auditoria .vnda-inp { border:1px solid #cbd5e1; border-radius:4px; padding:5px 8px; font-size:12px; background:#fff; }
      #modal-vnda-auditoria .vnda-btn { border:1px solid transparent; border-radius:4px; padding:6px 11px; font-size:11px; font-weight:700; cursor:pointer; display:inline-flex; align-items:center; gap:5px; }
      #modal-vnda-auditoria .vnda-btn:disabled { opacity:.55; cursor:not-allowed; }
      #modal-vnda-auditoria .vnda-tbl-wrap { background:#fff; border:1px solid #cbd5e1; border-radius:6px; overflow:auto; max-height:36vh; }
      #modal-vnda-auditoria table { width:100%; border-collapse:collapse; font-size:11px; }
      #modal-vnda-auditoria th { position:sticky; top:0; background:#f1f5f9; color:#334155; text-align:left; padding:7px 8px; border-bottom:1px solid #cbd5e1; font-weight:700; }
      #modal-vnda-auditoria td { padding:6px 8px; border-bottom:1px solid #e2e8f0; vertical-align:middle; }
      #modal-vnda-auditoria .num { text-align:right; font-variant-numeric:tabular-nums; }
      #modal-vnda-auditoria .vnda-badge { display:inline-block; padding:2px 7px; border-radius:4px; font-size:10px; font-weight:700; }
    `;
    document.head.appendChild(style);

    const wrap = document.createElement("div");
    wrap.id = "modal-vnda-auditoria";
    wrap.innerHTML = `
      <div class="vnda-box" role="dialog" aria-modal="true" aria-label="Auditoria NFS-e Olist Vnda">
        <div class="vnda-head">
          <div>
            <div style="font-size:15px;font-weight:800;">🛒 Auditoria Automática Olist Vnda — NFS-e × Boleto × Pedidos API</div>
            <div style="font-size:11px;opacity:.92;">Extrai a memória de cálculo da Descrição do Serviço (Ecommerce, Direct, Pronta Entrega e Cancelamentos), confere o boleto e cruza na API Vnda</div>
          </div>
          <div style="display:flex;gap:8px;align-items:center;">
            <button type="button" id="vnda-btn-toggle-cfg" style="background:rgba(255,255,255,.18);color:#fff;border:none;border-radius:4px;padding:5px 10px;font-size:11px;font-weight:700;cursor:pointer;">⚙️ Configurar API Olist Vnda</button>
            <button type="button" onclick="fecharModalVndaAuditoria()" style="background:rgba(255,255,255,.18);color:#fff;border:none;border-radius:4px;padding:5px 10px;font-weight:700;cursor:pointer;">✕ Fechar</button>
          </div>
        </div>

        <div class="vnda-body">
          <div id="vnda-modal-feedback" style="display:none;border:1px solid;border-radius:6px;padding:8px 11px;font-size:12px;font-weight:600;"></div>

          <div class="vnda-card" id="vnda-card-config" style="display:none;border-color:#93c5fd;background:#eff6ff;">
            <div style="display:flex;justify-content:space-between;align-items:center;">
              <strong style="font-size:12px;color:#1e3a8a;">🔑 Credenciais e Parâmetros Contratuais — API Olist Vnda v2</strong>
              <span id="vnda-cfg-status-pill" style="font-size:11px;color:#1e40af;font-weight:600;"></span>
            </div>
            <div class="vnda-row">
              <div style="flex:1;min-width:190px;">
                <label class="vnda-lbl">URL Base da API</label>
                <input type="text" id="vnda-cfg-url" class="vnda-inp" style="width:100%;" placeholder="https://api.vnda.com.br">
              </div>
              <div style="flex:1;min-width:190px;">
                <label class="vnda-lbl">X-Shop-Host (Domínio Loja)</label>
                <input type="text" id="vnda-cfg-host" class="vnda-inp" style="width:100%;" placeholder="minhaloja.vnda.com.br">
              </div>
              <div style="flex:1.2;min-width:210px;">
                <label class="vnda-lbl">Token Bearer (deixe vazio p/ manter atual)</label>
                <input type="password" id="vnda-cfg-token" class="vnda-inp" style="width:100%;" placeholder="Cole o Token da API Vnda">
              </div>
            </div>
            <div class="vnda-row">
              <div>
                <label class="vnda-lbl">Mensalidade Contrato (R$)</label>
                <input type="number" step="0.01" id="vnda-cfg-mensalidade" class="vnda-inp" style="width:140px;" value="299.00">
              </div>
              <div>
                <label class="vnda-lbl">Comissão Contrato (%)</label>
                <input type="number" step="0.01" id="vnda-cfg-aliquota" class="vnda-inp" style="width:120px;" value="1.00">
              </div>
              <div>
                <label class="vnda-lbl">Critério de Frete na Base</label>
                <select id="vnda-cfg-frete" class="vnda-inp">
                  <option value="AUTO">Automático (Melhor aderência)</option>
                  <option value="SEM_FRETE">Sem Frete (Total - Frete)</option>
                  <option value="COM_FRETE">Com Frete (Total Pedido)</option>
                </select>
              </div>
              <div>
                <label class="vnda-lbl">Tolerância Aceita (R$)</label>
                <input type="number" step="0.01" id="vnda-cfg-tolerancia" class="vnda-inp" style="width:110px;" value="1.00">
              </div>
              <div style="margin-left:auto;display:flex;gap:8px;">
                <button type="button" id="vnda-btn-testar-cfg" class="vnda-btn" style="background:#fff;border-color:#1d4ed8;color:#1d4ed8;">🔌 Testar Conexão</button>
                <button type="button" id="vnda-btn-salvar-cfg" class="vnda-btn" style="background:#1d4ed8;color:#fff;">💾 Salvar Configuração</button>
              </div>
            </div>
          </div>

          <div class="vnda-card">
            <div style="font-size:12px;font-weight:800;color:#0f172a;">1. Conferir Nova Fatura Olist Vnda</div>
            <div class="vnda-row">
              <div style="flex:1;min-width:220px;">
                <label class="vnda-lbl">PDF ou XML da NFS-e (Olist Vnda)</label>
                <input type="file" id="vnda-inp-nfse" accept=".pdf,.xml,.txt" class="vnda-inp" style="width:100%;">
              </div>
              <div style="flex:1;min-width:220px;">
                <label class="vnda-lbl">PDF do Boleto (opcional)</label>
                <input type="file" id="vnda-inp-boleto" accept=".pdf" class="vnda-inp" style="width:100%;">
              </div>
              <div>
                <label class="vnda-lbl">Valor Boleto (manual se s/ PDF)</label>
                <input type="text" id="vnda-inp-valor-boleto" class="vnda-inp" style="width:130px;" placeholder="Ex: 2742,82">
              </div>
              <div>
                <label class="vnda-lbl">Vencimento Boleto</label>
                <input type="date" id="vnda-inp-venc-boleto" class="vnda-inp">
              </div>
            </div>
            <div class="vnda-row">
              <div style="flex:1.5;min-width:260px;">
                <label class="vnda-lbl">Linha Digitável (opcional — extrai valor e vencimento)</label>
                <input type="text" id="vnda-inp-linha" class="vnda-inp" style="width:100%;" placeholder="47 ou 44 dígitos do boleto bancário">
              </div>
              <div>
                <label class="vnda-lbl">Período Vendas De (auto se vazio)</label>
                <input type="date" id="vnda-inp-per-ini" class="vnda-inp">
              </div>
              <div>
                <label class="vnda-lbl">Até (auto se vazio)</label>
                <input type="date" id="vnda-inp-per-fim" class="vnda-inp">
              </div>
              <div>
                <label class="vnda-lbl">Critério Frete</label>
                <select id="vnda-inp-frete" class="vnda-inp">
                  <option value="">Padrão Config</option>
                  <option value="AUTO">Automático</option>
                  <option value="SEM_FRETE">Sem Frete</option>
                  <option value="COM_FRETE">Com Frete</option>
                </select>
              </div>
              <label style="display:flex;align-items:center;gap:6px;font-size:11px;font-weight:600;color:#334155;padding-bottom:6px;cursor:pointer;">
                <input type="checkbox" id="vnda-chk-consultar-api" checked> Cruzar pedidos na API Vnda
              </label>
              <button type="button" id="vnda-btn-auditar" class="vnda-btn" style="background:#4338ca;color:#fff;margin-left:auto;padding:8px 15px;font-size:12px;">
                🔍 Auditar NFS-e × Boleto × API
              </button>
            </div>
            <details style="font-size:11px;color:#475569;">
              <summary style="cursor:pointer;font-weight:600;">Ou cole o texto da Descrição do Serviço (se não estiver com o PDF)</summary>
              <textarea id="vnda-inp-desc-texto" class="vnda-inp" rows="3" style="width:100%;margin-top:6px;" placeholder="Cole aqui a Descrição do Serviço da NFS-e Vnda..."></textarea>
            </details>
          </div>

          <div id="vnda-detalhe-painel" style="display:none;flex-direction:column;gap:10px;">
            <div class="vnda-kpis" id="vnda-kpis"></div>

            <div class="vnda-card">
              <div style="display:flex;justify-content:space-between;align-items:center;flex-wrap:wrap;gap:8px;">
                <div id="vnda-detalhe-titulo" style="font-size:13px;font-weight:800;color:#0f172a;"></div>
                <div style="display:flex;gap:6px;flex-wrap:wrap;">
                  <button type="button" id="vnda-btn-reconsultar" class="vnda-btn" style="background:#0f766e;color:#fff;">🔄 Reconsultar API Vnda</button>
                  <button type="button" id="vnda-btn-relatorio" class="vnda-btn" style="background:#0f172a;color:#fff;">📄 Relatório PDF / Contestação</button>
                  <button type="button" id="vnda-btn-lancar-cp" class="vnda-btn" style="background:#15803d;color:#fff;">✅ Lançar no Contas a Pagar</button>
                </div>
              </div>

              <div id="vnda-detalhe-alertas" style="display:flex;flex-direction:column;gap:5px;"></div>

              <div class="vnda-tbl-wrap">
                <table>
                  <thead>
                    <tr>
                      <th>Componente da Fatura</th>
                      <th class="num">Cobrado na NFS-e</th>
                      <th class="num">Apurado na API Vnda</th>
                      <th class="num">Diferença</th>
                      <th>Conferência</th>
                    </tr>
                  </thead>
                  <tbody id="vnda-tbody-comparativo"></tbody>
                </table>
              </div>

              <div id="vnda-api-frete-resumo" style="font-size:11px;color:#334155;background:#f1f5f9;padding:7px 10px;border-radius:4px;display:none;"></div>

              <details id="vnda-det-cancelados" style="display:none;">
                <summary id="vnda-det-cancelados-sum" style="cursor:pointer;font-size:11px;font-weight:700;color:#991b1b;"></summary>
                <div class="vnda-tbl-wrap" style="margin-top:6px;max-height:22vh;">
                  <table>
                    <thead>
                      <tr>
                        <th>Pedido</th>
                        <th>Canal</th>
                        <th>Confirmado em</th>
                        <th>Cancelado em</th>
                        <th class="num">Valor s/ Frete</th>
                        <th class="num">Valor c/ Frete</th>
                      </tr>
                    </thead>
                    <tbody id="vnda-tbody-cancelados"></tbody>
                  </table>
                </div>
              </details>
            </div>
          </div>

          <div class="vnda-card">
            <div style="display:flex;justify-content:space-between;align-items:center;">
              <strong style="font-size:12px;color:#0f172a;">📚 Histórico de Auditorias Olist Vnda</strong>
              <span id="vnda-hist-resumo" style="font-size:11px;color:#64748b;"></span>
            </div>
            <div class="vnda-tbl-wrap" style="max-height:24vh;">
              <table>
                <thead>
                  <tr>
                    <th>NFS-e</th>
                    <th>Emissão / Período</th>
                    <th class="num">NFS-e Líquida</th>
                    <th class="num">Boleto</th>
                    <th class="num">API Vnda</th>
                    <th>Status</th>
                    <th>Contas a Pagar</th>
                    <th>Ações</th>
                  </tr>
                </thead>
                <tbody id="vnda-tbody-historico"></tbody>
              </table>
            </div>
          </div>
        </div>
      </div>
    `;
    document.body.appendChild(wrap);

    document.getElementById("vnda-btn-toggle-cfg").addEventListener("click", () => {
      const card = document.getElementById("vnda-card-config");
      card.style.display = card.style.display === "none" ? "flex" : "none";
    });
    document.getElementById("vnda-btn-salvar-cfg").addEventListener("click", salvarConfig);
    document.getElementById("vnda-btn-testar-cfg").addEventListener("click", testarConfig);
    document.getElementById("vnda-btn-auditar").addEventListener("click", executarAuditoria);
    document.getElementById("vnda-btn-reconsultar").addEventListener("click", reconsultarAtual);
    document.getElementById("vnda-btn-relatorio").addEventListener("click", abrirRelatorioAtual);
    document.getElementById("vnda-btn-lancar-cp").addEventListener("click", lancarAtualNoCp);

    wrap.addEventListener("click", (ev) => {
      if (ev.target === wrap) fecharModalVndaAuditoria();
    });
  }

  async function carregarConfig() {
    const resp = await reqAuth(`${VNDA_API}/config`);
    if (!resp.ok) return;
    _config = await resp.json();
    document.getElementById("vnda-cfg-url").value = _config.api_url || "https://api.vnda.com.br";
    document.getElementById("vnda-cfg-host").value = _config.shop_host || "";
    document.getElementById("vnda-cfg-token").value = "";
    document.getElementById("vnda-cfg-token").placeholder = _config.tem_token
      ? `Configurado (${_config.token_mascarado}) — vazio mantém`
      : "Cole o Token Bearer da API Vnda";
    document.getElementById("vnda-cfg-mensalidade").value = Number(_config.mensalidade_contratada ?? 299).toFixed(2);
    document.getElementById("vnda-cfg-aliquota").value = Number(_config.aliquota_comissao_pct ?? 1).toFixed(2);
    document.getElementById("vnda-cfg-frete").value = _config.base_calculo_frete || "AUTO";
    document.getElementById("vnda-cfg-tolerancia").value = Number(_config.tolerancia_reais ?? 1).toFixed(2);
    document.getElementById("vnda-cfg-status-pill").textContent = _config.tem_token
      ? `Token ativo • ${_config.ultimo_status || "Pronto"}`
      : "Token pendente de configuração";
  }

  async function salvarConfig() {
    setStatusMsg("Salvando configuração Olist Vnda...", "info");
    const payload = {
      api_url: document.getElementById("vnda-cfg-url").value.trim() || "https://api.vnda.com.br",
      shop_host: document.getElementById("vnda-cfg-host").value.trim(),
      api_token: document.getElementById("vnda-cfg-token").value.trim() || null,
      mensalidade_contratada: Number(document.getElementById("vnda-cfg-mensalidade").value || 299),
      aliquota_comissao_pct: Number(document.getElementById("vnda-cfg-aliquota").value || 1),
      base_calculo_frete: document.getElementById("vnda-cfg-frete").value || "AUTO",
      tolerancia_reais: Number(document.getElementById("vnda-cfg-tolerancia").value || 1),
    };
    const resp = await reqAuth(`${VNDA_API}/config`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(payload),
    });
    const data = await resp.json().catch(() => ({}));
    if (!resp.ok) {
      setStatusMsg(data.detail || "Erro ao salvar configuração Olist Vnda.", "erro");
      return;
    }
    _config = data;
    await carregarConfig();
    setStatusMsg("Configuração da API Olist Vnda salva com sucesso!", "ok");
  }

  async function testarConfig() {
    setStatusMsg("Testando conexão com a API Olist Vnda...", "info");
    const payload = {
      api_url: document.getElementById("vnda-cfg-url").value.trim() || null,
      shop_host: document.getElementById("vnda-cfg-host").value.trim(),
      api_token: document.getElementById("vnda-cfg-token").value.trim() || null,
    };
    const resp = await reqAuth(`${VNDA_API}/config/testar`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(payload),
    });
    const data = await resp.json().catch(() => ({}));
    if (data.ok) {
      setStatusMsg(data.mensagem || "Conexão Vnda OK!", "ok");
    } else {
      setStatusMsg(data.mensagem || data.detail || "Falha ao testar conexão com a Vnda.", "erro");
    }
    await carregarConfig();
  }

  async function carregarHistorico() {
    const resp = await reqAuth(`${VNDA_API}/auditorias`);
    if (!resp.ok) return;
    const data = await resp.json();
    _auditorias = data.auditorias || [];
    _resumo = data.resumo || {};
    renderizarHistorico();
  }

  function renderizarHistorico() {
    const resEl = document.getElementById("vnda-hist-resumo");
    if (resEl) {
      resEl.textContent = `${_resumo.total || 0} auditoria(s) • ${_resumo.aprovadas || 0} aprovada(s) • ${_resumo.divergentes || 0} divergente(s)`;
    }
    const tb = document.getElementById("vnda-tbody-historico");
    if (!tb) return;
    if (!_auditorias.length) {
      tb.innerHTML = `<tr><td colspan="8" style="text-align:center;color:#64748b;padding:14px;">Nenhuma NFS-e Olist Vnda auditada ainda. Envie o PDF/XML acima para começar.</td></tr>`;
      return;
    }
    tb.innerHTML = _auditorias
      .map((a) => {
        const cpBadge = a.titulo_id
          ? `<span class="vnda-badge" style="background:#d1fae5;color:#065f46;">Lançada</span>`
          : `<span style="color:#64748b;">Pendente</span>`;
        const difBol =
          a.diferenca_nf_boleto != null
            ? `<div style="font-size:10px;color:${Math.abs(a.diferenca_nf_boleto) <= 0.01 ? "#065f46" : "#991b1b"}">${fmtDifBRL(a.diferenca_nf_boleto)}</div>`
            : "";
        const difApi =
          a.diferenca_nf_api != null
            ? `<div style="font-size:10px;color:${Math.abs(a.diferenca_nf_api) <= 1 ? "#065f46" : "#991b1b"}">${fmtDifBRL(a.diferenca_nf_api)}</div>`
            : "";
        return `
          <tr>
            <td><b>NFS-e ${escHtml(a.numero_nfse)}</b><div style="font-size:10px;color:#64748b;">Comp: ${escHtml(a.competencia || "-")}</div></td>
            <td>${escHtml(a.dt_emissao || "-")}<div style="font-size:10px;color:#64748b;">Vendas: ${escHtml(a.periodo_inicio || "-")} a ${escHtml(a.periodo_fim || "-")}</div></td>
            <td class="num"><b>${fmtBRL(a.valor_liquido_nfse)}</b></td>
            <td class="num">${fmtBRL(a.valor_boleto)}${difBol}</td>
            <td class="num">${fmtBRL(a.valor_esperado_api)}${difApi}</td>
            <td>${statusBadgeHtml(a.status_auditoria)}</td>
            <td>${cpBadge}</td>
            <td>
              <div style="display:flex;gap:4px;">
                <button type="button" class="vnda-btn" data-ver="${escHtml(a.id)}" style="background:#eff6ff;color:#1d4ed8;padding:4px 7px;">👁️ Ver</button>
                <button type="button" class="vnda-btn" data-del="${escHtml(a.id)}" style="background:#fee2e2;color:#991b1b;padding:4px 7px;">🗑️</button>
              </div>
            </td>
          </tr>`;
      })
      .join("");

    tb.querySelectorAll("[data-ver]").forEach((btn) => {
      btn.addEventListener("click", () => abrirDetalhePorId(btn.getAttribute("data-ver")));
    });
    tb.querySelectorAll("[data-del]").forEach((btn) => {
      btn.addEventListener("click", () => excluirAuditoria(btn.getAttribute("data-del")));
    });
  }

  async function abrirDetalhePorId(id) {
    const resp = await reqAuth(`${VNDA_API}/auditorias/${encodeURIComponent(id)}`);
    if (!resp.ok) {
      setStatusMsg("Não foi possível carregar os detalhes da auditoria.", "erro");
      return;
    }
    const data = await resp.json();
    _atual = data.auditoria;
    renderizarDetalhe(_atual);
  }

  function renderizarDetalhe(aud) {
    const painel = document.getElementById("vnda-detalhe-painel");
    if (!aud || !painel) return;
    painel.style.display = "flex";

    const det = aud.detalhes || {};
    const nfse = det.nfse || {};
    const formula = nfse.formula || {};
    const alertas = det.alertas || [];
    const linhas = det.comparativo_linhas || [];
    const apiRes = det.api_resumo || null;

    document.getElementById("vnda-detalhe-titulo").innerHTML =
      `NFS-e ${escHtml(aud.numero_nfse)} • Período ${escHtml(aud.periodo_inicio || "-")} a ${escHtml(aud.periodo_fim || "-")} &nbsp; ${statusBadgeHtml(aud.status_auditoria)}`;

    const difBolTxt =
      aud.diferenca_nf_boleto != null
        ? `Dif. p/ NFS-e: ${fmtDifBRL(aud.diferenca_nf_boleto)}`
        : aud.dt_vencimento_boleto
        ? `Venc: ${aud.dt_vencimento_boleto}`
        : "Boleto não anexado";
    const difApiTxt =
      aud.diferenca_nf_api != null
        ? `Dif. NFS-e vs API: ${fmtDifBRL(aud.diferenca_nf_api)}`
        : aud.consultou_api
        ? "Conferido"
        : "API não consultada";

    document.getElementById("vnda-kpis").innerHTML = `
      <div class="vnda-kpi"><span>Valor Líquido NFS-e</span><strong>${fmtBRL(aud.valor_liquido_nfse)}</strong><small>Mensalidade ${fmtBRL(aud.mensalidade_nf)} + Comissão ${fmtBRL(aud.comissao_nf)}</small></div>
      <div class="vnda-kpi"><span>Boleto Bancário</span><strong>${fmtBRL(aud.valor_boleto)}</strong><small>${escHtml(difBolTxt)}${aud.dt_vencimento_boleto ? " • Venc " + escHtml(aud.dt_vencimento_boleto) : ""}</small></div>
      <div class="vnda-kpi"><span>Esperado API Vnda</span><strong>${fmtBRL(aud.valor_esperado_api)}</strong><small>${escHtml(difApiTxt)}</small></div>
      <div class="vnda-kpi"><span>Base Vendas (NFS-e)</span><strong>${fmtBRL(formula.base_total_calculada)}</strong><small>Ecom ${fmtBRL(formula.base_ecommerce_calculada)} + Direct ${fmtBRL(formula.base_direct_calculada)}</small></div>
    `;

    const corAlerta = {
      OK: { bg: "#ecfdf5", bd: "#86efac", fg: "#065f46", ico: "✅" },
      INFO: { bg: "#eff6ff", bd: "#93c5fd", fg: "#1e40af", ico: "ℹ️" },
      ATENCAO: { bg: "#fffbeb", bd: "#fcd34d", fg: "#92400e", ico: "⚠️" },
      CRITICO: { bg: "#fef2f2", bd: "#fca5a5", fg: "#991b1b", ico: "🚨" },
    };
    document.getElementById("vnda-detalhe-alertas").innerHTML = alertas
      .map((a) => {
        const c = corAlerta[a.nivel] || corAlerta.INFO;
        return `<div style="background:${c.bg};border:1px solid ${c.bd};color:${c.fg};border-radius:4px;padding:6px 9px;font-size:11px;">
          <b>${c.ico} ${escHtml(a.titulo)}:</b> ${escHtml(a.detalhe)}
        </div>`;
      })
      .join("");

    const tbComp = document.getElementById("vnda-tbody-comparativo");
    if (linhas.length) {
      tbComp.innerHTML = linhas
        .map((ln) => {
          const ok = ln.status === "OK";
          const cor = ok ? "#065f46" : "#991b1b";
          return `<tr>
            <td><b>${escHtml(ln.item)}</b></td>
            <td class="num">${fmtBRL(ln.nf_valor)}</td>
            <td class="num">${fmtBRL(ln.api_valor)}</td>
            <td class="num" style="color:${cor};font-weight:700;">${fmtDifBRL(ln.diferenca)}</td>
            <td style="color:${cor};font-weight:700;">${escHtml(ln.status)}</td>
          </tr>`;
        })
        .join("");
    } else {
      const linhasNota = [
        ["Mensalidade Fixa", formula.mensalidade],
        ["Confirmados Ecommerce", formula.confirmados_ecommerce],
        ["(-) Cancelados Ecommerce", formula.cancelados_ecommerce],
        ["Subtotal Líquido Ecommerce", formula.base_ecommerce_calculada],
        ["Confirmados Direct", formula.confirmados_direct],
        ["(-) Cancelados Direct", formula.cancelados_direct],
        ["Pronta Entrega Líquido", Number(formula.confirmados_pronta_entrega || 0) - Number(formula.cancelados_pronta_entrega || 0)],
        [`Comissão (${Number(formula.aliquota_principal_pct || 1).toFixed(2)}%)`, formula.comissao_total_calculada],
        ["Total Líquido NFS-e", aud.valor_liquido_nfse],
      ];
      tbComp.innerHTML = linhasNota
        .map(
          ([k, v]) => `<tr><td>${escHtml(k)}</td><td class="num"><b>${fmtBRL(v)}</b></td><td class="num" style="color:#94a3b8;">API não consultada</td><td class="num">-</td><td>-</td></tr>`
        )
        .join("");
    }

    const freteDiv = document.getElementById("vnda-api-frete-resumo");
    if (apiRes) {
      const sfTotal =
        Number(apiRes.ecommerce.sem_frete.liquido || 0) +
        Number(apiRes.direct.sem_frete.liquido || 0) +
        Number(apiRes.pronta_entrega.sem_frete.liquido || 0);
      const cfTotal =
        Number(apiRes.ecommerce.com_frete.liquido || 0) +
        Number(apiRes.direct.com_frete.liquido || 0) +
        Number(apiRes.pronta_entrega.com_frete.liquido || 0);
      freteDiv.style.display = "block";
      freteDiv.innerHTML =
        `<b>API Olist Vnda:</b> ${apiRes.qtd_pedidos_lidos || 0} pedido(s) analisado(s) em ${apiRes.paginas_consultadas || 1} página(s) • ` +
        `Critério aplicado: <b>${det.criterio_frete_usado === "com_frete" ? "Com Frete" : "Sem Frete"}</b> • ` +
        `Total Sem Frete: <b>${fmtBRL(sfTotal)}</b> | Total Com Frete: <b>${fmtBRL(cfTotal)}</b>`;
    } else {
      freteDiv.style.display = "none";
    }

    const detCanc = document.getElementById("vnda-det-cancelados");
    const tbCanc = document.getElementById("vnda-tbody-cancelados");
    const cancs = (apiRes && apiRes.cancelados_detalhe) || [];
    if (cancs.length) {
      detCanc.style.display = "block";
      document.getElementById("vnda-det-cancelados-sum").textContent =
        `🚫 Ver ${cancs.length} pedido(s) cancelado(s) apurado(s) na API Vnda no período`;
      tbCanc.innerHTML = cancs
        .map(
          (c) => `<tr>
            <td><b>${escHtml(c.code)}</b></td>
            <td>${escHtml(c.channel)}</td>
            <td>${escHtml(c.confirmed_at || "-")}</td>
            <td>${escHtml(c.canceled_at || "-")}</td>
            <td class="num">${fmtBRL(c.sem_frete)}</td>
            <td class="num">${fmtBRL(c.com_frete)}</td>
          </tr>`
        )
        .join("");
    } else {
      detCanc.style.display = "none";
      tbCanc.innerHTML = "";
    }

    const btnCp = document.getElementById("vnda-btn-lancar-cp");
    if (aud.titulo_id) {
      btnCp.textContent = "✅ Já Lançado no Contas a Pagar";
      btnCp.disabled = true;
    } else {
      btnCp.textContent =
        aud.status_auditoria === "DIVERGENTE"
          ? "⚠️ Lançar no CP (Mesmo Divergente)"
          : "✅ Lançar no Contas a Pagar";
      btnCp.disabled = false;
    }
  }

  async function executarAuditoria() {
    const nfInput = document.getElementById("vnda-inp-nfse");
    const descTxt = document.getElementById("vnda-inp-desc-texto").value.trim();
    if ((!nfInput.files || !nfInput.files.length) && !descTxt) {
      setStatusMsg("Selecione o PDF/XML da NFS-e da Olist Vnda ou cole o texto da Descrição do Serviço.", "aviso");
      return;
    }

    const btn = document.getElementById("vnda-btn-auditar");
    btn.disabled = true;
    setStatusMsg("Auditando NFS-e, boleto e consultando pedidos na API Olist Vnda...", "info");
    try {
      const fd = new FormData();
      if (nfInput.files && nfInput.files[0]) fd.append("nfse_arquivo", nfInput.files[0]);
      if (descTxt) fd.append("descricao_texto", descTxt);

      const bolInput = document.getElementById("vnda-inp-boleto");
      if (bolInput.files && bolInput.files[0]) fd.append("boleto_arquivo", bolInput.files[0]);

      const vBol = document.getElementById("vnda-inp-valor-boleto").value.trim();
      const vencBol = document.getElementById("vnda-inp-venc-boleto").value.trim();
      const linha = document.getElementById("vnda-inp-linha").value.trim();
      const pIni = document.getElementById("vnda-inp-per-ini").value.trim();
      const pFim = document.getElementById("vnda-inp-per-fim").value.trim();
      const frete = document.getElementById("vnda-inp-frete").value.trim();
      const consultarApi = document.getElementById("vnda-chk-consultar-api").checked;

      if (vBol) fd.append("valor_boleto_manual", vBol);
      if (vencBol) fd.append("dt_vencimento_manual", vencBol);
      if (linha) fd.append("linha_digitavel_manual", linha);
      if (pIni) fd.append("periodo_inicio", pIni);
      if (pFim) fd.append("periodo_fim", pFim);
      if (frete) fd.append("base_calculo_frete", frete);
      fd.append("consultar_api", consultarApi ? "true" : "false");

      const resp = await reqAuth(`${VNDA_API}/auditar`, { method: "POST", body: fd });
      const data = await resp.json().catch(() => ({}));
      if (!resp.ok) {
        setStatusMsg(data.detail || "Falha ao auditar NFS-e Olist Vnda.", "erro");
        return;
      }

      _atual = data.auditoria;
      renderizarDetalhe(_atual);
      await carregarHistorico();

      const st = _atual.status_auditoria;
      setStatusMsg(
        st === "DIVERGENTE"
          ? `Auditoria concluída: NFS-e ${_atual.numero_nfse} apresentou DIVERGÊNCIA — revise o quadro abaixo.`
          : `Auditoria concluída: NFS-e ${_atual.numero_nfse} — Status ${st}.`,
        st === "DIVERGENTE" ? "erro" : st === "ATENCAO" ? "aviso" : "ok"
      );
    } finally {
      btn.disabled = false;
    }
  }

  async function reconsultarAtual() {
    if (!_atual) return;
    setStatusMsg("Reconsultando pedidos na API Olist Vnda...", "info");
    const pIni = document.getElementById("vnda-inp-per-ini").value.trim() || _atual.periodo_inicio;
    const pFim = document.getElementById("vnda-inp-per-fim").value.trim() || _atual.periodo_fim;
    const frete = document.getElementById("vnda-inp-frete").value.trim() || null;

    const resp = await reqAuth(`${VNDA_API}/auditorias/${encodeURIComponent(_atual.id)}/reconsultar-api`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ periodo_inicio: pIni, periodo_fim: pFim, base_calculo_frete: frete }),
    });
    const data = await resp.json().catch(() => ({}));
    if (!resp.ok) {
      setStatusMsg(data.detail || "Falha ao reconsultar API Vnda.", "erro");
      return;
    }
    _atual = data.auditoria;
    renderizarDetalhe(_atual);
    await carregarHistorico();
    setStatusMsg("Cruzamento com a API Vnda atualizado.", _atual.status_auditoria === "DIVERGENTE" ? "erro" : "ok");
  }

  async function abrirRelatorioAtual() {
    if (!_atual) return;
    const resp = await reqAuth(`${VNDA_API}/auditorias/${encodeURIComponent(_atual.id)}/relatorio-html`);
    if (!resp.ok) {
      setStatusMsg("Falha ao gerar relatório de auditoria.", "erro");
      return;
    }
    const htmlStr = await resp.text();
    const w = window.open("", "_blank");
    if (w) {
      w.document.open();
      w.document.write(htmlStr);
      w.document.close();
    } else {
      const blob = new Blob([htmlStr], { type: "text/html;charset=utf-8" });
      const url = URL.createObjectURL(blob);
      window.open(url, "_blank");
    }
  }

  async function lancarAtualNoCp() {
    if (!_atual) return;
    let forcar = false;
    if (_atual.status_auditoria === "DIVERGENTE") {
      const ok = window.confirm(
        `A NFS-e ${_atual.numero_nfse} está marcada como DIVERGENTE.\n\nDeseja realmente lançar no Contas a Pagar mesmo com a divergência?`
      );
      if (!ok) return;
      forcar = true;
    }
    setStatusMsg("Lançando título no Contas a Pagar...", "info");
    const resp = await reqAuth(`${VNDA_API}/auditorias/${encodeURIComponent(_atual.id)}/lancar-cp`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        dt_vencimento: _atual.dt_vencimento_boleto || null,
        forcar_divergente: forcar,
      }),
    });
    const data = await resp.json().catch(() => ({}));
    if (!resp.ok) {
      setStatusMsg(data.detail || "Não foi possível lançar no Contas a Pagar.", "erro");
      return;
    }
    _atual = data.auditoria;
    renderizarDetalhe(_atual);
    await carregarHistorico();
    if (typeof window.carregarDadosIniciais === "function") {
      window.carregarDadosIniciais().catch(() => {});
    }
    setStatusMsg(`Título lançado no Contas a Pagar (ID: ${data.titulo_id}).`, "ok");
  }

  async function excluirAuditoria(id) {
    if (!window.confirm("Remover este registro de auditoria Olist Vnda do histórico?")) return;
    const resp = await reqAuth(`${VNDA_API}/auditorias/${encodeURIComponent(id)}`, { method: "DELETE" });
    if (!resp.ok) {
      setStatusMsg("Erro ao excluir auditoria.", "erro");
      return;
    }
    if (_atual && _atual.id === id) {
      _atual = null;
      document.getElementById("vnda-detalhe-painel").style.display = "none";
    }
    await carregarHistorico();
    setStatusMsg("Auditoria removida do histórico.", "info");
  }

  window.abrirModalVndaAuditoria = async function () {
    garantirModalDom();
    setStatusMsg("", "info");
    document.getElementById("modal-vnda-auditoria").classList.add("aberto");
    await Promise.all([carregarConfig(), carregarHistorico()]);
    if (_config && !_config.tem_token) {
      document.getElementById("vnda-card-config").style.display = "flex";
    }
  };

  window.fecharModalVndaAuditoria = function () {
    const el = document.getElementById("modal-vnda-auditoria");
    if (el) el.classList.remove("aberto");
  };
})();
