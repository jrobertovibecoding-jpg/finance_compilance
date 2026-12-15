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

    const modal = document.createElement("div");
    modal.id = "modal-orcamento-executivo";
    modal.style.cssText = [
      "display:none",
      "position:fixed",
      "inset:0",
      "z-index:10050",
      "background:rgba(15,23,42,0.72)",
      "backdrop-filter:blur(2px)",
      "align-items:center",
      "justify-content:center",
      "padding:14px",
      "font-family:-apple-system,BlinkMacSystemFont,'Segoe UI',Roboto,sans-serif",
    ].join(";");

    modal.innerHTML = `
      <div style="background:#f1f5f9;width:min(1460px,98vw);height:min(94vh,940px);border-radius:12px;display:flex;flex-direction:column;overflow:hidden;box-shadow:0 24px 60px rgba(15,23,42,0.45);border:1px solid #cbd5e1;">
        <!-- TOP HEADER -->
        <div style="background:#ffffff;border-bottom:1px solid #e2e8f0;padding:10px 18px;display:flex;align-items:center;justify-content:space-between;gap:12px;flex-wrap:wrap;">
          <div style="display:flex;align-items:center;gap:10px;">
            <span style="background:#2563eb;color:#fff;font-weight:800;font-size:13px;padding:6px 11px;border-radius:8px;letter-spacing:0.2px;">💼 Orçamento</span>
            <div>
              <div style="font-size:14.5px;font-weight:800;color:#0f172a;line-height:1.2;">Orçamento Executivo por Gestor</div>
              <div style="font-size:11px;color:#64748b;">Tempo real com Contas a Pagar, Rateios, Conciliação OFX e Receita Bruta do DRE</div>
            </div>
          </div>

          <div style="display:flex;align-items:center;gap:8px;flex-wrap:wrap;">
            <label style="font-size:11.5px;color:#475569;font-weight:600;">Mês:
              <select id="orc-sel-mes" style="margin-left:4px;padding:5px 8px;border:1px solid #cbd5e1;border-radius:6px;font-size:12px;background:#fff;color:#0f172a;font-weight:600;"></select>
            </label>
            <label style="font-size:11.5px;color:#475569;font-weight:600;">Ano:
              <select id="orc-sel-ano" style="margin-left:4px;padding:5px 8px;border:1px solid #cbd5e1;border-radius:6px;font-size:12px;background:#fff;color:#0f172a;font-weight:600;"></select>
            </label>
            <label style="font-size:11.5px;color:#475569;font-weight:600;">Centro de Custo:
              <select id="orc-sel-cc" style="margin-left:4px;padding:5px 8px;border:1px solid #cbd5e1;border-radius:6px;font-size:12px;background:#fff;color:#0f172a;max-width:210px;">
                <option value="">Todos</option>
              </select>
            </label>

            <!-- Segmented Toggle Previsto | Realizado -->
            <div style="display:inline-flex;background:#e2e8f0;padding:2px;border-radius:7px;margin-left:4px;">
              <button type="button" id="orc-btn-previsto" style="border:none;padding:5px 12px;border-radius:5px;font-size:12px;font-weight:700;cursor:pointer;transition:all .15s;">Previsto</button>
              <button type="button" id="orc-btn-realizado" style="border:none;padding:5px 12px;border-radius:5px;font-size:12px;font-weight:700;cursor:pointer;transition:all .15s;">Realizado</button>
            </div>

            <button type="button" id="orc-btn-seed" title="Aplicar as 18 metas mensais padrão BOAH para este ano" style="background:#eef2ff;color:#4338ca;border:1px solid #c7d2fe;padding:5px 10px;border-radius:6px;font-size:11.5px;font-weight:700;cursor:pointer;">✨ Metas Padrão BOAH</button>
            <button type="button" id="orc-btn-pdf" title="Imprimir / Salvar PDF Executivo deste Gestor ou Visão Geral" style="background:#0f172a;color:#ffffff;border:none;padding:5px 11px;border-radius:6px;font-size:11.5px;font-weight:700;cursor:pointer;">🖨️ PDF Executivo</button>
            <button type="button" id="orc-btn-excel" title="Exportar painel completo para Excel (.xlsx)" style="background:#059669;color:#ffffff;border:none;padding:5px 11px;border-radius:6px;font-size:11.5px;font-weight:700;cursor:pointer;">📊 Excel</button>
            <button type="button" id="orc-btn-fechar" style="background:#f8fafc;color:#334155;border:1px solid #cbd5e1;padding:5px 10px;border-radius:6px;font-size:12px;font-weight:700;cursor:pointer;">✕</button>
          </div>
        </div>

        <!-- 10-TAB GESTOR BAR -->
        <div id="orc-tabs-bar" style="background:#ffffff;border-bottom:1px solid #e2e8f0;padding:0 16px;display:flex;align-items:center;gap:4px;overflow-x:auto;white-space:nowrap;flex-shrink:0;"></div>

        <!-- BODY -->
        <div id="orc-body" style="flex:1;overflow-y:auto;padding:14px 18px 24px 18px;">
          <div style="text-align:center;padding:50px;color:#64748b;font-size:13px;">Carregando Orçamento Executivo...</div>
        </div>
      </div>

      <!-- DRILL-DOWN OVERLAY -->
      <div id="orc-drilldown-overlay" style="display:none;position:fixed;inset:0;z-index:10080;background:rgba(15,23,42,0.55);align-items:center;justify-content:center;padding:16px;">
        <div style="background:#ffffff;width:min(980px,95vw);max-height:85vh;border-radius:10px;display:flex;flex-direction:column;overflow:hidden;box-shadow:0 20px 50px rgba(0,0,0,0.35);border:1px solid #cbd5e1;">
          <div style="padding:12px 16px;border-bottom:1px solid #e2e8f0;display:flex;justify-content:space-between;align-items:center;background:#f8fafc;">
            <div>
              <div id="orc-dd-titulo" style="font-size:14px;font-weight:800;color:#0f172a;">Lançamentos do Orçamento</div>
              <div id="orc-dd-sub" style="font-size:11.5px;color:#64748b;"></div>
            </div>
            <button type="button" id="orc-dd-fechar" style="background:#fff;border:1px solid #cbd5e1;border-radius:6px;padding:4px 10px;font-size:12px;font-weight:700;cursor:pointer;color:#334155;">✕ Fechar</button>
          </div>
          <div id="orc-dd-body" style="flex:1;overflow:auto;padding:12px 16px;"></div>
        </div>
      </div>
    `;

    document.body.appendChild(modal);

    // Populate month/year selects
    const selMes = document.getElementById("orc-sel-mes");
    MESES_NOMES.forEach((m, idx) => {
      const opt = document.createElement("option");
      opt.value = String(idx + 1);
      opt.textContent = m;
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
      btnP.style.background = "#2563eb";
      btnP.style.color = "#ffffff";
      btnR.style.background = "transparent";
      btnR.style.color = "#475569";
    } else {
      btnR.style.background = "#059669";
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
    bodyEl.innerHTML = `<div style="text-align:center;padding:60px;color:#64748b;font-size:13px;">⏳ Carregando dados de ${_state.gestor} (${MESES_NOMES[_state.mes - 1]}/${_state.ano})...</div>`;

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
      bodyEl.innerHTML = `<div style="background:#fef2f2;border:1px solid #fecaca;color:#991b1b;padding:16px;border-radius:8px;font-size:13px;">❌ Erro ao carregar Orçamento: ${esc(err.message)}</div>`;
    }
  }

  function preencherSelectCC(lista) {
    const sel = document.getElementById("orc-sel-cc");
    if (!sel) return;
    const atual = _state.centroCustoId || "";
    const html = ['<option value="">Todos</option>']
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
            dot = `<span title="Acima do orçamento anual" style="display:inline-block;width:6px;height:6px;border-radius:50%;background:#ef4444;margin-left:5px;vertical-align:middle;"></span>`;
          }
        }
        return `<button type="button" data-gestor="${esc(g)}" style="
          background:transparent;
          border:none;
          border-bottom:${ativo ? "2.5px solid #4f46e5" : "2.5px solid transparent"};
          color:${ativo ? "#4f46e5" : "#475569"};
          font-weight:${ativo ? "700" : "500"};
          font-size:12.5px;
          padding:11px 13px;
          cursor:pointer;
          transition:all .15s;
        ">${esc(g)}${dot}</button>`;
      })
      .join("");

    bar.querySelectorAll("button[data-gestor]").forEach((btn) => {
      btn.addEventListener("click", () => {
        _state.gestor = btn.getAttribute("data-gestor");
        carregarPainel();
      });
    });
  }

  function cardTipoDespesa(titulo, bloco, corTema, compacto) {
    const isBlue = corTema === "blue";
    const bg = isBlue ? "#f0f7ff" : "#fff7ed";
    const borderLeft = isBlue ? "#2563eb" : "#ea580c";
    const titleColor = isBlue ? "#1d4ed8" : "#c2410c";
    const barColor = isBlue ? "#3b82f6" : "#f97316";
    const prevPct = Math.min(100, Math.max(0, Number(bloco.pct_prev || 0)));
    const realPct = Math.min(100, Math.max(0, Number(bloco.pct_real || 0)));
    const estourou = Number(bloco.pct_prev || 0) > 100;

    return `
      <div style="background:${bg};border:1px solid ${isBlue ? "#dbeafe" : "#ffedd5"};border-left:3.5px solid ${borderLeft};border-radius:8px;padding:${compacto ? "10px 12px" : "12px 14px"};">
        ${
          titulo
            ? `<div style="font-size:10.5px;font-weight:800;color:${titleColor};letter-spacing:0.4px;margin-bottom:8px;text-transform:uppercase;">${esc(titulo)}</div>`
            : ""
        }
        <div style="display:flex;justify-content:space-between;font-size:11.5px;margin-bottom:3px;">
          <span style="color:#64748b;">Orçado:</span>
          <span style="font-weight:700;color:#0f172a;font-variant-numeric:tabular-nums;">${fmtNum(bloco.orcado)}</span>
        </div>
        <div style="display:flex;justify-content:space-between;font-size:11.5px;margin-bottom:3px;">
          <span style="color:#64748b;">Previsto:</span>
          <span style="font-weight:700;color:#c2410c;font-variant-numeric:tabular-nums;">${fmtNum(bloco.previsto)}</span>
        </div>
        <div style="display:flex;justify-content:space-between;font-size:11.5px;margin-bottom:8px;">
          <span style="color:#64748b;">Realizado:</span>
          <span style="font-weight:700;color:#047857;font-variant-numeric:tabular-nums;">${fmtNum(bloco.realizado)}</span>
        </div>
        <!-- Dual Progress Bar -->
        <div style="position:relative;height:7px;background:#e2e8f0;border-radius:999px;overflow:hidden;margin-bottom:6px;">
          <div style="position:absolute;left:0;top:0;bottom:0;width:${prevPct}%;background:${estourou ? "#fca5a5" : isBlue ? "#bfdbfe" : "#fed7aa"};border-radius:999px;"></div>
          <div style="position:absolute;left:0;top:0;bottom:0;width:${realPct}%;background:${barColor};border-radius:999px;"></div>
        </div>
        <div style="display:flex;justify-content:space-between;font-size:10.5px;font-weight:700;">
          <span style="color:${estourou ? "#dc2626" : "#b45309"};">Prev: ${Math.round(bloco.pct_prev || 0)}%</span>
          <span style="color:#047857;">Real: ${Math.round(bloco.pct_real || 0)}%</span>
        </div>
      </div>
    `;
  }

  function renderizarCorpo(dados) {
    const bodyEl = document.getElementById("orc-body");
    const p = dados.painel;
    const mesNome = MESES_NOMES[dados.mes - 1].toUpperCase();

    const bannerSeed = !dados.tem_metas
      ? `
        <div style="background:#eef2ff;border:1px solid #c7d2fe;border-radius:8px;padding:10px 14px;margin-bottom:12px;display:flex;justify-content:space-between;align-items:center;gap:12px;flex-wrap:wrap;">
          <div style="font-size:12.5px;color:#312e81;">
            <strong>💡 Nenhuma meta mensal configurada para ${dados.ano}.</strong> Clique em <b>✨ Metas Padrão BOAH</b> para carregar automaticamente os 18 orçamentos dos gestores (ou edite qualquer linha na tabela abaixo).
          </div>
          <button type="button" id="orc-btn-seed-inline" style="background:#4f46e5;color:#fff;border:none;padding:6px 12px;border-radius:6px;font-size:12px;font-weight:700;cursor:pointer;">✨ Carregar Metas Padrão BOAH</button>
        </div>
      `
      : "";

    const recMesTxt =
      dados.receita_bruta_mes > 0
        ? `Receita Bruta (${dados.mes_label}): <strong>${fmtBrl(dados.receita_bruta_mes)}</strong> • Previsto: <strong>${(p.mes.total.pct_receita_prev || 0).toFixed(1)}%</strong> • Realizado: <strong>${(p.mes.total.pct_receita_real || 0).toFixed(1)}%</strong>`
        : `Receita Bruta (${dados.mes_label}) ainda não informada no DRE Gerencial.`;

    const recAnoTxt =
      dados.receita_bruta_ano > 0
        ? `Acumulado ${dados.ano}: <strong>${fmtBrl(dados.receita_bruta_ano)}</strong> • Prev: <strong>${(p.acumulado.total.pct_receita_prev || 0).toFixed(1)}%</strong> • Real: <strong>${(p.acumulado.total.pct_receita_real || 0).toFixed(1)}%</strong>`
        : "";

    // Mini comparativo dos 9 gestores na Visão Geral
    let rankingHtml = "";
    if (_state.gestor === "Visão Geral" && Array.isArray(dados.resumo_abas) && dados.resumo_abas.length) {
      const cards = dados.resumo_abas
        .map((r) => {
          const valM = _state.modo === "REALIZADO" ? r.realizado_mes : r.previsto_mes;
          const pctM = r.orcado_mes > 0 ? Math.round((valM / r.orcado_mes) * 100) : 0;
          const over = r.orcado_mes > 0 && valM > r.orcado_mes;
          return `
            <div class="orc-mini-gestor" data-gestor="${esc(r.gestor)}" style="background:#ffffff;border:1px solid ${over ? "#fecaca" : "#e2e8f0"};border-radius:8px;padding:8px 10px;cursor:pointer;transition:transform .1s;">
              <div style="font-size:11px;font-weight:700;color:#1e293b;white-space:nowrap;overflow:hidden;text-overflow:ellipsis;" title="${esc(r.gestor)}">${esc(r.gestor)}</div>
              <div style="display:flex;justify-content:space-between;align-items:baseline;margin-top:4px;font-variant-numeric:tabular-nums;">
                <span style="font-size:12px;font-weight:800;color:${over ? "#dc2626" : "#0f172a"};">${fmtNum(valM)}</span>
                <span style="font-size:10px;font-weight:700;color:${over ? "#dc2626" : "#64748b"};">${r.orcado_mes > 0 ? pctM + "%" : "s/ meta"}</span>
              </div>
              <div style="height:4px;background:#e2e8f0;border-radius:99px;margin-top:5px;overflow:hidden;">
                <div style="height:100%;width:${Math.min(100, pctM)}%;background:${over ? "#ef4444" : "#3b82f6"};"></div>
              </div>
            </div>
          `;
        })
        .join("");

      rankingHtml = `
        <div style="margin-bottom:14px;">
          <div style="font-size:11px;font-weight:800;color:#475569;text-transform:uppercase;letter-spacing:0.4px;margin-bottom:6px;">Raio-X por Gestor — ${esc(dados.mes_label)} (${_state.modo === "REALIZADO" ? "Realizado" : "Previsto"}) • Clique para abrir</div>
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
            : `<span style="font-weight:700;color:${ln.dif >= 0 ? "#059669" : "#dc2626"};">${fmtNum(ln.dif)}</span>`;

        const mesesTds = (ln.meses || [])
          .map((v, idx) => {
            const clickable = Math.abs(Number(v || 0)) >= 0.005;
            return `<td style="text-align:right;padding:7px 6px;font-variant-numeric:tabular-nums;${
              clickable ? "cursor:pointer;color:#0f172a;" : "color:#94a3b8;"
            }" ${
              clickable
                ? `class="orc-cell-dd" data-gestor="${esc(ln.gestor_area)}" data-grupo="${esc(ln.grupo_codigo)}" data-sub="" data-mes="${idx + 1}" data-label="${esc(ln.grupo_nome)}" title="Clique para ver lançamentos de ${MESES_NOMES[idx]}/${dados.ano}"`
                : ""
            }>${fmtCelula(v)}</td>`;
          })
          .join("");

        tbodyHtml += `
          <tr style="background:#ffffff;border-bottom:1px solid #e2e8f0;">
            <td style="padding:7px 10px;font-weight:700;color:#0f172a;white-space:nowrap;">
              <span class="orc-toggle-grp" data-key="${esc(key)}" style="display:inline-block;width:16px;cursor:${temSubs ? "pointer" : "default"};color:#64748b;user-select:none;">${
                temSubs ? (aberto ? "▾" : "▸") : "•"
              }</span>
              ${esc(ln.grupo_nome)}
              ${
                _state.gestor === "Visão Geral"
                  ? `<span style="margin-left:6px;font-size:10px;font-weight:600;color:#64748b;background:#f1f5f9;padding:1px 6px;border-radius:4px;">${esc(ln.gestor_area)}</span>`
                  : ""
              }
            </td>
            <td style="text-align:right;padding:4px 6px;background:#faf5ff;white-space:nowrap;">
              <input type="number" step="0.01" min="0" value="${Number(ln.orc_mes || 0).toFixed(2)}"
                class="orc-meta-input"
                data-gestor="${esc(ln.gestor_area)}"
                data-grupo="${esc(ln.grupo_codigo)}"
                data-nome="${esc(ln.grupo_nome)}"
                data-tipo="${esc(ln.tipo_despesa)}"
                style="width:82px;text-align:right;padding:3px 5px;border:1px solid #d8b4fe;border-radius:4px;font-size:11.5px;font-weight:700;color:#6b21a8;background:#ffffff;font-variant-numeric:tabular-nums;" />
              <button type="button" class="orc-meta-save" title="Salvar Orçamento Mensal" style="border:none;background:transparent;cursor:pointer;font-size:12px;padding:0 2px;">💾</button>
            </td>
            ${mesesTds}
            <td style="text-align:right;padding:7px 8px;font-weight:800;background:#f8fafc;color:#0f172a;font-variant-numeric:tabular-nums;cursor:pointer;"
              class="orc-cell-dd" data-gestor="${esc(ln.gestor_area)}" data-grupo="${esc(ln.grupo_codigo)}" data-sub="" data-mes="" data-label="${esc(ln.grupo_nome)} (Ano Todo)">${fmtNum(ln.total)}</td>
            <td style="text-align:right;padding:7px 6px;color:#475569;font-variant-numeric:tabular-nums;">${fmtNum(ln.media_mes)}</td>
            <td style="text-align:right;padding:7px 8px;font-weight:700;color:#6b21a8;background:#faf5ff;font-variant-numeric:tabular-nums;">${ln.orc_ano > 0 ? fmtNum(ln.orc_ano) : "-"}</td>
            <td style="text-align:right;padding:7px 8px;font-variant-numeric:tabular-nums;">${difHtml}</td>
          </tr>
        `;

        if (aberto && temSubs) {
          ln.subcategorias.forEach((sub) => {
            const subMesesTds = (sub.meses || [])
              .map((v, idx) => {
                const clickable = Math.abs(Number(v || 0)) >= 0.005;
                return `<td style="text-align:right;padding:5px 6px;font-size:11px;font-variant-numeric:tabular-nums;${
                  clickable ? "cursor:pointer;color:#334155;" : "color:#cbd5e1;"
                }" ${
                  clickable
                    ? `class="orc-cell-dd" data-gestor="${esc(ln.gestor_area)}" data-grupo="${esc(ln.grupo_codigo)}" data-sub="${esc(sub.subcategoria_codigo)}" data-mes="${idx + 1}" data-label="${esc(sub.subcategoria_nome)}"`
                    : ""
                }>${fmtCelula(v)}</td>`;
              })
              .join("");

            tbodyHtml += `
              <tr style="background:#f8fafc;border-bottom:1px solid #f1f5f9;">
                <td style="padding:5px 10px 5px 30px;font-size:11.5px;color:#475569;white-space:nowrap;">${esc(sub.subcategoria_nome)}</td>
                <td style="text-align:right;padding:5px 6px;font-size:11px;color:#94a3b8;">${sub.orc_mes > 0 ? fmtNum(sub.orc_mes) : "-"}</td>
                ${subMesesTds}
                <td style="text-align:right;padding:5px 8px;font-size:11.5px;font-weight:700;color:#334155;font-variant-numeric:tabular-nums;cursor:pointer;"
                  class="orc-cell-dd" data-gestor="${esc(ln.gestor_area)}" data-grupo="${esc(ln.grupo_codigo)}" data-sub="${esc(sub.subcategoria_codigo)}" data-mes="" data-label="${esc(sub.subcategoria_nome)} (Ano Todo)">${fmtNum(sub.total)}</td>
                <td style="text-align:right;padding:5px 6px;font-size:11px;color:#64748b;font-variant-numeric:tabular-nums;">${fmtNum(sub.media_mes)}</td>
                <td style="text-align:right;padding:5px 8px;font-size:11px;color:#94a3b8;">${sub.orc_ano > 0 ? fmtNum(sub.orc_ano) : "-"}</td>
                <td style="text-align:right;padding:5px 8px;font-size:11px;color:#94a3b8;">${sub.dif == null ? "-" : fmtNum(sub.dif)}</td>
              </tr>
            `;
          });
        }
      });

      const totDif = totOrcAno > 0 ? totOrcAno - totGeral : null;
      tbodyHtml += `
        <tr style="background:#e2e8f0;font-weight:800;color:#0f172a;border-top:2px solid #cbd5e1;">
          <td style="padding:8px 10px;">TOTAL — ${esc(p.gestor)}</td>
          <td style="text-align:right;padding:8px 8px;color:#581c87;font-variant-numeric:tabular-nums;">${fmtNum(totOrcMes)}</td>
          ${totMeses.map((v) => `<td style="text-align:right;padding:8px 6px;font-variant-numeric:tabular-nums;">${fmtCelula(v)}</td>`).join("")}
          <td style="text-align:right;padding:8px 8px;font-variant-numeric:tabular-nums;">${fmtNum(totGeral)}</td>
          <td style="text-align:right;padding:8px 6px;font-variant-numeric:tabular-nums;">${fmtNum(totGeral / 12)}</td>
          <td style="text-align:right;padding:8px 8px;color:#581c87;font-variant-numeric:tabular-nums;">${totOrcAno > 0 ? fmtNum(totOrcAno) : "-"}</td>
          <td style="text-align:right;padding:8px 8px;color:${totDif != null && totDif < 0 ? "#dc2626" : "#059669"};font-variant-numeric:tabular-nums;">${totDif == null ? "-" : fmtNum(totDif)}</td>
        </tr>
      `;
    }

    // Alerta executivo automático de estouro (>= 80% / >= 100%)
    let alertaMetaHtml = "";
    const pctMesAtivo =
      _state.modo === "REALIZADO" ? Number(p.mes.total.pct_real || 0) : Number(p.mes.total.pct_prev || 0);
    if (p.mes.total.orcado > 0 && pctMesAtivo >= 100) {
      alertaMetaHtml = `
        <div style="background:#fef2f2;border:1px solid #fecaca;border-left:4px solid #dc2626;border-radius:8px;padding:9px 14px;margin-bottom:12px;display:flex;justify-content:space-between;align-items:center;gap:10px;flex-wrap:wrap;font-size:12px;color:#991b1b;">
          <span>🚨 <strong>Alerta de Estouro (${esc(p.gestor)} — ${esc(dados.mes_label)}):</strong> consumo em <strong>${pctMesAtivo.toFixed(1)}%</strong> do orçamento mensal (${fmtBrl(_state.modo === "REALIZADO" ? p.mes.total.realizado : p.mes.total.previsto)} vs meta ${fmtBrl(p.mes.total.orcado)}).</span>
          <span style="font-weight:800;background:#fee2e2;padding:2px 8px;border-radius:999px;">Acima da Meta</span>
        </div>`;
    } else if (p.mes.total.orcado > 0 && pctMesAtivo >= 80) {
      alertaMetaHtml = `
        <div style="background:#fffbeb;border:1px solid #fde68a;border-left:4px solid #d97706;border-radius:8px;padding:9px 14px;margin-bottom:12px;display:flex;justify-content:space-between;align-items:center;gap:10px;flex-wrap:wrap;font-size:12px;color:#92400e;">
          <span>⚠️ <strong>Atenção Orçamentária (${esc(p.gestor)} — ${esc(dados.mes_label)}):</strong> já consumiu <strong>${pctMesAtivo.toFixed(1)}%</strong> da meta mensal.</span>
          <span style="font-weight:800;background:#fef3c7;padding:2px 8px;border-radius:999px;">Zona de Atenção (&ge; 80%)</span>
        </div>`;
    }

    bodyEl.innerHTML = `
      ${bannerSeed}
      ${alertaMetaHtml}
      <!-- 2-COLUMN EXECUTIVE HEADER -->
      <div style="display:grid;grid-template-columns:1.18fr 1fr;gap:14px;margin-bottom:14px;">
        <!-- LEFT CARD: FIXAS x VARIÁVEIS (MÊS + ACUMULADO) -->
        <div style="background:#ffffff;border:1px solid #e2e8f0;border-radius:10px;padding:14px 16px;box-shadow:0 1px 3px rgba(15,23,42,0.04);">
          <div style="font-size:15px;font-weight:800;color:#0f172a;margin-bottom:10px;">${esc(p.gestor)}</div>
          <div style="font-size:10px;font-weight:800;color:#64748b;letter-spacing:0.6px;margin-bottom:6px;">${mesNome}</div>
          <div style="display:grid;grid-template-columns:1fr 1fr;gap:10px;margin-bottom:12px;">
            ${cardTipoDespesa("Despesas Fixas", p.mes.fixas, "blue", false)}
            ${cardTipoDespesa("Despesas Variáveis", p.mes.variaveis, "orange", false)}
          </div>
          <div style="font-size:10px;font-weight:800;color:#64748b;letter-spacing:0.6px;margin-bottom:6px;">ACUMULADO ${dados.ano}</div>
          <div style="display:grid;grid-template-columns:1fr 1fr;gap:10px;">
            ${cardTipoDespesa("", p.acumulado.fixas, "blue", true)}
            ${cardTipoDespesa("", p.acumulado.variaveis, "orange", true)}
          </div>
        </div>

        <!-- RIGHT CARD: RESUMO DO MÊS + ACUMULADO + % RECEITA -->
        <div style="background:#ffffff;border:1px solid #e2e8f0;border-radius:10px;padding:14px 16px;box-shadow:0 1px 3px rgba(15,23,42,0.04);display:flex;flex-direction:column;justify-content:space-between;">
          <div>
            <div style="font-size:15px;font-weight:800;color:#0f172a;margin-bottom:12px;">Resumo — ${esc(dados.mes_label)}</div>
            <div style="display:grid;grid-template-columns:repeat(3,1fr);gap:10px;margin-bottom:18px;">
              <div style="background:#eef2ff;border:1px solid #e0e7ff;border-radius:8px;padding:14px 10px;text-align:center;">
                <div style="font-size:11px;font-weight:700;color:#4f46e5;margin-bottom:4px;">Orçado</div>
                <div style="font-size:19px;font-weight:800;color:#3730a3;font-variant-numeric:tabular-nums;">${fmtNum(p.mes.total.orcado)}</div>
              </div>
              <div style="background:#fefce8;border:1px solid #fef08a;border-radius:8px;padding:14px 10px;text-align:center;">
                <div style="font-size:11px;font-weight:700;color:#b45309;margin-bottom:4px;">Previsto</div>
                <div style="font-size:19px;font-weight:800;color:#b45309;font-variant-numeric:tabular-nums;">${fmtNum(p.mes.total.previsto)}</div>
              </div>
              <div style="background:#ecfdf5;border:1px solid #d1fae5;border-radius:8px;padding:14px 10px;text-align:center;">
                <div style="font-size:11px;font-weight:700;color:#047857;margin-bottom:4px;">Realizado</div>
                <div style="font-size:19px;font-weight:800;color:#047857;font-variant-numeric:tabular-nums;">${fmtNum(p.mes.total.realizado)}</div>
              </div>
            </div>

            <div style="border-top:1px solid #e2e8f0;padding-top:14px;">
              <div style="font-size:12px;font-weight:700;color:#475569;margin-bottom:10px;">Acumulado ${dados.ano}</div>
              <div style="display:grid;grid-template-columns:repeat(3,1fr);gap:10px;text-align:center;">
                <div>
                  <div style="font-size:10.5px;color:#64748b;">Orçado</div>
                  <div style="font-size:15px;font-weight:800;color:#3730a3;font-variant-numeric:tabular-nums;">${fmtNum(p.acumulado.total.orcado)}</div>
                </div>
                <div>
                  <div style="font-size:10.5px;color:#64748b;">Previsto</div>
                  <div style="font-size:15px;font-weight:800;color:#c2410c;font-variant-numeric:tabular-nums;">${fmtNum(p.acumulado.total.previsto)}</div>
                </div>
                <div>
                  <div style="font-size:10.5px;color:#64748b;">Realizado</div>
                  <div style="font-size:15px;font-weight:800;color:#047857;font-variant-numeric:tabular-nums;">${fmtNum(p.acumulado.total.realizado)}</div>
                </div>
              </div>
            </div>
          </div>

          <div style="margin-top:14px;background:#f8fafc;border:1px solid #e2e8f0;border-radius:7px;padding:9px 12px;font-size:11px;color:#475569;line-height:1.5;">
            <div>📈 ${recMesTxt}</div>
            ${recAnoTxt ? `<div>📊 ${recAnoTxt}</div>` : ""}
          </div>
        </div>
      </div>

      ${rankingHtml}

      <!-- FLUXO ANUAL TABLE -->
      <div style="background:#ffffff;border:1px solid #e2e8f0;border-radius:10px;overflow:hidden;box-shadow:0 1px 3px rgba(15,23,42,0.04);">
        <div style="padding:11px 14px;border-bottom:1px solid #e2e8f0;display:flex;justify-content:space-between;align-items:center;flex-wrap:wrap;gap:8px;">
          <div style="font-size:14px;font-weight:800;color:#0f172a;">Fluxo Anual — ${esc(p.gestor)}</div>
          <div style="font-size:11px;color:#64748b;">Clique em um valor para ver os lançamentos • Edite o <b>Orç/Mês</b> e clique em 💾</div>
        </div>
        <div style="overflow-x:auto;">
          <table style="width:100%;border-collapse:collapse;font-size:11.5px;">
            <thead>
              <tr style="background:#f8fafc;border-bottom:1.5px solid #cbd5e1;color:#334155;">
                <th style="text-align:left;padding:8px 10px;white-space:nowrap;">Categoria / Subcategoria</th>
                <th style="text-align:right;padding:8px 8px;background:#f3e8ff;color:#581c87;white-space:nowrap;">Orç/Mês</th>
                ${MESES_NOMES.map((m) => `<th style="text-align:right;padding:8px 6px;white-space:nowrap;">${m}</th>`).join("")}
                <th style="text-align:right;padding:8px 8px;background:#f1f5f9;white-space:nowrap;">Total</th>
                <th style="text-align:right;padding:8px 6px;white-space:nowrap;">Média/Mês</th>
                <th style="text-align:right;padding:8px 8px;background:#f3e8ff;color:#581c87;white-space:nowrap;">Orç. Ano</th>
                <th style="text-align:right;padding:8px 8px;white-space:nowrap;">Dif.</th>
              </tr>
            </thead>
            <tbody>${tbodyHtml}</tbody>
          </table>
        </div>
      </div>
    `;

    // Wire inline seed button
    const btnSeedInline = document.getElementById("orc-btn-seed-inline");
    if (btnSeedInline) btnSeedInline.addEventListener("click", aplicarMetasPadrao);

    // Wire mini gestor cards
    bodyEl.querySelectorAll(".orc-mini-gestor").forEach((el) => {
      el.addEventListener("click", () => {
        _state.gestor = el.getAttribute("data-gestor");
        carregarPainel();
      });
    });

    // Wire group expand/collapse
    bodyEl.querySelectorAll(".orc-toggle-grp").forEach((el) => {
      el.addEventListener("click", () => {
        const key = el.getAttribute("data-key");
        if (_gruposAbertos.has(key)) _gruposAbertos.delete(key);
        else _gruposAbertos.add(key);
        renderizarCorpo(_dadosAtual);
      });
    });

    // Wire inline budget save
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

    // Wire drilldown cells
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
          <span>Total: <strong style="color:#0f172a;font-size:13.5px;">${fmtBrl(data.total)}</strong></span>
        </div>
        <table style="width:100%;border-collapse:collapse;font-size:11.5px;">
          <thead>
            <tr style="background:#f8fafc;border-bottom:1.5px solid #cbd5e1;color:#334155;">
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
                  <tr style="border-bottom:1px solid #f1f5f9;">
                    <td style="padding:6px 8px;white-space:nowrap;">${esc(it.dt_vencimento || "-")}</td>
                    <td style="padding:6px 8px;font-family:monospace;white-space:nowrap;">${esc(it.numero_documento || "-")}</td>
                    <td style="padding:6px 8px;font-weight:600;color:#0f172a;">${esc(it.favorecido || "-")}</td>
                    <td style="padding:6px 8px;color:#475569;">${esc(it.subcategoria || "-")}</td>
                    <td style="padding:6px 8px;color:#64748b;max-width:220px;overflow:hidden;text-overflow:ellipsis;white-space:nowrap;" title="${esc(it.descricao || "")}">${esc(it.descricao || "-")}</td>
                    <td style="padding:6px 8px;text-align:center;">
                      <span style="font-size:10px;font-weight:700;padding:2px 6px;border-radius:4px;background:${pago ? "#dcfce7" : "#fef3c7"};color:${pago ? "#166534" : "#92400e"};">${esc(it.status)}</span>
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
    if (!confirm(`Aplicar as 18 metas mensais padrão BOAH para o ano ${_state.ano}? (Metas que você já personalizou não serão sobrescritas)`)) {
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
      toast(`Metas padrão BOAH aplicadas (${data.criados} criadas).`, "sucesso");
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
        <td style="text-align:right;color:#581c87;font-weight:700;">${fmtNum(ln.orc_mes)}</td>
        ${(ln.meses || []).map((v) => `<td style="text-align:right;">${fmtCelula(v)}</td>`).join("")}
        <td style="text-align:right;font-weight:800;">${fmtNum(ln.total)}</td>
        <td style="text-align:right;">${fmtNum(ln.media_mes)}</td>
        <td style="text-align:right;color:#581c87;font-weight:700;">${ln.orc_ano > 0 ? fmtNum(ln.orc_ano) : "-"}</td>
        <td style="text-align:right;font-weight:700;color:${ln.dif != null && ln.dif < 0 ? "#dc2626" : "#059669"};">${ln.dif == null ? "-" : fmtNum(ln.dif)}</td>
      </tr>`
      )
      .join("");

    const w = window.open("", "_blank", "width=1180,height=800");
    if (!w) {
      alert("Libere pop-ups para gerar o PDF Executivo.");
      return;
    }
    w.document.write(`<!DOCTYPE html><html lang="pt-BR"><head><meta charset="utf-8"><title>Orçamento Executivo — ${esc(p.gestor)} (${esc(d.mes_label)})</title>
      <style>
        @page { size: A4 landscape; margin: 10mm; }
        body { font-family: Inter, Segoe UI, Arial, sans-serif; color: #0f172a; font-size: 10px; margin: 0; }
        h1 { font-size: 15px; margin: 0 0 3px 0; }
        .sub { color: #475569; margin-bottom: 10px; font-size: 10.5px; }
        .kpis { display: grid; grid-template-columns: repeat(6, 1fr); gap: 8px; margin-bottom: 12px; }
        .kpi { border: 1px solid #cbd5e1; border-radius: 6px; padding: 7px 9px; }
        .kpi .l { font-size: 9px; text-transform: uppercase; color: #64748b; font-weight: 700; }
        .kpi .v { font-size: 13px; font-weight: 800; margin-top: 2px; }
        table { width: 100%; border-collapse: collapse; font-size: 9.5px; }
        th, td { border-bottom: 1px solid #e2e8f0; padding: 4px 5px; }
        th { background: #f8fafc; font-weight: 700; color: #334155; text-align: right; }
        th:first-child { text-align: left; }
      </style></head><body>
      <h1>JR FinCloud — Orçamento Executivo: ${esc(p.gestor)}</h1>
      <div class="sub">Competência: <strong>${esc(d.mes_label)}</strong> • Visão: <strong>${esc(d.modo)}</strong> • Gerado em: ${new Date().toLocaleString("pt-BR")}</div>
      <div class="kpis">
        <div class="kpi"><div class="l">Orçado (${esc(d.mes_label)})</div><div class="v" style="color:#3730a3;">${fmtBrl(p.mes.total.orcado)}</div></div>
        <div class="kpi"><div class="l">Previsto (${esc(d.mes_label)})</div><div class="v" style="color:#b45309;">${fmtBrl(p.mes.total.previsto)}</div></div>
        <div class="kpi"><div class="l">Realizado (${esc(d.mes_label)})</div><div class="v" style="color:#047857;">${fmtBrl(p.mes.total.realizado)}</div></div>
        <div class="kpi"><div class="l">Orçado ${d.ano}</div><div class="v" style="color:#3730a3;">${fmtBrl(p.acumulado.total.orcado)}</div></div>
        <div class="kpi"><div class="l">Previsto ${d.ano}</div><div class="v" style="color:#b45309;">${fmtBrl(p.acumulado.total.previsto)}</div></div>
        <div class="kpi"><div class="l">Realizado ${d.ano}</div><div class="v" style="color:#047857;">${fmtBrl(p.acumulado.total.realizado)}</div></div>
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
