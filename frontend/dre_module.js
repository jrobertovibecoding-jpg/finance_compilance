(function () {
  "use strict";

  const DRE_API = "/api/v2/relatorios";
  let _dreAtual = null;
  let _receitasAtual = [];
  let _abertosSec = new Set(["1", "2", "4", "5", "7"]);
  let _abertosGrp = new Set();

  const CANAIS_SUGERIDOS = [
    "Boah - Barra",
    "Boah - SDB",
    "Boah - Vilas",
    "Boah - Horto",
    "Boah - Paseo",
    "Boah - Matriz",
    "E-commerce / Olist Vnda",
    "Direct / Social Selling",
    "Solar - Geral",
    "Adquirente - Getnet",
    "Adquirente - Pagar.me",
  ];

  function esc(v) {
    return String(v == null ? "" : v)
      .replace(/&/g, "&amp;")
      .replace(/</g, "&lt;")
      .replace(/>/g, "&gt;")
      .replace(/"/g, "&quot;")
      .replace(/'/g, "&#39;");
  }

  function brl(v) {
    if (v == null || v === "") return "-";
    return Number(v || 0).toLocaleString("pt-BR", { style: "currency", currency: "BRL" });
  }

  function pct(v) {
    if (v == null || v === "") return "-";
    return `${Number(v).toFixed(1)}%`;
  }

  function ahBadge(v, tipoLinha) {
    if (v == null) return `<span style="color:#94a3b8;">-</span>`;
    const n = Number(v);
    if (Math.abs(n) < 0.05) return `<span style="color:#64748b;">0,0%</span>`;
    const subiu = n > 0;
    const bom = tipoLinha === "RECEITA" || tipoLinha === "SUBTOTAL" || tipoLinha === "RESULTADO" ? subiu : !subiu;
    const cor = bom ? "#059669" : "#dc2626";
    const seta = subiu ? "▲" : "▼";
    return `<span style="color:${cor};font-weight:700;">${seta} ${Math.abs(n).toFixed(1)}%</span>`;
  }

  async function reqAuth(url, options) {
    if (typeof window.apiFetch === "function") {
      return window.apiFetch(url, options || {});
    }
    return fetch(url, Object.assign({ credentials: "include" }, options || {}));
  }

  function setMsg(txt, tipo) {
    const el = document.getElementById("dre-cfo-feedback");
    if (!el) return;
    if (!txt) {
      el.style.display = "none";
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
    el.textContent = txt;
  }

  function garantirDom() {
    if (document.getElementById("modal-dre-cfo")) return;

    const st = document.createElement("style");
    st.id = "dre-cfo-styles";
    st.textContent = `
      #modal-dre-cfo { display:none; position:fixed; inset:0; z-index:9999; background:rgba(15,23,42,.66); align-items:center; justify-content:center; padding:12px; }
      #modal-dre-cfo.aberto { display:flex; }
      #modal-dre-cfo .dre-box { background:#fff; width:min(1340px, 99vw); max-height:94vh; border-radius:8px; box-shadow:0 24px 60px rgba(0,0,0,.38); display:flex; flex-direction:column; overflow:hidden; font-family:inherit; }
      #modal-dre-cfo .dre-head { background:linear-gradient(135deg,#0f172a,#1e3a8a); color:#fff; padding:12px 18px; display:flex; justify-content:space-between; align-items:center; gap:12px; }
      #modal-dre-cfo .dre-body { padding:13px 16px; overflow-y:auto; display:flex; flex-direction:column; gap:10px; background:#f8fafc; }
      #modal-dre-cfo .dre-bar { background:#fff; border:1px solid #cbd5e1; border-radius:6px; padding:9px 12px; display:flex; flex-wrap:wrap; gap:10px; align-items:flex-end; }
      #modal-dre-cfo .dre-lbl { display:block; font-size:9.5px; font-weight:800; color:#475569; text-transform:uppercase; margin-bottom:2px; }
      #modal-dre-cfo .dre-inp { border:1px solid #cbd5e1; border-radius:4px; padding:5px 8px; font-size:12px; background:#fff; }
      #modal-dre-cfo .dre-btn { border:1px solid transparent; border-radius:4px; padding:6px 11px; font-size:11px; font-weight:700; cursor:pointer; display:inline-flex; align-items:center; gap:5px; }
      #modal-dre-cfo .dre-kpis { display:grid; grid-template-columns:repeat(auto-fit,minmax(190px,1fr)); gap:8px; }
      #modal-dre-cfo .dre-kpi { background:#fff; border:1px solid #cbd5e1; border-left:4px solid #1e3a8a; border-radius:6px; padding:8px 11px; }
      #modal-dre-cfo .dre-kpi span { display:block; font-size:9.5px; font-weight:800; color:#64748b; text-transform:uppercase; }
      #modal-dre-cfo .dre-kpi strong { font-size:16px; color:#0f172a; }
      #modal-dre-cfo .dre-kpi small { display:block; font-size:10.5px; font-weight:700; color:#475569; margin-top:2px; }
      #modal-dre-cfo .dre-tbl-wrap { background:#fff; border:1px solid #cbd5e1; border-radius:6px; overflow:auto; max-height:52vh; }
      #modal-dre-cfo table { width:100%; border-collapse:collapse; font-size:11.5px; }
      #modal-dre-cfo th { position:sticky; top:0; background:#0f172a; color:#fff; padding:7px 8px; text-align:left; font-weight:700; white-space:nowrap; z-index:2; }
      #modal-dre-cfo td { padding:6px 8px; border-bottom:1px solid #e2e8f0; }
      #modal-dre-cfo .num { text-align:right; font-variant-numeric:tabular-nums; white-space:nowrap; }
      #modal-dre-cfo tr.tr-sub { background:#e2e8f0; font-weight:800; color:#0f172a; }
      #modal-dre-cfo tr.tr-res { background:#dbeafe; font-weight:800; color:#1e3a8a; }
      #modal-dre-cfo tr.tr-rec { background:#ecfdf5; font-weight:800; color:#065f46; cursor:pointer; }
      #modal-dre-cfo tr.tr-sec { background:#fff; font-weight:700; color:#0f172a; cursor:pointer; }
      #modal-dre-cfo tr.tr-sec:hover, #modal-dre-cfo tr.tr-grp:hover, #modal-dre-cfo tr.tr-cnt:hover { background:#f1f5f9; }
      #modal-dre-cfo tr.tr-grp { background:#f8fafc; color:#334155; font-size:11px; cursor:pointer; }
      #modal-dre-cfo tr.tr-cnt { background:#ffffff; color:#475569; font-size:10.5px; cursor:pointer; }
      #modal-dre-cfo .dre-drill { background:#fffbeb; border:1px solid #fcd34d; border-radius:6px; padding:10px 12px; display:none; }
    `;
    document.head.appendChild(st);

    const now = new Date();
    const anoAtual = now.getFullYear();
    const mesAtual = now.getMonth() + 1;

    const wrap = document.createElement("div");
    wrap.id = "modal-dre-cfo";
    wrap.innerHTML = `
      <div class="dre-box" role="dialog" aria-modal="true" aria-label="DRE Gerencial CFO">
        <div class="dre-head">
          <div>
            <div style="font-size:15px;font-weight:800;">📊 DRE Gerencial — Padrão Executivo (CFO)</div>
            <div style="font-size:11px;opacity:.9;">Cascata Oficial (Receita Líquida → Margem de Contribuição → EBITDA → Lucro Líquido → Caixa Livre) • Competência / Caixa / Vencimento • Drill-Down</div>
          </div>
          <div style="display:flex;gap:8px;align-items:center;">
            <button type="button" id="dre-btn-toggle-rec" style="background:#10b981;color:#fff;border:none;border-radius:4px;padding:6px 11px;font-size:11px;font-weight:700;cursor:pointer;">💰 Receitas (Linx PDF / Getnet / Vnda)</button>
            <button type="button" onclick="fecharModalDreGerencial()" style="background:rgba(255,255,255,.18);color:#fff;border:none;border-radius:4px;padding:5px 10px;font-weight:700;cursor:pointer;">✕ Fechar</button>
          </div>
        </div>

        <div class="dre-body">
          <div id="dre-cfo-feedback" style="display:none;border:1px solid;border-radius:6px;padding:7px 11px;font-size:12px;font-weight:600;"></div>

          <div class="dre-bar">
            <div>
              <label class="dre-lbl">Ano</label>
              <input type="number" id="dre-f-ano" class="dre-inp" style="width:78px;" value="${anoAtual}" min="2020" max="2100">
            </div>
            <div>
              <label class="dre-lbl">Período / Visão</label>
              <select id="dre-f-mes" class="dre-inp">
                <option value="">Anual (Jan–Dez Matricial)</option>
                ${["Janeiro","Fevereiro","Março","Abril","Maio","Junho","Julho","Agosto","Setembro","Outubro","Novembro","Dezembro"]
                  .map((n, i) => `<option value="${i + 1}" ${i + 1 === mesAtual ? "selected" : ""}>${String(i + 1).padStart(2, "0")} - ${n}</option>`)
                  .join("")}
              </select>
            </div>
            <div>
              <label class="dre-lbl">Regime Contábil</label>
              <select id="dre-f-regime" class="dre-inp">
                <option value="COMPETENCIA">Competência (Data Emissão)</option>
                <option value="CAIXA">Caixa (Pagos / Conciliados)</option>
                <option value="VENCIMENTO">Orçamento (Data Vencimento)</option>
              </select>
            </div>
            <div>
              <label class="dre-lbl">Empresa / Filial</label>
              <select id="dre-f-empresa" class="dre-inp" style="min-width:170px;">
                <option value="">Todas as Empresas</option>
              </select>
            </div>
            <button type="button" id="dre-btn-atualizar" class="dre-btn" style="background:#1e3a8a;color:#fff;">🔄 Atualizar DRE</button>
            <div style="margin-left:auto;display:flex;gap:6px;">
              <button type="button" id="dre-btn-xlsx" class="dre-btn" style="background:#15803d;color:#fff;">📊 Exportar Excel (.xlsx)</button>
              <button type="button" id="dre-btn-pdf" class="dre-btn" style="background:#0f172a;color:#fff;">🖨️ Imprimir / PDF</button>
            </div>
          </div>

          <div id="dre-painel-receitas" class="dre-bar" style="display:none;flex-direction:column;align-items:stretch;border-color:#10b981;background:#ecfdf5;">
            <div style="display:flex;justify-content:space-between;align-items:center;flex-wrap:wrap;gap:8px;">
              <strong style="font-size:12px;color:#065f46;">💰 Receita Bruta do Período (Linx Microvix PDF • Getnet / Pagar.me • API Olist Vnda • Lançamento Manual)</strong>
              <div style="display:flex;gap:6px;flex-wrap:wrap;">
                <button type="button" id="dre-btn-puxar-vnda" class="dre-btn" style="background:#4338ca;color:#fff;">🛒 Puxar E-commerce da API Vnda</button>
              </div>
            </div>
            <div style="display:flex;flex-wrap:wrap;gap:8px;align-items:flex-end;background:#fff;padding:8px;border-radius:5px;border:1px solid #a7f3d0;">
              <div>
                <label class="dre-lbl">Competência (AAAA-MM)</label>
                <input type="month" id="dre-rec-comp" class="dre-inp" value="${anoAtual}-${String(mesAtual).padStart(2, "0")}">
              </div>
              <div style="flex:1;min-width:180px;">
                <label class="dre-lbl">Loja / Canal / Adquirente</label>
                <input type="text" id="dre-rec-canal" list="dre-canais-datalist" class="dre-inp" style="width:100%;" placeholder="Ex: Boah - Barra">
                <datalist id="dre-canais-datalist">${CANAIS_SUGERIDOS.map((c) => `<option value="${esc(c)}">`).join("")}</datalist>
              </div>
              <div>
                <label class="dre-lbl">Receita Bruta (R$)</label>
                <input type="number" step="0.01" id="dre-rec-bruta" class="dre-inp" style="width:125px;" placeholder="0.00">
              </div>
              <div>
                <label class="dre-lbl">Devoluções/Canc. (R$)</label>
                <input type="number" step="0.01" id="dre-rec-deduc" class="dre-inp" style="width:115px;" value="0.00">
              </div>
              <div>
                <label class="dre-lbl">Taxas Cartão (R$)</label>
                <input type="number" step="0.01" id="dre-rec-taxa" class="dre-inp" style="width:115px;" value="0.00">
              </div>
              <button type="button" id="dre-btn-salvar-rec" class="dre-btn" style="background:#059669;color:#fff;">💾 Salvar Receita</button>
            </div>
            <div style="display:flex;flex-wrap:wrap;gap:8px;align-items:center;background:#fff;padding:8px;border-radius:5px;border:1px solid #a7f3d0;">
              <span style="font-size:11px;font-weight:700;color:#065f46;">Importar Linx Vendas por Lojas (.xls / .html), PDF ou CSV:</span>
              <input type="file" id="dre-rec-arquivo" accept=".xls,.html,.htm,.pdf,.csv" class="dre-inp">
              <button type="button" id="dre-btn-importar-rec" class="dre-btn" style="background:#0f766e;color:#fff;">📥 Extrair e Salvar Receitas</button>
            </div>
            <div id="dre-lista-receitas" style="font-size:11px;"></div>
          </div>

          <div class="dre-kpis" id="dre-kpis"></div>

          <div class="dre-tbl-wrap">
            <table>
              <thead id="dre-thead"></thead>
              <tbody id="dre-tbody"></tbody>
            </table>
          </div>

          <div id="dre-drill-box" class="dre-drill"></div>
        </div>
      </div>
    `;
    document.body.appendChild(wrap);

    document.getElementById("dre-btn-toggle-rec").addEventListener("click", () => {
      const p = document.getElementById("dre-painel-receitas");
      p.style.display = p.style.display === "none" ? "flex" : "none";
      if (p.style.display === "flex") carregarReceitas();
    });
    document.getElementById("dre-btn-atualizar").addEventListener("click", carregarDre);
    document.getElementById("dre-f-mes").addEventListener("change", carregarDre);
    document.getElementById("dre-f-regime").addEventListener("change", carregarDre);
    document.getElementById("dre-f-empresa").addEventListener("change", carregarDre);
    document.getElementById("dre-btn-xlsx").addEventListener("click", () => exportarDre("xlsx"));
    document.getElementById("dre-btn-pdf").addEventListener("click", () => exportarDre("html"));
    document.getElementById("dre-btn-salvar-rec").addEventListener("click", salvarReceitaManual);
    document.getElementById("dre-btn-importar-rec").addEventListener("click", importarReceitaArquivo);
    document.getElementById("dre-btn-puxar-vnda").addEventListener("click", puxarReceitaVnda);

    wrap.addEventListener("click", (ev) => {
      if (ev.target === wrap) fecharModalDreGerencial();
    });
  }

  function obterParamsQuery() {
    const ano = document.getElementById("dre-f-ano").value || new Date().getFullYear();
    const mes = document.getElementById("dre-f-mes").value;
    const regime = document.getElementById("dre-f-regime").value || "COMPETENCIA";
    const emp = document.getElementById("dre-f-empresa").value;
    const qs = new URLSearchParams({ ano: String(ano), regime });
    if (mes) qs.set("mes", String(mes));
    if (emp) qs.set("empresa_id", emp);
    return { ano: Number(ano), mes: mes ? Number(mes) : null, regime, emp, qs: qs.toString() };
  }

  async function carregarDre() {
    const { qs, ano, mes } = obterParamsQuery();
    const compInput = document.getElementById("dre-rec-comp");
    if (compInput && mes) compInput.value = `${ano}-${String(mes).padStart(2, "0")}`;

    setMsg("Calculando DRE Gerencial...", "info");
    const resp = await reqAuth(`${DRE_API}/dre-gerencial?${qs}`);
    const data = await resp.json().catch(() => ({}));
    if (!resp.ok) {
      setMsg(data.detail || "Falha ao carregar DRE Gerencial.", "erro");
      return;
    }
    _dreAtual = data.dre;
    preencherEmpresas(_dreAtual.empresas || []);
    renderizarKpis(_dreAtual);
    renderizarTabela(_dreAtual);
    setMsg("", "info");
  }

  function preencherEmpresas(empresas) {
    const sel = document.getElementById("dre-f-empresa");
    if (!sel || sel.options.length > 1) return;
    empresas.forEach((e) => {
      const opt = document.createElement("option");
      opt.value = e.id;
      opt.textContent = e.nome;
      sel.appendChild(opt);
    });
  }

  function renderizarKpis(dre) {
    const k = dre.kpis || {};
    const semReceita = !k.receita_bruta || k.receita_bruta <= 0;
    const corEbitda = k.ebitda >= 0 ? "#059669" : "#dc2626";
    const corLucro = k.lucro_liquido_operacional >= 0 ? "#059669" : "#dc2626";
    const corCaixa = k.geracao_caixa_livre >= 0 ? "#059669" : "#dc2626";
    document.getElementById("dre-kpis").innerHTML = `
      <div class="dre-kpi" style="border-left-color:#10b981;">
        <span>Receita Bruta (${esc(dre.competencia_label)})</span>
        <strong>${brl(k.receita_bruta)}</strong>
        <small>${semReceita ? "Informe/importe em 💰 Receitas" : `Líquida: ${brl(k.receita_liquida)}`}</small>
      </div>
      <div class="dre-kpi" style="border-left-color:#0284c7;">
        <span>Margem de Contribuição</span>
        <strong>${brl(k.margem_contribuicao)}</strong>
        <small>${k.margem_contribuicao_pct != null ? `${pct(k.margem_contribuicao_pct)} s/ Receita` : "Aguardando Receita"}</small>
      </div>
      <div class="dre-kpi" style="border-left-color:${corEbitda};">
        <span>EBITDA Operacional</span>
        <strong style="color:${corEbitda};">${brl(k.ebitda)}</strong>
        <small>${k.ebitda_pct != null ? `${pct(k.ebitda_pct)} s/ Receita` : `Saídas Op.: ${brl(k.total_saidas_operacionais)}`}</small>
      </div>
      <div class="dre-kpi" style="border-left-color:${corLucro};">
        <span>Lucro Líquido Operacional</span>
        <strong style="color:${corLucro};">${brl(k.lucro_liquido_operacional)}</strong>
        <small>${k.lucro_liquido_pct != null ? `${pct(k.lucro_liquido_pct)} Margem Líquida` : "Após Desp. Financeiras"}</small>
      </div>
      <div class="dre-kpi" style="border-left-color:${corCaixa};">
        <span>Geração de Caixa Livre</span>
        <strong style="color:${corCaixa};">${brl(k.geracao_caixa_livre)}</strong>
        <small>Após CAPEX, Sócios e Mútuos</small>
      </div>
    `;
  }

  function renderizarTabela(dre) {
    const anual = dre.mes == null;
    const thead = document.getElementById("dre-thead");
    const tbody = document.getElementById("dre-tbody");
    const meses = dre.meses_labels || [];

    if (anual) {
      thead.innerHTML = `<tr>
        <th style="min-width:260px;">Estrutura do DRE (Clique p/ expandir)</th>
        ${meses.map((m) => `<th class="num">${esc(m)}</th>`).join("")}
        <th class="num">YTD (${dre.ano})</th>
        <th class="num">AV %</th>
      </tr>`;
    } else {
      thead.innerHTML = `<tr>
        <th style="min-width:300px;">Estrutura do DRE (Clique p/ expandir ou abrir Raio-X)</th>
        <th class="num">${esc(dre.competencia_label)}</th>
        <th class="num">Acumulado ${dre.ano}</th>
        <th class="num">AV %</th>
        <th class="num">AH % (vs Mês Ant.)</th>
      </tr>`;
    }

    const rows = [];
    (dre.linhas || []).forEach((ln) => {
      const temGrupos = (ln.grupos || []).length > 0;
      const aberto = _abertosSec.has(ln.codigo);
      const cls =
        ln.tipo === "RESULTADO"
          ? "tr-res"
          : ln.tipo === "SUBTOTAL"
          ? "tr-sub"
          : ln.tipo === "RECEITA"
          ? "tr-rec"
          : "tr-sec";
      const ico = temGrupos ? (aberto ? "▾ " : "▸ ") : "";

      if (anual) {
        rows.push(`<tr class="${cls}" data-sec="${esc(ln.codigo)}">
          <td>${ico}${esc(ln.titulo)}</td>
          ${ln.meses.map((v) => `<td class="num">${v ? brl(v) : "-"}</td>`).join("")}
          <td class="num"><b>${brl(ln.ytd)}</b></td>
          <td class="num">${pct(ln.av_pct)}</td>
        </tr>`);
      } else {
        rows.push(`<tr class="${cls}" data-sec="${esc(ln.codigo)}">
          <td>${ico}${esc(ln.titulo)}</td>
          <td class="num">${brl(ln.valor)}</td>
          <td class="num">${brl(ln.ytd)}</td>
          <td class="num">${pct(ln.av_pct)}</td>
          <td class="num">${ahBadge(ln.ah_pct, ln.tipo)}</td>
        </tr>`);
      }

      if (temGrupos && aberto) {
        ln.grupos.forEach((g, gi) => {
          const gKey = `${ln.codigo}::${gi}`;
          const gAberto = _abertosGrp.has(gKey);
          const gIco = (g.contas || []).length ? (gAberto ? "▾ " : "▸ ") : "• ";
          if (anual) {
            rows.push(`<tr class="tr-grp" data-grp="${esc(gKey)}">
              <td style="padding-left:20px;">${gIco}${esc(g.grupo)}</td>
              ${g.meses.map((v) => `<td class="num">${v ? brl(v) : "-"}</td>`).join("")}
              <td class="num">${brl(g.ytd)}</td>
              <td class="num">${pct(g.av_pct)}</td>
            </tr>`);
          } else {
            rows.push(`<tr class="tr-grp" data-grp="${esc(gKey)}">
              <td style="padding-left:20px;">${gIco}${esc(g.grupo)}</td>
              <td class="num">${brl(g.valor)}</td>
              <td class="num">${brl(g.ytd)}</td>
              <td class="num">${pct(g.av_pct)}</td>
              <td class="num">${ahBadge(g.ah_pct, ln.tipo)}</td>
            </tr>`);
          }

          if (gAberto && (g.contas || []).length) {
            g.contas.forEach((c, ci) => {
              const cKey = `${ln.codigo}::${gi}::${ci}`;
              if (anual) {
                rows.push(`<tr class="tr-cnt" data-cnt="${esc(cKey)}">
                  <td style="padding-left:38px;">🔎 ${esc(c.conta)} <span style="color:#94a3b8;">(${c.qtd_itens})</span></td>
                  ${c.meses.map((v) => `<td class="num">${v ? brl(v) : "-"}</td>`).join("")}
                  <td class="num">${brl(c.ytd)}</td>
                  <td class="num">${pct(c.av_pct)}</td>
                </tr>`);
              } else {
                rows.push(`<tr class="tr-cnt" data-cnt="${esc(cKey)}">
                  <td style="padding-left:38px;">🔎 ${esc(c.conta)} <span style="color:#94a3b8;">(${c.qtd_itens} lanç.)</span></td>
                  <td class="num">${brl(c.valor)}</td>
                  <td class="num">${brl(c.ytd)}</td>
                  <td class="num">${pct(c.av_pct)}</td>
                  <td class="num">${ahBadge(c.ah_pct, ln.tipo)}</td>
                </tr>`);
              }
            });
          }
        });
      }
    });

    tbody.innerHTML = rows.join("");

    tbody.querySelectorAll("[data-sec]").forEach((tr) => {
      tr.addEventListener("click", () => {
        const k = tr.getAttribute("data-sec");
        if (_abertosSec.has(k)) _abertosSec.delete(k);
        else _abertosSec.add(k);
        renderizarTabela(_dreAtual);
      });
    });
    tbody.querySelectorAll("[data-grp]").forEach((tr) => {
      tr.addEventListener("click", () => {
        const k = tr.getAttribute("data-grp");
        if (_abertosGrp.has(k)) _abertosGrp.delete(k);
        else _abertosGrp.add(k);
        renderizarTabela(_dreAtual);
      });
    });
    tbody.querySelectorAll("[data-cnt]").forEach((tr) => {
      tr.addEventListener("click", () => abrirDrillDown(tr.getAttribute("data-cnt")));
    });
  }

  function abrirDrillDown(cKey) {
    const [secCod, gi, ci] = cKey.split("::");
    const ln = (_dreAtual.linhas || []).find((l) => l.codigo === secCod);
    const grp = ln && ln.grupos[Number(gi)];
    const cnt = grp && grp.contas[Number(ci)];
    const box = document.getElementById("dre-drill-box");
    if (!cnt || !box) return;
    box.style.display = "block";
    const itens = cnt.itens || [];
    box.innerHTML = `
      <div style="display:flex;justify-content:space-between;align-items:center;margin-bottom:6px;">
        <strong style="font-size:12px;color:#92400e;">🔎 Raio-X (Drill-Down): ${esc(cnt.conta)} — ${itens.length} lançamento(s) • Total ${brl(cnt.valor)}</strong>
        <button type="button" onclick="document.getElementById('dre-drill-box').style.display='none'" style="border:none;background:#fde68a;color:#92400e;border-radius:4px;padding:3px 8px;font-weight:700;cursor:pointer;">✕ Fechar</button>
      </div>
      <div style="max-height:200px;overflow:auto;background:#fff;border:1px solid #fde68a;border-radius:4px;">
        <table>
          <thead><tr><th>Data Ref.</th><th>Doc / NF</th><th>Favorecido</th><th>Centro Custo</th><th>Status</th><th class="num">Valor</th></tr></thead>
          <tbody>
            ${itens.map((it) => `<tr>
              <td>${esc(it.dt_ref)}</td>
              <td>${esc(it.numero_documento)}</td>
              <td><b>${esc(it.favorecido)}</b><div style="font-size:9.5px;color:#64748b;">${esc(it.descricao)}</div></td>
              <td>${esc(it.centro_custo || "-")}</td>
              <td>${esc(it.status)}</td>
              <td class="num"><b>${brl(it.valor)}</b></td>
            </tr>`).join("")}
          </tbody>
        </table>
      </div>
    `;
    box.scrollIntoView({ behavior: "smooth", block: "nearest" });
  }

  async function carregarReceitas() {
    const { ano, mes } = obterParamsQuery();
    const qs = new URLSearchParams({ ano: String(ano) });
    if (mes) qs.set("mes", String(mes));
    const resp = await reqAuth(`${DRE_API}/dre-receitas?${qs.toString()}`);
    if (!resp.ok) return;
    const data = await resp.json();
    _receitasAtual = data.receitas || [];
    const div = document.getElementById("dre-lista-receitas");
    if (!_receitasAtual.length) {
      div.innerHTML = `<div style="color:#047857;">Nenhuma receita cadastrada para este período. Informe acima, suba um PDF (Linx / Getnet / Pagar.me) ou clique em <b>Puxar E-commerce da API Vnda</b>.</div>`;
      return;
    }
    div.innerHTML = `<table style="background:#fff;border:1px solid #a7f3d0;border-radius:4px;">
      <thead><tr><th>Comp.</th><th>Loja / Canal</th><th>Origem</th><th class="num">Bruta</th><th class="num">Devol.</th><th class="num">Taxas</th><th>Ação</th></tr></thead>
      <tbody>
        ${_receitasAtual.map((r) => `<tr>
          <td>${esc(r.competencia)}</td>
          <td><b>${esc(r.canal_loja)}</b></td>
          <td>${esc(r.origem)}</td>
          <td class="num"><b>${brl(r.receita_bruta)}</b></td>
          <td class="num">${brl(r.deducoes_devolucoes)}</td>
          <td class="num">${brl(r.taxas_adquirente)}</td>
          <td><button type="button" data-del-rec="${esc(r.id)}" style="background:#fee2e2;color:#991b1b;border:none;border-radius:3px;padding:2px 7px;cursor:pointer;font-weight:700;">🗑️</button></td>
        </tr>`).join("")}
      </tbody>
    </table>`;
    div.querySelectorAll("[data-del-rec]").forEach((b) => {
      b.addEventListener("click", async () => {
        await reqAuth(`${DRE_API}/dre-receitas/${encodeURIComponent(b.getAttribute("data-del-rec"))}`, { method: "DELETE" });
        await Promise.all([carregarReceitas(), carregarDre()]);
      });
    });
  }

  async function salvarReceitaManual() {
    const comp = document.getElementById("dre-rec-comp").value;
    const canal = document.getElementById("dre-rec-canal").value.trim();
    const bruta = Number(document.getElementById("dre-rec-bruta").value || 0);
    const deduc = Number(document.getElementById("dre-rec-deduc").value || 0);
    const taxa = Number(document.getElementById("dre-rec-taxa").value || 0);
    if (!comp || !canal) {
      setMsg("Informe a competência e a Loja / Canal.", "erro");
      return;
    }
    const resp = await reqAuth(`${DRE_API}/dre-receitas`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        itens: [{ competencia: comp, canal_loja: canal, origem: "MANUAL", receita_bruta: bruta, deducoes_devolucoes: deduc, taxas_adquirente: taxa }],
      }),
    });
    if (!resp.ok) {
      setMsg("Erro ao salvar receita.", "erro");
      return;
    }
    document.getElementById("dre-rec-bruta").value = "";
    setMsg(`Receita de ${canal} (${comp}) salva no DRE!`, "ok");
    await Promise.all([carregarReceitas(), carregarDre()]);
  }

  async function importarReceitaArquivo() {
    const inp = document.getElementById("dre-rec-arquivo");
    const comp = document.getElementById("dre-rec-comp").value;
    if (!inp.files || !inp.files.length) {
      setMsg("Selecione o PDF (Linx / Getnet / Pagar.me) ou CSV primeiro.", "erro");
      return;
    }
    setMsg("Extraindo receitas do arquivo...", "info");
    const fd = new FormData();
    fd.append("arquivo", inp.files[0]);
    fd.append("competencia", comp);
    fd.append("salvar_automatico", "true");
    const resp = await reqAuth(`${DRE_API}/dre-receitas/importar`, { method: "POST", body: fd });
    const data = await resp.json().catch(() => ({}));
    if (!resp.ok) {
      setMsg(data.detail || "Falha ao importar arquivo de receitas.", "erro");
      return;
    }
    if (!data.qtd_detectadas) {
      setMsg("Não foram detectadas linhas de faturamento neste PDF. Você pode lançar o total manualmente acima.", "erro");
      return;
    }
    setMsg(`Importadas ${data.qtd_detectadas} linha(s) de receita (${data.origem})!`, "ok");
    await Promise.all([carregarReceitas(), carregarDre()]);
  }

  async function puxarReceitaVnda() {
    const comp = document.getElementById("dre-rec-comp").value;
    const [anoS, mesS] = (comp || "").split("-");
    const ano = Number(anoS || document.getElementById("dre-f-ano").value);
    const mes = Number(mesS || document.getElementById("dre-f-mes").value || new Date().getMonth() + 1);
    setMsg(`Consultando vendas de ${String(mes).padStart(2, "0")}/${ano} na API Olist Vnda...`, "info");
    const resp = await reqAuth(`${DRE_API}/dre-receitas/puxar-vnda`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ ano, mes }),
    });
    const data = await resp.json().catch(() => ({}));
    if (!resp.ok) {
      setMsg(data.detail || "Falha ao puxar receitas da API Olist Vnda.", "erro");
      return;
    }
    setMsg(`Receitas E-commerce e Direct importadas da API Olist Vnda (${data.qtd_pedidos_lidos} pedidos)!`, "ok");
    await Promise.all([carregarReceitas(), carregarDre()]);
  }

  async function exportarDre(formato) {
    const { qs } = obterParamsQuery();
    const url = `${DRE_API}/dre-gerencial/exportar?${qs}&formato=${formato}`;
    const resp = await reqAuth(url);
    if (!resp.ok) {
      setMsg("Erro ao exportar DRE.", "erro");
      return;
    }
    if (formato === "html") {
      const htmlStr = await resp.text();
      const w = window.open("", "_blank");
      if (w) {
        w.document.open();
        w.document.write(htmlStr);
        w.document.close();
      }
      return;
    }
    const blob = await resp.blob();
    const a = document.createElement("a");
    a.href = URL.createObjectURL(blob);
    a.download = `DRE_CFO_${_dreAtual ? _dreAtual.ano : "JR"}.xlsx`;
    a.click();
    setTimeout(() => URL.revokeObjectURL(a.href), 5000);
  }

  window.abrirModalDreGerencial = async function () {
    garantirDom();
    document.getElementById("modal-dre-cfo").classList.add("aberto");
    await carregarDre();
  };

  window.fecharModalDreGerencial = function () {
    const el = document.getElementById("modal-dre-cfo");
    if (el) el.classList.remove("aberto");
  };
})();
