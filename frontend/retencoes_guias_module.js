(function () {
  "use strict";

  const RET_API = "/api/v2/retencoes";
  let _guiasAnalisadas = [];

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
    if (document.getElementById("modal-retencoes-guias")) return;
    const modal = document.createElement("div");
    modal.id = "modal-retencoes-guias";
    modal.style.cssText =
      "display:none;position:fixed;inset:0;z-index:10060;background:rgba(15,23,42,0.68);backdrop-filter:blur(2px);align-items:center;justify-content:center;padding:12px;font-family:Inter,-apple-system,BlinkMacSystemFont,'Segoe UI',Roboto,sans-serif;";
    modal.innerHTML = `
      <div style="background:#f8fafc;width:min(1160px,98vw);max-height:92vh;border-radius:8px;display:flex;flex-direction:column;overflow:hidden;box-shadow:0 24px 60px rgba(0,0,0,0.4);border:1px solid #cbd5e1;">
        <!-- CABEÇALHO JR FINCLOUD -->
        <div style="background:linear-gradient(135deg,#0f172a 0%,#065f46 100%);color:#ffffff;padding:12px 18px;display:flex;justify-content:space-between;align-items:center;gap:12px;flex-wrap:wrap;">
          <div style="display:flex;align-items:center;gap:10px;">
            <span style="background:rgba(16,185,129,0.22);border:1px solid rgba(16,185,129,0.55);color:#a7f3d0;font-weight:800;font-size:10px;padding:4px 8px;border-radius:4px;">JR FINCLOUD</span>
            <div>
              <div style="font-size:15px;font-weight:800;">🏛️ Associação Automática de Guias de Retenção (DARF / ISS / INSS / IBS-CBS)</div>
              <div style="font-size:11px;opacity:0.88;">Suba os PDFs das guias da contabilidade (1708 IRRF, 5952 CRF/PCC, DAM ISS, INSS, IBS/CBS) para cruzar automaticamente com as NFs lançadas</div>
            </div>
          </div>
          <button type="button" id="retg-btn-fechar" style="background:rgba(255,255,255,0.18);color:#fff;border:none;border-radius:4px;padding:5px 10px;font-weight:700;cursor:pointer;">✕ Fechar</button>
        </div>

        <!-- ÁREA DE UPLOAD -->
        <div style="background:#ffffff;border-bottom:1px solid #cbd5e1;padding:11px 16px;display:flex;justify-content:space-between;align-items:center;gap:10px;flex-wrap:wrap;">
          <div style="font-size:12px;color:#334155;">
            Selecione 1 ou vários PDFs de guias (ex.: <b>DARF 1708</b> + <b>DARF 5952</b> do mês). O sistema lê código de barras, PA, vencimento e vincula às NFs retidas.
          </div>
          <div style="display:flex;gap:8px;align-items:center;">
            <input type="file" id="retg-input-pdfs" accept=".pdf,application/pdf" multiple style="display:none;">
            <button type="button" id="retg-btn-upload" style="background:#065f46;color:#ffffff;border:none;padding:7px 14px;border-radius:5px;font-size:12px;font-weight:700;cursor:pointer;">📎 Selecionar PDFs das Guias</button>
            <button type="button" id="retg-btn-confirmar" style="display:none;background:#0f172a;color:#ffffff;border:none;padding:7px 14px;border-radius:5px;font-size:12px;font-weight:700;cursor:pointer;">🚀 Confirmar Associação e Lançar no CP</button>
          </div>
        </div>

        <!-- CORPO -->
        <div id="retg-body" style="flex:1;overflow-y:auto;padding:14px 16px;">
          <div style="text-align:center;padding:42px 20px;color:#64748b;border:1.5px dashed #cbd5e1;border-radius:8px;background:#ffffff;">
            <div style="font-size:14px;font-weight:700;color:#0f172a;margin-bottom:4px;">Nenhuma guia carregada ainda</div>
            <div style="font-size:12px;">Clique em <b>📎 Selecionar PDFs das Guias</b> acima para analisar os DARFs / DAMs recebidos da contabilidade.</div>
          </div>
        </div>
      </div>
    `;
    document.body.appendChild(modal);

    document.getElementById("retg-btn-fechar").addEventListener("click", fecharModalAssociarGuiasRetencao);
    document.getElementById("retg-btn-upload").addEventListener("click", () => {
      document.getElementById("retg-input-pdfs").click();
    });
    document.getElementById("retg-input-pdfs").addEventListener("change", analisarArquivos);
    document.getElementById("retg-btn-confirmar").addEventListener("click", confirmarAssociacao);
  }

  async function analisarArquivos(ev) {
    const files = Array.from(ev.target.files || []);
    ev.target.value = "";
    if (!files.length) return;

    const body = document.getElementById("retg-body");
    const btnConf = document.getElementById("retg-btn-confirmar");
    btnConf.style.display = "none";
    body.innerHTML = `<div style="text-align:center;padding:40px;color:#475569;font-size:13px;">⏳ Lendo ${files.length} guia(s) PDF e cruzando com as retenções em aberto...</div>`;

    const fd = new FormData();
    files.forEach((f) => fd.append("files", f));

    try {
      const resp = await reqAuth(`${RET_API}/analisar-guias`, { method: "POST", body: fd });
      const data = await resp.json().catch(() => ({}));
      if (!resp.ok || !data.success) throw new Error(data.detail || `Erro HTTP ${resp.status}`);
      _guiasAnalisadas = data.guias || [];
      renderizarResultado(_guiasAnalisadas, data.total_retencoes_abertas || 0);
      if (_guiasAnalisadas.length) btnConf.style.display = "inline-flex";
    } catch (err) {
      body.innerHTML = `<div style="background:#fef2f2;border:1px solid #fecaca;color:#991b1b;padding:14px;border-radius:6px;font-size:12.5px;">❌ Erro ao analisar guias: ${esc(err.message)}</div>`;
    }
  }

  function renderizarResultado(guias, totAbertas) {
    const body = document.getElementById("retg-body");
    if (!guias.length) {
      body.innerHTML = `<div style="text-align:center;padding:30px;color:#64748b;">Nenhuma guia válida identificada nos PDFs.</div>`;
      return;
    }

    const totalValor = guias.reduce((a, g) => a + Number(g.valor_total || 0), 0);
    const exatas = guias.filter((g) => g.status_match === "EXATO").length;

    const cards = guias
      .map((g, idx) => {
        const isExato = g.status_match === "EXATO";
        const isParc = g.status_match === "PARCIAL";
        const badgeBg = isExato ? "#dcfce7" : isParc ? "#fef3c7" : "#f1f5f9";
        const badgeFg = isExato ? "#065f46" : isParc ? "#92400e" : "#475569";
        const badgeTxt = isExato ? "✅ MATCH EXATO COM NFs" : isParc ? "⚠️ MATCH PARCIAL" : "ℹ️ SEM RETENÇÃO ABERTA";
        const vincs = g.retencoes_vinculadas || [];

        return `
          <div style="background:#ffffff;border:1px solid ${isExato ? "#86efac" : "#cbd5e1"};border-left:4px solid ${isExato ? "#059669" : isParc ? "#d97706" : "#64748b"};border-radius:6px;padding:11px 14px;margin-bottom:10px;">
            <div style="display:flex;justify-content:space-between;align-items:flex-start;gap:10px;flex-wrap:wrap;">
              <div>
                <label style="display:inline-flex;align-items:center;gap:6px;cursor:pointer;font-size:13px;font-weight:800;color:#0f172a;">
                  <input type="checkbox" class="retg-chk-guia" data-idx="${idx}" checked>
                  ${esc(g.rotulo_receita || g.codigo_receita)} — ${brl(g.valor_total)}
                </label>
                <div style="font-size:11px;color:#475569;margin-top:2px;">
                  Arquivo: <b>${esc(g.arquivo)}</b> • PA: <b>${esc(g.periodo_apuracao || "-")}</b> • Vencimento: <b>${esc(g.dt_vencimento || "-")}</b> • Doc: <span style="font-family:monospace;">${esc(g.numero_documento || "-")}</span>
                </div>
                ${g.linha_digitavel ? `<div style="font-size:10.5px;color:#065f46;font-family:monospace;margin-top:3px;">Cód. Barras (48d): ${esc(g.linha_digitavel)}</div>` : ""}
              </div>
              <span style="background:${badgeBg};color:${badgeFg};padding:3px 9px;border-radius:4px;font-size:10.5px;font-weight:800;">${badgeTxt}</span>
            </div>

            <div style="margin-top:8px;background:#f8fafc;border:1px solid #e2e8f0;border-radius:5px;padding:8px 10px;">
              <div style="font-size:10.5px;font-weight:700;color:#334155;margin-bottom:5px;">${esc(g.criterio || "")}</div>
              ${
                vincs.length
                  ? `<table style="width:100%;border-collapse:collapse;font-size:11px;">
                      <thead>
                        <tr style="background:#0f172a;color:#fff;">
                          <th style="text-align:left;padding:4px 6px;">NF</th>
                          <th style="text-align:left;padding:4px 6px;">Fornecedor</th>
                          <th style="text-align:left;padding:4px 6px;">Competência</th>
                          <th style="text-align:left;padding:4px 6px;">Imposto</th>
                          <th style="text-align:right;padding:4px 6px;">Valor Retido</th>
                        </tr>
                      </thead>
                      <tbody>
                        ${vincs
                          .map(
                            (rv) => `
                          <tr style="border-bottom:1px solid #e2e8f0;">
                            <td style="padding:4px 6px;font-family:monospace;font-weight:700;">${esc(rv.numero_documento)}</td>
                            <td style="padding:4px 6px;">${esc(rv.favorecido)}</td>
                            <td style="padding:4px 6px;">${esc(rv.competencia || "-")}</td>
                            <td style="padding:4px 6px;font-weight:700;color:#065f46;">${esc(rv.tipo)}</td>
                            <td style="padding:4px 6px;text-align:right;font-weight:700;">${brl(rv.valor)}</td>
                          </tr>`
                          )
                          .join("")}
                      </tbody>
                    </table>`
                  : `<div style="font-size:11px;color:#64748b;">A guia será lançada normalmente no Contas a Pagar como DARF/Guia, mesmo sem retenção prévia aberta.</div>`
              }
            </div>
          </div>
        `;
      })
      .join("");

    body.innerHTML = `
      <div style="display:grid;grid-template-columns:repeat(3,1fr);gap:10px;margin-bottom:12px;">
        <div style="background:#fff;border:1px solid #cbd5e1;border-left:4px solid #0f172a;border-radius:6px;padding:8px 12px;">
          <div style="font-size:9.5px;font-weight:800;color:#64748b;text-transform:uppercase;">Guias Lidas</div>
          <div style="font-size:17px;font-weight:800;color:#0f172a;">${guias.length} guia(s) • ${brl(totalValor)}</div>
        </div>
        <div style="background:#fff;border:1px solid #cbd5e1;border-left:4px solid #059669;border-radius:6px;padding:8px 12px;">
          <div style="font-size:9.5px;font-weight:800;color:#64748b;text-transform:uppercase;">Associação Automática Exata</div>
          <div style="font-size:17px;font-weight:800;color:#065f46;">${exatas} de ${guias.length}</div>
        </div>
        <div style="background:#fff;border:1px solid #cbd5e1;border-left:4px solid #d97706;border-radius:6px;padding:8px 12px;">
          <div style="font-size:9.5px;font-weight:800;color:#64748b;text-transform:uppercase;">Retenções Abertas no Sistema</div>
          <div style="font-size:17px;font-weight:800;color:#b45309;">${totAbertas}</div>
        </div>
      </div>
      ${cards}
    `;
  }

  async function confirmarAssociacao() {
    const chks = Array.from(document.querySelectorAll(".retg-chk-guia:checked"));
    if (!chks.length) {
      toast("Marque ao menos uma guia para confirmar.", "erro");
      return;
    }
    const selecionadas = chks.map((c) => {
      const g = _guiasAnalisadas[Number(c.getAttribute("data-idx"))];
      return {
        codigo_receita: g.codigo_receita || "DARF",
        denominacao: g.denominacao || g.rotulo_receita || "",
        tipo_guia: g.tipo_guia || "DARF",
        periodo_apuracao: g.periodo_apuracao || "",
        dt_vencimento: g.dt_vencimento || new Date().toISOString().slice(0, 10),
        numero_documento: g.numero_documento || "",
        numero_recibo: g.numero_recibo || "",
        linha_digitavel: g.linha_digitavel || null,
        valor_total: Number(g.valor_total || 0),
        retencao_ids: (g.retencoes_vinculadas || []).map((r) => r.retencao_id).filter(Boolean),
      };
    });

    const btn = document.getElementById("retg-btn-confirmar");
    btn.disabled = true;
    btn.textContent = "⏳ Salvando...";
    try {
      const resp = await reqAuth(`${RET_API}/confirmar-associacao`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ guias: selecionadas }),
      });
      const data = await resp.json().catch(() => ({}));
      if (!resp.ok || !data.success) throw new Error(data.detail || "Falha ao associar guias");
      const qtdOk = (data.lancados || []).length;
      const qtdDup = (data.duplicados || []).length;
      toast(
        `${qtdOk} guia(s) associada(s) e lançada(s) no Contas a Pagar${qtdDup ? ` (${qtdDup} já existia(m))` : ""}!`,
        "sucesso"
      );
      if (typeof window.carregarDadosIniciais === "function") await window.carregarDadosIniciais();
      fecharModalAssociarGuiasRetencao();
    } catch (err) {
      toast("Erro ao confirmar associação: " + err.message, "erro");
    } finally {
      btn.disabled = false;
      btn.textContent = "🚀 Confirmar Associação e Lançar no CP";
    }
  }

  function abrirModalAssociarGuiasRetencao() {
    ensureDom();
    const m = document.getElementById("modal-retencoes-guias");
    if (m) m.style.display = "flex";
  }

  function fecharModalAssociarGuiasRetencao() {
    const m = document.getElementById("modal-retencoes-guias");
    if (m) m.style.display = "none";
  }

  window.abrirModalAssociarGuiasRetencao = abrirModalAssociarGuiasRetencao;
  window.fecharModalAssociarGuiasRetencao = fecharModalAssociarGuiasRetencao;
})();
