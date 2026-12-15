(function () {
  "use strict";

  const API_ENC = "/api/v2/retencoes/lancar-encargos-folha";
  const API_ENC_PDF = "/api/v2/retencoes/analisar-encargos-pdf";
  const UNIDADES_PADRAO = [
    "Boah - Matriz",
    "Boah - Barra",
    "Boah - SDB",
    "Boah - Vilas",
    "Boah - Horto",
    "Boah - Paseo",
  ];

  let _gfdFiliais = [{ unidade: "Boah - Matriz", valor: 0 }];
  let _gfdConsignados = [{ nome: "", valor: 0 }];
  let _dctfInssFiliais = [{ unidade: "Boah - Matriz", valor: 0 }];
  let _dctfIrrfLinhas = [{ unidade: "Boah - Matriz", funcionario: "", valor: 0 }];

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

  function num(id) {
    const el = document.getElementById(id);
    return el ? parseFloat(el.value || "0") || 0 : 0;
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
    if (document.getElementById("modal-encargos-folha")) return;

    const modal = document.createElement("div");
    modal.id = "modal-encargos-folha";
    modal.style.cssText =
      "display:none;position:fixed;inset:0;z-index:10065;background:rgba(15,23,42,0.68);backdrop-filter:blur(2px);align-items:center;justify-content:center;padding:12px;font-family:Inter,-apple-system,BlinkMacSystemFont,'Segoe UI',Roboto,sans-serif;";

    const hoje = new Date();
    const compDefault = `${String(hoje.getMonth() || 12).padStart(2, "0")}/${hoje.getMonth() === 0 ? hoje.getFullYear() - 1 : hoje.getFullYear()}`;
    const vencDefault = `${hoje.getFullYear()}-${String(hoje.getMonth() + 1).padStart(2, "0")}-20`;

    modal.innerHTML = `
      <div style="background:#f8fafc;width:min(1260px,98vw);max-height:94vh;border-radius:8px;display:flex;flex-direction:column;overflow:hidden;box-shadow:0 24px 60px rgba(0,0,0,0.42);border:1px solid #cbd5e1;">
        <!-- CABEÇALHO JR FINCLOUD -->
        <div style="background:linear-gradient(135deg,#0f172a 0%,#065f46 100%);color:#ffffff;padding:12px 18px;display:flex;justify-content:space-between;align-items:center;gap:12px;flex-wrap:wrap;">
          <div style="display:flex;align-items:center;gap:10px;">
            <span style="background:rgba(16,185,129,0.22);border:1px solid rgba(16,185,129,0.55);color:#a7f3d0;font-weight:800;font-size:10px;padding:4px 8px;border-radius:4px;">JR FINCLOUD</span>
            <div>
              <div style="font-size:15px;font-weight:800;">📋 Encargos da Folha — GFD (FGTS + Consignado) &amp; DARF DCTFWeb (INSS + IRRF 0561)</div>
              <div style="font-size:11px;opacity:0.88;">Lança 1 título por guia (conciliação OFX exata) com rateio automático por filial, separação do Consignado no DRE e histórico por colaborador</div>
            </div>
          </div>
          <div style="display:flex;gap:7px;align-items:center;flex-wrap:wrap;">
            <input type="file" id="enc-input-pdfs" accept=".pdf,application/pdf" multiple style="display:none;">
            <button type="button" id="enc-btn-ler-pdfs" title="Subir PDFs da DMF (GFD, Detalhe Consignado, DARF DCTFWeb, Recibo) para preencher tudo automaticamente" style="background:#059669;color:#fff;border:1px solid #34d399;border-radius:4px;padding:5px 11px;font-size:11px;font-weight:800;cursor:pointer;">📎 Ler PDFs (Auto-Preencher)</button>
            <button type="button" id="enc-btn-capa" style="background:#0f172a;color:#fff;border:1px solid rgba(255,255,255,0.25);border-radius:4px;padding:5px 11px;font-size:11px;font-weight:700;cursor:pointer;">🖨️ Capa p/ Físico (A4)</button>
            <button type="button" id="enc-btn-lancar" style="background:#10b981;color:#fff;border:none;border-radius:4px;padding:6px 13px;font-size:11.5px;font-weight:800;cursor:pointer;">🚀 Lançar no Contas a Pagar</button>
            <button type="button" id="enc-btn-fechar" style="background:rgba(255,255,255,0.18);color:#fff;border:none;border-radius:4px;padding:5px 10px;font-weight:700;cursor:pointer;">✕</button>
          </div>
        </div>

        <!-- COMPETÊNCIA E VENCIMENTO -->
        <div style="background:#ffffff;border-bottom:1px solid #cbd5e1;padding:9px 16px;display:flex;align-items:flex-end;gap:14px;flex-wrap:wrap;">
          <div>
            <label style="display:block;font-size:9.5px;font-weight:800;color:#475569;text-transform:uppercase;">Competência (PA)</label>
            <input type="text" id="enc-comp" value="${compDefault}" placeholder="11/2026" style="width:95px;padding:5px 8px;border:1px solid #cbd5e1;border-radius:4px;font-size:12px;font-weight:700;">
          </div>
          <div>
            <label style="display:block;font-size:9.5px;font-weight:800;color:#475569;text-transform:uppercase;">Vencimento das Guias</label>
            <input type="date" id="enc-venc" value="${vencDefault}" style="padding:5px 8px;border:1px solid #cbd5e1;border-radius:4px;font-size:12px;font-weight:700;">
          </div>
          <div style="margin-left:auto;display:flex;gap:12px;align-items:center;font-size:12px;">
            <div>GFD (FGTS+Consig.): <strong id="enc-resumo-gfd" style="color:#065f46;">R$ 0,00</strong></div>
            <div>DARF DCTFWeb: <strong id="enc-resumo-dctf" style="color:#0f172a;">R$ 0,00</strong></div>
            <div style="background:#ecfdf5;border:1px solid #86efac;padding:4px 10px;border-radius:5px;color:#065f46;">Total Pacote: <strong id="enc-resumo-total">R$ 0,00</strong></div>
          </div>
        </div>

        <!-- CORPO EM 2 COLUNAS -->
        <div style="flex:1;min-height:0;overflow-y:auto;padding:14px 16px;display:grid;grid-template-columns:1fr 1fr;gap:14px;align-items:start;">
          <!-- COLUNA 1: GFD (FGTS DIGITAL + CONSIGNADO) -->
          <div style="background:#ffffff;border:1px solid #cbd5e1;border-top:3.5px solid #065f46;border-radius:6px;padding:12px 14px;display:flex;flex-direction:column;gap:10px;">
            <div style="display:flex;justify-content:space-between;align-items:center;">
              <label style="font-size:13px;font-weight:800;color:#065f46;display:inline-flex;align-items:center;gap:6px;cursor:pointer;">
                <input type="checkbox" id="enc-chk-gfd" checked> 1. GFD — Guia do FGTS Digital (PIX)
              </label>
              <span style="font-size:10px;font-weight:700;background:#ecfdf5;color:#065f46;padding:2px 7px;border-radius:4px;">Separa Consignado do DRE</span>
            </div>

            <div style="display:grid;grid-template-columns:1fr 1fr 1fr;gap:8px;">
              <div>
                <label style="display:block;font-size:10px;font-weight:700;color:#475569;">Identificador Guia</label>
                <input type="text" id="enc-gfd-doc" placeholder="0126121479868640-0" style="width:100%;padding:5px 7px;border:1px solid #cbd5e1;border-radius:4px;font-size:11.5px;font-family:monospace;">
              </div>
              <div>
                <label style="display:block;font-size:10px;font-weight:700;color:#065f46;">FGTS Mensal/Resc. (21404)</label>
                <input type="number" step="0.01" id="enc-gfd-fgts" value="0.00" style="width:100%;padding:5px 7px;border:1px solid #86efac;border-radius:4px;font-size:12px;font-weight:800;text-align:right;color:#065f46;">
              </div>
              <div>
                <label style="display:block;font-size:10px;font-weight:700;color:#b45309;">Consignado Folha (21401)</label>
                <input type="number" step="0.01" id="enc-gfd-consig" value="0.00" style="width:100%;padding:5px 7px;border:1px solid #fde68a;border-radius:4px;font-size:12px;font-weight:800;text-align:right;color:#b45309;">
              </div>
            </div>

            <div>
              <label style="display:block;font-size:10px;font-weight:700;color:#475569;">PIX Copia e Cola (QR Code da GFD)</label>
              <input type="text" id="enc-gfd-pix" placeholder="Cole o código PIX EMV (000201...) da Guia do FGTS Digital" style="width:100%;padding:5px 7px;border:1px solid #cbd5e1;border-radius:4px;font-size:11px;font-family:monospace;">
            </div>

            <!-- Rateio FGTS por Filial -->
            <div style="background:#f8fafc;border:1px solid #e2e8f0;border-radius:5px;padding:8px 10px;">
              <div style="display:flex;justify-content:space-between;align-items:center;margin-bottom:6px;gap:4px;flex-wrap:wrap;">
                <span style="font-size:10.5px;font-weight:800;color:#0f172a;">Rateio FGTS por Filial</span>
                <div style="display:flex;gap:4px;">
                  <button type="button" id="enc-gfd-6lojas" style="background:#ecfdf5;border:1px solid #86efac;color:#065f46;border-radius:4px;padding:2px 7px;font-size:10px;font-weight:700;cursor:pointer;">⚡ 6 Lojas</button>
                  <button type="button" id="enc-add-gfd-filial" style="background:#fff;border:1px solid #cbd5e1;border-radius:4px;padding:2px 7px;font-size:10.5px;font-weight:700;cursor:pointer;">+ Filial</button>
                </div>
              </div>
              <div id="enc-gfd-filiais-wrap"></div>
              <div id="enc-gfd-filiais-check" style="font-size:10.5px;font-weight:700;margin-top:5px;"></div>
            </div>

            <!-- Detalhamento Consignado por Colaborador -->
            <div style="background:#fffbeb;border:1px solid #fde68a;border-radius:5px;padding:8px 10px;">
              <div style="display:flex;justify-content:space-between;align-items:center;margin-bottom:6px;gap:4px;flex-wrap:wrap;">
                <span style="font-size:10.5px;font-weight:800;color:#92400e;">Colaboradores com Consignado</span>
                <div style="display:flex;gap:4px;">
                  <button type="button" id="enc-agrupar-consig" title="Soma automaticamente contratos repetidos do mesmo colaborador em 1 linha" style="background:#fff;border:1px solid #f59e0b;border-radius:4px;padding:2px 7px;font-size:10px;font-weight:700;cursor:pointer;color:#92400e;">⚡ Agrupar por Nome</button>
                  <button type="button" id="enc-add-gfd-consig" style="background:#fff;border:1px solid #fcd34d;border-radius:4px;padding:2px 7px;font-size:10.5px;font-weight:700;cursor:pointer;color:#92400e;">+ Colaborador</button>
                </div>
              </div>
              <div id="enc-gfd-consig-wrap"></div>
              <div id="enc-gfd-consig-check" style="font-size:10.5px;font-weight:700;margin-top:5px;"></div>
            </div>
          </div>

          <!-- COLUNA 2: DARF DCTFWEB UNIFICADO (INSS + TERCEIROS + IRRF 0561) -->
          <div style="background:#ffffff;border:1px solid #cbd5e1;border-top:3.5px solid #0f172a;border-radius:6px;padding:12px 14px;display:flex;flex-direction:column;gap:10px;">
            <div style="display:flex;justify-content:space-between;align-items:center;">
              <label style="font-size:13px;font-weight:800;color:#0f172a;display:inline-flex;align-items:center;gap:6px;cursor:pointer;">
                <input type="checkbox" id="enc-chk-dctf" checked> 2. DARF DCTFWeb (INSS + Terceiros + IRRF 0561)
              </label>
              <span style="font-size:10px;font-weight:700;background:#f1f5f9;color:#0f172a;padding:2px 7px;border-radius:4px;">Desdobra INSS × IRRF</span>
            </div>

            <div style="display:grid;grid-template-columns:1fr 1fr;gap:8px;">
              <div>
                <label style="display:block;font-size:10px;font-weight:700;color:#475569;">Nº Documento DARF</label>
                <input type="text" id="enc-dctf-doc" placeholder="07.16.26348.2861085-5" style="width:100%;padding:5px 7px;border:1px solid #cbd5e1;border-radius:4px;font-size:11.5px;font-family:monospace;">
              </div>
              <div>
                <label style="display:block;font-size:10px;font-weight:700;color:#475569;">Nº Recibo DCTFWeb</label>
                <input type="text" id="enc-dctf-recibo" placeholder="50000564038343" style="width:100%;padding:5px 7px;border:1px solid #cbd5e1;border-radius:4px;font-size:11.5px;font-family:monospace;">
              </div>
            </div>

            <div>
              <label style="display:block;font-size:10px;font-weight:700;color:#475569;">Código de Barras / Linha Digitável (48 dígitos)</label>
              <input type="text" id="enc-dctf-barras" placeholder="858000004734 391303852634 520716263480 286108550834" style="width:100%;padding:5px 7px;border:1px solid #cbd5e1;border-radius:4px;font-size:11px;font-family:monospace;">
            </div>

            <div style="display:grid;grid-template-columns:repeat(4,1fr);gap:6px;">
              <div>
                <label style="display:block;font-size:9.5px;font-weight:700;color:#475569;">INSS Segurados</label>
                <input type="number" step="0.01" id="enc-inss-seg" value="0.00" style="width:100%;padding:5px 6px;border:1px solid #cbd5e1;border-radius:4px;font-size:11.5px;font-weight:700;text-align:right;">
              </div>
              <div>
                <label style="display:block;font-size:9.5px;font-weight:700;color:#475569;">Patronal + RAT</label>
                <input type="number" step="0.01" id="enc-inss-pat" value="0.00" style="width:100%;padding:5px 6px;border:1px solid #cbd5e1;border-radius:4px;font-size:11.5px;font-weight:700;text-align:right;">
              </div>
              <div>
                <label style="display:block;font-size:9.5px;font-weight:700;color:#475569;">Terceiros (Sist. S)</label>
                <input type="number" step="0.01" id="enc-inss-terc" value="0.00" style="width:100%;padding:5px 6px;border:1px solid #cbd5e1;border-radius:4px;font-size:11.5px;font-weight:700;text-align:right;">
              </div>
              <div>
                <label style="display:block;font-size:9.5px;font-weight:700;color:#065f46;">IRRF Folha (0561)</label>
                <input type="number" step="0.01" id="enc-irrf-0561" value="0.00" style="width:100%;padding:5px 6px;border:1px solid #86efac;border-radius:4px;font-size:11.5px;font-weight:800;text-align:right;color:#065f46;">
              </div>
            </div>

            <!-- Rateio INSS+Terceiros por Filial -->
            <div style="background:#f8fafc;border:1px solid #e2e8f0;border-radius:5px;padding:8px 10px;">
              <div style="display:flex;justify-content:space-between;align-items:center;margin-bottom:6px;gap:4px;flex-wrap:wrap;">
                <span style="font-size:10.5px;font-weight:800;color:#0f172a;">Rateio INSS + Terceiros (21405)</span>
                <div style="display:flex;gap:4px;">
                  <button type="button" id="enc-inss-copiar-fgts" title="Calcula automaticamente o rateio do INSS na mesma proporção das filiais do FGTS" style="background:#ecfdf5;border:1px solid #86efac;color:#065f46;border-radius:4px;padding:2px 7px;font-size:10px;font-weight:700;cursor:pointer;">⚡ Copiar % do FGTS</button>
                  <button type="button" id="enc-inss-6lojas" style="background:#f1f5f9;border:1px solid #cbd5e1;color:#0f172a;border-radius:4px;padding:2px 7px;font-size:10px;font-weight:700;cursor:pointer;">⚡ 6 Lojas</button>
                  <button type="button" id="enc-add-inss-filial" style="background:#fff;border:1px solid #cbd5e1;border-radius:4px;padding:2px 7px;font-size:10.5px;font-weight:700;cursor:pointer;">+ Filial</button>
                </div>
              </div>
              <div id="enc-inss-filiais-wrap"></div>
              <div id="enc-inss-filiais-check" style="font-size:10.5px;font-weight:700;margin-top:5px;"></div>
            </div>

            <!-- Rateio IRRF 0561 -->
            <div style="background:#f0fdf4;border:1px solid #bbf7d0;border-radius:5px;padding:8px 10px;">
              <div style="display:flex;justify-content:space-between;align-items:center;margin-bottom:6px;">
                <span style="font-size:10.5px;font-weight:800;color:#065f46;">Rateio IRRF Folha 0561 por Filial / Colaborador (21406)</span>
                <button type="button" id="enc-add-irrf-linha" style="background:#fff;border:1px solid #86efac;border-radius:4px;padding:2px 7px;font-size:10.5px;font-weight:700;cursor:pointer;color:#065f46;">+ Linha</button>
              </div>
              <div id="enc-irrf-linhas-wrap"></div>
              <div id="enc-irrf-linhas-check" style="font-size:10.5px;font-weight:700;margin-top:5px;"></div>
            </div>
          </div>
        </div>
      </div>
    `;

    document.body.appendChild(modal);

    document.getElementById("enc-btn-fechar").addEventListener("click", fecharModalEncargosFolha);
    document.getElementById("enc-btn-ler-pdfs").addEventListener("click", () => {
      document.getElementById("enc-input-pdfs").click();
    });
    document.getElementById("enc-input-pdfs").addEventListener("change", importarPdfsEncargos);
    document.getElementById("enc-btn-capa").addEventListener("click", imprimirCapaEncargos);
    document.getElementById("enc-btn-lancar").addEventListener("click", lancarEncargos);

    ["enc-gfd-fgts", "enc-gfd-consig", "enc-inss-seg", "enc-inss-pat", "enc-inss-terc", "enc-irrf-0561", "enc-chk-gfd", "enc-chk-dctf"].forEach((id) => {
      document.getElementById(id).addEventListener("input", recalcularTudo);
      document.getElementById(id).addEventListener("change", recalcularTudo);
    });

    document.getElementById("enc-gfd-6lojas").addEventListener("click", () => {
      _gfdFiliais = UNIDADES_PADRAO.map((u) => ({ unidade: u, valor: 0 }));
      renderListas();
    });
    document.getElementById("enc-add-gfd-filial").addEventListener("click", () => {
      _gfdFiliais.push({ unidade: UNIDADES_PADRAO[_gfdFiliais.length % UNIDADES_PADRAO.length], valor: 0 });
      renderListas();
    });
    document.getElementById("enc-agrupar-consig").addEventListener("click", () => {
      const mapa = new Map();
      _gfdConsignados.forEach((r) => {
        const nm = (r.nome || "").trim().toUpperCase();
        const v = Number(r.valor || 0);
        if (!nm && v <= 0) return;
        mapa.set(nm || "COLABORADOR", Number(((mapa.get(nm || "COLABORADOR") || 0) + v).toFixed(2)));
      });
      if (mapa.size) {
        _gfdConsignados = Array.from(mapa.entries()).map(([nome, valor]) => ({ nome, valor }));
        renderListas();
        toast(`Consignados agrupados em ${_gfdConsignados.length} colaborador(es)!`, "sucesso");
      }
    });
    document.getElementById("enc-add-gfd-consig").addEventListener("click", () => {
      _gfdConsignados.push({ nome: "", valor: 0 });
      renderListas();
    });
    document.getElementById("enc-inss-6lojas").addEventListener("click", () => {
      _dctfInssFiliais = UNIDADES_PADRAO.map((u) => ({ unidade: u, valor: 0 }));
      renderListas();
    });
    document.getElementById("enc-inss-copiar-fgts").addEventListener("click", () => {
      const inssTot = Number((num("enc-inss-seg") + num("enc-inss-pat") + num("enc-inss-terc")).toFixed(2));
      const baseGf = _gfdFiliais.filter((r) => Number(r.valor || 0) > 0);
      const somaGf = baseGf.reduce((a, r) => a + Number(r.valor || 0), 0);
      if (inssTot <= 0 || somaGf <= 0) {
        toast("Preencha o INSS acima e o rateio das lojas no FGTS primeiro.", "erro");
        return;
      }
      let acum = 0;
      _dctfInssFiliais = baseGf.map((r, idx) => {
        if (idx === baseGf.length - 1) {
          return { unidade: r.unidade, valor: Number((inssTot - acum).toFixed(2)) };
        }
        const v = Number(((Number(r.valor) / somaGf) * inssTot).toFixed(2));
        acum = Number((acum + v).toFixed(2));
        return { unidade: r.unidade, valor: v };
      });
      renderListas();
      toast("Rateio do INSS calculado automaticamente na proporção das lojas do FGTS!", "sucesso");
    });
    document.getElementById("enc-add-inss-filial").addEventListener("click", () => {
      _dctfInssFiliais.push({ unidade: UNIDADES_PADRAO[_dctfInssFiliais.length % UNIDADES_PADRAO.length], valor: 0 });
      renderListas();
    });
    document.getElementById("enc-add-irrf-linha").addEventListener("click", () => {
      _dctfIrrfLinhas.push({ unidade: UNIDADES_PADRAO[_dctfIrrfLinhas.length % UNIDADES_PADRAO.length], funcionario: "", valor: 0 });
      renderListas();
    });
  }

  async function importarPdfsEncargos(ev) {
    const files = Array.from(ev.target.files || []);
    ev.target.value = "";
    if (!files.length) return;
    const btn = document.getElementById("enc-btn-ler-pdfs");
    if (btn) {
      btn.disabled = true;
      btn.textContent = "⏳ Lendo PDFs...";
    }
    const fd = new FormData();
    files.forEach((f) => fd.append("files", f));
    try {
      const resp = await reqAuth(API_ENC_PDF, { method: "POST", body: fd });
      const data = await resp.json().catch(() => ({}));
      if (!resp.ok || !data.success) throw new Error(data.detail || "Falha ao ler PDFs");
      const d = data.dados || {};
      const setV = (id, val) => {
        const el = document.getElementById(id);
        if (el && val !== undefined && val !== null && val !== "" && val !== 0) el.value = val;
      };
      setV("enc-comp", d.competencia);
      setV("enc-venc", d.dt_vencimento);
      setV("enc-gfd-doc", d.gfd_doc);
      setV("enc-gfd-pix", d.gfd_pix);
      if (d.gfd_fgts > 0) setV("enc-gfd-fgts", Number(d.gfd_fgts).toFixed(2));
      if (d.gfd_consignado > 0) setV("enc-gfd-consig", Number(d.gfd_consignado).toFixed(2));
      if (Array.isArray(d.consignados) && d.consignados.length) {
        _gfdConsignados = d.consignados.map((c) => ({ nome: c.nome, valor: Number(c.valor || 0) }));
      }
      setV("enc-dctf-doc", d.dctf_doc);
      setV("enc-dctf-recibo", d.dctf_recibo);
      setV("enc-dctf-barras", d.dctf_barras);
      if (d.inss_segurados > 0) setV("enc-inss-seg", Number(d.inss_segurados).toFixed(2));
      if (d.inss_patronal > 0) setV("enc-inss-pat", Number(d.inss_patronal).toFixed(2));
      if (d.inss_terceiros > 0) setV("enc-inss-terc", Number(d.inss_terceiros).toFixed(2));
      if (d.irrf_0561 > 0) setV("enc-irrf-0561", Number(d.irrf_0561).toFixed(2));
      renderListas();
      toast(`${(d.arquivos_lidos || []).length} PDF(s) lido(s) e preenchido(s) automaticamente!`, "sucesso");
    } catch (err) {
      toast("Erro ao ler PDFs: " + err.message, "erro");
    } finally {
      if (btn) {
        btn.disabled = false;
        btn.textContent = "📎 Ler PDFs (Auto-Preencher)";
      }
    }
  }

  function renderListas() {
    const selUnidade = (atual) =>
      UNIDADES_PADRAO.map((u) => `<option value="${esc(u)}" ${u === atual ? "selected" : ""}>${esc(u)}</option>`).join("");

    // GFD Filiais
    const wGfdF = document.getElementById("enc-gfd-filiais-wrap");
    wGfdF.innerHTML = _gfdFiliais
      .map(
        (r, i) => `
      <div style="display:grid;grid-template-columns:1fr 110px 26px;gap:5px;margin-bottom:4px;">
        <select data-g="gf" data-i="${i}" style="padding:4px 6px;border:1px solid #cbd5e1;border-radius:4px;font-size:11px;">${selUnidade(r.unidade)}</select>
        <input type="number" step="0.01" data-gv="gf" data-i="${i}" value="${Number(r.valor || 0).toFixed(2)}" style="padding:4px 6px;border:1px solid #cbd5e1;border-radius:4px;font-size:11px;text-align:right;font-weight:700;">
        <button type="button" data-del="gf" data-i="${i}" style="border:1px solid #fecaca;background:#fef2f2;color:#b91c1c;border-radius:4px;cursor:pointer;">✕</button>
      </div>`
      )
      .join("");

    // GFD Consignados
    const wGfdC = document.getElementById("enc-gfd-consig-wrap");
    wGfdC.innerHTML = _gfdConsignados
      .map(
        (r, i) => `
      <div style="display:grid;grid-template-columns:1fr 110px 26px;gap:5px;margin-bottom:4px;">
        <input type="text" data-cn="gc" data-i="${i}" value="${esc(r.nome)}" placeholder="Nome do colaborador (ex.: Alex Ferreira)" style="padding:4px 6px;border:1px solid #fcd34d;border-radius:4px;font-size:11px;">
        <input type="number" step="0.01" data-gv="gc" data-i="${i}" value="${Number(r.valor || 0).toFixed(2)}" style="padding:4px 6px;border:1px solid #fcd34d;border-radius:4px;font-size:11px;text-align:right;font-weight:700;">
        <button type="button" data-del="gc" data-i="${i}" style="border:1px solid #fecaca;background:#fef2f2;color:#b91c1c;border-radius:4px;cursor:pointer;">✕</button>
      </div>`
      )
      .join("");

    // INSS Filiais
    const wInssF = document.getElementById("enc-inss-filiais-wrap");
    wInssF.innerHTML = _dctfInssFiliais
      .map(
        (r, i) => `
      <div style="display:grid;grid-template-columns:1fr 110px 26px;gap:5px;margin-bottom:4px;">
        <select data-g="if" data-i="${i}" style="padding:4px 6px;border:1px solid #cbd5e1;border-radius:4px;font-size:11px;">${selUnidade(r.unidade)}</select>
        <input type="number" step="0.01" data-gv="if" data-i="${i}" value="${Number(r.valor || 0).toFixed(2)}" style="padding:4px 6px;border:1px solid #cbd5e1;border-radius:4px;font-size:11px;text-align:right;font-weight:700;">
        <button type="button" data-del="if" data-i="${i}" style="border:1px solid #fecaca;background:#fef2f2;color:#b91c1c;border-radius:4px;cursor:pointer;">✕</button>
      </div>`
      )
      .join("");

    // IRRF Linhas
    const wIrrf = document.getElementById("enc-irrf-linhas-wrap");
    wIrrf.innerHTML = _dctfIrrfLinhas
      .map(
        (r, i) => `
      <div style="display:grid;grid-template-columns:125px 1fr 95px 26px;gap:5px;margin-bottom:4px;">
        <select data-g="ir" data-i="${i}" style="padding:4px 5px;border:1px solid #86efac;border-radius:4px;font-size:10.5px;">${selUnidade(r.unidade)}</select>
        <input type="text" data-cn="ir" data-i="${i}" value="${esc(r.funcionario)}" placeholder="Colaborador (opcional)" style="padding:4px 6px;border:1px solid #86efac;border-radius:4px;font-size:11px;">
        <input type="number" step="0.01" data-gv="ir" data-i="${i}" value="${Number(r.valor || 0).toFixed(2)}" style="padding:4px 6px;border:1px solid #86efac;border-radius:4px;font-size:11px;text-align:right;font-weight:700;">
        <button type="button" data-del="ir" data-i="${i}" style="border:1px solid #fecaca;background:#fef2f2;color:#b91c1c;border-radius:4px;cursor:pointer;">✕</button>
      </div>`
      )
      .join("");

    // Wire events
    const modal = document.getElementById("modal-encargos-folha");
    modal.querySelectorAll("select[data-g]").forEach((el) => {
      el.addEventListener("change", () => {
        const g = el.getAttribute("data-g");
        const i = Number(el.getAttribute("data-i"));
        if (g === "gf") _gfdFiliais[i].unidade = el.value;
        else if (g === "if") _dctfInssFiliais[i].unidade = el.value;
        else if (g === "ir") _dctfIrrfLinhas[i].unidade = el.value;
      });
    });
    modal.querySelectorAll("input[data-cn]").forEach((el) => {
      el.addEventListener("input", () => {
        const g = el.getAttribute("data-cn");
        const i = Number(el.getAttribute("data-i"));
        if (g === "gc") _gfdConsignados[i].nome = el.value;
        else if (g === "ir") _dctfIrrfLinhas[i].funcionario = el.value;
      });
    });
    modal.querySelectorAll("input[data-gv]").forEach((el) => {
      el.addEventListener("input", () => {
        const g = el.getAttribute("data-gv");
        const i = Number(el.getAttribute("data-i"));
        const v = parseFloat(el.value || "0") || 0;
        if (g === "gf") _gfdFiliais[i].valor = v;
        else if (g === "gc") _gfdConsignados[i].valor = v;
        else if (g === "if") _dctfInssFiliais[i].valor = v;
        else if (g === "ir") _dctfIrrfLinhas[i].valor = v;
        recalcularTudo();
      });
    });
    modal.querySelectorAll("button[data-del]").forEach((btn) => {
      btn.addEventListener("click", () => {
        const g = btn.getAttribute("data-del");
        const i = Number(btn.getAttribute("data-i"));
        if (g === "gf" && _gfdFiliais.length > 1) _gfdFiliais.splice(i, 1);
        else if (g === "gc" && _gfdConsignados.length > 1) _gfdConsignados.splice(i, 1);
        else if (g === "if" && _dctfInssFiliais.length > 1) _dctfInssFiliais.splice(i, 1);
        else if (g === "ir" && _dctfIrrfLinhas.length > 1) _dctfIrrfLinhas.splice(i, 1);
        renderListas();
      });
    });

    recalcularTudo();
  }

  function msgTrava(soma, alvo, label) {
    if (alvo <= 0) return `<span style="color:#64748b;">Informe o valor de ${label} acima.</span>`;
    const dif = Number((alvo - soma).toFixed(2));
    if (Math.abs(dif) <= 0.05) {
      return `<span style="color:#065f46;">✅ Rateio fechado: ${brl(soma)} (Diferença R$ 0,00)</span>`;
    }
    return `<span style="color:#b45309;">⚠️ Soma rateada: ${brl(soma)} • Falta alocar: ${brl(dif)} (se deixar zerado, vai 100% na Matriz)</span>`;
  }

  function recalcularTudo() {
    const fgts = num("enc-gfd-fgts");
    const consig = num("enc-gfd-consig");
    const totGfd = Number((fgts + consig).toFixed(2));

    const inssTot = Number((num("enc-inss-seg") + num("enc-inss-pat") + num("enc-inss-terc")).toFixed(2));
    const irrf = num("enc-irrf-0561");
    const totDctf = Number((inssTot + irrf).toFixed(2));

    const chkGfd = document.getElementById("enc-chk-gfd")?.checked;
    const chkDctf = document.getElementById("enc-chk-dctf")?.checked;

    document.getElementById("enc-resumo-gfd").textContent = brl(chkGfd ? totGfd : 0);
    document.getElementById("enc-resumo-dctf").textContent = brl(chkDctf ? totDctf : 0);
    document.getElementById("enc-resumo-total").textContent = brl((chkGfd ? totGfd : 0) + (chkDctf ? totDctf : 0));

    const somaGf = _gfdFiliais.reduce((a, r) => a + Number(r.valor || 0), 0);
    const somaGc = _gfdConsignados.reduce((a, r) => a + Number(r.valor || 0), 0);
    const somaIf = _dctfInssFiliais.reduce((a, r) => a + Number(r.valor || 0), 0);
    const somaIr = _dctfIrrfLinhas.reduce((a, r) => a + Number(r.valor || 0), 0);

    document.getElementById("enc-gfd-filiais-check").innerHTML = msgTrava(somaGf, fgts, "FGTS");
    document.getElementById("enc-gfd-consig-check").innerHTML = msgTrava(somaGc, consig, "Consignado");
    document.getElementById("enc-inss-filiais-check").innerHTML = msgTrava(somaIf, inssTot, "INSS + Terceiros");
    document.getElementById("enc-irrf-linhas-check").innerHTML = msgTrava(somaIr, irrf, "IRRF 0561");
  }

  async function lancarEncargos() {
    const comp = (document.getElementById("enc-comp")?.value || "").trim() || "11/2026";
    const venc = (document.getElementById("enc-venc")?.value || "").trim();
    if (!venc) {
      toast("Informe a data de vencimento das guias.", "erro");
      return;
    }

    const guiasPayload = [];

    // 1. GFD (FGTS + Consignado)
    if (document.getElementById("enc-chk-gfd")?.checked) {
      const fgts = num("enc-gfd-fgts");
      const consig = num("enc-gfd-consig");
      const totGfd = Number((fgts + consig).toFixed(2));
      if (totGfd > 0) {
        const rateios = [];
        const gfValidos = _gfdFiliais.filter((r) => Number(r.valor || 0) > 0);
        const somaGf = gfValidos.reduce((a, r) => a + Number(r.valor || 0), 0);
        if (fgts > 0) {
          if (gfValidos.length && Math.abs(somaGf - fgts) <= 0.05) {
            gfValidos.forEach((r) =>
              rateios.push({ unidade_nome: r.unidade, rubrica: "FGTS", plano_codigo: "21404", valor: Number(r.valor), observacao: `FGTS ${comp} - ${r.unidade}` })
            );
          } else {
            rateios.push({ unidade_nome: "Boah - Matriz", rubrica: "FGTS", plano_codigo: "21404", valor: fgts, observacao: `FGTS Mensal ${comp}` });
          }
        }
        const gcValidos = _gfdConsignados.filter((r) => Number(r.valor || 0) > 0);
        const somaGc = gcValidos.reduce((a, r) => a + Number(r.valor || 0), 0);
        if (consig > 0) {
          if (gcValidos.length && Math.abs(somaGc - consig) <= 0.05) {
            gcValidos.forEach((r) =>
              rateios.push({
                unidade_nome: "Boah - Matriz",
                rubrica: "CONSIGNADO",
                plano_codigo: "21401",
                valor: Number(r.valor),
                observacao: `Consignado Folha ${comp} - ${r.nome || "Colaborador"}`,
              })
            );
          } else {
            rateios.push({ unidade_nome: "Boah - Matriz", rubrica: "CONSIGNADO", plano_codigo: "21401", valor: consig, observacao: `Repasse Empréstimo Consignado ${comp}` });
          }
        }
        const nomesConsig = gcValidos.map((r) => `${r.nome || "Colab"} (${brl(r.valor)})`).join(" | ");
        guiasPayload.push({
          tipo_guia: "GFD",
          competencia: comp,
          dt_vencimento: venc,
          numero_documento: (document.getElementById("enc-gfd-doc")?.value || "").trim() || `GFD-${comp.replace("/", "-")}`,
          forma_pgto: "PIX",
          pix_chave: (document.getElementById("enc-gfd-pix")?.value || "").trim() || null,
          valor_total: totGfd,
          descricao: `GFD FGTS Digital ${comp} (FGTS ${brl(fgts)} + Consignado ${brl(consig)})`,
          observacao: nomesConsig ? `Consignados: ${nomesConsig}` : null,
          rateios,
        });
      }
    }

    // 2. DARF DCTFWeb (INSS + Terceiros + IRRF 0561)
    if (document.getElementById("enc-chk-dctf")?.checked) {
      const seg = num("enc-inss-seg");
      const pat = num("enc-inss-pat");
      const terc = num("enc-inss-terc");
      const inssTot = Number((seg + pat + terc).toFixed(2));
      const irrf = num("enc-irrf-0561");
      const totDctf = Number((inssTot + irrf).toFixed(2));
      if (totDctf > 0) {
        const rateios = [];
        const ifValidos = _dctfInssFiliais.filter((r) => Number(r.valor || 0) > 0);
        const somaIf = ifValidos.reduce((a, r) => a + Number(r.valor || 0), 0);
        if (inssTot > 0) {
          if (ifValidos.length && Math.abs(somaIf - inssTot) <= 0.05) {
            ifValidos.forEach((r) =>
              rateios.push({ unidade_nome: r.unidade, rubrica: "INSS", plano_codigo: "21405", valor: Number(r.valor), observacao: `INSS+Terceiros ${comp} - ${r.unidade}` })
            );
          } else {
            rateios.push({ unidade_nome: "Boah - Matriz", rubrica: "INSS", plano_codigo: "21405", valor: inssTot, observacao: `INSS Seg ${brl(seg)} + Pat ${brl(pat)} + Terc ${brl(terc)}` });
          }
        }
        const irValidos = _dctfIrrfLinhas.filter((r) => Number(r.valor || 0) > 0);
        const somaIr = irValidos.reduce((a, r) => a + Number(r.valor || 0), 0);
        if (irrf > 0) {
          if (irValidos.length && Math.abs(somaIr - irrf) <= 0.05) {
            irValidos.forEach((r) =>
              rateios.push({
                unidade_nome: r.unidade,
                rubrica: "IRRF_FOLHA",
                plano_codigo: "21406",
                valor: Number(r.valor),
                observacao: `IRRF 0561 ${comp} - ${r.funcionario || r.unidade}`,
              })
            );
          } else {
            rateios.push({ unidade_nome: "Boah - Matriz", rubrica: "IRRF_FOLHA", plano_codigo: "21406", valor: irrf, observacao: `IRRF Folha 0561 ${comp}` });
          }
        }
        guiasPayload.push({
          tipo_guia: "DCTFWEB",
          competencia: comp,
          dt_vencimento: venc,
          numero_documento: (document.getElementById("enc-dctf-doc")?.value || "").trim() || `DCTFWEB-${comp.replace("/", "-")}`,
          numero_recibo: (document.getElementById("enc-dctf-recibo")?.value || "").trim() || null,
          forma_pgto: "GUIA",
          cod_barras: (document.getElementById("enc-dctf-barras")?.value || "").trim() || null,
          valor_total: totDctf,
          descricao: `DARF DCTFWeb ${comp} (INSS+Terc ${brl(inssTot)} + IRRF 0561 ${brl(irrf)})`,
          observacao: `Segurados: ${brl(seg)} | Patronal/RAT: ${brl(pat)} | Terceiros: ${brl(terc)} | IRRF 0561: ${brl(irrf)}`,
          rateios,
        });
      }
    }

    if (!guiasPayload.length) {
      toast("Informe o valor de pelo menos uma guia (GFD ou DARF DCTFWeb).", "erro");
      return;
    }

    const btn = document.getElementById("enc-btn-lancar");
    btn.disabled = true;
    btn.textContent = "⏳ Lançando...";
    try {
      const resp = await reqAuth(API_ENC, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ guias: guiasPayload }),
      });
      const data = await resp.json().catch(() => ({}));
      if (!resp.ok || !data.success) throw new Error(data.detail || "Falha ao lançar encargos");
      const qtd = (data.lancados || []).length;
      const dup = (data.duplicados || []).length;
      toast(`${qtd} guia(s) de encargos lançada(s) com rateio no Contas a Pagar${dup ? ` (${dup} já existia(m))` : ""}!`, "sucesso");
      if (typeof window.carregarDadosIniciais === "function") await window.carregarDadosIniciais();
    } catch (err) {
      toast("Erro ao lançar encargos: " + err.message, "erro");
    } finally {
      btn.disabled = false;
      btn.textContent = "🚀 Lançar no Contas a Pagar";
    }
  }

  function imprimirCapaEncargos() {
    const comp = (document.getElementById("enc-comp")?.value || "").trim();
    const venc = (document.getElementById("enc-venc")?.value || "").trim();
    const fgts = num("enc-gfd-fgts");
    const consig = num("enc-gfd-consig");
    const seg = num("enc-inss-seg");
    const pat = num("enc-inss-pat");
    const terc = num("enc-inss-terc");
    const irrf = num("enc-irrf-0561");
    const totGfd = fgts + consig;
    const totDctf = seg + pat + terc + irrf;

    const w = window.open("", "_blank", "width=900,height=740");
    if (!w) {
      alert("Libere pop-ups para imprimir a Capa de Encargos.");
      return;
    }
    w.document.write(`<!DOCTYPE html><html lang="pt-BR"><head><meta charset="utf-8"><title>Capa de Encargos da Folha — ${esc(comp)}</title>
      <style>
        @page { size: A4 portrait; margin: 12mm; }
        body { font-family: Inter, Segoe UI, Arial, sans-serif; color: #0f172a; font-size: 11px; margin: 0; }
        .top { background: #0f172a; color: #fff; padding: 10px 14px; border-bottom: 3px solid #059669; margin-bottom: 12px; }
        h1 { font-size: 15px; margin: 0 0 2px; }
        h2 { font-size: 12px; text-transform: uppercase; border-bottom: 1.5px solid #cbd5e1; padding-bottom: 3px; margin: 14px 0 6px; color: #065f46; }
        table { width: 100%; border-collapse: collapse; margin-bottom: 8px; }
        th, td { border-bottom: 1px solid #e2e8f0; padding: 5px 7px; text-align: left; }
        th { background: #f8fafc; font-size: 10px; text-transform: uppercase; color: #475569; }
        .r { text-align: right; font-variant-numeric: tabular-nums; font-weight: 700; }
        .ass { margin-top: 30px; display: flex; gap: 30px; }
        .ass div { flex: 1; border-top: 1px solid #334155; padding-top: 4px; text-align: center; font-size: 10px; color: #475569; }
      </style></head><body>
      <div class="top">
        <h1>JR FinCloud — Capa de Conferência &amp; Pagamento de Encargos da Folha</h1>
        <div>Competência: <strong>${esc(comp)}</strong> • Vencimento: <strong>${esc(venc)}</strong> • Total Geral: <strong>${brl(totGfd + totDctf)}</strong></div>
      </div>
      <h2>1. GFD — Guia do FGTS Digital (${brl(totGfd)})</h2>
      <table>
        <thead><tr><th>Rubrica / Natureza DRE</th><th>Documento / Forma</th><th class="r">Valor</th></tr></thead>
        <tbody>
          <tr><td>21404 - FGTS Mensal/Rescisório (Encargo Empresa)</td><td>${esc(document.getElementById("enc-gfd-doc")?.value || "-")} • PIX</td><td class="r">${brl(fgts)}</td></tr>
          <tr><td>21401 - Empréstimo Consignado (Repasse Folha — não infla FGTS)</td><td>${_gfdConsignados.filter(x => x.valor > 0).length} colaborador(es)</td><td class="r">${brl(consig)}</td></tr>
          <tr style="background:#ecfdf5;"><td><strong>TOTAL GUIA GFD (DÉBITO ÚNICO OFX)</strong></td><td></td><td class="r">${brl(totGfd)}</td></tr>
        </tbody>
      </table>
      <h2>2. DARF DCTFWeb Unificado (${brl(totDctf)})</h2>
      <table>
        <thead><tr><th>Composição DCTFWeb</th><th>Rubrica DRE</th><th class="r">Valor</th></tr></thead>
        <tbody>
          <tr><td>INSS Segurados (1082 / 1099)</td><td>21405 - INSS</td><td class="r">${brl(seg)}</td></tr>
          <tr><td>INSS Patronal + GILRAT (1138 / 1646)</td><td>21405 - INSS</td><td class="r">${brl(pat)}</td></tr>
          <tr><td>Contribuição Terceiros / Sistema S (1170..1200)</td><td>21405 - INSS</td><td class="r">${brl(terc)}</td></tr>
          <tr><td>IRRF Folha — Rendimento Trabalho Assalariado (0561)</td><td>21406 - IRRF Folha</td><td class="r">${brl(irrf)}</td></tr>
          <tr style="background:#f1f5f9;"><td><strong>TOTAL GUIA DARF DCTFWEB (DÉBITO ÚNICO OFX)</strong></td><td>Doc: ${esc(document.getElementById("enc-dctf-doc")?.value || "-")}</td><td class="r">${brl(totDctf)}</td></tr>
        </tbody>
      </table>
      <div class="ass"><div>Conferido por (Financeiro / DP)</div><div>Aprovação Diretoria</div></div>
      <script>window.onload = () => setTimeout(() => window.print(), 250);</script>
    </body></html>`);
    w.document.close();
  }

  function abrirModalEncargosFolha() {
    ensureDom();
    renderListas();
    const m = document.getElementById("modal-encargos-folha");
    if (m) m.style.display = "flex";
  }

  function fecharModalEncargosFolha() {
    const m = document.getElementById("modal-encargos-folha");
    if (m) m.style.display = "none";
  }

  window.abrirModalEncargosFolha = abrirModalEncargosFolha;
  window.fecharModalEncargosFolha = fecharModalEncargosFolha;
})();
