(function () {
  "use strict";

  const GNRE_API = "/api/v2/gnre";
  let _guias = [];
  let _resumo = {};
  let _filtroStatus = "TODOS";
  let _selecionadas = new Set();

  function escHtml(v) {
    return String(v == null ? "" : v)
      .replace(/&/g, "&amp;")
      .replace(/</g, "&lt;")
      .replace(/>/g, "&gt;")
      .replace(/"/g, "&quot;")
      .replace(/'/g, "&#39;");
  }

  function fmtBRL(v) {
    return Number(v || 0).toLocaleString("pt-BR", { style: "currency", currency: "BRL" });
  }

  function hojeISO() {
    return new Date().toISOString().slice(0, 10);
  }

  function diasAtrasISO(dias) {
    const d = new Date();
    d.setDate(d.getDate() - Number(dias || 0));
    return d.toISOString().slice(0, 10);
  }

  async function reqAuth(url, options) {
    if (typeof window.apiFetch === "function") {
      return window.apiFetch(url, options || {});
    }
    return fetch(url, Object.assign({ credentials: "include" }, options || {}));
  }

  function setStatusMsg(texto, tipo) {
    const el = document.getElementById("gnre-modal-feedback");
    if (!el) return;
    if (!texto) {
      el.style.display = "none";
      el.textContent = "";
      return;
    }
    const cores = {
      ok: { bg: "#ecfdf5", bd: "#86efac", fg: "#065f46" },
      erro: { bg: "#fef2f2", bd: "#fca5a5", fg: "#991b1b" },
      info: { bg: "#eff6ff", bd: "#93c5fd", fg: "#1e40af" },
    };
    const c = cores[tipo] || cores.info;
    el.style.display = "block";
    el.style.background = c.bg;
    el.style.borderColor = c.bd;
    el.style.color = c.fg;
    el.textContent = texto;
  }

  function garantirModalDom() {
    if (document.getElementById("modal-gnre-emissao")) return;

    const style = document.createElement("style");
    style.id = "gnre-module-styles";
    style.textContent = `
      #modal-gnre-emissao { display:none; position:fixed; inset:0; z-index:9999; background:rgba(15,23,42,.62); align-items:center; justify-content:center; padding:16px; }
      #modal-gnre-emissao.aberto { display:flex; }
      #modal-gnre-emissao .gnre-box { background:#fff; width:min(1180px, 98vw); max-height:92vh; border-radius:8px; box-shadow:0 24px 60px rgba(0,0,0,.35); display:flex; flex-direction:column; overflow:hidden; font-family:inherit; }
      #modal-gnre-emissao .gnre-head { background:linear-gradient(135deg,#0f766e,#0369a1); color:#fff; padding:12px 18px; display:flex; justify-content:space-between; align-items:center; gap:12px; }
      #modal-gnre-emissao .gnre-body { padding:14px 18px; overflow-y:auto; display:flex; flex-direction:column; gap:12px; background:#f8fafc; }
      #modal-gnre-emissao .gnre-kpis { display:grid; grid-template-columns:repeat(auto-fit,minmax(145px,1fr)); gap:8px; }
      #modal-gnre-emissao .gnre-kpi { background:#fff; border:1px solid #cbd5e1; border-radius:6px; padding:8px 10px; }
      #modal-gnre-emissao .gnre-kpi span { display:block; font-size:10px; font-weight:700; color:#64748b; text-transform:uppercase; }
      #modal-gnre-emissao .gnre-kpi strong { font-size:15px; color:#0f172a; }
      #modal-gnre-emissao .gnre-card { background:#fff; border:1px solid #cbd5e1; border-radius:6px; padding:10px 12px; display:flex; flex-wrap:wrap; gap:10px; align-items:flex-end; justify-content:space-between; }
      #modal-gnre-emissao .gnre-lbl { display:block; font-size:10px; font-weight:700; color:#475569; margin-bottom:3px; text-transform:uppercase; }
      #modal-gnre-emissao .gnre-inp { border:1px solid #cbd5e1; border-radius:4px; padding:5px 8px; font-size:12px; background:#fff; }
      #modal-gnre-emissao .gnre-btn { border:1px solid transparent; border-radius:4px; padding:6px 11px; font-size:11px; font-weight:700; cursor:pointer; display:inline-flex; align-items:center; gap:5px; }
      #modal-gnre-emissao .gnre-btn:disabled { opacity:.55; cursor:not-allowed; }
      #modal-gnre-emissao .gnre-tabs { display:flex; gap:6px; flex-wrap:wrap; }
      #modal-gnre-emissao .gnre-tab { background:#fff; border:1px solid #cbd5e1; border-radius:999px; padding:4px 11px; font-size:11px; font-weight:600; cursor:pointer; color:#334155; }
      #modal-gnre-emissao .gnre-tab.ativo { background:#0f766e; color:#fff; border-color:#0f766e; }
      #modal-gnre-emissao .gnre-tbl-wrap { background:#fff; border:1px solid #cbd5e1; border-radius:6px; overflow:auto; max-height:42vh; }
      #modal-gnre-emissao table { width:100%; border-collapse:collapse; font-size:11px; }
      #modal-gnre-emissao th { position:sticky; top:0; background:#f1f5f9; color:#334155; text-align:left; padding:7px 8px; border-bottom:1px solid #cbd5e1; font-weight:700; }
      #modal-gnre-emissao td { padding:6px 8px; border-bottom:1px solid #e2e8f0; vertical-align:middle; }
      #modal-gnre-emissao .badge { display:inline-block; padding:2px 6px; border-radius:4px; font-size:10px; font-weight:700; }
    `;
    document.head.appendChild(style);

    const wrap = document.createElement("div");
    wrap.id = "modal-gnre-emissao";
    wrap.innerHTML = `
      <div class="gnre-box" role="dialog" aria-modal="true" aria-label="Emissão de GNRE, DUA-ES e DARE-SP">
        <div class="gnre-head">
          <div>
            <div style="font-size:15px;font-weight:800;">🧾 Emissor de Guias Interestaduais — GNRE v2.00 • DUA-ES • Lote DARE-SP</div>
            <div style="font-size:11px;opacity:.9;">Extração de DIFAL/FCP via XML de NF-e, transmissão mTLS (Certificado A1) e lançamento automático no Contas a Pagar</div>
          </div>
          <button type="button" onclick="fecharModalGnreEmissao()" style="background:rgba(255,255,255,.18);color:#fff;border:none;border-radius:4px;padding:5px 10px;font-weight:700;cursor:pointer;">✕ Fechar</button>
        </div>

        <div class="gnre-body">
          <div class="gnre-kpis" id="gnre-kpis"></div>

          <div id="gnre-alerta-fluxo" style="display:none;background:#fffbeb;border:1px solid #fcd34d;color:#92400e;border-radius:6px;padding:8px 11px;font-size:11.5px;font-weight:600;align-items:center;justify-content:space-between;gap:8px;flex-wrap:wrap;"></div>

          <div id="gnre-modal-feedback" style="display:none;border:1px solid;border-radius:6px;padding:8px 11px;font-size:12px;font-weight:600;"></div>

          <div class="gnre-card">
            <div style="display:flex;gap:10px;flex-wrap:wrap;align-items:flex-end;">
              <div>
                <label class="gnre-lbl">1. Importar XML(s) ou .ZIP de NF-e (DIFAL/FCP)</label>
                <input type="file" id="gnre-input-nfes" accept=".xml,.zip" multiple class="gnre-inp">
              </div>
              <div>
                <label class="gnre-lbl">Vencimento / Pagamento</label>
                <input type="date" id="gnre-dt-vencimento" class="gnre-inp" value="${hojeISO()}">
              </div>
              <div>
                <label class="gnre-lbl">Ambiente Webservice</label>
                <select id="gnre-ambiente" class="gnre-inp">
                  <option value="PRODUCAO">Produção (Oficial)</option>
                  <option value="HOMOLOGACAO">Homologação (Teste)</option>
                </select>
              </div>
              <button type="button" id="gnre-btn-importar" class="gnre-btn" style="background:#0284c7;color:#fff;">📥 Carregar NF-es</button>
            </div>
            <div style="display:flex;flex-direction:column;gap:4px;">
              <label style="display:flex;align-items:center;gap:6px;font-size:11px;font-weight:600;color:#1e293b;cursor:pointer;">
                <input type="checkbox" id="gnre-chk-lancar-auto" checked>
                Lançar automaticamente no Contas a Pagar após emissão/retorno
              </label>
              <label style="display:flex;align-items:center;gap:6px;font-size:11px;font-weight:600;color:#0f766e;cursor:pointer;">
                <input type="checkbox" id="gnre-chk-baixar-pacote" checked>
                Gerar e baixar automaticamente o Pacote Guias + NFs (.ZIP) após emissão / retorno SP
              </label>
            </div>
          </div>

          <div class="gnre-card" style="background:#f0fdfa;border-color:#99f6e4;flex-direction:column;align-items:stretch;">
            <div style="display:flex;gap:10px;flex-wrap:wrap;align-items:flex-end;justify-content:space-between;">
              <div style="display:flex;gap:8px;flex-wrap:wrap;align-items:flex-end;">
                <div>
                  <label class="gnre-lbl" style="color:#0f766e;">2. Linx Microvix B2C — Data Inicial</label>
                  <input type="date" id="gnre-b2c-dt-ini" class="gnre-inp" value="${diasAtrasISO(3)}">
                </div>
                <div>
                  <label class="gnre-lbl" style="color:#0f766e;">Data Final</label>
                  <input type="date" id="gnre-b2c-dt-fim" class="gnre-inp" value="${hojeISO()}">
                </div>
                <div>
                  <label class="gnre-lbl" style="color:#0f766e;">Somente NFs (opcional)</label>
                  <input type="text" id="gnre-b2c-nfs-filtro" class="gnre-inp" placeholder="Ex: 53336, 53500" style="width:155px;">
                </div>
                <button type="button" id="gnre-btn-b2c-sync" class="gnre-btn" style="background:#0f766e;color:#fff;">🔄 Buscar NF-es Linx B2C</button>
                <button type="button" id="gnre-btn-b2c-pdf-aberto" class="gnre-btn" style="background:#0369a1;color:#fff;" title="Leia o PDF 'Pesquisa de contas a pagar' (Em Aberto) do Microvix para buscar SOMENTE as NFs em aberto sem risco de trazer notas já pagas">📋 Buscar pelo PDF Em Aberto (Microvix)</button>
                <input type="file" id="gnre-input-b2c-pdf-aberto" accept=".pdf" style="display:none;">
                <button type="button" id="gnre-btn-b2c-config-toggle" class="gnre-btn" style="background:#fff;border-color:#0f766e;color:#0f766e;">⚙️ Config. Linx B2C</button>
              </div>
              <div id="gnre-b2c-status-badge" style="font-size:11px;color:#115e59;font-weight:600;">Credenciais B2C: não configuradas</div>
            </div>

            <div id="gnre-b2c-config-painel" style="display:none;margin-top:8px;padding-top:10px;border-top:1px dashed #5eead4;gap:8px;flex-wrap:wrap;align-items:flex-end;">
              <div>
                <label class="gnre-lbl">Usuário WebAPI</label>
                <input type="text" id="gnre-b2c-user" class="gnre-inp" value="linx_b2c" placeholder="linx_b2c" style="width:130px;">
              </div>
              <div>
                <label class="gnre-lbl">Senha WebAPI</label>
                <input type="password" id="gnre-b2c-pass" class="gnre-inp" placeholder="Deixe vazio p/ manter" style="width:165px;">
              </div>
              <div>
                <label class="gnre-lbl">Chave de Integração (Key)</label>
                <input type="text" id="gnre-b2c-chave" class="gnre-inp" placeholder="GUID / Chave Microvix" style="width:240px;">
              </div>
              <div>
                <label class="gnre-lbl">CNPJ Empresa (Microvix)</label>
                <input type="text" id="gnre-b2c-cnpj" class="gnre-inp" placeholder="Somente números" style="width:155px;">
              </div>
              <button type="button" id="gnre-btn-b2c-salvar" class="gnre-btn" style="background:#0369a1;color:#fff;">💾 Salvar Credenciais</button>
            </div>
          </div>

          <div class="gnre-card" style="background:#f1f5f9;">
            <div style="display:flex;gap:8px;flex-wrap:wrap;align-items:center;">
              <button type="button" id="gnre-btn-emitir" class="gnre-btn" style="background:#0f766e;color:#fff;">⚡ Emitir Selecionadas (GNRE / DUA-ES)</button>
              <button type="button" id="gnre-btn-consultar-proc" class="gnre-btn" style="background:#2563eb;color:#fff;display:none;" title="Consulta na SEFAZ-PE os recibos que ficaram em processamento sem duplicar guias">🔍 Consultar Processando SEFAZ</button>
              <button type="button" id="gnre-btn-lote-sp" class="gnre-btn" style="background:#7c3aed;color:#fff;">📄 Baixar Lote XML SP</button>
              <button type="button" id="gnre-btn-retorno-sp" class="gnre-btn" style="background:#b45309;color:#fff;">📎 Importar Retorno DARE-SP (.zip / .pdf)</button>
              <input type="file" id="gnre-input-retorno-sp" accept=".zip,.pdf" style="display:none;">
              <button type="button" id="gnre-btn-pacote-zip" class="gnre-btn" style="background:#0369a1;color:#fff;" title="Baixar .ZIP com Excel Guias × NFs, Capa Imprimível, PDF Unificado e Guias Individuais">📦 Pacote Guias + NFs (.ZIP)</button>
              <button type="button" id="gnre-btn-relacao-pdf" class="gnre-btn" style="background:#0f172a;color:#fff;" title="Abrir Relação Completa Guias × NFs e Espelhos pronta para Imprimir/PDF">🖨️ Relação Guias × NFs (PDF)</button>
              <button type="button" id="gnre-btn-atualizar" class="gnre-btn" style="background:#fff;border-color:#cbd5e1;color:#334155;">🔄 Atualizar</button>
            </div>
            <div class="gnre-tabs" id="gnre-tabs">
              <button type="button" class="gnre-tab ativo" data-filtro="TODOS">Todas</button>
              <button type="button" class="gnre-tab" data-filtro="PENDENTES">Pendentes / SP</button>
              <button type="button" class="gnre-tab" data-filtro="PROCESSANDO">⏳ Processando SEFAZ</button>
              <button type="button" class="gnre-tab" data-filtro="EMITIDA">Emitidas</button>
              <button type="button" class="gnre-tab" data-filtro="LANCADO">Lançadas no CP</button>
              <button type="button" class="gnre-tab" data-filtro="ERRO">Erros</button>
            </div>
          </div>

          <div class="gnre-tbl-wrap">
            <table>
              <thead>
                <tr>
                  <th style="width:28px;"><input type="checkbox" id="gnre-chk-todas" title="Selecionar todas visíveis"></th>
                  <th>NF-e</th>
                  <th>UF / Guia</th>
                  <th>Destinatário / IBGE</th>
                  <th>DIFAL / FCP</th>
                  <th>Total</th>
                  <th>Vencimento</th>
                  <th>Status &amp; Retorno SEFAZ</th>
                  <th>Código de Barras / Controle</th>
                  <th style="text-align:right;">Ações</th>
                </tr>
              </thead>
              <tbody id="gnre-tbody"></tbody>
            </table>
          </div>
        </div>
      </div>
    `;
    document.body.appendChild(wrap);

    wrap.addEventListener("click", function (ev) {
      if (ev.target === wrap) fecharModalGnreEmissao();
    });
    document.addEventListener("keydown", function (ev) {
      if (ev.key === "Escape" && wrap.classList.contains("aberto")) {
        fecharModalGnreEmissao();
      }
    });

    document.getElementById("gnre-btn-importar").addEventListener("click", importarNfes);
    document.getElementById("gnre-btn-b2c-sync").addEventListener("click", sincronizarMicrovixB2C);
    document.getElementById("gnre-btn-b2c-pdf-aberto").addEventListener("click", function () {
      document.getElementById("gnre-input-b2c-pdf-aberto").click();
    });
    document.getElementById("gnre-input-b2c-pdf-aberto").addEventListener("change", sincronizarMicrovixPdfAberto);
    document.getElementById("gnre-btn-b2c-config-toggle").addEventListener("click", function () {
      const p = document.getElementById("gnre-b2c-config-painel");
      if (p) p.style.display = p.style.display === "none" ? "flex" : "none";
    });
    document.getElementById("gnre-btn-b2c-salvar").addEventListener("click", salvarConfigMicrovixB2C);
    document.getElementById("gnre-btn-emitir").addEventListener("click", emitirSelecionadas);
    document.getElementById("gnre-btn-consultar-proc").addEventListener("click", consultarProcessandoSefaz);
    document.getElementById("gnre-btn-lote-sp").addEventListener("click", baixarLoteSpXml);
    document.getElementById("gnre-btn-retorno-sp").addEventListener("click", function () {
      document.getElementById("gnre-input-retorno-sp").click();
    });
    document.getElementById("gnre-input-retorno-sp").addEventListener("change", importarRetornoSp);
    document.getElementById("gnre-btn-pacote-zip").addEventListener("click", function () {
      baixarPacoteGuiasNfs("zip");
    });
    document.getElementById("gnre-btn-relacao-pdf").addEventListener("click", function () {
      baixarPacoteGuiasNfs("html");
    });
    document.getElementById("gnre-btn-atualizar").addEventListener("click", carregarGuias);
    document.getElementById("gnre-chk-todas").addEventListener("change", function (ev) {
      const visiveis = filtrarLista();
      if (ev.target.checked) {
        visiveis.forEach((g) => _selecionadas.add(g.id));
      } else {
        visiveis.forEach((g) => _selecionadas.delete(g.id));
      }
      renderTabela();
    });
    document.getElementById("gnre-tabs").addEventListener("click", function (ev) {
      const btn = ev.target.closest(".gnre-tab");
      if (!btn) return;
      _filtroStatus = btn.getAttribute("data-filtro") || "TODOS";
      document.querySelectorAll("#gnre-tabs .gnre-tab").forEach((b) => {
        b.classList.toggle("ativo", b === btn);
      });
      renderTabela();
    });
  }

  function filtrarLista() {
    if (_filtroStatus === "TODOS") return _guias;
    if (_filtroStatus === "PENDENTES") {
      return _guias.filter((g) => ["PENDENTE_EMISSAO", "AGUARDANDO_DARE_SP", "PROCESSANDO"].includes(g.status));
    }
    if (_filtroStatus === "EMITIDA") {
      return _guias.filter((g) => ["EMITIDA", "LANCADO"].includes(g.status));
    }
    return _guias.filter((g) => g.status === _filtroStatus);
  }

  function badgeStatus(st) {
    const mapa = {
      PENDENTE_EMISSAO: { bg: "#fef3c7", fg: "#92400e", txt: "Pendente Emissão" },
      AGUARDANDO_DARE_SP: { bg: "#ede9fe", fg: "#5b21b6", txt: "Aguardando DARE-SP" },
      PROCESSANDO: { bg: "#dbeafe", fg: "#1e40af", txt: "Processando SEFAZ" },
      EMITIDA: { bg: "#d1fae5", fg: "#065f46", txt: "Emitida (Pronta p/ CP)" },
      LANCADO: { bg: "#dcfce7", fg: "#166534", txt: "Lançada no CP" },
      ERRO: { bg: "#fee2e2", fg: "#991b1b", txt: "Erro / Rejeição" },
    };
    const m = mapa[st] || { bg: "#e2e8f0", fg: "#334155", txt: st };
    return `<span class="badge" style="background:${m.bg};color:${m.fg};">${escHtml(m.txt)}</span>`;
  }

  function renderKpis() {
    const el = document.getElementById("gnre-kpis");
    if (!el) return;
    const totalEmitidas = Number(_resumo.emitidas || 0) + Number(_resumo.lancadas || 0);
    el.innerHTML = `
      <div class="gnre-kpi"><span>Total Importadas</span><strong>${Number(_resumo.total_guias || 0)}</strong></div>
      <div class="gnre-kpi"><span>Pendentes / SP</span><strong style="color:#b45309;">${Number(_resumo.pendentes || 0)}</strong></div>
      <div class="gnre-kpi"><span>Emitidas</span><strong style="color:#0f766e;">${totalEmitidas}</strong></div>
      <div class="gnre-kpi"><span>Lançadas no CP</span><strong style="color:#166534;">${Number(_resumo.lancadas || 0)}</strong></div>
      <div class="gnre-kpi"><span>Valor Total DIFAL/FCP</span><strong>${fmtBRL(_resumo.valor_total || 0)}</strong></div>
    `;

    const btnProc = document.getElementById("gnre-btn-consultar-proc");
    const qtdProc = _guias.filter((g) => g.status === "PROCESSANDO" && g.recibo_lote).length;
    if (btnProc) {
      if (qtdProc > 0) {
        btnProc.style.display = "inline-flex";
        btnProc.textContent = `🔍 Consultar Processando (${qtdProc})`;
      } else {
        btnProc.style.display = "none";
      }
    }

    const qtdPendSefaz = _guias.filter((g) => g.status === "PENDENTE_EMISSAO" && g.uf_favorecida !== "SP").length;
    const qtdSp = _guias.filter((g) => (g.status === "PENDENTE_EMISSAO" || g.status === "AGUARDANDO_DARE_SP") && g.uf_favorecida === "SP").length;
    const btnEmitir = document.getElementById("gnre-btn-emitir");
    if (btnEmitir) {
      btnEmitir.textContent = qtdPendSefaz > 0
        ? `⚡ Emitir Pendentes na SEFAZ (${qtdPendSefaz})`
        : "⚡ Emitir Selecionadas (GNRE / DUA-ES)";
    }
    const alertaFluxo = document.getElementById("gnre-alerta-fluxo");
    if (alertaFluxo) {
      const msgs = [];
      if (qtdPendSefaz > 0) msgs.push(`${qtdPendSefaz} guia(s) em Pendente Emissão (clique em "⚡ Emitir Pendentes na SEFAZ" para gerar o código de barras)`);
      if (qtdProc > 0) msgs.push(`${qtdProc} aguardando retorno na SEFAZ-PE (clique em "🔍 Consultar Processando")`);
      if (qtdSp > 0) msgs.push(`${qtdSp} de SP (use "📄 Baixar Lote XML SP" → portal DARE-SP → "📎 Importar Retorno DARE-SP")`);
      if (msgs.length) {
        alertaFluxo.style.display = "flex";
        alertaFluxo.innerHTML = `<span>⚠️ <strong>Pendência para imprimir com código de barras:</strong> ${escHtml(msgs.join(" • "))}.</span>`
          + (qtdPendSefaz > 0 ? `<button type="button" id="gnre-btn-emitir-atalho" class="gnre-btn" style="background:#0f766e;color:#fff;padding:4px 10px;">⚡ Emitir ${qtdPendSefaz} Agora</button>` : "");
        const bAt = document.getElementById("gnre-btn-emitir-atalho");
        if (bAt) {
          bAt.onclick = () => {
            _guias.filter((g) => g.status === "PENDENTE_EMISSAO" && g.uf_favorecida !== "SP").forEach((g) => _selecionadas.add(g.id));
            renderTabela();
            emitirSelecionadas();
          };
        }
      } else {
        alertaFluxo.style.display = "none";
        alertaFluxo.innerHTML = "";
      }
    }
  }

  function renderTabela() {
    const tbody = document.getElementById("gnre-tbody");
    if (!tbody) return;
    const lista = filtrarLista();
    if (!lista.length) {
      tbody.innerHTML = `<tr><td colspan="10" style="text-align:center;padding:24px;color:#64748b;">Nenhuma guia neste filtro. Importe arquivos .xml ou .zip de NF-e acima.</td></tr>`;
      return;
    }

    tbody.innerHTML = lista
      .map((g) => {
        const chk = _selecionadas.has(g.id) ? "checked" : "";
        const ufCor = g.uf_favorecida === "SP" ? "#7c3aed" : g.uf_favorecida === "ES" ? "#0369a1" : "#0f766e";
        const barInfo = g.linha_digitavel || g.codigo_barras || g.numero_controle || "-";
        const acoes = [];
        if (g.tem_documento) {
          acoes.push(`<button type="button" class="gnre-btn" data-acao="par" data-id="${escHtml(g.id)}" style="background:#f0fdfa;border-color:#0f766e;color:#0f766e;padding:4px 7px;" title="Abrir Guia + DANFE juntos para imprimir">📑 Guia+NF</button>`);
          acoes.push(`<button type="button" class="gnre-btn" data-acao="doc" data-id="${escHtml(g.id)}" style="background:#e0f2fe;color:#0369a1;padding:4px 7px;" title="Abrir PDF ou Espelho">🖨️ Guia</button>`);
        }
        acoes.push(`<button type="button" class="gnre-btn" data-acao="nfe" data-id="${escHtml(g.id)}" style="background:#f1f5f9;border-color:#cbd5e1;color:#0f172a;padding:4px 7px;" title="Abrir DANFE / NF-e relacionada">📄 NF-e</button>`);
        if (g.status !== "LANCADO" && (g.codigo_barras || g.status === "EMITIDA")) {
          acoes.push(`<button type="button" class="gnre-btn" data-acao="lancar" data-id="${escHtml(g.id)}" style="background:#dcfce7;color:#166534;padding:4px 7px;" title="Lançar no Contas a Pagar">💸 Lançar</button>`);
        }
        if (g.status !== "LANCADO") {
          acoes.push(`<button type="button" class="gnre-btn" data-acao="excluir" data-id="${escHtml(g.id)}" style="background:#fee2e2;color:#991b1b;padding:4px 7px;" title="Remover guia">🗑️</button>`);
        }
        return `
          <tr>
            <td><input type="checkbox" class="gnre-row-chk" data-id="${escHtml(g.id)}" ${chk}></td>
            <td><strong>${escHtml(g.numero_nf)}</strong><div style="color:#64748b;font-size:10px;">${escHtml(g.data_emissao_nf || "")}</div></td>
            <td>
              <span class="badge" style="background:${ufCor};color:#fff;">${escHtml(g.uf_favorecida)}</span>
              <div style="font-size:10px;color:#475569;margin-top:2px;">${escHtml(g.tipo_guia)}</div>
            </td>
            <td>
              <div style="max-width:190px;white-space:nowrap;overflow:hidden;text-overflow:ellipsis;" title="${escHtml(g.dest_nome || "")}">${escHtml(g.dest_nome || "-")}</div>
              <div style="font-size:10px;color:#64748b;">${escHtml(g.dest_municipio || "")} ${g.dest_ibge ? "• " + escHtml(g.dest_ibge) : ""}</div>
            </td>
            <td>
              <div>DIFAL: ${fmtBRL(g.valor_difal)}</div>
              <div style="font-size:10px;color:#64748b;">FCP: ${fmtBRL(g.valor_fcp)}</div>
            </td>
            <td><strong>${fmtBRL(g.valor_total)}</strong></td>
            <td>${escHtml(g.dt_vencimento || "-")}</td>
            <td>
              ${badgeStatus(g.status)}
              ${g.mensagem_sefaz ? `<div style="font-size:10px;color:#475569;max-width:210px;margin-top:2px;">${escHtml(g.mensagem_sefaz)}</div>` : ""}
            </td>
            <td style="font-family:monospace;font-size:10px;max-width:170px;word-break:break-all;">${escHtml(barInfo)}</td>
            <td style="text-align:right;white-space:nowrap;">${acoes.join(" ")}</td>
          </tr>
        `;
      })
      .join("");

    tbody.querySelectorAll(".gnre-row-chk").forEach((el) => {
      el.addEventListener("change", function () {
        const id = el.getAttribute("data-id");
        if (el.checked) _selecionadas.add(id);
        else _selecionadas.delete(id);
      });
    });

    tbody.querySelectorAll("button[data-acao]").forEach((btn) => {
      btn.addEventListener("click", function () {
        const acao = btn.getAttribute("data-acao");
        const id = btn.getAttribute("data-id");
        if (acao === "doc") abrirDocumentoGuia(id);
        else if (acao === "par") abrirParGuiaDanfe(id);
        else if (acao === "nfe") abrirNfeGuia(id);
        else if (acao === "lancar") lancarGuiaIndividual(id);
        else if (acao === "excluir") excluirGuia(id);
      });
    });
  }

  async function carregarGuias() {
    try {
      const resp = await reqAuth(`${GNRE_API}/guias`);
      if (!resp.ok) {
        const err = await resp.json().catch(() => ({}));
        throw new Error(err.detail || `Erro HTTP ${resp.status}`);
      }
      const data = await resp.json();
      _guias = data.guias || [];
      _resumo = data.resumo || {};
      renderKpis();
      renderTabela();
    } catch (e) {
      setStatusMsg(`Falha ao carregar guias: ${e.message}`, "erro");
    }
  }

  async function importarNfes() {
    const input = document.getElementById("gnre-input-nfes");
    if (!input || !input.files || !input.files.length) {
      setStatusMsg("Selecione ao menos um arquivo .xml ou .zip de NF-e.", "erro");
      return;
    }
    const fd = new FormData();
    Array.from(input.files).forEach((f) => fd.append("arquivos", f));
    const dtVenc = document.getElementById("gnre-dt-vencimento").value;
    if (dtVenc) fd.append("dt_vencimento", dtVenc);

    setStatusMsg("Lendo XMLs e extraindo DIFAL / FCP...", "info");
    try {
      const resp = await reqAuth(`${GNRE_API}/importar-nfe`, { method: "POST", body: fd });
      const data = await resp.json().catch(() => ({}));
      if (!resp.ok) throw new Error(data.detail || `Erro HTTP ${resp.status}`);

      (data.importadas || []).forEach((g) => _selecionadas.add(g.id));
      input.value = "";
      const msgs = [`${(data.importadas || []).length} guia(s) carregada(s).`];
      if ((data.ignoradas || []).length) msgs.push(`${data.ignoradas.length} já emitida(s)/ignorada(s).`);
      if ((data.erros || []).length) msgs.push(`${data.erros.length} rejeitada(s): ${data.erros[0].erro}`);
      setStatusMsg(msgs.join(" "), (data.erros || []).length && !(data.importadas || []).length ? "erro" : "ok");
      await carregarGuias();
    } catch (e) {
      setStatusMsg(`Erro na importação: ${e.message}`, "erro");
    }
  }

  function _montarLotesEmissao(ids) {
    const porId = new Map(_guias.map((g) => [String(g.id), g]));
    const buckets = new Map();
    for (const rawId of ids) {
      const g = porId.get(String(rawId));
      if (!g) {
        if (!buckets.has("OUTROS")) buckets.set("OUTROS", []);
        buckets.get("OUTROS").push(rawId);
        continue;
      }
      if (g.status === "LANCADO" || g.status === "EMITIDA") continue;
      const uf = String(g.uf_favorecida || "OUTROS").toUpperCase();
      if (!buckets.has(uf)) buckets.set(uf, []);
      buckets.get(uf).push(g.id);
    }

    const lotes = [];
    for (const [uf, ufIds] of buckets.entries()) {
      const tamMax = uf === "ES" ? 4 : (uf === "SP" ? 50 : 25);
      for (let i = 0; i < ufIds.length; i += tamMax) {
        const fatia = ufIds.slice(i, i + tamMax);
        lotes.push({ uf, ids: fatia });
      }
    }
    return lotes;
  }

  async function _lerJsonSeguro(resp) {
    const txt = await resp.text().catch(() => "");
    let data = {};
    try {
      data = txt ? JSON.parse(txt) : {};
    } catch (_) {
      data = {};
    }
    if (!resp.ok) {
      const detalhe =
        data.detail ||
        (resp.status === 502 || resp.status === 504
          ? `Erro HTTP ${resp.status} (instabilidade/timeout na comunicação com a SEFAZ — tente consultar processando)`
          : `Erro HTTP ${resp.status}`);
      const err = new Error(detalhe);
      err.status = resp.status;
      throw err;
    }
    return data;
  }

  async function _posRetornoLotes(emitidasTotais, lancarAuto, tituloZip) {
    const qtdOk = emitidasTotais.length;
    await carregarGuias();
    if (qtdOk && lancarAuto && typeof window.carregarDadosIniciais === "function") {
      await window.carregarDadosIniciais();
    }
    const baixarAuto = document.getElementById("gnre-chk-baixar-pacote")?.checked;
    if (qtdOk > 0 && baixarAuto) {
      const idsOk = emitidasTotais.map((g) => g.id).filter(Boolean);
      await baixarPacoteGuiasNfs("zip", idsOk, tituloZip);
    }
  }

  async function emitirSelecionadas() {
    let ids = Array.from(_selecionadas);
    if (!ids.length) {
      ids = _guias
        .filter((g) => ["PENDENTE_EMISSAO", "ERRO", "PROCESSANDO"].includes(g.status))
        .map((g) => g.id);
    }
    if (!ids.length) {
      setStatusMsg("Selecione ao menos uma guia pendente para transmitir à SEFAZ.", "erro");
      return;
    }

    const lotes = _montarLotesEmissao(ids);
    if (!lotes.length) {
      setStatusMsg("As guias selecionadas já foram emitidas.", "info");
      return;
    }

    const ambiente = document.getElementById("gnre-ambiente").value || "PRODUCAO";
    const dtVenc = document.getElementById("gnre-dt-vencimento").value || hojeISO();
    const lancarAuto = document.getElementById("gnre-chk-lancar-auto").checked;

    const btn = document.getElementById("gnre-btn-emitir");
    btn.disabled = true;

    const emitidasTotais = [];
    const errosTotais = [];
    const avisosTotais = [];

    try {
      for (let i = 0; i < lotes.length; i++) {
        const lote = lotes[i];
        setStatusMsg(
          `Transmitindo lote ${i + 1}/${lotes.length} (UF ${lote.uf} • ${lote.ids.length} guia(s)) com Certificado A1 (${ambiente})...`,
          "info"
        );
        try {
          const resp = await reqAuth(`${GNRE_API}/emitir`, {
            method: "POST",
            headers: { "Content-Type": "application/json" },
            body: JSON.stringify({
              guia_ids: lote.ids,
              ambiente: ambiente,
              dt_vencimento: dtVenc,
              dt_pagamento: dtVenc,
              lancar_automatico: lancarAuto,
            }),
          });
          const data = await _lerJsonSeguro(resp);
          emitidasTotais.push(...(data.emitidas || []));
          errosTotais.push(...(data.erros || []));
          avisosTotais.push(...(data.avisos || []));
        } catch (loteErr) {
          const msg = loteErr?.message || "Falha na transmissão do lote";
          if (loteErr?.status === 400 && /certificado/i.test(msg)) {
            throw loteErr;
          }
          errosTotais.push({ uf: lote.uf, erro: `${lote.uf}: ${msg}` });
        }
      }

      const qtdOk = emitidasTotais.length;
      const qtdErr = errosTotais.length;
      const qtdAv = avisosTotais.length;
      const partes = [`${qtdOk} emitida(s)`];
      if (qtdAv) partes.push(`${qtdAv} em fluxo SP / processamento`);
      if (qtdErr) partes.push(`${qtdErr} com erro (${errosTotais[0].erro})`);
      setStatusMsg(`Retorno SEFAZ: ${partes.join(" • ")}.`, qtdErr && !qtdOk ? "erro" : (qtdOk ? "ok" : "info"));

      await _posRetornoLotes(emitidasTotais, lancarAuto, "Lote Emissão GNRE / DUA-ES");
    } catch (e) {
      setStatusMsg(`Falha ao emitir: ${e.message}`, "erro");
      await carregarGuias().catch(() => {});
    } finally {
      btn.disabled = false;
    }
  }

  async function consultarProcessandoSefaz() {
    const idsSel = Array.from(_selecionadas).filter((id) => {
      const g = _guias.find((x) => x.id === id);
      return g && g.status === "PROCESSANDO" && g.recibo_lote;
    });
    const baseGuias = idsSel.length
      ? idsSel.map((id) => _guias.find((x) => x.id === id)).filter(Boolean)
      : _guias.filter((x) => x.status === "PROCESSANDO" && x.recibo_lote);

    const porRecibo = new Map();
    for (const g of baseGuias) {
      const rec = String(g.recibo_lote || "");
      if (!porRecibo.has(rec)) porRecibo.set(rec, []);
      porRecibo.get(rec).push(g.id);
    }

    const gruposIds = [];
    const reciboLists = Array.from(porRecibo.values());
    for (let i = 0; i < reciboLists.length; i += 2) {
      gruposIds.push(reciboLists.slice(i, i + 2).flat());
    }
    if (!gruposIds.length) {
      gruposIds.push(idsSel);
    }

    const lancarAuto = document.getElementById("gnre-chk-lancar-auto").checked;
    const btn = document.getElementById("gnre-btn-consultar-proc");
    if (btn) btn.disabled = true;

    const emitidasTotais = [];
    const errosTotais = [];
    const procTotais = [];
    let recibosConsultados = 0;

    try {
      for (let i = 0; i < gruposIds.length; i++) {
        setStatusMsg(
          `Consultando recibos em processamento na SEFAZ-PE (${i + 1}/${gruposIds.length})...`,
          "info"
        );
        const resp = await reqAuth(`${GNRE_API}/consultar-processando`, {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({
            guia_ids: gruposIds[i],
            lancar_automatico: lancarAuto,
          }),
        });
        const data = await _lerJsonSeguro(resp);
        emitidasTotais.push(...(data.emitidas || []));
        errosTotais.push(...(data.erros || []));
        procTotais.push(...(data.ainda_processando || []));
        recibosConsultados += Number(data.recibos_consultados || 0);
      }

      const qtdOk = emitidasTotais.length;
      const qtdProc = procTotais.length;
      const qtdErr = errosTotais.length;
      const partes = [`${qtdOk} emitida(s)`];
      if (qtdProc) partes.push(`${qtdProc} ainda processando na SEFAZ`);
      if (qtdErr) partes.push(`${qtdErr} com erro (${errosTotais[0].erro})`);
      setStatusMsg(
        `Retorno da consulta SEFAZ (${recibosConsultados} lote(s)): ${partes.join(" • ")}.`,
        qtdErr && !qtdOk ? "erro" : (qtdOk ? "ok" : "info")
      );

      await _posRetornoLotes(emitidasTotais, lancarAuto, "Lote GNRE Consultado SEFAZ");
    } catch (e) {
      setStatusMsg(`Falha ao consultar lotes em processamento: ${e.message}`, "erro");
      await carregarGuias().catch(() => {});
    } finally {
      if (btn) btn.disabled = false;
    }
  }

  async function baixarLoteSpXml() {
    const dtVenc = document.getElementById("gnre-dt-vencimento").value || hojeISO();
    const spSelecionadas = Array.from(_selecionadas).filter((id) => {
      const g = _guias.find((x) => x.id === id);
      return g && g.uf_favorecida === "SP";
    });

    setStatusMsg("Gerando arquivo LOTE_SP_GNRE.xml...", "info");
    try {
      const resp = await reqAuth(`${GNRE_API}/lote-sp-xml`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          guia_ids: spSelecionadas,
          dt_vencimento: dtVenc,
          dt_pagamento: dtVenc,
        }),
      });
      if (!resp.ok) {
        const err = await resp.json().catch(() => ({}));
        throw new Error(err.detail || `Erro HTTP ${resp.status}`);
      }
      const blob = await resp.blob();
      const url = URL.createObjectURL(blob);
      const a = document.createElement("a");
      a.href = url;
      a.download = `LOTE_SP_GNRE_${dtVenc}.xml`;
      document.body.appendChild(a);
      a.click();
      a.remove();
      setTimeout(() => URL.revokeObjectURL(url), 4000);
      setStatusMsg("XML de Lote São Paulo baixado! Suba no portal DARE-SP e depois importe o retorno .zip/.pdf aqui.", "ok");
    } catch (e) {
      setStatusMsg(`Erro ao gerar Lote SP: ${e.message}`, "erro");
    }
  }

  async function importarRetornoSp(ev) {
    const input = ev.target;
    if (!input.files || !input.files.length) return;
    const fd = new FormData();
    fd.append("arquivo", input.files[0]);
    fd.append("lancar_automatico", document.getElementById("gnre-chk-lancar-auto").checked ? "true" : "false");

    setStatusMsg("Lendo retorno DARE-SP (.zip / .pdf) e vinculando códigos de barras...", "info");
    try {
      const resp = await reqAuth(`${GNRE_API}/importar-retorno-sp`, { method: "POST", body: fd });
      const data = await resp.json().catch(() => ({}));
      if (!resp.ok) throw new Error(data.detail || `Erro HTTP ${resp.status}`);

      const vinc = (data.vinculadas || []).length;
      const nEncLista = data.nao_encontradas || [];
      const nEnc = nEncLista.length;
      const detalheNEnc = nEnc
        ? " (" + nEncLista.slice(0, 5).map((x) => `${x.arquivo || "PDF"}${x.nota_fiscal ? " NF " + x.nota_fiscal : ""}${x.valor ? " R$ " + Number(x.valor).toFixed(2) : ""}`).join("; ") + (nEnc > 5 ? "..." : "") + ")"
        : "";
      setStatusMsg(
        `Retorno DARE-SP processado: ${vinc} guia(s) vinculada(s) e pronta(s)${nEnc ? `, ${nEnc} sem NF correspondente${detalheNEnc}` : ""}.`,
        vinc ? "ok" : "erro"
      );
      await carregarGuias();
      if (vinc && document.getElementById("gnre-chk-lancar-auto").checked && typeof window.carregarDadosIniciais === "function") {
        await window.carregarDadosIniciais();
      }
      if (vinc > 0 && document.getElementById("gnre-chk-baixar-pacote")?.checked) {
        const idsSp = (data.vinculadas || []).map((g) => g.id).filter(Boolean);
        await baixarPacoteGuiasNfs("zip", idsSp, "Lote Retorno DARE-SP", "Pacote_DARE_SP_NFs");
      }
    } catch (e) {
      setStatusMsg(`Erro no retorno DARE-SP: ${e.message}`, "erro");
    } finally {
      input.value = "";
    }
  }

  async function baixarPacoteGuiasNfs(formato = "zip", idsOverride = null, tituloLote = "", prefixoArquivo = "") {
    const manualClick = !(Array.isArray(idsOverride) && idsOverride.length);
    let ids = manualClick ? Array.from(_selecionadas) : idsOverride;
    if (!ids.length) {
      ids = _guias.filter((g) => ["EMITIDA", "LANCADO"].includes(g.status)).map((g) => g.id);
    }
    if (!ids.length) {
      setStatusMsg("Nenhuma guia emitida/vinculada disponível para gerar o pacote Guias + NFs.", "erro");
      return;
    }

    let avisoIgnoradas = "";
    if (manualClick && _guias.length) {
      const mapaGuias = new Map(_guias.map((g) => [g.id, g]));
      const idsEmitidas = ids.filter((id) => {
        const g = mapaGuias.get(id);
        return g && (["EMITIDA", "LANCADO"].includes(g.status) || Boolean(g.codigo_barras || g.linha_digitavel));
      });
      const qtdPendentesSel = ids.length - idsEmitidas.length;
      if (idsEmitidas.length === 0 && qtdPendentesSel > 0) {
        const pendSefaz = ids.filter((id) => {
          const g = mapaGuias.get(id);
          return g && g.status === "PENDENTE_EMISSAO" && g.uf_favorecida !== "SP";
        });
        if (pendSefaz.length > 0 && confirm(`Essas ${qtdPendentesSel} guia(s) selecionada(s) ainda estão PENDENTES de emissão (sem código de barras).\n\nDeseja transmitir agora para a SEFAZ (${pendSefaz.length} GNRE/DUA-ES) antes de gerar as guias para impressão?`)) {
          await emitirSelecionadas();
        } else {
          setStatusMsg(`Geração cancelada: ${qtdPendentesSel} guia(s) selecionada(s) ainda sem código de barras (emita na SEFAZ ou consulte o lote primeiro).`, "erro");
        }
        return;
      }
      if (qtdPendentesSel > 0) {
        ids = idsEmitidas;
        avisoIgnoradas = ` (${qtdPendentesSel} pendente(s) sem código de barras ficaram de fora até emissão)`;
      }
    }

    const fmt = (formato || "zip").toLowerCase();
    try {
      const resp = await reqAuth(`${GNRE_API}/pacote-guias`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          guia_ids: ids,
          formato: fmt,
          titulo_lote: tituloLote || "Relação de Guias Interestaduais & NFs Relacionadas",
        }),
      });
      if (!resp.ok) {
        const err = await resp.json().catch(() => ({}));
        throw new Error(err.detail || `Erro HTTP ${resp.status}`);
      }

      if (fmt === "html") {
        const htmlTxt = await resp.text();
        const win = window.open("", "_blank", "width=1060,height=800");
        if (!win) {
          const blobHtml = new Blob([htmlTxt], { type: "text/html;charset=utf-8" });
          const url = URL.createObjectURL(blobHtml);
          window.open(url, "_blank", "noopener");
          setTimeout(() => URL.revokeObjectURL(url), 60000);
          return;
        }
        win.document.open();
        win.document.write(htmlTxt);
        win.document.close();
        return;
      }

      const blob = await resp.blob();
      const url = URL.createObjectURL(blob);
      const a = document.createElement("a");
      a.href = url;
      const dt = document.getElementById("gnre-dt-vencimento")?.value || hojeISO();
      const basePref = prefixoArquivo || (fmt === "xlsx" ? "Relacao_Guias_NFs" : "Pacote_GNRE_NFs");
      a.download = `${basePref}_${dt}.${fmt}`;
      document.body.appendChild(a);
      a.click();
      a.remove();
      setTimeout(() => URL.revokeObjectURL(url), 5000);
      setStatusMsg(`Pacote Guias + NFs (${fmt.toUpperCase()}) gerado para ${ids.length} guia(s)${avisoIgnoradas}!`, "ok");
    } catch (e) {
      setStatusMsg(`Aviso ao gerar pacote Guias + NFs: ${e.message}`, "erro");
    }
  }

  async function _abrirHtmlOuPdfNovaAba(url, msgErroPrefix) {
    try {
      const resp = await reqAuth(url);
      if (!resp.ok) {
        const err = await resp.json().catch(() => ({}));
        throw new Error(err.detail || `Erro HTTP ${resp.status}`);
      }
      const blob = await resp.blob();
      const blobUrl = URL.createObjectURL(blob);
      window.open(blobUrl, "_blank", "noopener");
      setTimeout(() => URL.revokeObjectURL(blobUrl), 60000);
    } catch (e) {
      setStatusMsg(`${msgErroPrefix}: ${e.message}`, "erro");
    }
  }

  async function abrirDocumentoGuia(guiaId) {
    await _abrirHtmlOuPdfNovaAba(`${GNRE_API}/guias/${encodeURIComponent(guiaId)}/documento`, "Não foi possível abrir o documento");
  }

  async function abrirNfeGuia(guiaId) {
    await _abrirHtmlOuPdfNovaAba(`${GNRE_API}/guias/${encodeURIComponent(guiaId)}/nfe`, "Não foi possível abrir a NF-e");
  }

  async function abrirParGuiaDanfe(guiaId) {
    await _abrirHtmlOuPdfNovaAba(`${GNRE_API}/guias/${encodeURIComponent(guiaId)}/guia-e-danfe`, "Não foi possível abrir Guia + DANFE");
  }

  async function lancarGuiaIndividual(guiaId) {
    try {
      const resp = await reqAuth(`${GNRE_API}/guias/${encodeURIComponent(guiaId)}/lancar`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({}),
      });
      const data = await resp.json().catch(() => ({}));
      if (!resp.ok) throw new Error(data.detail || `Erro HTTP ${resp.status}`);

      setStatusMsg("Guia lançada automaticamente no Contas a Pagar!", "ok");
      await carregarGuias();
      if (typeof window.carregarDadosIniciais === "function") {
        await window.carregarDadosIniciais();
      }
    } catch (e) {
      setStatusMsg(`Erro ao lançar guia: ${e.message}`, "erro");
    }
  }

  async function excluirGuia(guiaId) {
    try {
      const resp = await reqAuth(`${GNRE_API}/guias/${encodeURIComponent(guiaId)}`, { method: "DELETE" });
      const data = await resp.json().catch(() => ({}));
      if (!resp.ok) throw new Error(data.detail || `Erro HTTP ${resp.status}`);
      _selecionadas.delete(guiaId);
      await carregarGuias();
    } catch (e) {
      setStatusMsg(`Erro ao excluir guia: ${e.message}`, "erro");
    }
  }

  async function carregarConfigMicrovixB2C() {
    try {
      const resp = await reqAuth(`${GNRE_API}/microvix/config`);
      if (!resp.ok) return;
      const data = await resp.json().catch(() => ({}));
      const cfg = data.config || {};
      const elUser = document.getElementById("gnre-b2c-user");
      const elChave = document.getElementById("gnre-b2c-chave");
      const elCnpj = document.getElementById("gnre-b2c-cnpj");
      const elPass = document.getElementById("gnre-b2c-pass");
      const badge = document.getElementById("gnre-b2c-status-badge");
      if (elUser) elUser.value = cfg.microvix_user || "linx_b2c";
      if (elChave) elChave.value = cfg.microvix_chave || "";
      if (elCnpj) elCnpj.value = cfg.microvix_cnpj || "";
      if (elPass) {
        elPass.value = "";
        elPass.placeholder = cfg.tem_senha ? "•••••••• (salva)" : "Senha WebAPI";
      }
      if (badge) {
        if (cfg.configurada) {
          badge.textContent = cfg.ultimo_status
            ? `✓ B2C Ativa • ${cfg.ultimo_status}`
            : `✓ B2C Configurada (CNPJ ${cfg.microvix_cnpj})`;
        } else {
          badge.textContent = "Credenciais B2C: clique em Config. Linx B2C para configurar";
        }
      }
    } catch (_) {
      /* silencioso */
    }
  }

  async function salvarConfigMicrovixB2C() {
    const user = (document.getElementById("gnre-b2c-user").value || "linx_b2c").trim();
    const pass = document.getElementById("gnre-b2c-pass").value;
    const chave = (document.getElementById("gnre-b2c-chave").value || "").trim();
    const cnpj = (document.getElementById("gnre-b2c-cnpj").value || "").trim();

    if (!chave || !cnpj) {
      setStatusMsg("Informe Chave de Integração e CNPJ da Empresa na Linx Microvix.", "erro");
      return;
    }

    setStatusMsg("Salvando credenciais Linx Microvix B2C...", "info");
    try {
      const payload = {
        microvix_user: user,
        microvix_chave: chave,
        microvix_cnpj: cnpj,
      };
      if (pass) payload.microvix_password = pass;

      const resp = await reqAuth(`${GNRE_API}/microvix/config`, {
        method: "PUT",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(payload),
      });
      const data = await resp.json().catch(() => ({}));
      if (!resp.ok) throw new Error(data.detail || `Erro HTTP ${resp.status}`);

      setStatusMsg("Credenciais Linx Microvix B2C salvas com criptografia!", "ok");
      const p = document.getElementById("gnre-b2c-config-painel");
      if (p) p.style.display = "none";
      await carregarConfigMicrovixB2C();
    } catch (e) {
      setStatusMsg(`Erro ao salvar config B2C: ${e.message}`, "erro");
    }
  }

  async function sincronizarMicrovixB2C() {
    const dtIni = document.getElementById("gnre-b2c-dt-ini").value || diasAtrasISO(3);
    const dtFim = document.getElementById("gnre-b2c-dt-fim").value || hojeISO();
    const dtVenc = document.getElementById("gnre-dt-vencimento").value || hojeISO();
    const nfsRaw = (document.getElementById("gnre-b2c-nfs-filtro")?.value || "").trim();
    const nfsPermitidas = nfsRaw ? nfsRaw.split(/[\s,;]+/).map((s) => s.trim()).filter(Boolean) : [];
    const btn = document.getElementById("gnre-btn-b2c-sync");
    if (btn) btn.disabled = true;

    setStatusMsg(`Consultando NF-es B2C na Linx Microvix (${dtIni} a ${dtFim})...`, "info");
    try {
      const resp = await reqAuth(`${GNRE_API}/microvix/sincronizar`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          data_inicial: dtIni,
          data_fim: dtFim,
          dt_vencimento: dtVenc,
          nfs_permitidas: nfsPermitidas,
          ignorar_ja_no_cp: true,
        }),
      });
      const data = await resp.json().catch(() => ({}));
      if (!resp.ok) throw new Error(data.detail || `Erro HTTP ${resp.status}`);

      (data.importadas || []).forEach((g) => _selecionadas.add(g.id));
      const msg = data.mensagem || `${(data.importadas || []).length} guia(s) DIFAL carregada(s) da Linx B2C.`;
      setStatusMsg(msg, "ok");
      await Promise.all([carregarGuias(), carregarConfigMicrovixB2C()]);
    } catch (e) {
      setStatusMsg(`Falha B2C Microvix: ${e.message}`, "erro");
    } finally {
      if (btn) btn.disabled = false;
    }
  }

  async function sincronizarMicrovixPdfAberto(ev) {
    const input = ev.target;
    if (!input.files || !input.files.length) return;
    const dtVenc = document.getElementById("gnre-dt-vencimento").value || hojeISO();
    const fd = new FormData();
    fd.append("arquivo", input.files[0]);
    if (dtVenc) fd.append("dt_vencimento", dtVenc);

    const btn = document.getElementById("gnre-btn-b2c-pdf-aberto");
    if (btn) btn.disabled = true;
    setStatusMsg("Lendo PDF 'Em Aberto' do Microvix e buscando SOMENTE essas NFs na Linx B2C...", "info");

    try {
      const resp = await reqAuth(`${GNRE_API}/microvix/sincronizar-pdf-aberto`, {
        method: "POST",
        body: fd,
      });
      const data = await resp.json().catch(() => ({}));
      if (!resp.ok) throw new Error(data.detail || `Erro HTTP ${resp.status}`);

      (data.importadas || []).forEach((g) => _selecionadas.add(g.id));
      let msg = data.mensagem || `${(data.importadas || []).length} guia(s) carregada(s) do PDF em aberto.`;
      if ((data.nao_encontradas_linx || []).length) {
        msg += ` NFs sem XML retornado na Linx: ${data.nao_encontradas_linx.slice(0, 10).join(", ")}${(data.nao_encontradas_linx.length > 10 ? "..." : "")}`;
      }
      setStatusMsg(msg, (data.importadas || []).length || (data.ignoradas || []).length ? "ok" : "info");
      await Promise.all([carregarGuias(), carregarConfigMicrovixB2C()]);
    } catch (e) {
      setStatusMsg(`Falha ao cruzar PDF Em Aberto: ${e.message}`, "erro");
    } finally {
      if (btn) btn.disabled = false;
      input.value = "";
    }
  }

  window.abrirModalGnreEmissao = async function () {
    garantirModalDom();
    const modal = document.getElementById("modal-gnre-emissao");
    modal.classList.add("aberto");
    setStatusMsg("", "info");
    await Promise.all([carregarGuias(), carregarConfigMicrovixB2C()]);
  };

  window.fecharModalGnreEmissao = function () {
    const modal = document.getElementById("modal-gnre-emissao");
    if (modal) modal.classList.remove("aberto");
  };
})();
