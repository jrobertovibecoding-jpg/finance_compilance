import { useEffect, useMemo, useState } from "react";
import { ArrowRightLeft, Check, Copy, FileCheck2, Plus, Printer, Trash2, X } from "lucide-react";
import { formatBRL, formatDateBR, formatDocBr, todayISO, valorPorExtensoBRL } from "../lib/format";
import type { TituloCompat } from "../types/api";

interface AutorizacaoPagamentoModalProps {
  open: boolean;
  titulos: TituloCompat[];
  workspaceNome: string;
  workspaceCnpj?: string | null;
  onClose: () => void;
}

type DecisaoTipo = "APROVADO" | "RESSALVAS" | "REJEITADO";
type ModalTab = "PAGAMENTOS" | "TRANSFERENCIAS";

interface TransferenciaRow {
  id: string;
  origem: string;
  destino: string;
  finalidade: string;
  valorStr: string;
}

const DEFAULT_TRANSFERENCIAS: TransferenciaRow[] = [
  { id: "t-barra", origem: "Boah - Barra", destino: "Matriz (Itaú Ag 0334 Cc 98775-7)", finalidade: "Reforço de Caixa", valorStr: "" },
  { id: "t-horto", origem: "Boah - Horto", destino: "Matriz (Itaú Ag 0334 Cc 98775-7)", finalidade: "Reforço de Caixa", valorStr: "" },
  { id: "t-paseo", origem: "Boah - Paseo", destino: "Matriz (Itaú Ag 0334 Cc 98775-7)", finalidade: "Reforço de Caixa", valorStr: "" },
  { id: "t-sdb", origem: "Boah - SDB", destino: "Matriz (Itaú Ag 0334 Cc 98775-7)", finalidade: "Reforço de Caixa", valorStr: "" },
  { id: "t-vilas", origem: "Boah - Vilas", destino: "Matriz (Itaú Ag 0334 Cc 98775-7)", finalidade: "Reforço de Caixa", valorStr: "" },
  { id: "t-online", origem: "Boah - Online", destino: "Matriz (Itaú Ag 0334 Cc 98775-7)", finalidade: "Reforço de Caixa", valorStr: "" },
];

function parseBRNumber(raw: string): number {
  const s = (raw || "").trim().replace(/[R$\s]/g, "");
  if (!s) return 0;
  if (s.includes(",") && s.includes(".")) {
    return Number(s.replace(/\./g, "").replace(",", ".")) || 0;
  }
  if (s.includes(",")) {
    return Number(s.replace(",", ".")) || 0;
  }
  return Number(s) || 0;
}

function classificarGrupo(t: TituloCompat): "BOLETOS" | "PIX" | "TRIBUTOS_FOLHA" {
  const meio = (t.meio_pgto || "").toUpperCase();
  const tipo = (t.tipo || "").toUpperCase();
  if (
    meio.includes("FOLHA") ||
    tipo.includes("FOLHA") ||
    tipo.includes("DARF") ||
    tipo.includes("GNRE") ||
    tipo.includes("FGTS") ||
    tipo.includes("INSS") ||
    tipo.includes("TRIBUTO")
  ) {
    return "TRIBUTOS_FOLHA";
  }
  if (meio.includes("BOLETO")) return "BOLETOS";
  return "PIX";
}

function extrairCfop(codOp?: string): string {
  if (!codOp) return "";
  const m = codOp.match(/\b(\d\.\d{3})\b/);
  return m ? `CFOP ${m[1]}` : "";
}

function resolverCategoriaEArea(t: TituloCompat): { categoria: string; grupo: string; area: string } {
  const catRaw = (t.plano || t.ccusto || "").trim();
  const cod = (catRaw.match(/^(\d{3,5})/) || [])[1] || "";
  let grupo = "";
  let area = (t.solicitante || "").trim();

  if (cod.startsWith("121")) {
    grupo = "121 - Custo Variável - Produção";
    if (!area) area = cod === "12111" || cod === "12113" ? "Produção" : "Compras";
  } else if (cod.startsWith("211")) {
    grupo = "211 - Despesa Fixa - Administrativas";
    if (!area) area = "Financeiro / Administrativo";
  } else if (cod.startsWith("212")) {
    grupo = "212 - Despesa Fixa - Operacional";
    if (!area) area = "Financeiro / Administrativo";
  } else if (cod.startsWith("214")) {
    grupo = "214 - Despesa Fixa - Pessoal";
    if (!area) area = "Financeiro / Administrativo";
  } else if (cod.startsWith("222")) {
    grupo = "222 - Despesa Variável - Com Vendas";
    if (!area) area = "Planejamento / OPP";
  } else if (cod.startsWith("223")) {
    grupo = "223 - Impostos & Tributos";
    if (!area) area = "Fiscal / Financeiro";
  }

  return {
    categoria: catRaw || "Geral",
    grupo,
    area: area || "Financeiro / Administrativo",
  };
}

