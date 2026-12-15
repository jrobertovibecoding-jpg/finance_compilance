(function () {
  "use strict";

  const ORC_API = "/api/v2/orcamento";
  const MESES_NOMES = ["Jan", "Fev", "Mar", "Abr", "Mai", "Jun", "Jul", "Ago", "Set", "Out", "Nov", "Dez"];

  let _state = {
    ano: new Date().getFullYear(),
    mes: new Date().getMonth() + 1,
    modo: "PREVISTO",
    gestor: "Visão Geral",
    centroCustoId: "",
    empresaId: "",
  };
  let _dadosAtual = null;
  let _gruposAbertos = new Set();

  function esc(v) {
    return String(v == null ? "" : v)
      .replace(/&/g, "&amp;")
      .replace(/</g, "&lt;")
      .replace(/>/g, "&gt;")
      .replace(/"/g, "&quot;")
      .replace(/'/g, "&#39;");
  }

  function fmtNum(v) {
    if (v == null || v === "") return "-";
    const n = Number(v || 0);
    return n.toLocaleString("pt-BR", { minimumFractionDigits: 2, maximumFractionDigits: 2 });
  }

  function fmtCelula(v) {
    const n = Number(v || 0);
    if (Math.abs(n) < 0.005) return "-";
    return n.toLocaleString("pt-BR", { minimumFractionDigits: 2, maximumFractionDigits: 2 });
  }

  function fmtBrl(v) {
    return Number(v || 0).toLocaleString("pt-BR", { style: "currency", currency: "BRL" });
  }

  async function reqAuth(url, options) {
    if (typeof window.apiFetch === "function") {
      return window.apiFetch(url, options || {});
    }
    return fetch(url, Object.assign({ credentials: "include" }, options || {}));
  }

  function toast(msg, tipo) {
    if (typeof window.mostrarToast === "function") {
      window.mostrarToast(msg, tipo || "info");
    } else if (tipo === "erro") {
      alert(msg);
    }
  }

  function ensureModalDOM() {
    if (document.getElementById("modal-orcamento-executivo")) return;

    const st = document.createElement("style");
    st.id = "jr-orcamento-styles";
    st.textContent = `
      #modal-orcamento-executivo { display:none; position:fixed; inset:0; z-index:10050; background:rgba(15,23,42,0.68); backdrop-filter:blur(2px); align-items:center; justify-content:center; padding:12px; font-family:Inter,-apple-system,BlinkMacSystemFont,'Segoe UI',Roboto,sans-serif; }
      #modal-orcamento-executivo .jro-box { background:#f8fafc; width:min(1440px,99vw); height:min(94vh,940px); border-radius:8px; display:flex; flex-direction:column; overflow:hidden; box-shadow:0 24px 60px rgba(0,0,0,0.4); border:1px solid #cbd5e1; }
      #modal-orcamento-executivo .jro-head { background:linear-gradient(135deg,#0f172a 0%,#065f46 100%); color:#ffffff; padding:12px 18px; display:flex; align-items:center; justify-content:space-between; gap:12px; flex-wrap:wrap; }
      #modal-orcamento-executivo .jro-filters { background:#ffffff; border-bottom:1px solid #cbd5e1; padding:9px 16px; display:flex; align-items:flex-end; justify-content:space-between; gap:10px; flex-wrap:wrap; }
      #modal-orcamento-executivo .jro-lbl { display:block; font-size:9.5px; font-weight:800; color:#475569; text-transform:uppercase; margin-bottom:2px; letter-spacing:0.3px; }
      #modal-orcamento-executivo .jro-inp { border:1px solid #cbd5e1; border-radius:4px; padding:5px 8px; font-size:12px; background:#ffffff; color:#0f172a; font-weight:600; }
      #modal-orcamento-executivo .jro-tabs { background:#f1f5f9; border-bottom:1px solid #cbd5e1; padding:0 14px; display:flex; align-items:center; gap:2px; overflow-x:auto; white-space:nowrap; flex-shrink:0; }
      #modal-orcamento-executivo .jro-tab { background:transparent; border:none; border-bottom:2.5px solid transparent; color:#475569; font-weight:600; font-size:12px; padding:9px 13px; cursor:pointer; transition:all .15s; }
      #modal-orcamento-executivo .jro-tab:hover { color:#0f172a; background:rgba(255,255,255,0.6); }
      #modal-orcamento-executivo .jro-tab.ativo { background:#ffffff; color:#065f46; border-bottom-color:#059669; font-weight:800; }
      #modal-orcamento-executivo .jro-kpis { display:grid; grid-template-columns:repeat(auto-fit,minmax(210px,1fr)); gap:10px; margin-bottom:12px; }
      #modal-orcamento-executivo .jro-kpi { background:#ffffff; border:1px solid #cbd5e1; border-left:4px solid #065f46; border-radius:6px; padding:10px 13px; }
      #modal-orcamento-executivo .jro-kpi span { display:block; font-size:9.5px; font-weight:800; color:#64748b; text-transform:uppercase; letter-spacing:0.3px; }
      #modal-orcamento-executivo .jro-kpi strong { display:block; font-size:18px; color:#0f172a; font-weight:800; font-variant-numeric:tabular-nums; margin-top:2px; }
      #modal-orcamento-executivo .jro-kpi small { display:block; font-size:10.5px; font-weight:600; color:#475569; margin-top:3px; font-variant-numeric:tabular-nums; }
      #modal-orcamento-executivo .jro-tbl-wrap { background:#ffffff; border:1px solid #cbd5e1; border-radius:6px; overflow:hidden; }
      #modal-orcamento-executivo table { width:100%; border-collapse:collapse; font-size:11.5px; font-variant-numeric:tabular-nums; }
      #modal-orcamento-executivo thead th { position:sticky; top:0; background:#0f172a; color:#ffffff; padding:8px 7px; font-weight:700; white-space:nowrap; z-index:2; text-align:right; }
      #modal-orcamento-executivo thead th:first-child { text-align:left; padding-left:10px; }
      #modal-orcamento-executivo tbody td { padding:6px 7px; border-bottom:1px solid #e2e8f0; }
      #modal-orcamento-executivo tbody tr.jro-grp:hover { background:#f1f5f9; }
      #modal-orcamento-executivo tbody tr.jro-sub { background:#f8fafc; }
      #modal-orcamento-executivo tbody tr.jro-sub:hover { background:#ecfdf5; }
      #modal-orcamento-executivo .orc-cell-dd:hover { text-decoration:underline; color:#065f46 !important; }
    `;
    document.head.appendChild(st);

    const modal = document.createElement("div");
    modal.id = "modal-orcamento-executivo";
    modal.innerHTML = `
      <div class="jro-box" role="dialog" aria-modal="true" aria-label="Orçamento Executivo JR FinCloud">
        <!-- CABEÇALHO IDENTIDADE JR FINCLOUD -->
        <div class="jro-head">
          <div style="display:flex;align-items:center;gap:11px;">
            <span style="background:rgba(16,185,129,0.22);border:1px solid rgba(16,185,129,0.55);color:#a7f3d0;font-weight:800;font-size:10px;padding:4px 8px;border-radius:4px;letter-spacing:0.6px;">JR FINCLOUD</span>
            <div>
              <div style="font-size:15px;font-weight:800;line-height:1.2;">💼 Orçamento Executivo por Gestor &amp; Centro de Custo</div>
              <div style="font-size:11px;opacity:0.88;">Integrado em tempo real ao Contas a Pagar, Rateios, Conciliação OFX e Receita Bruta do DRE</div>
            </div>
          </div>
          <div style="display:flex;align-items:center;gap:7px;flex-wrap:wrap;">
            <button type="button" id="orc-btn-seed" title="Aplicar as 18 metas mensais padrão para este ano" style="background:rgba(255,255,255,0.14);color:#ffffff;border:1px solid rgba(255,255,255,0.28);padding:5px 10px;border-radius:4px;font-size:11px;font-weight:700;cursor:pointer;">✨ Metas Padrão</button>
            <button type="button" id="orc-btn-pdf" title="Imprimir / Salvar PDF Executivo" style="background:#0f172a;color:#ffffff;border:1px solid rgba(255,255,255,0.25);padding:5px 10px;border-radius:4px;font-size:11px;font-weight:700;cursor:pointer;">🖨️ PDF Executivo</button>
            <button type="button" id="orc-btn-excel" title="Exportar painel completo para Excel (.xlsx)" style="background:#10b981;color:#ffffff;border:none;padding:5px 11px;border-radius:4px;font-size:11px;font-weight:700;cursor:pointer;">📊 Exportar Excel</button>
            <button type="button" id="orc-btn-fechar" style="background:rgba(255,255,255,0.18);color:#ffffff;border:none;padding:5px 10px;border-radius:4px;font-size:11.5px;font-weight:700;cursor:pointer;">✕ Fechar</button>
          </div>
        </div>

        <!-- BARRA DE FILTROS PADRÃO DRE CFO -->
        <div class="jro-filters">
          <div style="display:flex;align-items:flex-end;gap:10px;flex-wrap:wrap;">
            <div>
              <label class="jro-lbl">Mês Referência</label>
              <select id="orc-sel-mes" class="jro-inp"></select>
            </div>
            <div>
              <label class="jro-lbl">Ano</label>
              <select id="orc-sel-ano" class="jro-inp"></select>
            </div>
            <div>
              <label class="jro-lbl">Centro de Custo / Unidade</label>
              <select id="orc-sel-cc" class="jro-inp" style="min-width:190px;max-width:250px;">
                <option value="">Todos os Centros de Custo</option>
              </select>
            </div>
          </div>

          <div style="display:flex;align-items:center;gap:8px;">
            <span style="font-size:10px;font-weight:800;color:#64748b;text-transform:uppercase;">Regime da Tabela:</span>
            <div style="display:inline-flex;background:#e2e8f0;padding:2px;border-radius:5px;">
              <button type="button" id="orc-btn-previsto" style="border:none;padding:5px 12px;border-radius:4px;font-size:11.5px;font-weight:700;cursor:pointer;transition:all .15s;">Previsto (Lançado)</button>
              <button type="button" id="orc-btn-realizado" style="border:none;padding:5px 12px;border-radius:4px;font-size:11.5px;font-weight:700;cursor:pointer;transition:all .15s;">Realizado (Pago)</button>
            </div>
          </div>
        </div>

        <!-- ABAS DOS 9 GESTORES + VISÃO GERAL -->
        <div id="orc-tabs-bar" class="jro-tabs"></div>

        <!-- CONTEÚDO -->
        <div id="orc-body" style="flex:1;overflow-y:auto;padding:13px 16px 22px 16px;">
          <div style="text-align:center;padding:50px;color:#64748b;font-size:13px;">Carregando Orçamento Executivo...</div>
        </div>
      </div>

      <!-- DRILL-DOWN OVERLAY -->
      <div id="orc-drilldown-overlay" style="display:none;position:fixed;inset:0;z-index:10080;background:rgba(15,23,42,0.58);align-items:center;justify-content:center;padding:16px;">
        <div style="background:#ffffff;width:min(980px,95vw);max-height:85vh;border-radius:8px;display:flex;flex-direction:column;overflow:hidden;box-shadow:0 20px 50px rgba(0,0,0,0.4);border:1px solid #cbd5e1;">
          <div style="padding:11px 16px;display:flex;justify-content:space-between;align-items:center;background:linear-gradient(135deg,#0f172a,#065f46);color:#ffffff;">
            <div>
              <div id="orc-dd-titulo" style="font-size:14px;font-weight:800;">Lançamentos do Orçamento</div>
              <div id="orc-dd-sub" style="font-size:11px;opacity:0.88;"></div>
            </div>
            <button type="button" id="orc-dd-fechar" style="background:rgba(255,255,255,0.18);border:none;border-radius:4px;padding:5px 10px;font-size:11.5px;font-weight:700;cursor:pointer;color:#ffffff;">✕ Fechar</button>
          </div>
          <div id="orc-dd-body" style="flex:1;overflow:auto;padding:12px 16px;"></div>
        </div>
      </div>
    `;

    document.body.appendChild(modal);

    const selMes = document.getElementById("orc-sel-mes");
    MESES_NOMES.forEach((m, idx) => {
      const opt = document.createElement("option");
      opt.value = String(idx + 1);
      opt.textContent = `${String(idx + 1).padStart(2, "0")} - ${m}`;
      selMes.appendChild(opt);
    });
    const selAno = document.getElementById("orc-sel-ano");
    const anoBase = new Date().getFullYear();
    for (let y = anoBase - 2; y <= anoBase + 2; y++) {
      const opt = document.createElement("option");
      opt.value = String(y);
      opt.textContent = String(y);
      selAno.appendChild(opt);
    }

    selMes.addEventListener("change", () => {
      _state.mes = Number(selMes.value);
      carregarPainel();
    });
    selAno.addEventListener("change", () => {
      _state.ano = Number(selAno.value);
      carregarPainel();
    });
    document.getElementById("orc-sel-cc").addEventListener("change", (e) => {
      _state.centroCustoId = e.target.value || "";
      carregarPainel();
    });
    document.getElementById("orc-btn-previsto").addEventListener("click", () => {
      if (_state.modo !== "PREVISTO") {
        _state.modo = "PREVISTO";
        carregarPainel();
      }
    });
    document.getElementById("orc-btn-realizado").addEventListener("click", () => {
      if (_state.modo !== "REALIZADO") {
        _state.modo = "REALIZADO";
        carregarPainel();
      }
    });
    document.getElementById("orc-btn-seed").addEventListener("click", aplicarMetasPadrao);
    document.getElementById("orc-btn-pdf").addEventListener("click", imprimirPdfExecutivo);
    document.getElementById("orc-btn-excel").addEventListener("click", exportarExcel);
    document.getElementById("orc-btn-fechar").addEventListener("click", fecharModalOrcamentoExecutivo);
    document.getElementById("orc-dd-fechar").addEventListener("click", () => {
      document.getElementById("orc-drilldown-overlay").style.display = "none";
    });
    document.getElementById("orc-drilldown-overlay").addEventListener("click", (e) => {
      if (e.target.id === "orc-drilldown-overlay") {
        e.currentTarget.style.display = "none";
      }
    });
  }

  function atualizarBotoesModo() {
    const btnP = document.getElementById("orc-btn-previsto");
    const btnR = document.getElementById("orc-btn-realizado");
    if (!btnP || !btnR) return;
    if (_state.modo === "PREVISTO") {
      btnP.style.background = "#0f172a";
      btnP.style.color = "#ffffff";
      btnR.style.background = "transparent";
      btnR.style.color = "#475569";
    } else {
      btnR.style.background = "#065f46";
      btnR.style.color = "#ffffff";
      btnP.style.background = "transparent";
      btnP.style.color = "#475569";
    }
  }

  async function carregarPainel() {
    ensureModalDOM();
    document.getElementById("orc-sel-mes").value = String(_state.mes);
    document.getElementById("orc-sel-ano").value = String(_state.ano);
    atualizarBotoesModo();

    const bodyEl = document.getElementById("orc-body");
    bodyEl.innerHTML = `<div style="text-align:center;padding:60px;color:#64748b;font-size:13px;">⏳ Carregando dados de ${esc(_state.gestor)} (${MESES_NOMES[_state.mes - 1]}/${_state.ano})...</div>`;

    const qs = new URLSearchParams({
      ano: String(_state.ano),
      mes: String(_state.mes),
      modo: _state.modo,
    });
    if (_state.gestor && _state.gestor !== "Visão Geral") qs.set("gestor", _state.gestor);
    if (_state.centroCustoId) qs.set("centro_custo_id", _state.centroCustoId);
    if (_state.empresaId) qs.set("empresa_id", _state.empresaId);

    try {
      const resp = await reqAuth(`${ORC_API}/painel?${qs.toString()}`);
      const data = await resp.json();
      if (!resp.ok || !data.success) {
        throw new Error(data.detail || "Falha ao carregar orçamento");
      }
      _dadosAtual = data.orcamento;
      preencherSelectCC(_dadosAtual.centros_custo || []);
      renderizarAbas(_dadosAtual);
      renderizarCorpo(_dadosAtual);
    } catch (err) {
      bodyEl.innerHTML = `<div style="background:#fef2f2;border:1px solid #fecaca;color:#991b1b;padding:16px;border-radius:6px;font-size:13px;">❌ Erro ao carregar Orçamento: ${esc(err.message)}</div>`;
    }
  }

  function preencherSelectCC(lista) {
    const sel = document.getElementById("orc-sel-cc");
    if (!sel) return;
    const atual = _state.centroCustoId || "";
    const html = ['<option value="">Todos os Centros de Custo</option>']
      .concat(
        lista.map(
          (c) =>
            `<option value="${esc(c.id)}" ${c.id === atual ? "selected" : ""}>${esc(c.codigo)} - ${esc(c.nome)}</option>`
        )
      )
      .join("");
    sel.innerHTML = html;
  }

  function renderizarAbas(dados) {
    const bar = document.getElementById("orc-tabs-bar");
    if (!bar) return;
    const resumoMap = {};
    (dados.resumo_abas || []).forEach((r) => {
      resumoMap[r.gestor] = r;
    });

    bar.innerHTML = (dados.gestores || [])
      .map((g) => {
        const ativo = g === _state.gestor;
        const r = resumoMap[g];
        let dot = "";
        if (r && r.orcado_ano > 0) {
          const valAno = _state.modo === "REALIZADO" ? r.realizado_ano : r.previsto_ano;
          if (valAno > r.orcado_ano) {
            dot = `<span title="Acima do orçamento anual" style="display:inline-block;width:6px;height:6px;border-radius:50%;background:#dc2626;margin-left:5px;vertical-align:middle;"></span>`;
          }
        }
        return `<button type="button" class="jro-tab ${ativo ? "ativo" : ""}" data-gestor="${esc(g)}">${esc(g)}${dot}</button>`;
      })
      .join("");

    bar.querySelectorAll("button[data-gestor]").forEach((btn) => {
      btn.addEventListener("click", () => {
        _state.gestor = btn.getAttribute("data-gestor");
        carregarPainel();
      });
    });
  }

  function blocoFixaVariavel(titulo, blocoMes, blocoAno, corAcento, mesLabel, ano) {
    const prevM = Math.min(100, Math.max(0, Number(blocoMes.pct_prev || 0)));
    const realM = Math.min(100, Math.max(0, Number(blocoMes.pct_real || 0)));
    const prevA = Math.min(100, Math.max(0, Number(blocoAno.pct_prev || 0)));
    const realA = Math.min(100, Math.max(0, Number(blocoAno.pct_real || 0)));
    const overM = Number(blocoMes.pct_prev || 0) > 100;
    const overA = Number(blocoAno.pct_prev || 0) > 100;

    return `
      <div style="background:#ffffff;border:1px solid #cbd5e1;border-left:4px solid ${corAcento};border-radius:6px;padding:11px 14px;">
        <div style="display:flex;justify-content:space-between;align-items:center;margin-bottom:8px;">
          <span style="font-size:11px;font-weight:800;color:#0f172a;text-transform:uppercase;letter-spacing:0.4px;">${esc(titulo)}</span>
          <span style="font-size:10px;font-weight:700;color:#64748b;">Orçado × Previsto × Realizado</span>
        </div>
        <div style="display:grid;grid-template-columns:1fr 1fr;gap:12px;">
          <!-- Mês -->
          <div style="background:#f8fafc;border:1px solid #e2e8f0;border-radius:5px;padding:8px 10px;">
            <div style="font-size:9.5px;font-weight:800;color:#475569;text-transform:uppercase;margin-bottom:5px;">Mês (${esc(mesLabel)})</div>
            <div style="display:flex;justify-content:space-between;font-size:11px;margin-bottom:2px;"><span style="color:#64748b;">Orçado</span><strong style="color:#0f172a;">${fmtBrl(blocoMes.orcado)}</strong></div>
            <div style="display:flex;justify-content:space-between;font-size:11px;margin-bottom:2px;"><span style="color:#64748b;">Previsto</span><strong style="color:#b45309;">${fmtBrl(blocoMes.previsto)}</strong></div>
            <div style="display:flex;justify-content:space-between;font-size:11px;margin-bottom:6px;"><span style="color:#64748b;">Realizado</span><strong style="color:#065f46;">${fmtBrl(blocoMes.realizado)}</strong></div>
            <div style="position:relative;height:6px;background:#e2e8f0;border-radius:99px;overflow:hidden;margin-bottom:4px;">
              <div style="position:absolute;left:0;top:0;bottom:0;width:${prevM}%;background:${overM ? "#fca5a5" : "#fde68a"};"></div>
              <div style="position:absolute;left:0;top:0;bottom:0;width:${realM}%;background:${corAcento};"></div>
            </div>
            <div style="display:flex;justify-content:space-between;font-size:10px;font-weight:700;">
              <span style="color:${overM ? "#dc2626" : "#b45309"};">Prev: ${Math.round(blocoMes.pct_prev || 0)}%</span>
              <span style="color:#065f46;">Real: ${Math.round(blocoMes.pct_real || 0)}%</span>
            </div>
          </div>

          <!-- Acumulado Ano -->
          <div style="background:#f8fafc;border:1px solid #e2e8f0;border-radius:5px;padding:8px 10px;">
            <div style="font-size:9.5px;font-weight:800;color:#475569;text-transform:uppercase;margin-bottom:5px;">Acumulado ${ano}</div>
            <div style="display:flex;justify-content:space-between;font-size:11px;margin-bottom:2px;"><span style="color:#64748b;">Orçado</span><strong style="color:#0f172a;">${fmtBrl(blocoAno.orcado)}</strong></div>
            <div style="display:flex;justify-content:space-between;font-size:11px;margin-bottom:2px;"><span style="color:#64748b;">Previsto</span><strong style="color:#b45309;">${fmtBrl(blocoAno.previsto)}</strong></div>
            <div style="display:flex;justify-content:space-between;font-size:11px;margin-bottom:6px;"><span style="color:#64748b;">Realizado</span><strong style="color:#065f46;">${fmtBrl(blocoAno.realizado)}</strong></div>
            <div style="position:relative;height:6px;background:#e2e8f0;border-radius:99px;overflow:hidden;margin-bottom:4px;">
              <div style="position:absolute;left:0;top:0;bottom:0;width:${prevA}%;background:${overA ? "#fca5a5" : "#fde68a"};"></div>
              <div style="position:absolute;left:0;top:0;bottom:0;width:${realA}%;background:${corAcento};"></div>
            </div>
            <div style="display:flex;justify-content:space-between;font-size:10px;font-weight:700;">
              <span style="color:${overA ? "#dc2626" : "#b45309"};">Prev: ${Math.round(blocoAno.pct_prev || 0)}%</span>
              <span style="color:#065f46;">Real: ${Math.round(blocoAno.pct_real || 0)}%</span>
            </div>
          </div>
        </div>
      </div>
    `;
  }

  function renderizarCorpo(dados) {
    const bodyEl = document.getElementById("orc-body");
    const p = dados.painel;

    const bannerSeed = !dados.tem_metas
      ? `
        <div style="background:#ecfdf5;border:1px solid #86efac;border-radius:6px;padding:9px 14px;margin-bottom:10px;display:flex;justify-content:space-between;align-items:center;gap:12px;flex-wrap:wrap;">
          <div style="font-size:12px;color:#065f46;">
            <strong>💡 Nenhuma meta mensal configurada para ${dados.ano}.</strong> Clique em <b>✨ Metas Padrão</b> para carregar automaticamente os 18 orçamentos dos gestores (ou edite qualquer linha abaixo).
          </div>
          <button type="button" id="orc-btn-seed-inline" style="background:#065f46;color:#fff;border:none;padding:6px 12px;border-radius:4px;font-size:11.5px;font-weight:700;cursor:pointer;">✨ Carregar Metas Padrão</button>
        </div>
      `
      : "";

    const valorAtivoMes = _state.modo === "REALIZADO" ? p.mes.total.realizado : p.mes.total.previsto;
    const saldoMes = p.mes.total.orcado - valorAtivoMes;
    const pctMesAtivo =
      _state.modo === "REALIZADO" ? Number(p.mes.total.pct_real || 0) : Number(p.mes.total.pct_prev || 0);

    let alertaMetaHtml = "";
    if (p.mes.total.orcado > 0 && pctMesAtivo >= 100) {
      alertaMetaHtml = `
        <div style="background:#fef2f2;border:1px solid #fecaca;border-left:4px solid #dc2626;border-radius:6px;padding:8px 14px;margin-bottom:10px;display:flex;justify-content:space-between;align-items:center;gap:10px;flex-wrap:wrap;font-size:12px;color:#991b1b;">
          <span>🚨 <strong>Alerta de Estouro (${esc(p.gestor)} — ${esc(dados.mes_label)}):</strong> consumo em <strong>${pctMesAtivo.toFixed(1)}%</strong> do orçamento mensal (${fmtBrl(valorAtivoMes)} vs meta ${fmtBrl(p.mes.total.orcado)}).</span>
          <span style="font-weight:800;background:#fee2e2;padding:2px 8px;border-radius:4px;">ACIMA DA META</span>
        </div>`;
    } else if (p.mes.total.orcado > 0 && pctMesAtivo >= 80) {
      alertaMetaHtml = `
        <div style="background:#fffbeb;border:1px solid #fde68a;border-left:4px solid #d97706;border-radius:6px;padding:8px 14px;margin-bottom:10px;display:flex;justify-content:space-between;align-items:center;gap:10px;flex-wrap:wrap;font-size:12px;color:#92400e;">
          <span>⚠️ <strong>Atenção Orçamentária (${esc(p.gestor)} — ${esc(dados.mes_label)}):</strong> já consumiu <strong>${pctMesAtivo.toFixed(1)}%</strong> da meta mensal.</span>
          <span style="font-weight:800;background:#fef3c7;padding:2px 8px;border-radius:4px;">ATENÇÃO (&ge; 80%)</span>
        </div>`;
    }

    const pctRecMes =
      dados.receita_bruta_mes > 0
        ? `${((valorAtivoMes / dados.receita_bruta_mes) * 100).toFixed(1)}% da Receita (${fmtBrl(dados.receita_bruta_mes)})`
        : "Receita do mês não informada no DRE";

    // Mini comparativo dos 9 gestores na Visão Geral
    let rankingHtml = "";
    if (_state.gestor === "Visão Geral" && Array.isArray(dados.resumo_abas) && dados.resumo_abas.length) {
      const cards = dados.resumo_abas
        .map((r) => {
          const valM = _state.modo === "REALIZADO" ? r.realizado_mes : r.previsto_mes;
          const pctM = r.orcado_mes > 0 ? Math.round((valM / r.orcado_mes) * 100) : 0;
          const over = r.orcado_mes > 0 && valM > r.orcado_mes;
          return `
            <div class="orc-mini-gestor" data-gestor="${esc(r.gestor)}" style="background:#ffffff;border:1px solid ${over ? "#fca5a5" : "#cbd5e1"};border-top:3px solid ${over ? "#dc2626" : "#065f46"};border-radius:6px;padding:8px 10px;cursor:pointer;">
              <div style="font-size:11px;font-weight:700;color:#0f172a;white-space:nowrap;overflow:hidden;text-overflow:ellipsis;" title="${esc(r.gestor)}">${esc(r.gestor)}</div>
              <div style="display:flex;justify-content:space-between;align-items:baseline;margin-top:4px;font-variant-numeric:tabular-nums;">
                <span style="font-size:12px;font-weight:800;color:${over ? "#dc2626" : "#0f172a"};">${fmtNum(valM)}</span>
                <span style="font-size:10px;font-weight:700;color:${over ? "#dc2626" : "#065f46"};">${r.orcado_mes > 0 ? pctM + "%" : "s/ meta"}</span>
              </div>
              <div style="height:4px;background:#e2e8f0;border-radius:99px;margin-top:5px;overflow:hidden;">
                <div style="height:100%;width:${Math.min(100, pctM)}%;background:${over ? "#dc2626" : "#059669"};"></div>
              </div>
            </div>
          `;
        })
        .join("");

      rankingHtml = `
        <div style="margin-bottom:12px;">
          <div style="font-size:10px;font-weight:800;color:#475569;text-transform:uppercase;letter-spacing:0.4px;margin-bottom:6px;">Raio-X por Gestor — ${esc(dados.mes_label)} (${_state.modo === "REALIZADO" ? "Realizado" : "Previsto"}) • Clique para detalhar</div>
          <div style="display:grid;grid-template-columns:repeat(auto-fill,minmax(175px,1fr));gap:8px;">${cards}</div>
        </div>
      `;
    }

    // Tabela Fluxo Anual
    const linhas = p.fluxo_anual || [];
    let tbodyHtml = "";
    if (!linhas.length) {
      tbodyHtml = `<tr><td colspan="18" style="text-align:center;padding:28px;color:#64748b;font-size:12.5px;">Nenhum lançamento ou meta encontrada para ${esc(p.gestor)} em ${dados.ano}.</td></tr>`;
    } else {
      const totMeses = new Array(12).fill(0);
      let totOrcMes = 0;
      let totOrcAno = 0;
      let totGeral = 0;

      linhas.forEach((ln) => {
        const key = `${ln.gestor_area}|${ln.grupo_codigo}`;
        const aberto = _gruposAbertos.has(key);
        const temSubs = Array.isArray(ln.subcategorias) && ln.subcategorias.length > 0;

        totOrcMes += Number(ln.orc_mes || 0);
        totOrcAno += Number(ln.orc_ano || 0);
        totGeral += Number(ln.total || 0);
        (ln.meses || []).forEach((v, i) => (totMeses[i] += Number(v || 0)));

        const difHtml =
          ln.dif == null
            ? `<span style="color:#94a3b8;">-</span>`
            : `<span style="font-weight:800;color:${ln.dif >= 0 ? "#065f46" : "#dc2626"};">${fmtNum(ln.dif)}</span>`;

        const mesesTds = (ln.meses || [])
          .map((v, idx) => {
            const clickable = Math.abs(Number(v || 0)) >= 0.005;
            return `<td style="text-align:right;${clickable ? "cursor:pointer;color:#0f172a;" : "color:#94a3b8;"}" ${
              clickable
                ? `class="orc-cell-dd" data-gestor="${esc(ln.gestor_area)}" data-grupo="${esc(ln.grupo_codigo)}" data-sub="" data-mes="${idx + 1}" data-label="${esc(ln.grupo_nome)}" title="Clique para ver lançamentos de ${MESES_NOMES[idx]}/${dados.ano}"`
                : ""
            }>${fmtCelula(v)}</td>`;
          })
          .join("");

        tbodyHtml += `
          <tr class="jro-grp">
            <td style="padding-left:10px;font-weight:700;color:#0f172a;white-space:nowrap;">
              <span class="orc-toggle-grp" data-key="${esc(key)}" style="display:inline-block;width:16px;cursor:${temSubs ? "pointer" : "default"};color:#065f46;user-select:none;">${
                temSubs ? (aberto ? "▾" : "▸") : "•"
              }</span>
              ${esc(ln.grupo_nome)}
              ${
                _state.gestor === "Visão Geral"
                  ? `<span style="margin-left:6px;font-size:10px;font-weight:700;color:#065f46;background:#ecfdf5;border:1px solid #a7f3d0;padding:1px 6px;border-radius:4px;">${esc(ln.gestor_area)}</span>`
                  : ""
              }
            </td>
            <td style="text-align:right;background:#ecfdf5;white-space:nowrap;">
              <input type="number" step="0.01" min="0" value="${Number(ln.orc_mes || 0).toFixed(2)}"
                class="orc-meta-input"
                data-gestor="${esc(ln.gestor_area)}"
                data-grupo="${esc(ln.grupo_codigo)}"
                data-nome="${esc(ln.grupo_nome)}"
                data-tipo="${esc(ln.tipo_despesa)}"
                style="width:82px;text-align:right;padding:3px 5px;border:1px solid #86efac;border-radius:4px;font-size:11.5px;font-weight:700;color:#065f46;background:#ffffff;" />
              <button type="button" class="orc-meta-save" title="Salvar Orçamento Mensal" style="border:none;background:transparent;cursor:pointer;font-size:12px;padding:0 2px;">💾</button>
            </td>
            ${mesesTds}
            <td style="text-align:right;font-weight:800;background:#f1f5f9;color:#0f172a;cursor:pointer;"
              class="orc-cell-dd" data-gestor="${esc(ln.gestor_area)}" data-grupo="${esc(ln.grupo_codigo)}" data-sub="" data-mes="" data-label="${esc(ln.grupo_nome)} (Ano Todo)">${fmtNum(ln.total)}</td>
            <td style="text-align:right;color:#475569;">${fmtNum(ln.media_mes)}</td>
            <td style="text-align:right;font-weight:700;color:#065f46;background:#ecfdf5;">${ln.orc_ano > 0 ? fmtNum(ln.orc_ano) : "-"}</td>
            <td style="text-align:right;">${difHtml}</td>
          </tr>
        `;

        if (aberto && temSubs) {
          ln.subcategorias.forEach((sub) => {
            const subMesesTds = (sub.meses || [])
              .map((v, idx) => {
                const clickable = Math.abs(Number(v || 0)) >= 0.005;
                return `<td style="text-align:right;font-size:11px;${clickable ? "cursor:pointer;color:#334155;" : "color:#cbd5e1;"}" ${
                  clickable
                    ? `class="orc-cell-dd" data-gestor="${esc(ln.gestor_area)}" data-grupo="${esc(ln.grupo_codigo)}" data-sub="${esc(sub.subcategoria_codigo)}" data-mes="${idx + 1}" data-label="${esc(sub.subcategoria_nome)}"`
                    : ""
                }>${fmtCelula(v)}</td>`;
              })
              .join("");

            tbodyHtml += `
              <tr class="jro-sub">
                <td style="padding-left:30px;font-size:11px;color:#475569;white-space:nowrap;">${esc(sub.subcategoria_nome)}</td>
                <td style="text-align:right;font-size:11px;color:#94a3b8;">${sub.orc_mes > 0 ? fmtNum(sub.orc_mes) : "-"}</td>
                ${subMesesTds}
                <td style="text-align:right;font-size:11px;font-weight:700;color:#334155;cursor:pointer;"
                  class="orc-cell-dd" data-gestor="${esc(ln.gestor_area)}" data-grupo="${esc(ln.grupo_codigo)}" data-sub="${esc(sub.subcategoria_codigo)}" data-mes="" data-label="${esc(sub.subcategoria_nome)} (Ano Todo)">${fmtNum(sub.total)}</td>
                <td style="text-align:right;font-size:11px;color:#64748b;">${fmtNum(sub.media_mes)}</td>
                <td style="text-align:right;font-size:11px;color:#94a3b8;">${sub.orc_ano > 0 ? fmtNum(sub.orc_ano) : "-"}</td>
                <td style="text-align:right;font-size:11px;color:#94a3b8;">${sub.dif == null ? "-" : fmtNum(sub.dif)}</td>
              </tr>
            `;
          });
        }
      });

      const totDif = totOrcAno > 0 ? totOrcAno - totGeral : null;
      tbodyHtml += `
        <tr style="background:#e2e8f0;font-weight:800;color:#0f172a;border-top:2px solid #94a3b8;">
          <td style="padding:8px 10px;">TOTAL — ${esc(p.gestor)}</td>
          <td style="text-align:right;color:#065f46;">${fmtNum(totOrcMes)}</td>
          ${totMeses.map((v) => `<td style="text-align:right;">${fmtCelula(v)}</td>`).join("")}
          <td style="text-align:right;">${fmtNum(totGeral)}</td>
          <td style="text-align:right;">${fmtNum(totGeral / 12)}</td>
          <td style="text-align:right;color:#065f46;">${totOrcAno > 0 ? fmtNum(totOrcAno) : "-"}</td>
          <td style="text-align:right;color:${totDif != null && totDif < 0 ? "#dc2626" : "#065f46"};">${totDif == null ? "-" : fmtNum(totDif)}</td>
        </tr>
      `;
    }

    bodyEl.innerHTML = `
      ${bannerSeed}
      ${alertaMetaHtml}

      <!-- FAIXA 1: 4 KPIS EXECUTIVOS (IDENTIDADE JR FINCLOUD / DRE CFO) -->
      <div class="jro-kpis">
        <div class="jro-kpi" style="border-left-color:#0f172a;">
          <span>Orçado — ${esc(dados.mes_label)}</span>
          <strong>${fmtBrl(p.mes.total.orcado)}</strong>
          <small>Acumulado ${dados.ano}: ${fmtBrl(p.acumulado.total.orcado)}</small>
        </div>
        <div class="jro-kpi" style="border-left-color:#d97706;">
          <span>Previsto (Contas a Pagar)</span>
          <strong style="color:#b45309;">${fmtBrl(p.mes.total.previsto)}</strong>
          <small>${Math.round(p.mes.total.pct_prev || 0)}% da meta • Ano: ${fmtBrl(p.acumulado.total.previsto)}</small>
        </div>
        <div class="jro-kpi" style="border-left-color:#059669;">
          <span>Realizado (Pago / OFX)</span>
          <strong style="color:#065f46;">${fmtBrl(p.mes.total.realizado)}</strong>
          <small>${Math.round(p.mes.total.pct_real || 0)}% da meta • Ano: ${fmtBrl(p.acumulado.total.realizado)}</small>
        </div>
        <div class="jro-kpi" style="border-left-color:${saldoMes < 0 ? "#dc2626" : "#10b981"};">
          <span>Saldo / Desvio (${_state.modo === "REALIZADO" ? "Real" : "Prev"})</span>
          <strong style="color:${saldoMes < 0 ? "#dc2626" : "#065f46"};">${fmtBrl(saldoMes)}</strong>
          <small>${esc(pctRecMes)}</small>
        </div>
      </div>

      <!-- FAIXA 2: DESPESAS FIXAS × VARIÁVEIS (MÊS & ACUMULADO) -->
      <div style="display:grid;grid-template-columns:1fr 1fr;gap:10px;margin-bottom:12px;">
        ${blocoFixaVariavel("Despesas Fixas", p.mes.fixas, p.acumulado.fixas, "#0f172a", dados.mes_label, dados.ano)}
        ${blocoFixaVariavel("Despesas Variáveis", p.mes.variaveis, p.acumulado.variaveis, "#065f46", dados.mes_label, dados.ano)}
      </div>

      ${rankingHtml}

      <!-- FAIXA 3: FLUXO ANUAL MATRICIAL (JAN–DEZ) -->
      <div class="jro-tbl-wrap">
        <div style="padding:9px 12px;border-bottom:1px solid #cbd5e1;background:#ffffff;display:flex;justify-content:space-between;align-items:center;flex-wrap:wrap;gap:8px;">
          <div style="font-size:13px;font-weight:800;color:#0f172a;">Fluxo Anual — ${esc(p.gestor)} (${dados.ano})</div>
          <div style="font-size:11px;color:#475569;">Clique em qualquer valor para <b>Drill-Down</b> dos títulos • Edite o <b>Orç/Mês</b> e salve em 💾</div>
        </div>
        <div style="overflow-x:auto;max-height:46vh;">
          <table>
            <thead>
              <tr>
                <th>Categoria / Subcategoria</th>
                <th style="background:#065f46;">Orç/Mês</th>
                ${MESES_NOMES.map((m) => `<th>${m}</th>`).join("")}
                <th style="background:#1e293b;">Total</th>
                <th>Média/Mês</th>
                <th style="background:#065f46;">Orç. Ano</th>
                <th>Dif.</th>
              </tr>
            </thead>
            <tbody>${tbodyHtml}</tbody>
          </table>
        </div>
      </div>
    `;

    const btnSeedInline = document.getElementById("orc-btn-seed-inline");
    if (btnSeedInline) btnSeedInline.addEventListener("click", aplicarMetasPadrao);

    bodyEl.querySelectorAll(".orc-mini-gestor").forEach((el) => {
      el.addEventListener("click", () => {
        _state.gestor = el.getAttribute("data-gestor");
        carregarPainel();
      });
    });

    bodyEl.querySelectorAll(".orc-toggle-grp").forEach((el) => {
      el.addEventListener("click", () => {
        const key = el.getAttribute("data-key");
        if (_gruposAbertos.has(key)) _gruposAbertos.delete(key);
        else _gruposAbertos.add(key);
        renderizarCorpo(_dadosAtual);
      });
    });

    bodyEl.querySelectorAll(".orc-meta-save").forEach((btn) => {
      btn.addEventListener("click", async () => {
        const td = btn.closest("td");
        const inp = td ? td.querySelector(".orc-meta-input") : null;
        if (!inp) return;
        const val = parseFloat(inp.value || "0");
        if (isNaN(val) || val < 0) {
          toast("Informe um valor válido (>= 0).", "erro");
          return;
        }
        btn.disabled = true;
        try {
          const resp = await reqAuth(`${ORC_API}/metas`, {
            method: "POST",
            headers: { "Content-Type": "application/json" },
            body: JSON.stringify({
              ano: _state.ano,
              gestor_area: inp.getAttribute("data-gestor"),
              grupo_codigo: inp.getAttribute("data-grupo"),
              grupo_nome: inp.getAttribute("data-nome"),
              tipo_despesa: inp.getAttribute("data-tipo") || "FIXA",
              orcamento_mensal: val,
            }),
          });
          const res = await resp.json();
          if (!resp.ok || !res.success) throw new Error(res.detail || "Falha ao salvar meta");
          toast("Meta mensal atualizada com sucesso!", "sucesso");
          carregarPainel();
        } catch (err) {
          toast("Erro ao salvar meta: " + err.message, "erro");
        } finally {
          btn.disabled = false;
        }
      });
    });

    bodyEl.querySelectorAll(".orc-cell-dd").forEach((cell) => {
      cell.addEventListener("click", () => {
        abrirDrilldown({
          gestor: cell.getAttribute("data-gestor"),
          grupo_codigo: cell.getAttribute("data-grupo"),
          subcategoria_codigo: cell.getAttribute("data-sub") || "",
          mes: cell.getAttribute("data-mes") || "",
          label: cell.getAttribute("data-label") || "",
        });
      });
    });
  }

  async function abrirDrilldown(params) {
    const ov = document.getElementById("orc-drilldown-overlay");
    const tit = document.getElementById("orc-dd-titulo");
    const sub = document.getElementById("orc-dd-sub");
    const body = document.getElementById("orc-dd-body");
    if (!ov) return;

    const mesTxt = params.mes ? `${MESES_NOMES[Number(params.mes) - 1]}/${_state.ano}` : `Ano ${_state.ano}`;
    tit.textContent = `${params.label || params.grupo_codigo} — ${mesTxt}`;
    sub.textContent = `Gestor: ${params.gestor} • Visão: ${_state.modo === "REALIZADO" ? "Realizado (Pago/Conciliado)" : "Previsto (Lançado no Contas a Pagar)"}`;
    body.innerHTML = `<div style="text-align:center;padding:30px;color:#64748b;font-size:12.5px;">⏳ Buscando lançamentos...</div>`;
    ov.style.display = "flex";

    const qs = new URLSearchParams({
      ano: String(_state.ano),
      modo: _state.modo,
    });
    if (params.mes) qs.set("mes", String(params.mes));
    if (params.gestor) qs.set("gestor", params.gestor);
    if (params.grupo_codigo) qs.set("grupo_codigo", params.grupo_codigo);
    if (params.subcategoria_codigo) qs.set("subcategoria_codigo", params.subcategoria_codigo);
    if (_state.centroCustoId) qs.set("centro_custo_id", _state.centroCustoId);

    try {
      const resp = await reqAuth(`${ORC_API}/drilldown?${qs.toString()}`);
      const data = await resp.json();
      if (!resp.ok || !data.success) throw new Error(data.detail || "Erro ao consultar lançamentos");

      const itens = data.itens || [];
      if (!itens.length) {
        body.innerHTML = `<div style="text-align:center;padding:28px;color:#64748b;font-size:12.5px;">Nenhum lançamento encontrado neste recorte.</div>`;
        return;
      }

      body.innerHTML = `
        <div style="margin-bottom:10px;display:flex;justify-content:space-between;align-items:center;font-size:12px;color:#334155;">
          <span><strong>${itens.length}</strong> lançamento(s) encontrado(s)</span>
          <span>Total: <strong style="color:#065f46;font-size:14px;">${fmtBrl(data.total)}</strong></span>
        </div>
        <table style="width:100%;border-collapse:collapse;font-size:11.5px;">
          <thead>
            <tr style="background:#0f172a;color:#ffffff;">
              <th style="text-align:left;padding:7px 8px;">Vencimento</th>
              <th style="text-align:left;padding:7px 8px;">Doc / NF</th>
              <th style="text-align:left;padding:7px 8px;">Favorecido</th>
              <th style="text-align:left;padding:7px 8px;">Subcategoria</th>
              <th style="text-align:left;padding:7px 8px;">Descrição</th>
              <th style="text-align:center;padding:7px 8px;">Status</th>
              <th style="text-align:right;padding:7px 8px;">Valor</th>
            </tr>
          </thead>
          <tbody>
            ${itens
              .map((it) => {
                const pago = it.status === "PAGO" || it.status === "CONCILIADO";
                return `
                  <tr style="border-bottom:1px solid #e2e8f0;">
                    <td style="padding:6px 8px;white-space:nowrap;">${esc(it.dt_vencimento || "-")}</td>
                    <td style="padding:6px 8px;font-family:monospace;white-space:nowrap;">${esc(it.numero_documento || "-")}</td>
                    <td style="padding:6px 8px;font-weight:600;color:#0f172a;">${esc(it.favorecido || "-")}</td>
                    <td style="padding:6px 8px;color:#475569;">${esc(it.subcategoria || "-")}</td>
                    <td style="padding:6px 8px;color:#64748b;max-width:220px;overflow:hidden;text-overflow:ellipsis;white-space:nowrap;" title="${esc(it.descricao || "")}">${esc(it.descricao || "-")}</td>
                    <td style="padding:6px 8px;text-align:center;">
                      <span style="font-size:10px;font-weight:700;padding:2px 6px;border-radius:4px;background:${pago ? "#dcfce7" : "#fef3c7"};color:${pago ? "#065f46" : "#92400e"};">${esc(it.status)}</span>
                    </td>
                    <td style="padding:6px 8px;text-align:right;font-weight:700;font-variant-numeric:tabular-nums;">${fmtBrl(it.valor)}</td>
                  </tr>
                `;
              })
              .join("")}
          </tbody>
        </table>
      `;
    } catch (err) {
      body.innerHTML = `<div style="color:#dc2626;padding:16px;font-size:12.5px;">❌ ${esc(err.message)}</div>`;
    }
  }

  async function aplicarMetasPadrao() {
    if (!confirm(`Aplicar as 18 metas mensais padrão para o ano ${_state.ano}? (Metas já personalizadas não serão sobrescritas)`)) {
      return;
    }
    try {
      const resp = await reqAuth(`${ORC_API}/seed-padrao`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ ano: _state.ano, sobrescrever: false }),
      });
      const data = await resp.json();
      if (!resp.ok || !data.success) throw new Error(data.detail || "Erro ao aplicar metas padrão");
      toast(`Metas padrão aplicadas (${data.criados} criadas).`, "sucesso");
      carregarPainel();
    } catch (err) {
      toast("Erro ao aplicar metas: " + err.message, "erro");
    }
  }

  function imprimirPdfExecutivo() {
    if (!_dadosAtual) {
      toast("Carregue o orçamento antes de imprimir.", "erro");
      return;
    }
    const d = _dadosAtual;
    const p = d.painel;
    const linhas = p.fluxo_anual || [];
    const rowsHtml = linhas
      .map(
        (ln) => `
      <tr>
        <td style="font-weight:700;">${esc(ln.grupo_nome)}</td>
        <td style="text-align:right;color:#065f46;font-weight:700;">${fmtNum(ln.orc_mes)}</td>
        ${(ln.meses || []).map((v) => `<td style="text-align:right;">${fmtCelula(v)}</td>`).join("")}
        <td style="text-align:right;font-weight:800;">${fmtNum(ln.total)}</td>
        <td style="text-align:right;">${fmtNum(ln.media_mes)}</td>
        <td style="text-align:right;color:#065f46;font-weight:700;">${ln.orc_ano > 0 ? fmtNum(ln.orc_ano) : "-"}</td>
        <td style="text-align:right;font-weight:700;color:${ln.dif != null && ln.dif < 0 ? "#dc2626" : "#065f46"};">${ln.dif == null ? "-" : fmtNum(ln.dif)}</td>
      </tr>`
      )
      .join("");

    const w = window.open("", "_blank", "width=1180,height=800");
    if (!w) {
      alert("Libere pop-ups para gerar o PDF Executivo.");
      return;
    }
    w.document.write(`<!DOCTYPE html><html lang="pt-BR"><head><meta charset="utf-8"><title>JR FinCloud — Orçamento: ${esc(p.gestor)} (${esc(d.mes_label)})</title>
      <style>
        @page { size: A4 landscape; margin: 10mm; }
        body { font-family: Inter, Segoe UI, Arial, sans-serif; color: #0f172a; font-size: 10px; margin: 0; }
        .top { background: #0f172a; color: #ffffff; padding: 10px 14px; border-bottom: 3px solid #059669; margin-bottom: 10px; }
        .top h1 { font-size: 14px; margin: 0 0 2px 0; }
        .top .sub { font-size: 10px; opacity: 0.85; }
        .kpis { display: grid; grid-template-columns: repeat(6, 1fr); gap: 8px; margin-bottom: 12px; }
        .kpi { border: 1px solid #cbd5e1; border-left: 3px solid #065f46; border-radius: 5px; padding: 7px 9px; }
        .kpi .l { font-size: 8.5px; text-transform: uppercase; color: #64748b; font-weight: 700; }
        .kpi .v { font-size: 12.5px; font-weight: 800; margin-top: 2px; }
        table { width: 100%; border-collapse: collapse; font-size: 9.5px; }
        th, td { border-bottom: 1px solid #e2e8f0; padding: 4px 5px; }
        th { background: #0f172a; color: #ffffff; font-weight: 700; text-align: right; }
        th:first-child { text-align: left; }
      </style></head><body>
      <div class="top">
        <h1>JR FinCloud — Orçamento Executivo: ${esc(p.gestor)}</h1>
        <div class="sub">Competência: <strong>${esc(d.mes_label)}</strong> • Regime: <strong>${esc(d.modo)}</strong> • Gerado em: ${new Date().toLocaleString("pt-BR")}</div>
      </div>
      <div class="kpis">
        <div class="kpi"><div class="l">Orçado (${esc(d.mes_label)})</div><div class="v">${fmtBrl(p.mes.total.orcado)}</div></div>
        <div class="kpi" style="border-left-color:#d97706;"><div class="l">Previsto (${esc(d.mes_label)})</div><div class="v" style="color:#b45309;">${fmtBrl(p.mes.total.previsto)}</div></div>
        <div class="kpi"><div class="l">Realizado (${esc(d.mes_label)})</div><div class="v" style="color:#065f46;">${fmtBrl(p.mes.total.realizado)}</div></div>
        <div class="kpi"><div class="l">Orçado ${d.ano}</div><div class="v">${fmtBrl(p.acumulado.total.orcado)}</div></div>
        <div class="kpi" style="border-left-color:#d97706;"><div class="l">Previsto ${d.ano}</div><div class="v" style="color:#b45309;">${fmtBrl(p.acumulado.total.previsto)}</div></div>
        <div class="kpi"><div class="l">Realizado ${d.ano}</div><div class="v" style="color:#065f46;">${fmtBrl(p.acumulado.total.realizado)}</div></div>
      </div>
      <table>
        <thead><tr><th>Categoria</th><th>Orç/Mês</th>${MESES_NOMES.map((m) => `<th>${m}</th>`).join("")}<th>Total</th><th>Média</th><th>Orç. Ano</th><th>Dif.</th></tr></thead>
        <tbody>${rowsHtml}</tbody>
      </table>
      <script>window.onload = () => setTimeout(() => window.print(), 250);</script>
    </body></html>`);
    w.document.close();
  }

  async function exportarExcel() {
    const qs = new URLSearchParams({
      ano: String(_state.ano),
      mes: String(_state.mes),
      modo: _state.modo,
    });
    if (_state.gestor && _state.gestor !== "Visão Geral") qs.set("gestor", _state.gestor);
    if (_state.centroCustoId) qs.set("centro_custo_id", _state.centroCustoId);
    try {
      const resp = await reqAuth(`${ORC_API}/exportar-xlsx?${qs.toString()}`);
      if (!resp.ok) throw new Error("Falha ao gerar Excel");
      const blob = await resp.blob();
      const url = URL.createObjectURL(blob);
      const a = document.createElement("a");
      a.href = url;
      a.download = `Orcamento_Gestores_${_state.ano}_${String(_state.mes).padStart(2, "0")}.xlsx`;
      document.body.appendChild(a);
      a.click();
      a.remove();
      URL.revokeObjectURL(url);
      toast("Excel do Orçamento exportado!", "sucesso");
    } catch (err) {
      toast("Erro ao exportar Excel: " + err.message, "erro");
    }
  }

  function abrirModalOrcamentoExecutivo(gestorInicial) {
    ensureModalDOM();
    if (gestorInicial && typeof gestorInicial === "string") {
      _state.gestor = gestorInicial;
    }
    const modal = document.getElementById("modal-orcamento-executivo");
    if (modal) modal.style.display = "flex";
    carregarPainel();
  }

  function fecharModalOrcamentoExecutivo() {
    const modal = document.getElementById("modal-orcamento-executivo");
    if (modal) modal.style.display = "none";
  }

  window.abrirModalOrcamentoExecutivo = abrirModalOrcamentoExecutivo;
  window.fecharModalOrcamentoExecutivo = fecharModalOrcamentoExecutivo;
})();
