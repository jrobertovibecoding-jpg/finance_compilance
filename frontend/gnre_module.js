(function () {
  "use strict";

  const GNRE_API = "/api/v2/gnre";
  let _guias = [];
  let _resumo = {};
  let _filtroStatus = "TODOS";
  let _filtroVencimento = "TODOS";
  let _buscaTexto = "";
  let _origemAtiva = "b2c";
  let _selecionadas = new Set();

  function svgIcon(nome, size = 14) {
    const s = `width="${size}" height="${size}" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" style="flex-shrink:0;"`;
    const icons = {
      doc: `<svg ${s}><path d="M14 2H6a2 2 0 0 0-2 2v16a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2V8z"/><polyline points="14 2 14 8 20 8"/><line x1="16" y1="13" x2="8" y2="13"/><line x1="16" y1="17" x2="8" y2="17"/></svg>`,
      bolt: `<svg ${s}><polygon points="13 2 3 14 12 14 11 22 21 10 12 10 13 2"/></svg>`,
      refresh: `<svg ${s}><polyline points="23 4 23 10 17 10"/><polyline points="1 20 1 14 7 14"/><path d="M3.51 9a9 9 0 0 1 14.85-3.36L23 10M1 14l4.64 4.36A9 9 0 0 0 20.49 15"/></svg>`,
      upload: `<svg ${s}><path d="M21 15v4a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2v-4"/><polyline points="17 8 12 3 7 8"/><line x1="12" y1="3" x2="12" y2="15"/></svg>`,
      download: `<svg ${s}><path d="M21 15v4a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2v-4"/><polyline points="7 10 12 15 17 10"/><line x1="12" y1="15" x2="12" y2="3"/></svg>`,
      search: `<svg ${s}><circle cx="11" cy="11" r="8"/><line x1="21" y1="21" x2="16.65" y2="16.65"/></svg>`,
      settings: `<svg ${s}><circle cx="12" cy="12" r="3"/><path d="M19.4 15a1.65 1.65 0 0 0 .33 1.82l.06.06a2 2 0 0 1-2.83 2.83l-.06-.06a1.65 1.65 0 0 0-1.82-.33 1.65 1.65 0 0 0-1 1.51V21a2 2 0 0 1-4 0v-.09A1.65 1.65 0 0 0 9 19.4a1.65 1.65 0 0 0-1.82.33l-.06.06a2 2 0 0 1-2.83-2.83l.06-.06a1.65 1.65 0 0 0 .33-1.82 1.65 1.65 0 0 0-1.51-1H3a2 2 0 0 1 0-4h.09A1.65 1.65 0 0 0 4.6 9a1.65 1.65 0 0 0-.33-1.82l-.06-.06a2 2 0 0 1 2.83-2.83l.06.06a1.65 1.65 0 0 0 1.82.33H9a1.65 1.65 0 0 0 1-1.51V3a2 2 0 0 1 4 0v.09a1.65 1.65 0 0 0 1 1.51 1.65 1.65 0 0 0 1.82-.33l.06-.06a2 2 0 0 1 2.83 2.83l-.06.06a1.65 1.65 0 0 0-.33 1.82V9a1.65 1.65 0 0 0 1.51 1H21a2 2 0 0 1 0 4h-.09a1.65 1.65 0 0 0-1.51 1z"/></svg>`,
      zip: `<svg ${s}><path d="M21 16V8a2 2 0 0 0-1-1.73l-7-4a2 2 0 0 0-2 0l-7 4A2 2 0 0 0 3 8v8a2 2 0 0 0 1 1.73l7 4a2 2 0 0 0 2 0l7-4A2 2 0 0 0 21 16z"/><polyline points="3.27 6.96 12 12.01 20.73 6.96"/><line x1="12" y1="22.08" x2="12" y2="12"/></svg>`,
      print: `<svg ${s}><polyline points="6 9 6 2 18 2 18 9"/><path d="M6 18H4a2 2 0 0 1-2-2v-5a2 2 0 0 1 2-2h16a2 2 0 0 1 2 2v5a2 2 0 0 1-2 2h-2"/><rect x="6" y="14" width="12" height="8"/></svg>`,
      calendar: `<svg ${s}><rect x="3" y="4" width="18" height="18" rx="2" ry="2"/><line x1="16" y1="2" x2="16" y2="6"/><line x1="8" y1="2" x2="8" y2="6"/><line x1="3" y1="10" x2="21" y2="10"/></svg>`,
      trash: `<svg ${s}><polyline points="3 6 5 6 21 6"/><path d="M19 6v14a2 2 0 0 1-2 2H7a2 2 0 0 1-2-2V6m3 0V4a2 2 0 0 1 2-2h4a2 2 0 0 1 2 2v2"/><line x1="10" y1="11" x2="10" y2="17"/><line x1="14" y1="11" x2="14" y2="17"/></svg>`,
      cash: `<svg ${s}><rect x="2" y="6" width="20" height="12" rx="2"/><circle cx="12" cy="12" r="2"/><path d="M6 12h.01M18 12h.01"/></svg>`,
      layers: `<svg ${s}><polygon points="12 2 2 7 12 12 22 7 12 2"/><polyline points="2 17 12 22 22 17"/><polyline points="2 12 12 17 22 12"/></svg>`,
      close: `<svg ${s}><line x1="18" y1="6" x2="6" y2="18"/><line x1="6" y1="6" x2="18" y2="18"/></svg>`,
      save: `<svg ${s}><path d="M19 21H5a2 2 0 0 1-2-2V5a2 2 0 0 1 2-2h11l5 5v11a2 2 0 0 1-2 2z"/><polyline points="17 21 17 13 7 13 7 21"/><polyline points="7 3 7 8 15 8"/></svg>`,
      alert: `<svg ${s}><path d="M10.29 3.86L1.82 18a2 2 0 0 0 1.71 3h16.94a2 2 0 0 0 1.71-3L13.71 3.86a2 2 0 0 0-3.42 0z"/><line x1="12" y1="9" x2="12" y2="13"/><line x1="12" y1="17" x2="12.01" y2="17"/></svg>`,
    };
    return icons[nome] || "";
  }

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
      #modal-gnre-emissao { display:none; position:fixed; inset:0; z-index:9999; background:rgba(15,23,42,.62); align-items:center; justify-content:center; padding:10px; }
      #modal-gnre-emissao.aberto { display:flex; }
      #modal-gnre-emissao .gnre-box { background:#fff; width:min(1440px, 98vw); height:min(93vh, 940px); max-height:94vh; border-radius:10px; box-shadow:0 24px 60px rgba(0,0,0,.35); display:flex; flex-direction:column; overflow:hidden; font-family:inherit; }
      #modal-gnre-emissao .gnre-head { background:linear-gradient(135deg,#0f172a,#065f46); color:#fff; padding:9px 16px; display:flex; justify-content:space-between; align-items:center; gap:12px; flex-shrink:0; }
      #modal-gnre-emissao .gnre-body { padding:10px 14px; overflow:hidden; display:flex; flex-direction:column; gap:8px; background:#f8fafc; flex:1 1 auto; min-height:0; }
      #modal-gnre-emissao .gnre-card { background:#fff; border:1px solid #cbd5e1; border-radius:8px; padding:8px 12px; display:flex; flex-wrap:wrap; gap:8px; align-items:center; justify-content:space-between; flex-shrink:0; }
      #modal-gnre-emissao .gnre-lbl { display:block; font-size:10px; font-weight:700; color:#475569; margin-bottom:2px; text-transform:uppercase; letter-spacing:.02em; }
      #modal-gnre-emissao .gnre-inp { border:1px solid #cbd5e1; border-radius:6px; padding:4px 8px; font-size:12px; background:#fff; color:#0f172a; height:30px; box-sizing:border-box; }
      #modal-gnre-emissao .gnre-btn { border:1px solid transparent; border-radius:6px; padding:5px 11px; font-size:11.5px; font-weight:700; cursor:pointer; display:inline-flex; align-items:center; gap:5px; line-height:1.2; transition:filter .15s, background .15s; white-space:nowrap; height:30px; box-sizing:border-box; }
      #modal-gnre-emissao .gnre-btn:hover:not(:disabled) { filter:brightness(.95); }
      #modal-gnre-emissao .gnre-btn:disabled { opacity:.55; cursor:not-allowed; }
      #modal-gnre-emissao .gnre-link { border:none; background:transparent; color:#0369a1; font-size:11.5px; font-weight:700; cursor:pointer; padding:4px 6px; border-radius:5px; display:inline-flex; align-items:center; gap:4px; white-space:nowrap; }
      #modal-gnre-emissao .gnre-link:hover { background:#e2e8f0; }
      #modal-gnre-emissao .gnre-tabs { display:flex; gap:5px; flex-wrap:wrap; align-items:center; }
      #modal-gnre-emissao .gnre-tab { background:#fff; border:1px solid #cbd5e1; border-radius:999px; padding:3px 10px; font-size:11px; font-weight:600; cursor:pointer; color:#334155; }
      #modal-gnre-emissao .gnre-tab.ativo { background:#065f46; color:#fff; border-color:#065f46; }
      #modal-gnre-emissao .gnre-tbl-wrap { background:#fff; border:1px solid #cbd5e1; border-radius:8px; overflow:auto; flex:1 1 auto; min-height:280px; }
      #modal-gnre-emissao table { width:100%; border-collapse:collapse; font-size:11.5px; }
      #modal-gnre-emissao th { position:sticky; top:0; z-index:2; background:#f1f5f9; color:#334155; text-align:left; padding:7px 8px; border-bottom:1px solid #cbd5e1; font-weight:700; font-size:11px; white-space:nowrap; }
      #modal-gnre-emissao td { padding:5px 8px; border-bottom:1px solid #e2e8f0; vertical-align:middle; }
      #modal-gnre-emissao tbody tr:hover { background:#f8fafc; }
      #modal-gnre-emissao .badge { display:inline-block; padding:2px 7px; border-radius:999px; font-size:10px; font-weight:700; white-space:nowrap; }
      #modal-gnre-emissao .gnre-act-btn { border:1px solid #cbd5e1; border-radius:5px; padding:3px 8px; font-size:11px; font-weight:600; cursor:pointer; display:inline-flex; align-items:center; gap:4px; background:#fff; color:#1e293b; }
      #modal-gnre-emissao .gnre-act-btn:hover { background:#f1f5f9; }
      #modal-gnre-emissao .gnre-td-link { background:none; border:none; padding:0; font:inherit; color:inherit; cursor:pointer; text-align:left; }
      #modal-gnre-emissao .gnre-td-link:hover { text-decoration:underline; color:#0369a1; }
      @media (max-width: 960px) {
        #modal-gnre-emissao .gnre-box { height:95vh; }
      }
    `;
    document.head.appendChild(style);

    const wrap = document.createElement("div");
    wrap.id = "modal-gnre-emissao";
    wrap.innerHTML = `
      <div class="gnre-box" role="dialog" aria-modal="true" aria-label="Emissão de GNRE, DUA-ES e DARE-SP">
        <div class="gnre-head">
          <div style="display:flex;align-items:center;gap:10px;">
            <div style="width:28px;height:28px;border-radius:7px;background:rgba(255,255,255,.14);display:flex;align-items:center;justify-content:center;">${svgIcon("doc", 16)}</div>
            <div>
              <div style="font-size:14px;font-weight:800;">Guias DIFAL — GNRE • DUA-ES • DARE-SP</div>
              <div style="font-size:11px;opacity:.82;">Carregue o PDF do Microvix, confira o vencimento e emita</div>
            </div>
          </div>
          <div style="display:flex;align-items:center;gap:6px;">
            <button type="button" id="gnre-btn-limpar-fila" class="gnre-btn" style="background:transparent;color:#cbd5e1;border:1px solid rgba(255,255,255,.2);height:28px;padding:3px 9px;font-size:11px;" title="Zerar fila do emissor (preserva títulos pagos no CP)">
              Zerar fila
            </button>
            <button type="button" id="gnre-btn-b2c-config-toggle" class="gnre-btn" style="background:rgba(255,255,255,.12);color:#fff;border:1px solid rgba(255,255,255,.2);height:28px;padding:4px 8px;" title="Configurar Linx Microvix B2C">
              ${svgIcon("settings", 14)}
            </button>
            <button type="button" onclick="fecharModalGnreEmissao()" class="gnre-btn" style="background:rgba(255,255,255,.16);color:#fff;border:1px solid rgba(255,255,255,.25);height:28px;">
              ${svgIcon("close", 13)} Fechar
            </button>
          </div>
        </div>

        <div class="gnre-body">
          <div id="gnre-b2c-config-painel" class="gnre-card" style="display:none;background:#f8fafc;border-style:dashed;justify-content:flex-start;">
            <div>
              <label class="gnre-lbl">Usuário WebAPI</label>
              <input type="text" id="gnre-b2c-user" class="gnre-inp" value="linx_b2c" placeholder="linx_b2c" style="width:120px;">
            </div>
            <div>
              <label class="gnre-lbl">Senha WebAPI</label>
              <input type="password" id="gnre-b2c-pass" class="gnre-inp" placeholder="Deixe vazio p/ manter" style="width:155px;">
            </div>
            <div>
              <label class="gnre-lbl">Chave de Integração (Key)</label>
              <input type="text" id="gnre-b2c-chave" class="gnre-inp" placeholder="GUID / Chave Microvix" style="width:240px;">
            </div>
            <div>
              <label class="gnre-lbl">CNPJ Empresa (Microvix)</label>
              <input type="text" id="gnre-b2c-cnpj" class="gnre-inp" placeholder="Somente números" style="width:145px;">
            </div>
            <button type="button" id="gnre-btn-b2c-salvar" class="gnre-btn" style="background:#0369a1;color:#fff;align-self:flex-end;">${svgIcon("save", 13)} Salvar</button>
          </div>

          <div id="gnre-alerta-fluxo" style="display:none;background:#fffbeb;border:1px solid #fcd34d;color:#92400e;border-radius:6px;padding:6px 11px;font-size:11.5px;font-weight:600;align-items:center;justify-content:space-between;gap:8px;flex-wrap:wrap;flex-shrink:0;"></div>

          <div id="gnre-modal-feedback" style="display:none;border:1px solid;border-radius:6px;padding:6px 11px;font-size:11.5px;font-weight:600;flex-shrink:0;"></div>

          <div class="gnre-card" style="flex-direction:column;align-items:stretch;gap:7px;">
            <div style="display:flex;gap:10px;flex-wrap:wrap;align-items:flex-end;justify-content:space-between;">
              <div style="display:flex;gap:6px;flex-wrap:wrap;align-items:center;">
                <button type="button" id="gnre-btn-b2c-pdf-aberto" class="gnre-btn" style="background:#0369a1;color:#fff;" title="Carrega as NFs em aberto do PDF 'Pesquisa de contas a pagar' do Microvix">${svgIcon("doc", 14)} Carregar PDF Microvix</button>
                <input type="file" id="gnre-input-b2c-pdf-aberto" accept=".pdf" style="display:none;">
                <button type="button" id="gnre-btn-xml-pick" class="gnre-link" title="Subir arquivos .xml ou .zip manualmente">${svgIcon("upload", 13)} XML / .ZIP</button>
                <input type="file" id="gnre-input-nfes" accept=".xml,.zip" multiple style="display:none;">
                <button type="button" id="gnre-btn-b2c-toggle-datas" class="gnre-link" style="color:#475569;" title="Buscar NF-es na Linx B2C por período">${svgIcon("calendar", 13)} Por data</button>
                <span id="gnre-b2c-status-badge" style="font-size:11px;color:#0f766e;font-weight:600;"></span>
              </div>

              <div style="display:flex;gap:10px;flex-wrap:wrap;align-items:flex-end;">
                <div>
                  <label class="gnre-lbl">Vencimento / Pgto</label>
                  <input type="date" id="gnre-dt-vencimento" class="gnre-inp" value="${hojeISO()}" style="font-weight:700;border-color:#0f766e;">
                </div>
                <div>
                  <label class="gnre-lbl">Ambiente</label>
                  <select id="gnre-ambiente" class="gnre-inp">
                    <option value="PRODUCAO">Produção</option>
                    <option value="HOMOLOGACAO">Homologação</option>
                  </select>
                </div>
                <div style="display:flex;gap:10px;align-items:center;height:30px;">
                  <label style="display:flex;align-items:center;gap:4px;font-size:11px;font-weight:600;color:#1e293b;cursor:pointer;white-space:nowrap;">
                    <input type="checkbox" id="gnre-chk-lancar-auto" checked> Lançar no CP
                  </label>
                  <label style="display:flex;align-items:center;gap:4px;font-size:11px;font-weight:600;color:#065f46;cursor:pointer;white-space:nowrap;">
                    <input type="checkbox" id="gnre-chk-baixar-pacote" checked> Baixar .ZIP auto
                  </label>
                </div>
              </div>
            </div>

            <div id="gnre-pane-b2c-datas" style="display:none;padding-top:7px;border-top:1px dashed #cbd5e1;gap:8px;flex-wrap:wrap;align-items:flex-end;">
              <div>
                <label class="gnre-lbl">Data Inicial</label>
                <input type="date" id="gnre-b2c-dt-ini" class="gnre-inp" value="${diasAtrasISO(3)}">
              </div>
              <div>
                <label class="gnre-lbl">Data Final</label>
                <input type="date" id="gnre-b2c-dt-fim" class="gnre-inp" value="${hojeISO()}">
              </div>
              <div>
                <label class="gnre-lbl">Somente NFs (opcional)</label>
                <input type="text" id="gnre-b2c-nfs-filtro" class="gnre-inp" placeholder="Ex: 53336, 53500" style="width:140px;">
              </div>
              <button type="button" id="gnre-btn-b2c-sync" class="gnre-btn" style="background:#0f766e;color:#fff;">${svgIcon("refresh", 13)} Buscar</button>
            </div>
          </div>

          <div style="display:flex;gap:8px;flex-wrap:wrap;align-items:center;justify-content:space-between;flex-shrink:0;">
            <div style="display:flex;gap:6px;flex-wrap:wrap;align-items:center;">
              <div class="gnre-tabs" id="gnre-tabs">
                <button type="button" class="gnre-tab ativo" data-filtro="TODOS">Todas</button>
                <button type="button" class="gnre-tab" data-filtro="PENDENTES">Pendentes</button>
                <button type="button" class="gnre-tab" data-filtro="EMITIDA">Emitidas</button>
                <button type="button" class="gnre-tab" data-filtro="PROCESSANDO" style="display:none;">Processando</button>
                <button type="button" class="gnre-tab" data-filtro="ERRO" style="display:none;">Erros</button>
              </div>
              <span id="gnre-kpis" style="font-size:11.5px;font-weight:700;color:#0f172a;margin-left:4px;"></span>
            </div>

            <div style="display:flex;gap:6px;flex-wrap:wrap;align-items:center;">
              <select id="gnre-filtro-vencimento" class="gnre-inp" style="display:none;height:28px;font-size:11px;" title="Filtrar por data de vencimento">
                <option value="TODOS">Todos vencimentos</option>
              </select>
              <input type="search" id="gnre-busca-texto" class="gnre-inp" placeholder="Buscar NF, cliente ou UF..." style="width:170px;height:28px;font-size:11px;">
              <button type="button" id="gnre-btn-emitir" class="gnre-btn" style="background:#065f46;color:#fff;height:28px;">${svgIcon("bolt", 13)} Emitir</button>
              <button type="button" id="gnre-btn-consultar-proc" class="gnre-btn" style="background:#2563eb;color:#fff;display:none;height:28px;">${svgIcon("search", 13)} Consultar</button>
              <button type="button" id="gnre-btn-lote-sp" class="gnre-btn" style="background:#7c3aed;color:#fff;display:none;height:28px;">${svgIcon("doc", 13)} XML SP</button>
              <button type="button" id="gnre-btn-retorno-sp" class="gnre-btn" style="background:#b45309;color:#fff;display:none;height:28px;">${svgIcon("upload", 13)} Retorno SP</button>
              <input type="file" id="gnre-input-retorno-sp" accept=".zip,.pdf" style="display:none;">
              <button type="button" id="gnre-btn-pacote-zip" class="gnre-btn" style="background:#0f172a;color:#fff;height:28px;" title="Baixar Pacote (.ZIP) com Guias, DANFEs e Capa">${svgIcon("zip", 13)} Baixar .ZIP</button>
              <button type="button" id="gnre-btn-relacao-pdf" class="gnre-btn" style="background:#fff;border-color:#cbd5e1;color:#0f172a;height:28px;padding:4px 8px;" title="Imprimir Relação Completa (PDF)">${svgIcon("print", 13)}</button>
            </div>
          </div>

          <div id="gnre-barra-selecao" style="display:none;background:#eef2ff;border:1px solid #c7d2fe;border-radius:6px;padding:5px 10px;align-items:center;justify-content:space-between;gap:8px;flex-wrap:wrap;flex-shrink:0;">
            <span id="gnre-sel-contador" style="font-size:11.5px;font-weight:700;color:#3730a3;"></span>
            <div style="display:flex;gap:6px;align-items:center;flex-wrap:wrap;">
              <button type="button" id="gnre-btn-reabrir" class="gnre-btn" style="background:#4f46e5;color:#fff;height:26px;padding:3px 10px;font-size:11px;">${svgIcon("calendar", 12)} Alterar Vencimento</button>
              <button type="button" id="gnre-btn-excluir-lote" class="gnre-btn" style="background:#fff;border-color:#fca5a5;color:#b91c1c;height:26px;padding:3px 10px;font-size:11px;">${svgIcon("trash", 12)} Excluir</button>
              <button type="button" id="gnre-btn-limpar-sel" class="gnre-link" style="color:#475569;">Limpar</button>
            </div>
          </div>

          <div class="gnre-tbl-wrap">
            <table>
              <thead>
                <tr>
                  <th style="width:28px;"><input type="checkbox" id="gnre-chk-todas" title="Selecionar todas visíveis"></th>
                  <th>NF-e</th>
                  <th>UF / Guia</th>
                  <th>Destinatário</th>
                  <th>Valor</th>
                  <th>Vencimento</th>
                  <th>Status</th>
                  <th>Código de Barras</th>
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

    document.getElementById("gnre-btn-xml-pick").addEventListener("click", function () {
      document.getElementById("gnre-input-nfes").click();
    });
    document.getElementById("gnre-input-nfes").addEventListener("change", importarNfes);
    document.getElementById("gnre-btn-b2c-toggle-datas").addEventListener("click", function () {
      const p = document.getElementById("gnre-pane-b2c-datas");
      if (p) p.style.display = p.style.display === "none" ? "flex" : "none";
    });
    document.getElementById("gnre-btn-b2c-sync").addEventListener("click", sincronizarMicrovixB2C);
    document.getElementById("gnre-btn-b2c-pdf-aberto").addEventListener("click", function () {
      document.getElementById("gnre-input-b2c-pdf-aberto").click();
    });
    document.getElementById("gnre-input-b2c-pdf-aberto").addEventListener("change", sincronizarMicrovixPdfAberto);
    document.getElementById("gnre-btn-b2c-config-toggle").addEventListener("click", function () {
      const p = document.getElementById("gnre-b2c-config-painel");
      if (p) p.style.display = p.style.display === "none" ? "flex" : "none";
    });
    document.getElementById("gnre-btn-limpar-fila").addEventListener("click", limparFilaZerada);
    document.getElementById("gnre-btn-b2c-salvar").addEventListener("click", salvarConfigMicrovixB2C);
    document.getElementById("gnre-dt-vencimento").addEventListener("change", atualizarContadorSelecao);
    document.getElementById("gnre-btn-emitir").addEventListener("click", emitirSelecionadas);
    document.getElementById("gnre-btn-consultar-proc").addEventListener("click", consultarProcessandoSefaz);
    document.getElementById("gnre-btn-lote-sp").addEventListener("click", baixarLoteSpXml);
    document.getElementById("gnre-btn-retorno-sp").addEventListener("click", function () {
      document.getElementById("gnre-input-retorno-sp").click();
    });
    document.getElementById("gnre-input-retorno-sp").addEventListener("change", importarRetornoSp);
    document.getElementById("gnre-btn-reabrir").addEventListener("click", function () {
      reabrirGuiasComNovaData(Array.from(_selecionadas));
    });
    document.getElementById("gnre-btn-excluir-lote").addEventListener("click", excluirSelecionadasLote);
    document.getElementById("gnre-btn-pacote-zip").addEventListener("click", function () {
      baixarPacoteGuiasNfs("zip");
    });
    document.getElementById("gnre-btn-relacao-pdf").addEventListener("click", function () {
      baixarPacoteGuiasNfs("html");
    });
    document.getElementById("gnre-btn-limpar-sel").addEventListener("click", function () {
      _selecionadas.clear();
      renderTabela();
    });
    document.getElementById("gnre-filtro-vencimento").addEventListener("change", function (ev) {
      _filtroVencimento = ev.target.value || "TODOS";
      if (_filtroVencimento !== "TODOS") {
        const permitidos = new Set(
          _guias.filter((g) => (g.dt_vencimento || "") === _filtroVencimento).map((g) => g.id)
        );
        Array.from(_selecionadas).forEach((id) => {
          if (!permitidos.has(id)) _selecionadas.delete(id);
        });
      }
      renderTabela();
    });
    document.getElementById("gnre-busca-texto").addEventListener("input", function (ev) {
      _buscaTexto = (ev.target.value || "").trim().toLowerCase();
      renderTabela();
    });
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

  function atualizarContadoresFiltro() {
    const qtdPend = _guias.filter((g) => ["PENDENTE_EMISSAO", "AGUARDANDO_DARE_SP", "PROCESSANDO"].includes(g.status)).length;
    const qtdProc = _guias.filter((g) => g.status === "PROCESSANDO").length;
    const qtdEmit = _guias.filter((g) => ["EMITIDA", "LANCADO"].includes(g.status)).length;
    const qtdErr = _guias.filter((g) => g.status === "ERRO").length;
    const mapa = {
      TODOS: _guias.length,
      PENDENTES: qtdPend,
      PROCESSANDO: qtdProc,
      EMITIDA: qtdEmit,
      ERRO: qtdErr,
    };
    const labels = {
      TODOS: "Todas",
      PENDENTES: "Pendentes",
      PROCESSANDO: "Processando",
      EMITIDA: "Emitidas",
      ERRO: "Erros",
    };
    document.querySelectorAll("#gnre-tabs .gnre-tab").forEach((b) => {
      const k = b.getAttribute("data-filtro") || "TODOS";
      const q = mapa[k] ?? 0;
      b.textContent = `${labels[k] || k} (${q})`;
      if (k === "PROCESSANDO" || k === "ERRO") {
        b.style.display = q > 0 ? "inline-block" : "none";
      }
    });

    const selVenc = document.getElementById("gnre-filtro-vencimento");
    if (selVenc) {
      const porData = new Map();
      _guias.forEach((g) => {
        const dt = String(g.dt_vencimento || "");
        if (!dt) return;
        porData.set(dt, (porData.get(dt) || 0) + 1);
      });
      const datasOrd = Array.from(porData.keys()).sort((a, b) => b.localeCompare(a));
      if (_filtroVencimento !== "TODOS" && !porData.has(_filtroVencimento)) {
        _filtroVencimento = "TODOS";
      }
      if (datasOrd.length > 1) {
        selVenc.style.display = "inline-block";
        selVenc.innerHTML =
          `<option value="TODOS">Vencimentos (${_guias.length})</option>` +
          datasOrd
            .map((dt) => `<option value="${escHtml(dt)}">${escHtml(dt)} (${porData.get(dt)})</option>`)
            .join("");
        selVenc.value = _filtroVencimento;
      } else {
        selVenc.style.display = "none";
      }
    }
  }

  function atualizarContadorSelecao() {
    const barra = document.getElementById("gnre-barra-selecao");
    const el = document.getElementById("gnre-sel-contador");
    const btnReabrir = document.getElementById("gnre-btn-reabrir");
    const dtVenc = document.getElementById("gnre-dt-vencimento")?.value || hojeISO();
    if (barra) {
      barra.style.display = _selecionadas.size > 0 ? "flex" : "none";
    }
    if (el && _selecionadas.size > 0) {
      const resumo = _resumoVencimentosSelecao(Array.from(_selecionadas));
      el.textContent = `${_selecionadas.size} marcada(s)${resumo ? ` (${resumo})` : ""}`;
    }
    if (btnReabrir) {
      btnReabrir.innerHTML = `${svgIcon("calendar", 12)} Alterar Vencimento p/ ${escHtml(dtVenc)}`;
    }
  }

  function filtrarLista() {
    let base = _guias;
    if (_filtroStatus === "PENDENTES") {
      base = base.filter((g) => ["PENDENTE_EMISSAO", "AGUARDANDO_DARE_SP", "PROCESSANDO"].includes(g.status));
    } else if (_filtroStatus === "EMITIDA") {
      base = base.filter((g) => ["EMITIDA", "LANCADO"].includes(g.status));
    } else if (_filtroStatus !== "TODOS") {
      base = base.filter((g) => g.status === _filtroStatus);
    }
    if (_filtroVencimento !== "TODOS") {
      base = base.filter((g) => (g.dt_vencimento || "") === _filtroVencimento);
    }
    if (_buscaTexto) {
      base = base.filter((g) => {
        const hay = [
          g.numero_nf,
          g.uf_favorecida,
          g.dest_nome,
          g.dest_municipio,
          g.codigo_barras,
          g.linha_digitavel,
          g.recibo_lote,
          g.dt_vencimento,
          g.mensagem_sefaz,
        ]
          .filter(Boolean)
          .join(" ")
          .toLowerCase();
        return hay.includes(_buscaTexto);
      });
    }
    return base;
  }

  function badgeStatus(st) {
    const mapa = {
      PENDENTE_EMISSAO: { bg: "#fef3c7", fg: "#92400e", txt: "Pendente" },
      AGUARDANDO_DARE_SP: { bg: "#ede9fe", fg: "#5b21b6", txt: "Aguardando DARE-SP" },
      PROCESSANDO: { bg: "#dbeafe", fg: "#1e40af", txt: "Processando" },
      EMITIDA: { bg: "#d1fae5", fg: "#065f46", txt: "Emitida" },
      LANCADO: { bg: "#dcfce7", fg: "#166534", txt: "No Contas a Pagar" },
      ERRO: { bg: "#fee2e2", fg: "#991b1b", txt: "Erro" },
    };
    const m = mapa[st] || { bg: "#e2e8f0", fg: "#334155", txt: st };
    return `<span class="badge" style="background:${m.bg};color:${m.fg};">${escHtml(m.txt)}</span>`;
  }

  function renderKpis() {
    const el = document.getElementById("gnre-kpis");
    if (el) {
      el.textContent = _guias.length ? `Total: ${fmtBRL(_resumo.valor_total || 0)}` : "";
    }
    atualizarContadoresFiltro();
    atualizarContadorSelecao();

    const btnProc = document.getElementById("gnre-btn-consultar-proc");
    const qtdProc = _guias.filter((g) => g.status === "PROCESSANDO" && g.recibo_lote).length;
    if (btnProc) {
      if (qtdProc > 0) {
        btnProc.style.display = "inline-flex";
        btnProc.innerHTML = `${svgIcon("search", 13)} Consultar (${qtdProc})`;
      } else {
        btnProc.style.display = "none";
      }
    }

    const qtdPendSefaz = _guias.filter((g) => ["PENDENTE_EMISSAO", "ERRO"].includes(g.status) && g.uf_favorecida !== "SP").length;
    const qtdSp = _guias.filter((g) => (g.status === "PENDENTE_EMISSAO" || g.status === "AGUARDANDO_DARE_SP") && g.uf_favorecida === "SP").length;
    const btnEmitir = document.getElementById("gnre-btn-emitir");
    if (btnEmitir) {
      btnEmitir.style.display = (qtdPendSefaz > 0 || _selecionadas.size > 0) ? "inline-flex" : "none";
      btnEmitir.innerHTML = qtdPendSefaz > 0
        ? `${svgIcon("bolt", 13)} Emitir (${qtdPendSefaz})`
        : `${svgIcon("bolt", 13)} Emitir`;
    }
    const btnLoteSp = document.getElementById("gnre-btn-lote-sp");
    const btnRetSp = document.getElementById("gnre-btn-retorno-sp");
    const temSp = _guias.some((g) => g.uf_favorecida === "SP" || g.tipo_guia === "DARE_SP");
    if (btnLoteSp) {
      btnLoteSp.style.display = temSp ? "inline-flex" : "none";
      btnLoteSp.innerHTML = `${svgIcon("doc", 13)} XML SP${qtdSp > 0 ? ` (${qtdSp})` : ""}`;
    }
    if (btnRetSp) {
      btnRetSp.style.display = temSp ? "inline-flex" : "none";
    }

    const alertaFluxo = document.getElementById("gnre-alerta-fluxo");
    if (alertaFluxo) {
      const msgs = [];
      if (qtdPendSefaz > 0) msgs.push(`${qtdPendSefaz} pendente(s) para emitir`);
      if (qtdProc > 0) msgs.push(`${qtdProc} em processamento na SEFAZ`);
      if (qtdSp > 0) msgs.push(`${qtdSp} de SP aguardando DARE-SP`);
      if (msgs.length) {
        alertaFluxo.style.display = "flex";
        alertaFluxo.innerHTML = `<span style="display:inline-flex;align-items:center;gap:6px;">${svgIcon("alert", 14)} <span>${escHtml(msgs.join(" • "))}.</span></span>`;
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
    atualizarContadorSelecao();
    const chkTodas = document.getElementById("gnre-chk-todas");
    if (chkTodas) {
      const marcadasVisiveis = lista.filter((g) => _selecionadas.has(g.id)).length;
      chkTodas.checked = lista.length > 0 && marcadasVisiveis === lista.length;
      chkTodas.indeterminate = marcadasVisiveis > 0 && marcadasVisiveis < lista.length;
    }
    if (!lista.length) {
      tbody.innerHTML = `<tr><td colspan="9" style="text-align:center;padding:36px;color:#64748b;">Nenhuma guia na fila. Clique em <strong>Carregar PDF Microvix</strong> acima para importar.</td></tr>`;
      return;
    }

    tbody.innerHTML = lista
      .map((g) => {
        const chk = _selecionadas.has(g.id) ? "checked" : "";
        const ufCor = g.uf_favorecida === "SP" ? "#7c3aed" : g.uf_favorecida === "ES" ? "#0369a1" : "#065f46";
        const barInfo = g.linha_digitavel || g.codigo_barras || g.numero_controle || "-";
        const acoes = [];
        if (g.tem_documento) {
          acoes.push(`<button type="button" class="gnre-act-btn" data-acao="par" data-id="${escHtml(g.id)}" style="background:#f0fdfa;border-color:#0f766e;color:#0f766e;" title="Abrir Guia + DANFE para imprimir">${svgIcon("layers", 13)} Guia+NF</button>`);
        } else {
          acoes.push(`<button type="button" class="gnre-act-btn" data-acao="nfe" data-id="${escHtml(g.id)}" title="Abrir DANFE / NF-e">${svgIcon("doc", 13)} NF</button>`);
        }
        if (g.status !== "LANCADO" && (g.codigo_barras || g.status === "EMITIDA")) {
          acoes.push(`<button type="button" class="gnre-act-btn" data-acao="lancar" data-id="${escHtml(g.id)}" style="background:#dcfce7;border-color:#86efac;color:#166534;" title="Lançar no Contas a Pagar">${svgIcon("cash", 13)} CP</button>`);
        }
        acoes.push(`<button type="button" class="gnre-act-btn" data-acao="excluir" data-id="${escHtml(g.id)}" style="border-color:#fca5a5;color:#b91c1c;" title="${g.status === "LANCADO" ? "Excluir guia e estornar título em aberto no CP" : "Excluir guia"}">${svgIcon("trash", 13)}</button>`);

        const fcpSub = Number(g.valor_fcp || 0) > 0
          ? `<div style="font-size:10px;color:#64748b;">DIFAL ${fmtBRL(g.valor_difal)} • FCP ${fmtBRL(g.valor_fcp)}</div>`
          : "";

        return `
          <tr>
            <td><input type="checkbox" class="gnre-row-chk" data-id="${escHtml(g.id)}" ${chk}></td>
            <td style="white-space:nowrap;">
              <button type="button" class="gnre-td-link" data-acao="nfe" data-id="${escHtml(g.id)}" title="Abrir DANFE da NF-e ${escHtml(g.numero_nf)}"><strong>${escHtml(g.numero_nf)}</strong></button>
              <span style="color:#64748b;font-size:10px;margin-left:3px;">${escHtml(g.data_emissao_nf || "")}</span>
            </td>
            <td style="white-space:nowrap;">
              <span class="badge" style="background:${ufCor};color:#fff;">${escHtml(g.uf_favorecida)}</span>
              <span style="font-size:10px;color:#475569;margin-left:3px;">${escHtml(g.tipo_guia)}</span>
            </td>
            <td>
              <div style="max-width:190px;white-space:nowrap;overflow:hidden;text-overflow:ellipsis;font-weight:600;color:#0f172a;" title="${escHtml(g.dest_nome || "")} (${escHtml(g.dest_municipio || "")})">${escHtml(g.dest_nome || "-")}</div>
              <div style="font-size:10px;color:#64748b;">${escHtml(g.dest_municipio || "")}</div>
            </td>
            <td style="white-space:nowrap;">
              <strong>${fmtBRL(g.valor_total)}</strong>
              ${fcpSub}
            </td>
            <td style="white-space:nowrap;font-weight:600;">${escHtml(g.dt_vencimento || "-")}</td>
            <td>
              ${badgeStatus(g.status)}
              ${g.status === "ERRO" && g.mensagem_sefaz ? `<div style="font-size:10px;color:#991b1b;max-width:180px;margin-top:2px;line-height:1.2;" title="${escHtml(g.mensagem_sefaz)}">${escHtml(g.mensagem_sefaz)}</div>` : ""}
            </td>
            <td>
              ${g.tem_documento
                ? `<button type="button" class="gnre-td-link" data-acao="doc" data-id="${escHtml(g.id)}" title="Abrir PDF/Espelho da guia (${escHtml(barInfo)})" style="font-family:monospace;font-size:10.5px;max-width:155px;white-space:nowrap;overflow:hidden;text-overflow:ellipsis;display:block;color:#0369a1;">${escHtml(barInfo)}</button>`
                : `<span style="font-family:monospace;font-size:10.5px;color:#64748b;">${escHtml(barInfo)}</span>`}
            </td>
            <td style="text-align:right;white-space:nowrap;">
              <div style="display:inline-flex;gap:4px;align-items:center;justify-content:flex-end;">${acoes.join("")}</div>
            </td>
          </tr>
        `;
      })
      .join("");

    tbody.querySelectorAll(".gnre-row-chk").forEach((el) => {
      el.addEventListener("change", function () {
        const id = el.getAttribute("data-id");
        if (el.checked) _selecionadas.add(id);
        else _selecionadas.delete(id);
        renderKpis();
      });
    });

    tbody.querySelectorAll("[data-acao]").forEach((btn) => {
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
      const tamMax = uf === "ES" ? 4 : (uf === "SP" ? 50 : 8);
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
      const todosIds = lotes.flatMap((l) => l.ids);
      let usouAsync = false;

      setStatusMsg(
        `Enfileirando emissão de ${todosIds.length} guia(s) com Certificado A1 (${ambiente})...`,
        "info"
      );

      const respAsync = await reqAuth(`${GNRE_API}/emitir-async`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          guia_ids: todosIds,
          ambiente: ambiente,
          dt_vencimento: dtVenc,
          dt_pagamento: dtVenc,
          lancar_automatico: lancarAuto,
        }),
      });

      if (respAsync.status === 202 || respAsync.ok) {
        const asyncData = await _lerJsonSeguro(respAsync);
        if (asyncData && asyncData.job_id) {
          usouAsync = true;
          const jobId = asyncData.job_id;
          let finalizado = false;
          for (let tentativa = 0; tentativa < 180; tentativa++) {
            await new Promise((r) => setTimeout(r, 1200));
            const rJob = await reqAuth(`/api/v2/jobs/${encodeURIComponent(jobId)}`, {
              method: "GET",
            });
            const job = await _lerJsonSeguro(rJob);
            const pct = Number(job.progresso_pct || 0);
            const etapa = job.etapa_atual || "Processando na SEFAZ...";
            setStatusMsg(`[${pct}%] ${etapa}`, "info");

            if (job.status === "DONE") {
              const res = job.resultado || {};
              emitidasTotais.push(...(res.emitidas || []));
              errosTotais.push(...(res.erros || []));
              avisosTotais.push(...(res.avisos || []));
              finalizado = true;
              break;
            }
            if (job.status === "FAILED") {
              throw new Error(job.erro_msg || "Falha no processamento em segundo plano.");
            }
          }
          if (!finalizado) {
            throw new Error("A emissão ainda está rodando em segundo plano. Clique em Atualizar em instantes.");
          }
        }
      } else if (respAsync.status !== 404) {
        await _lerJsonSeguro(respAsync);
      }

      if (!usouAsync) {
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
    const g = _guias.find((x) => x.id === guiaId);
    if (g && g.status === "LANCADO") {
      const ok = window.confirm(
        `A guia da NF-e ${g.numero_nf} (${g.uf_favorecida}) já está lançada no Contas a Pagar.\n\nExcluir a guia e estornar o título em aberto no Contas a Pagar?`
      );
      if (!ok) return;
    }
    try {
      const resp = await reqAuth(`${GNRE_API}/guias/${encodeURIComponent(guiaId)}`, { method: "DELETE" });
      const data = await _lerJsonSeguro(resp);
      _selecionadas.delete(guiaId);
      setStatusMsg(
        data.titulo_estornado
          ? "Guia removida e título em aberto estornado do Contas a Pagar."
          : "Guia removida.",
        "ok"
      );
      await carregarGuias();
      if (data.titulo_estornado && typeof window.carregarDadosIniciais === "function") {
        await window.carregarDadosIniciais();
      }
    } catch (e) {
      setStatusMsg(`Erro ao excluir guia: ${e.message}`, "erro");
    }
  }

  function _resumoVencimentosSelecao(ids) {
    const idSet = new Set((ids || []).map(String));
    const porDt = new Map();
    _guias.forEach((g) => {
      if (!idSet.has(String(g.id))) return;
      const dt = g.dt_vencimento || "sem data";
      porDt.set(dt, (porDt.get(dt) || 0) + 1);
    });
    return Array.from(porDt.entries())
      .sort((a, b) => b[0].localeCompare(a[0]))
      .map(([dt, q]) => `${dt}: ${q}`)
      .join(" • ");
  }

  async function excluirSelecionadasLote() {
    const ids = Array.from(_selecionadas);
    if (!ids.length) {
      setStatusMsg("Marque ao menos uma guia na tabela para excluir.", "erro");
      return;
    }
    const resumoDt = _resumoVencimentosSelecao(ids);
    const ok = window.confirm(
      `Excluir ${ids.length} guia(s) selecionada(s)?${resumoDt ? `\nPor vencimento: ${resumoDt}` : ""}\n\n(Títulos ainda em aberto no Contas a Pagar vinculados a essas guias também serão estornados.)`
    );
    if (!ok) return;

    const btn = document.getElementById("gnre-btn-excluir-lote");
    if (btn) btn.disabled = true;
    try {
      const resp = await reqAuth(`${GNRE_API}/excluir-lote`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ guia_ids: ids }),
      });
      const data = await _lerJsonSeguro(resp);
      ids.forEach((id) => _selecionadas.delete(id));
      const msg = [`${data.excluidas || 0} guia(s) excluída(s)`];
      if (data.titulos_estornados) msg.push(`${data.titulos_estornados} título(s) estornado(s) do CP`);
      if ((data.erros || []).length) msg.push(`${data.erros.length} bloqueada(s): ${data.erros[0].erro}`);
      setStatusMsg(msg.join(" • ") + ".", (data.erros || []).length && !data.excluidas ? "erro" : "ok");
      await carregarGuias();
      if (data.titulos_estornados && typeof window.carregarDadosIniciais === "function") {
        await window.carregarDadosIniciais();
      }
    } catch (e) {
      setStatusMsg(`Erro ao excluir lote: ${e.message}`, "erro");
    } finally {
      if (btn) btn.disabled = false;
    }
  }

  async function reabrirGuiasComNovaData(ids) {
    if (!ids || !ids.length) {
      setStatusMsg("Marque ao menos uma guia na tabela para corrigir o vencimento.", "erro");
      return;
    }
    const dtVenc = document.getElementById("gnre-dt-vencimento")?.value || hojeISO();
    const resumoDt = _resumoVencimentosSelecao(ids);
    const ok = window.confirm(
      `Reabrir ${ids.length} guia(s) para nova emissão com vencimento ${dtVenc}?${resumoDt ? `\nSeleção atual: ${resumoDt}` : ""}\n\nDica: use o filtro "Venc." acima da tabela caso queira selecionar só uma data específica.\nAs guias/códigos antigos serão limpos, títulos em aberto no Contas a Pagar serão estornados e você poderá emitir novamente.`
    );
    if (!ok) return;

    const btn = document.getElementById("gnre-btn-reabrir");
    if (btn) btn.disabled = true;
    try {
      const resp = await reqAuth(`${GNRE_API}/reabrir`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          guia_ids: ids,
          dt_vencimento: dtVenc,
          dt_pagamento: dtVenc,
        }),
      });
      const data = await _lerJsonSeguro(resp);
      (data.reabertas || []).forEach((g) => _selecionadas.add(g.id));
      const msg = [`${(data.reabertas || []).length} guia(s) reaberta(s) para ${dtVenc}`];
      if (data.titulos_estornados) msg.push(`${data.titulos_estornados} título(s) estornado(s) do CP`);
      if ((data.erros || []).length) msg.push(`${data.erros.length} não reaberta(s): ${data.erros[0].erro}`);
      else msg.push("clique em Emitir Selecionadas para gerar as novas guias");
      setStatusMsg(msg.join(" • ") + ".", (data.erros || []).length && !(data.reabertas || []).length ? "erro" : "ok");
      await carregarGuias();
      if (data.titulos_estornados && typeof window.carregarDadosIniciais === "function") {
        await window.carregarDadosIniciais();
      }
    } catch (e) {
      setStatusMsg(`Erro ao reabrir guias: ${e.message}`, "erro");
    } finally {
      if (btn) btn.disabled = false;
    }
  }

  async function limparFilaZerada() {
    if (!_guias.length) {
      setStatusMsg("A fila já está zerada.", "info");
      return;
    }
    const ok = window.confirm(
      `Limpar todas as ${_guias.length} guia(s) desta fila para começar do zero?\n\n` +
      `• Títulos GNRE em aberto (não pagos) no Contas a Pagar serão removidos para evitar duplicidade.\n` +
      `• Títulos já pagos/conciliados continuam preservados no Contas a Pagar.`
    );
    if (!ok) return;

    const btn = document.getElementById("gnre-btn-limpar-fila");
    if (btn) btn.disabled = true;
    try {
      const resp = await reqAuth(`${GNRE_API}/limpar-fila`, { method: "POST" });
      const data = await _lerJsonSeguro(resp);
      _selecionadas.clear();
      _filtroStatus = "TODOS";
      _filtroVencimento = "TODOS";
      document.querySelectorAll("#gnre-tabs .gnre-tab").forEach((b) => {
        b.classList.toggle("ativo", b.getAttribute("data-filtro") === "TODOS");
      });
      const partes = [`Fila zerada (${data.removidas || 0} guia(s) removida(s))`];
      if (data.titulos_estornados) partes.push(`${data.titulos_estornados} título(s) em aberto estornado(s) do CP`);
      if (data.titulos_pagos_preservados) partes.push(`${data.titulos_pagos_preservados} título(s) pago(s) preservado(s)`);
      setStatusMsg(partes.join(" • ") + ". Agora carregue o PDF Em Aberto do Microvix.", "ok");
      await carregarGuias();
      if (data.titulos_estornados && typeof window.carregarDadosIniciais === "function") {
        await window.carregarDadosIniciais();
      }
    } catch (e) {
      setStatusMsg(`Erro ao limpar fila: ${e.message}`, "erro");
    } finally {
      if (btn) btn.disabled = false;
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