export function AutorizacaoPagamentoModal({
  open,
  titulos,
  workspaceNome,
  workspaceCnpj,
  onClose,
}: AutorizacaoPagamentoModalProps) {
  const storageKey = `jr_fincloud_v2_transf_${workspaceNome.toLowerCase().replace(/[^a-z0-9]/g, "_")}`;

  const [aba, setAba] = useState<ModalTab>("PAGAMENTOS");
  const [copiado, setCopiado] = useState(false);
  const [dataLote, setDataLote] = useState(todayISO());
  const [saldoMatrizStr, setSaldoMatrizStr] = useState("0,00");
  const [saldoFiliaisStr, setSaldoFiliaisStr] = useState("0,00");
  const [sincronizarFiliais, setSincronizarFiliais] = useState(true);
  const [decisao, setDecisao] = useState<DecisaoTipo>("APROVADO");
  const [obsDiretoria, setObsDiretoria] = useState(
    "Pagamentos liberados conforme projeção de saldo disponível."
  );
  const [diretorNome, setDiretorNome] = useState("Diretoria Geral");

  const [transferencias, setTransferencias] = useState<TransferenciaRow[]>(() => {
    try {
      const saved = localStorage.getItem(storageKey);
      if (saved) {
        const parsed = JSON.parse(saved);
        if (Array.isArray(parsed) && parsed.length > 0) return parsed;
      }
    } catch {
      // ignore
    }
    return DEFAULT_TRANSFERENCIAS;
  });

  useEffect(() => {
    try {
      localStorage.setItem(
        storageKey,
        JSON.stringify(transferencias.map((t) => ({ ...t, valorStr: t.valorStr })))
      );
    } catch {
      // ignore
    }
  }, [transferencias, storageKey]);

  const transferenciasValidas = useMemo(
    () =>
      transferencias
        .map((t) => ({ ...t, valor: parseBRNumber(t.valorStr) }))
        .filter((t) => t.valor > 0),
    [transferencias]
  );

  const totalTransferencias = useMemo(
    () => transferenciasValidas.reduce((acc, t) => acc + t.valor, 0),
    [transferenciasValidas]
  );

  const saldoMatriz = parseBRNumber(saldoMatrizStr);
  const saldoFiliais =
    sincronizarFiliais && totalTransferencias > 0
      ? totalTransferencias
      : parseBRNumber(saldoFiliaisStr);
  const somaDisponivel = saldoMatriz + saldoFiliais;

  const grupos = useMemo(() => {
    const boletos: TituloCompat[] = [];
    const pix: TituloCompat[] = [];
    const tributos: TituloCompat[] = [];
    let total = 0;

    for (const t of titulos) {
      total += Number(t.valor || 0);
      const g = classificarGrupo(t);
      if (g === "BOLETOS") boletos.push(t);
      else if (g === "TRIBUTOS_FOLHA") tributos.push(t);
      else pix.push(t);
    }

    const soma = (arr: TituloCompat[]) => arr.reduce((a, x) => a + Number(x.valor || 0), 0);
    const secoes = [
      { key: "BOLETOS", titulo: "BOLETOS BANCÁRIOS (ITAÚ & OUTROS BANCOS)", cor: "#0f172a", itens: boletos, subtotal: soma(boletos) },
      { key: "PIX", titulo: "PIX & TRANSFERÊNCIAS (SERVIÇOS OPERACIONAIS & MEI)", cor: "#065f46", itens: pix, subtotal: soma(pix) },
      { key: "TRIBUTOS", titulo: "TRIBUTOS, GUIAS & FOLHA DE PAGAMENTO", cor: "#312e81", itens: tributos, subtotal: soma(tributos) },
    ].filter((s) => s.itens.length > 0);

    return { secoes, total };
  }, [titulos]);

  if (!open) return null;

  const saldoFinal = somaDisponivel - grupos.total;
  const agoraStr = new Date().toLocaleString("pt-BR", {
    day: "2-digit",
    month: "2-digit",
    year: "numeric",
    hour: "2-digit",
    minute: "2-digit",
  });

  function handleCopiarWhatsApp() {
    const linhas =
      aba === "TRANSFERENCIAS"
        ? [
            `*APROVAÇÃO DE TRANSFERÊNCIAS — ${workspaceNome}*`,
            `Data: *${formatDateBR(dataLote)}* • Emitido em ${agoraStr}`,
            `Total a Transferir: *${formatBRL(totalTransferencias)}* (${transferenciasValidas.length} operação(ões))`,
            "",
            ...transferenciasValidas.map(
              (t, i) =>
                `${i + 1}. ${t.origem} → ${t.destino} (${t.finalidade || "Transferência"}): *${formatBRL(t.valor)}*`
            ),
          ]
        : [
            `*AUTORIZAÇÃO DE PAGAMENTOS — ${workspaceNome}*`,
            `Lote: *${formatDateBR(dataLote)}* • Emitido em ${agoraStr}`,
            "",
            `*POSIÇÃO DE CAIXA:*`,
            `• Saldo Matriz: ${formatBRL(saldoMatriz)}`,
            `• (+) Total Filiais: ${formatBRL(saldoFiliais)}`,
            `• (=) Soma Disponível: *${formatBRL(somaDisponivel)}*`,
            `• (−) Despesas do Lote: *${formatBRL(grupos.total)}* (${titulos.length} título(s))`,
            `• (=) Saldo Final Projetado: *${formatBRL(saldoFinal)}*`,
            "",
            ...grupos.secoes.flatMap((s, idx) => [
              `*${idx + 1}. ${s.titulo} — ${formatBRL(s.subtotal)} (${s.itens.length})*`,
              ...s.itens.map(
                (t) => `  • ${t.favorecido} (${t.doc || "—"}): *${formatBRL(t.valor)}*`
              ),
              "",
            ]),
          ];
    navigator.clipboard.writeText(linhas.join("\n")).then(() => {
      setCopiado(true);
      setTimeout(() => setCopiado(false), 2500);
    });
  }

  function handleImprimirTransferencias() {
    const win = window.open("", "_blank", "width=1100,height=800");
    if (!win) return;
    const checkMark = (d: DecisaoTipo) => (decisao === d ? "[ X ]" : "[   ]");

    const rowsHtml = transferenciasValidas
      .map(
        (t, idx) => `
        <tr>
          <td style="width:6%;text-align:center;font-weight:700">${idx + 1}</td>
          <td style="width:28%;font-weight:700;color:#0f172a">${t.origem}</td>
          <td style="width:30%;color:#065f46;font-weight:700">${t.destino}</td>
          <td style="width:22%;color:#475569">${t.finalidade || "Reforço de Caixa"}</td>
          <td style="width:14%;text-align:right;font-weight:800;white-space:nowrap;font-variant-numeric:tabular-nums">${formatBRL(t.valor)}</td>
        </tr>`
      )
      .join("");

    win.document.write(`<!doctype html>
<html lang="pt-BR">
<head>
  <meta charset="utf-8" />
  <title>Aprovação de Transferências — ${workspaceNome} (${formatDateBR(dataLote)})</title>
  <style>
    @page { size: A4 landscape; margin: 12mm; }
    * { box-sizing: border-box; -webkit-print-color-adjust: exact !important; print-color-adjust: exact !important; color-adjust: exact !important; }
    body { font-family: "Segoe UI", Arial, Helvetica, sans-serif; color: #0f172a; margin: 0; font-size: 11px; line-height: 1.4; background: #fff; }
    .header { display: flex; justify-content: space-between; align-items: center; border-bottom: 2.5px solid #065f46; padding-bottom: 10px; margin-bottom: 16px; }
    .brand { display: flex; align-items: center; gap: 10px; }
    .logo { width: 36px; height: 36px; border-radius: 7px; background: #059669; color: #fff; font-weight: 800; font-size: 15px; display: flex; align-items: center; justify-content: center; }
    .emp-nome { font-size: 16px; font-weight: 800; }
    .emp-sub { font-size: 10px; color: #475569; }
    .rel-tit { font-size: 11px; font-weight: 800; color: #065f46; letter-spacing: 0.4px; margin-top: 2px; }
    .lote-pill { display: inline-block; background: #0f172a; color: #fff; font-weight: 800; font-size: 10.5px; padding: 4px 10px; border-radius: 6px; margin-bottom: 4px; }
    .sec-bar { background: #065f46; color: #fff; padding: 7px 12px; border-radius: 6px 6px 0 0; display: flex; justify-content: space-between; font-weight: 800; font-size: 10.5px; }
    table { width: 100%; border-collapse: collapse; border: 1px solid #cbd5e1; border-top: none; margin-bottom: 16px; }
    th { background: #1e293b; color: #f8fafc; text-align: left; padding: 7px 10px; font-size: 9.5px; text-transform: uppercase; }
    td { border-bottom: 1px solid #e2e8f0; padding: 8px 10px; vertical-align: middle; }
    .total-banner { background: #0f172a; color: #fff; border-radius: 8px; padding: 14px 18px; display: flex; justify-content: space-between; align-items: center; margin: 16px 0; }
    .total-banner .lbl { font-size: 10px; font-weight: 700; color: #a7f3d0; text-transform: uppercase; }
    .total-banner .big { font-size: 20px; font-weight: 800; text-align: right; font-variant-numeric: tabular-nums; }
    .total-banner .ext { font-size: 10px; color: #cbd5e1; text-align: right; margin-top: 2px; }
    .despacho { border: 1px solid #cbd5e1; border-radius: 8px; padding: 14px 16px; }
    .desp-head { display: flex; justify-content: space-between; font-weight: 800; font-size: 10.5px; color: #065f46; margin-bottom: 8px; }
    .desp-opts { display: flex; gap: 24px; font-weight: 700; font-size: 10px; margin-bottom: 10px; }
    .desp-obs { background: #f8fafc; border: 1px solid #e2e8f0; border-radius: 6px; padding: 8px 10px; font-size: 10px; margin-bottom: 28px; }
    .sigs { display: grid; grid-template-columns: repeat(3, 1fr); gap: 28px; margin-top: 24px; }
    .sig { border-top: 1px dashed #64748b; padding-top: 5px; text-align: center; }
    .sig-nome { font-weight: 800; font-size: 10.5px; }
    .sig-cargo { font-size: 9px; color: #64748b; }
  </style>
</head>
<body>
  <div class="header">
    <div class="brand">
      <div class="logo">JR</div>
      <div>
        <div class="emp-nome">${workspaceNome}</div>
        ${workspaceCnpj ? `<div class="emp-sub">CNPJ: ${formatDocBr(workspaceCnpj)}</div>` : ""}
        <div class="rel-tit">RELATÓRIO EXECUTIVO DE APROVAÇÃO DE TRANSFERÊNCIAS ENTRE CONTAS</div>
      </div>
    </div>
    <div style="text-align:right">
      <div class="lote-pill">DATA: ${formatDateBR(dataLote)}</div>
      <div class="emp-sub"><strong>Emissão:</strong> ${agoraStr}</div>
      <div class="emp-sub"><strong>Responsável:</strong> Tesouraria / Coordenador Financeiro</div>
    </div>
  </div>

  <div class="sec-bar">
    <span>PROGRAMAÇÃO DE TRANSFERÊNCIAS BANCÁRIAS (ORIGEM → DESTINO)</span>
    <span>TOTAL: ${transferenciasValidas.length} OPERAÇÃO(ÕES)</span>
  </div>
  <table>
    <thead>
      <tr>
        <th style="text-align:center">#</th>
        <th>Conta de Origem</th>
        <th>Conta de Destino</th>
        <th>Finalidade / Observação</th>
        <th style="text-align:right">Valor (R$)</th>
      </tr>
    </thead>
    <tbody>${rowsHtml}</tbody>
  </table>

  <div class="total-banner">
    <div>
      <div class="lbl">Total Consolidado de Transferências</div>
      <div style="font-size:12px;font-weight:700;margin-top:2px">${transferenciasValidas.length} transferência(s) programada(s) para ${formatDateBR(dataLote)}</div>
    </div>
    <div>
      <div class="big">${formatBRL(totalTransferencias)}</div>
      <div class="ext">(${valorPorExtensoBRL(totalTransferencias)})</div>
    </div>
  </div>

  <div class="despacho">
    <div class="desp-head">
      <span>DESPACHO & AUTORIZAÇÃO DA DIRETORIA</span>
      <span>DATA: ${formatDateBR(dataLote)}</span>
    </div>
    <div class="desp-opts">
      <span>${checkMark("APROVADO")} APROVADO INTEGRALMENTE</span>
      <span>${checkMark("RESSALVAS")} APROVADO COM RESSALVAS</span>
      <span>${checkMark("REJEITADO")} REJEITADO / REVER</span>
    </div>
    <div class="desp-obs"><strong>Observações:</strong> ${obsDiretoria || "—"}</div>
    <div class="sigs">
      <div class="sig">
        <div class="sig-nome">${diretorNome || "Diretoria Geral"}</div>
        <div class="sig-cargo">Diretoria Geral · Autorização Oficial</div>
      </div>
      <div class="sig">
        <div class="sig-nome">Controladoria & Finanças</div>
        <div class="sig-cargo">Conferência de Saldos</div>
      </div>
      <div class="sig">
        <div class="sig-nome">Tesouraria / Coordenador Financeiro</div>
        <div class="sig-cargo">Execução Bancária</div>
      </div>
    </div>
  </div>
  <script>window.onload = function() { window.print(); };</script>
</body>
</html>`);
    win.document.close();
  }

  function handleImprimirPagamentos() {
    const win = window.open("", "_blank", "width=1240,height=860");
    if (!win) return;

    const secoesHtml = grupos.secoes
      .map((sec, idx) => {
        const rows = sec.itens
          .map((t) => {
            const cfop = extrairCfop(t.cod_operacao);
            const { categoria, grupo, area } = resolverCategoriaEArea(t);
            const meio = (t.meio_pgto || "PIX").toUpperCase();
            const badgeCls = meio.includes("PIX")
              ? "badge-pix"
              : meio.includes("BOLETO")
                ? "badge-bol"
                : "badge-folha";
            return `
              <tr>
                <td class="col-doc">
                  <div class="doc-num">${t.doc || "—"}</div>
                  ${t.loteId ? `<div class="doc-id">${t.loteId}</div>` : ""}
                </td>
                <td class="col-fav">
                  <div class="fav-nome">${t.favorecido}</div>
                  ${t.cnpj ? `<div class="cnpj-pill">CNPJ/CPF: ${formatDocBr(t.cnpj)}</div>` : ""}
                </td>
                <td class="col-desc">
                  <div>${t.descricao || "—"}</div>
                  ${cfop ? `<span class="cfop-pill">${cfop}</span>` : ""}
                </td>
                <td class="col-cat">
                  <div class="cat-nome">${categoria}</div>
                  ${grupo ? `<div class="cat-sub">${grupo}</div>` : ""}
                </td>
                <td class="col-area">
                  <span class="area-pill">${area}</span>
                </td>
                <td class="col-tipo">
                  <span class="tipo-pill ${badgeCls}">${meio}</span>
                </td>
                <td class="col-val">${formatBRL(t.valor)}</td>
              </tr>`;
          })
          .join("");

        return `
          <div class="sec-wrap">
            <div class="sec-bar" style="background:${sec.cor}">
              <span>${idx + 1}. ${sec.titulo}</span>
              <span>TOTAL: ${sec.itens.length} TÍTULO(S)</span>
            </div>
            <table>
              <thead>
                <tr>
                  <th>Doc / ID</th>
                  <th>Favorecido / Fornecedor</th>
                  <th>Descrição / Objeto do Pagamento</th>
                  <th>Categoria (Plano de Contas)</th>
                  <th>Área / Resp.</th>
                  <th>Tipo Pag.</th>
                  <th class="right">Valor (R$)</th>
                </tr>
              </thead>
              <tbody>${rows}</tbody>
              <tfoot>
                <tr class="sub-row">
                  <td colspan="6" class="right">SUBTOTAL ${idx + 1}. ${sec.titulo}:</td>
                  <td class="right nowrap">${formatBRL(sec.subtotal)}</td>
                </tr>
              </tfoot>
            </table>
          </div>`;
      })
      .join("");

    const checkMark = (d: DecisaoTipo) => (decisao === d ? "[ X ]" : "[   ]");

    win.document.write(`<!doctype html>
<html lang="pt-BR">
<head>
  <meta charset="utf-8" />
  <title>Autorização de Pagamentos — ${workspaceNome} (${formatDateBR(dataLote)})</title>
  <style>
    @page { size: A4 landscape; margin: 10mm; }
    * { box-sizing: border-box; -webkit-print-color-adjust: exact !important; print-color-adjust: exact !important; color-adjust: exact !important; }
    body { font-family: "Segoe UI", Arial, Helvetica, sans-serif; color: #0f172a; margin: 0; font-size: 10px; line-height: 1.35; background: #ffffff; }
    thead { display: table-header-group; }
    tfoot { display: table-row-group; }
    .cat-sub { font-size: 8.5px; color: #64748b; margin-top: 2px; }
    .header { display: flex; justify-content: space-between; align-items: center; border-bottom: 2.5px solid #065f46; padding-bottom: 10px; margin-bottom: 12px; }
    .brand { display: flex; align-items: center; gap: 10px; }
    .logo { width: 34px; height: 34px; border-radius: 7px; background: #059669; color: #fff; font-weight: 800; font-size: 14px; display: flex; align-items: center; justify-content: center; }
    .emp-nome { font-size: 15px; font-weight: 800; color: #0f172a; letter-spacing: -0.2px; }
    .emp-sub { font-size: 10px; color: #475569; }
    .rel-tit { font-size: 10.5px; font-weight: 800; color: #065f46; letter-spacing: 0.4px; margin-top: 2px; }
    .meta { text-align: right; }
    .lote-pill { display: inline-block; background: #0f172a; color: #fff; font-weight: 800; font-size: 10.5px; padding: 4px 10px; border-radius: 6px; margin-bottom: 4px; }
    .kpis { display: grid; grid-template-columns: repeat(5, 1fr); gap: 8px; margin-bottom: 14px; }
    .kpi { border: 1px solid #cbd5e1; border-radius: 8px; padding: 8px 10px; background: #f8fafc; }
    .kpi-label { font-size: 8.5px; font-weight: 800; text-transform: uppercase; letter-spacing: 0.3px; color: #475569; }
    .kpi-val { font-size: 15px; font-weight: 800; margin-top: 3px; font-variant-numeric: tabular-nums; }
    .kpi-sub { font-size: 8.5px; color: #64748b; margin-top: 2px; }
    .kpi.pos { background: #ecfdf5; border-color: #a7f3d0; }
    .kpi.pos .kpi-val, .kpi.pos .kpi-label { color: #065f46; }
    .kpi.neg { background: #fef2f2; border-color: #fecaca; }
    .kpi.neg .kpi-val, .kpi.neg .kpi-label { color: #b91c1c; }
    .kpi.info { background: #eff6ff; border-color: #bfdbfe; }
    .kpi.info .kpi-val, .kpi.info .kpi-label { color: #1d4ed8; }
    .sec-wrap { margin-bottom: 14px; }
    .sec-bar { color: #fff; padding: 6px 10px; border-radius: 6px 6px 0 0; display: flex; justify-content: space-between; font-weight: 800; font-size: 10px; letter-spacing: 0.3px; }
    table { width: 100%; border-collapse: collapse; border: 1px solid #cbd5e1; border-top: none; }
    th { background: #1e293b; color: #f8fafc; text-align: left; padding: 5px 7px; font-size: 9px; font-weight: 700; }
    td { border-bottom: 1px solid #e2e8f0; border-right: 1px solid #f1f5f9; padding: 5px 7px; vertical-align: top; }
    tr { page-break-inside: avoid; }
    .col-doc { width: 9%; }
    .col-fav { width: 20%; }
    .col-desc { width: 29%; }
    .col-cat { width: 15%; }
    .col-area { width: 10%; text-align: center; }
    .col-tipo { width: 8%; text-align: center; }
    .col-val { width: 9%; text-align: right; font-weight: 800; white-space: nowrap; font-variant-numeric: tabular-nums; }
    .doc-num { font-weight: 800; color: #0f172a; }
    .doc-id { display: inline-block; margin-top: 2px; background: #e0f2fe; color: #0369a1; font-size: 8.5px; font-weight: 700; padding: 1px 5px; border-radius: 4px; }
    .fav-nome { font-weight: 800; color: #0f172a; text-transform: uppercase; }
    .cnpj-pill { display: inline-block; margin-top: 2px; background: #f1f5f9; color: #334155; font-size: 8.5px; padding: 1px 5px; border-radius: 4px; font-family: Consolas, monospace; }
    .cfop-pill { display: inline-block; margin-top: 3px; background: #dbeafe; color: #1d4ed8; font-size: 8.5px; font-weight: 700; padding: 1px 5px; border-radius: 4px; }
    .cat-nome { font-weight: 700; color: #065f46; }
    .area-pill { display: inline-block; border: 1px solid #cbd5e1; background: #f8fafc; color: #0f172a; font-weight: 700; font-size: 8.5px; padding: 2px 6px; border-radius: 5px; }
    .tipo-pill { display: inline-block; font-weight: 800; font-size: 8.5px; padding: 2px 6px; border-radius: 5px; }
    .badge-bol { background: #dbeafe; color: #1e40af; }
    .badge-pix { background: #dcfce7; color: #166534; }
    .badge-folha { background: #ede9fe; color: #5b21b6; }
    .sub-row td { background: #f8fafc; font-weight: 800; font-size: 10px; color: #0f172a; border-top: 1.5px solid #94a3b8; }
    .right { text-align: right; }
    .nowrap { white-space: nowrap; }
    .total-banner { background: #0f172a; color: #fff; border-radius: 8px; padding: 12px 16px; display: flex; justify-content: space-between; align-items: center; margin: 14px 0; page-break-inside: avoid; }
    .total-banner .lbl { font-size: 10px; font-weight: 700; color: #a7f3d0; text-transform: uppercase; }
    .total-banner .qtd { font-size: 12px; font-weight: 700; margin-top: 2px; }
    .total-banner .big { font-size: 20px; font-weight: 800; text-align: right; font-variant-numeric: tabular-nums; }
    .total-banner .ext { font-size: 9.5px; color: #cbd5e1; text-align: right; margin-top: 2px; }
    .despacho { border: 1px solid #cbd5e1; border-radius: 8px; padding: 12px 14px; page-break-inside: avoid; }
    .desp-head { display: flex; justify-content: space-between; font-weight: 800; font-size: 10px; color: #065f46; margin-bottom: 8px; }
    .desp-opts { display: flex; gap: 24px; font-weight: 700; font-size: 10px; margin-bottom: 8px; }
    .desp-obs { background: #f8fafc; border: 1px solid #e2e8f0; border-radius: 6px; padding: 7px 10px; font-size: 10px; margin-bottom: 24px; }
    .sigs { display: grid; grid-template-columns: repeat(3, 1fr); gap: 28px; margin-top: 20px; }
    .sig { border-top: 1px dashed #64748b; padding-top: 5px; text-align: center; }
    .sig-nome { font-weight: 800; font-size: 10px; color: #0f172a; }
    .sig-cargo { font-size: 8.5px; color: #64748b; }
  </style>
</head>
<body>
  <div class="header">
    <div class="brand">
      <div class="logo">JR</div>
      <div>
        <div class="emp-nome">${workspaceNome}</div>
        ${workspaceCnpj ? `<div class="emp-sub">CNPJ: ${formatDocBr(workspaceCnpj)}</div>` : ""}
        <div class="rel-tit">RELATÓRIO EXECUTIVO DE AUTORIZAÇÃO DE PAGAMENTOS</div>
      </div>
    </div>
    <div class="meta">
      <div class="lote-pill">LOTE: ${formatDateBR(dataLote)}</div>
      <div class="emp-sub"><strong>Emissão:</strong> ${agoraStr}</div>
      <div class="emp-sub"><strong>Responsável:</strong> Contas a Pagar / Coordenador Financeiro</div>
    </div>
  </div>

  <div class="kpis">
    <div class="kpi ${saldoMatriz < 0 ? "neg" : ""}">
      <div class="kpi-label">1. Saldo Matriz</div>
      <div class="kpi-val">${formatBRL(saldoMatriz)}</div>
      <div class="kpi-sub">Conta Principal (Itaú)</div>
    </div>
    <div class="kpi pos">
      <div class="kpi-label">2. + Total Filiais</div>
      <div class="kpi-val">+ ${formatBRL(saldoFiliais)}</div>
      <div class="kpi-sub">Contas das Lojas (OFX)</div>
    </div>
    <div class="kpi info">
      <div class="kpi-label">3. = Soma Disponível</div>
      <div class="kpi-val">${formatBRL(somaDisponivel)}</div>
      <div class="kpi-sub">Matriz + Filiais</div>
    </div>
    <div class="kpi neg">
      <div class="kpi-label">4. − Despesas / Lote</div>
      <div class="kpi-val">- ${formatBRL(grupos.total)}</div>
      <div class="kpi-sub">Boletos + PIX + Tributos</div>
    </div>
    <div class="kpi ${saldoFinal >= 0 ? "info" : "neg"}">
      <div class="kpi-label">5. = Saldo Final</div>
      <div class="kpi-val">${formatBRL(saldoFinal)}</div>
      <div class="kpi-sub">${saldoFinal >= 0 ? "Caixa positivo após baixas" : "Atenção: saldo negativo após baixas"}</div>
    </div>
  </div>

  ${secoesHtml}

  <div class="total-banner">
    <div>
      <div class="lbl">Total Consolidado do Lote a Pagar</div>
      <div class="qtd">${titulos.length} Lançamento(s) autorizado(s) para ${formatDateBR(dataLote)}</div>
    </div>
    <div>
      <div class="big">${formatBRL(grupos.total)}</div>
      <div class="ext">(${valorPorExtensoBRL(grupos.total)})</div>
    </div>
  </div>

  <div class="despacho">
    <div class="desp-head">
      <span>DESPACHO & DECISÃO DA DIRETORIA</span>
      <span>DATA DO LOTE: ${formatDateBR(dataLote)}</span>
    </div>
    <div class="desp-opts">
      <span>${checkMark("APROVADO")} APROVADO INTEGRALMENTE PARA PAGAMENTO</span>
      <span>${checkMark("RESSALVAS")} APROVADO COM RESSALVAS</span>
      <span>${checkMark("REJEITADO")} REJEITADO / REVER</span>
    </div>
    <div class="desp-obs"><strong>Observações da Diretoria:</strong> ${obsDiretoria || "—"}</div>
    <div class="sigs">
      <div class="sig">
        <div class="sig-nome">${diretorNome || "Diretoria Geral"}</div>
        <div class="sig-cargo">Diretoria Geral · Autorização Oficial de Pagamento</div>
      </div>
      <div class="sig">
        <div class="sig-nome">Controladoria & Finanças</div>
        <div class="sig-cargo">Conferência de Saldo & Disponibilidade</div>
      </div>
      <div class="sig">
        <div class="sig-nome">Contas a Pagar / Coordenador Financeiro</div>
        <div class="sig-cargo">Validação e Conferência de Documentos</div>
      </div>
    </div>
  </div>

  <script>window.onload = function() { window.print(); };</script>
</body>
</html>`);
    win.document.close();
  }

  return (
    <div className="fixed inset-0 z-50 bg-slate-950/60 backdrop-blur-xs flex items-center justify-center p-4">
      <div className="w-full max-w-5xl bg-white rounded-2xl shadow-2xl border border-slate-200 overflow-hidden flex flex-col max-h-[90vh]">
        {/* Header + 2-tab switch */}
        <div className="bg-slate-900 px-6 py-4 flex flex-wrap items-center justify-between gap-3 text-white">
          <div className="flex items-center gap-2.5">
            <FileCheck2 className="w-5 h-5 text-emerald-400" />
            <div>
              <h2 className="text-base font-bold">Autorização de Pagamentos & Transferências</h2>
              <p className="text-xs text-slate-400">
                {workspaceNome} • Lote {formatDateBR(dataLote)}
              </p>
            </div>
          </div>

          <div className="flex items-center gap-2">
            <div className="flex items-center bg-slate-800 p-1 rounded-lg">
              <button
                type="button"
                onClick={() => setAba("PAGAMENTOS")}
                className={`inline-flex items-center gap-1.5 px-3 py-1.5 rounded-md text-xs font-semibold cursor-pointer ${
                  aba === "PAGAMENTOS" ? "bg-emerald-600 text-white" : "text-slate-300 hover:text-white"
                }`}
              >
                <FileCheck2 className="w-3.5 h-3.5" />
                Pagamentos ({titulos.length})
              </button>
              <button
                type="button"
                onClick={() => setAba("TRANSFERENCIAS")}
                className={`inline-flex items-center gap-1.5 px-3 py-1.5 rounded-md text-xs font-semibold cursor-pointer ${
                  aba === "TRANSFERENCIAS" ? "bg-emerald-600 text-white" : "text-slate-300 hover:text-white"
                }`}
              >
                <ArrowRightLeft className="w-3.5 h-3.5" />
                Transferências ({transferenciasValidas.length})
              </button>
            </div>

            <button
              type="button"
              onClick={onClose}
              className="p-1.5 rounded-lg text-slate-400 hover:text-white hover:bg-slate-800 cursor-pointer"
            >
              <X className="w-4 h-4" />
            </button>
          </div>
        </div>

        <div className="p-5 space-y-4 overflow-y-auto flex-1">
          {aba === "PAGAMENTOS" ? (
            <>
              {/* 5-Card Cash Flow Strip */}
              <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-5 gap-3">
                <div className="rounded-xl border border-slate-200 bg-slate-50 p-3">
                  <label className="block text-[10px] font-bold uppercase text-slate-500">1. Saldo Matriz (R$)</label>
                  <input
                    type="text"
                    value={saldoMatrizStr}
                    onChange={(e) => setSaldoMatrizStr(e.target.value)}
                    placeholder="-2.296,17"
                    className="mt-1 w-full rounded-md border border-slate-300 bg-white px-2 py-1 text-sm font-bold tabular-nums text-slate-900"
                  />
                </div>

                <div className="rounded-xl border border-emerald-200 bg-emerald-50/60 p-3">
                  <div className="flex items-center justify-between">
                    <label className="text-[10px] font-bold uppercase text-emerald-700">2. + Total Filiais</label>
                    {sincronizarFiliais && totalTransferencias > 0 && (
                      <span className="text-[9px] font-bold text-emerald-700 bg-emerald-100 px-1.5 py-0.5 rounded">
                        Auto
                      </span>
                    )}
                  </div>
                  <input
                    type="text"
                    value={
                      sincronizarFiliais && totalTransferencias > 0
                        ? totalTransferencias.toFixed(2).replace(".", ",")
                        : saldoFiliaisStr
                    }
                    onChange={(e) => {
                      setSincronizarFiliais(false);
                      setSaldoFiliaisStr(e.target.value);
                    }}
                    placeholder="75.119,73"
                    className="mt-1 w-full rounded-md border border-emerald-300 bg-white px-2 py-1 text-sm font-bold tabular-nums text-emerald-800"
                  />
                </div>

                <div className="rounded-xl border border-blue-200 bg-blue-50/60 p-3">
                  <div className="text-[10px] font-bold uppercase text-blue-700">3. = Soma Disponível</div>
                  <div className="mt-1.5 text-lg font-bold text-blue-800 tabular-nums">{formatBRL(somaDisponivel)}</div>
                  <div className="text-[10px] text-slate-500">Matriz + Filiais</div>
                </div>

                <div className="rounded-xl border border-red-200 bg-red-50/60 p-3">
                  <div className="text-[10px] font-bold uppercase text-red-700">4. − Despesas / Lote</div>
                  <div className="mt-1.5 text-lg font-bold text-red-700 tabular-nums">- {formatBRL(grupos.total)}</div>
                  <div className="text-[10px] text-slate-500">{titulos.length} título(s)</div>
                </div>

                <div
                  className={`rounded-xl border p-3 ${
                    saldoFinal >= 0 ? "border-emerald-300 bg-emerald-50" : "border-red-300 bg-red-50"
                  }`}
                >
                  <div className={`text-[10px] font-bold uppercase ${saldoFinal >= 0 ? "text-emerald-800" : "text-red-700"}`}>
                    5. = Saldo Final
                  </div>
                  <div className={`mt-1.5 text-lg font-bold tabular-nums ${saldoFinal >= 0 ? "text-emerald-800" : "text-red-700"}`}>
                    {formatBRL(saldoFinal)}
                  </div>
                  <div className="text-[10px] text-slate-600">
                    {saldoFinal >= 0 ? "Caixa positivo após baixas" : "Saldo negativo após baixas"}
                  </div>
                </div>
              </div>

              {/* Despacho & Configurações */}
              <div className="grid grid-cols-1 sm:grid-cols-4 gap-3 bg-slate-50 border border-slate-200 rounded-xl p-3.5 text-xs">
                <div>
                  <label className="block text-[10px] font-bold uppercase text-slate-500 mb-1">Data do Lote</label>
                  <input
                    type="date"
                    value={dataLote}
                    onChange={(e) => setDataLote(e.target.value)}
                    className="w-full rounded-lg border border-slate-300 bg-white px-2.5 py-1.5"
                  />
                </div>
                <div>
                  <label className="block text-[10px] font-bold uppercase text-slate-500 mb-1">Diretoria (Assinatura)</label>
                  <input
                    type="text"
                    value={diretorNome}
                    onChange={(e) => setDiretorNome(e.target.value)}
                    placeholder="Ex: Camila Schreiber"
                    className="w-full rounded-lg border border-slate-300 bg-white px-2.5 py-1.5"
                  />
                </div>
                <div>
                  <label className="block text-[10px] font-bold uppercase text-slate-500 mb-1">Despacho</label>
                  <select
                    value={decisao}
                    onChange={(e) => setDecisao(e.target.value as DecisaoTipo)}
                    className="w-full rounded-lg border border-slate-300 bg-white px-2.5 py-1.5"
                  >
                    <option value="APROVADO">Aprovado Integralmente</option>
                    <option value="RESSALVAS">Aprovado com Ressalvas</option>
                    <option value="REJEITADO">Rejeitado / Rever</option>
                  </select>
                </div>
                <div>
                  <label className="block text-[10px] font-bold uppercase text-slate-500 mb-1">Observações da Diretoria</label>
                  <input
                    type="text"
                    value={obsDiretoria}
                    onChange={(e) => setObsDiretoria(e.target.value)}
                    className="w-full rounded-lg border border-slate-300 bg-white px-2.5 py-1.5"
                  />
                </div>
              </div>

              {/* Prévia agrupada */}
              {grupos.secoes.map((sec, idx) => (
                <div key={sec.key} className="border border-slate-200 rounded-xl overflow-hidden">
                  <div
                    className="px-4 py-2 text-white text-xs font-bold flex items-center justify-between"
                    style={{ backgroundColor: sec.cor }}
                  >
                    <span>
                      {idx + 1}. {sec.titulo}
                    </span>
                    <span>
                      {sec.itens.length} título(s) • {formatBRL(sec.subtotal)}
                    </span>
                  </div>
                  <div className="overflow-x-auto">
                    <table className="w-full text-left border-collapse text-xs">
                      <thead>
                        <tr className="bg-slate-50 border-b border-slate-200 text-[10px] font-semibold uppercase text-slate-500">
                          <th className="px-3 py-2">Doc / ID</th>
                          <th className="px-3 py-2">Favorecido / CNPJ</th>
                          <th className="px-3 py-2">Descrição</th>
                          <th className="px-3 py-2">Categoria / Área</th>
                          <th className="px-3 py-2">Tipo</th>
                          <th className="px-3 py-2 text-right">Valor</th>
                        </tr>
                      </thead>
                      <tbody className="divide-y divide-slate-100">
                        {sec.itens.map((t) => {
                          const { categoria, area } = resolverCategoriaEArea(t);
                          return (
                            <tr key={t.id}>
                              <td className="px-3 py-2 font-semibold text-slate-900 whitespace-nowrap">
                                <div>{t.doc || "—"}</div>
                                {t.loteId && <div className="text-[10px] text-blue-700 font-mono">{t.loteId}</div>}
                              </td>
                              <td className="px-3 py-2">
                                <div className="font-semibold text-slate-900">{t.favorecido}</div>
                                <div className="text-[10px] text-slate-500 tabular-nums">{formatDocBr(t.cnpj)}</div>
                              </td>
                              <td className="px-3 py-2 text-slate-700 max-w-xs truncate">{t.descricao || "—"}</td>
                              <td className="px-3 py-2">
                                <div className="text-emerald-800 font-medium">{categoria}</div>
                                <div className="text-[10px] text-slate-500">{area}</div>
                              </td>
                              <td className="px-3 py-2 text-[10px] font-bold text-slate-700">{t.meio_pgto || "PIX"}</td>
                              <td className="px-3 py-2 text-right font-bold tabular-nums whitespace-nowrap">
                                {formatBRL(t.valor)}
                              </td>
                            </tr>
                          );
                        })}
                      </tbody>
                    </table>
                  </div>
                </div>
              ))}

              {/* Total Consolidado */}
              <div className="bg-slate-900 text-white rounded-xl px-5 py-3.5 flex flex-wrap items-center justify-between gap-2">
                <div>
                  <div className="text-[10px] font-bold uppercase text-emerald-400">Total Consolidado do Lote a Pagar</div>
                  <div className="text-xs font-semibold">
                    {titulos.length} lançamento(s) autorizado(s) para {formatDateBR(dataLote)}
                  </div>
                </div>
                <div className="text-right">
                  <div className="text-xl font-bold tabular-nums">{formatBRL(grupos.total)}</div>
                  <div className="text-[11px] text-slate-300">({valorPorExtensoBRL(grupos.total)})</div>
                </div>
              </div>
            </>
          ) : (
            /* ABA 2: TRANSFERÊNCIAS ENTRE CONTAS */
            <div className="space-y-4">
              <div className="flex flex-wrap items-center justify-between gap-2 bg-emerald-50 border border-emerald-200 rounded-xl px-4 py-3 text-xs">
                <div className="text-emerald-900">
                  <strong>Integração automática:</strong> a soma das transferências preenchidas abaixo (
                  <strong>{formatBRL(totalTransferencias)}</strong>) alimenta automaticamente o Card{" "}
                  <strong>2. + Total Filiais</strong> da Autorização de Pagamentos.
                </div>
                <label className="inline-flex items-center gap-1.5 font-semibold text-emerald-800 cursor-pointer">
                  <input
                    type="checkbox"
                    checked={sincronizarFiliais}
                    onChange={(e) => setSincronizarFiliais(e.target.checked)}
                    className="rounded border-emerald-400"
                  />
                  Sincronizar c/ Filiais
                </label>
              </div>

              <div className="border border-slate-200 rounded-xl overflow-hidden">
                <div className="bg-slate-50 px-4 py-2.5 border-b border-slate-200 flex items-center justify-between">
                  <span className="text-xs font-bold text-slate-700">
                    Contas de Origem → Destino (salvas automaticamente neste navegador)
                  </span>
                  <button
                    type="button"
                    onClick={() =>
                      setTransferencias((prev) => [
                        ...prev,
                        {
                          id: `t-${Date.now()}`,
                          origem: "",
                          destino: "Matriz (Itaú Ag 0334 Cc 98775-7)",
                          finalidade: "Reforço de Caixa",
                          valorStr: "",
                        },
                      ])
                    }
                    className="inline-flex items-center gap-1 px-3 py-1.5 rounded-lg bg-emerald-600 hover:bg-emerald-700 text-white text-xs font-semibold cursor-pointer"
                  >
                    <Plus className="w-3.5 h-3.5" />
                    Nova Linha
                  </button>
                </div>

                <div className="p-3 space-y-2">
                  {transferencias.map((row) => (
                    <div key={row.id} className="grid grid-cols-12 gap-2 items-center text-xs">
                      <input
                        type="text"
                        value={row.origem}
                        onChange={(e) =>
                          setTransferencias((prev) =>
                            prev.map((x) => (x.id === row.id ? { ...x, origem: e.target.value } : x))
                          )
                        }
                        placeholder="Conta Origem (ex: Boah - Barra)"
                        className="col-span-3 rounded-lg border border-slate-300 px-2.5 py-1.5"
                      />
                      <input
                        type="text"
                        value={row.destino}
                        onChange={(e) =>
                          setTransferencias((prev) =>
                            prev.map((x) => (x.id === row.id ? { ...x, destino: e.target.value } : x))
                          )
                        }
                        placeholder="Conta Destino"
                        className="col-span-4 rounded-lg border border-slate-300 px-2.5 py-1.5"
                      />
                      <input
                        type="text"
                        value={row.finalidade}
                        onChange={(e) =>
                          setTransferencias((prev) =>
                            prev.map((x) => (x.id === row.id ? { ...x, finalidade: e.target.value } : x))
                          )
                        }
                        placeholder="Finalidade (ex: Mútuo, Reforço)"
                        className="col-span-2 rounded-lg border border-slate-300 px-2.5 py-1.5"
                      />
                      <input
                        type="text"
                        value={row.valorStr}
                        onChange={(e) =>
                          setTransferencias((prev) =>
                            prev.map((x) => (x.id === row.id ? { ...x, valorStr: e.target.value } : x))
                          )
                        }
                        placeholder="0,00"
                        className="col-span-2 rounded-lg border border-slate-300 px-2.5 py-1.5 text-right font-bold tabular-nums"
                      />
                      <button
                        type="button"
                        onClick={() => setTransferencias((prev) => prev.filter((x) => x.id !== row.id))}
                        className="col-span-1 inline-flex justify-center p-1.5 rounded-lg text-red-600 hover:bg-red-50 cursor-pointer"
                      >
                        <Trash2 className="w-3.5 h-3.5" />
                      </button>
                    </div>
                  ))}
                </div>
              </div>

              <div className="bg-slate-900 text-white rounded-xl px-5 py-3.5 flex flex-wrap items-center justify-between gap-2">
                <div>
                  <div className="text-[10px] font-bold uppercase text-emerald-400">
                    Total Programado de Transferências
                  </div>
                  <div className="text-xs font-semibold">
                    {transferenciasValidas.length} transferência(s) com valor &gt; R$ 0,00
                  </div>
                </div>
                <div className="text-right">
                  <div className="text-xl font-bold tabular-nums">{formatBRL(totalTransferencias)}</div>
                  <div className="text-[11px] text-slate-300">({valorPorExtensoBRL(totalTransferencias)})</div>
                </div>
              </div>
            </div>
          )}
        </div>

        {/* Footer */}
        <div className="px-6 py-4 bg-slate-50 border-t border-slate-200 flex flex-wrap items-center justify-between gap-2">
          <button
            type="button"
            onClick={onClose}
            className="px-4 py-2 rounded-lg border border-slate-300 bg-white text-xs font-semibold text-slate-700 cursor-pointer"
          >
            Fechar
          </button>

          <div className="flex items-center gap-2">
            <button
              type="button"
              onClick={handleCopiarWhatsApp}
              className="inline-flex items-center gap-1.5 px-4 py-2 rounded-lg border border-emerald-300 bg-emerald-50 hover:bg-emerald-100 text-emerald-800 text-xs font-semibold cursor-pointer"
            >
              {copiado ? <Check className="w-3.5 h-3.5" /> : <Copy className="w-3.5 h-3.5" />}
              {copiado ? "Resumo Copiado!" : "Copiar p/ WhatsApp Diretoria"}
            </button>
            <button
              type="button"
              disabled={aba === "TRANSFERENCIAS" && transferenciasValidas.length === 0}
              onClick={aba === "TRANSFERENCIAS" ? handleImprimirTransferencias : handleImprimirPagamentos}
              className="inline-flex items-center gap-1.5 px-4 py-2 rounded-lg bg-emerald-600 hover:bg-emerald-700 disabled:opacity-50 text-white text-xs font-semibold cursor-pointer"
            >
              <Printer className="w-3.5 h-3.5" />
              {aba === "TRANSFERENCIAS"
                ? "Imprimir / Salvar PDF (Transferências)"
                : "Imprimir / Salvar PDF (Pagamentos)"}
            </button>
          </div>
        </div>
      </div>
    </div>
  );
}
