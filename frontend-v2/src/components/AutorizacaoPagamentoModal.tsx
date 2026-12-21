import { useMemo, useState } from "react";
import { Check, Copy, FileCheck2, Printer, X } from "lucide-react";
import { formatBRL, formatDateBR, formatDocBr } from "../lib/format";
import type { TituloCompat } from "../types/api";

interface AutorizacaoPagamentoModalProps {
  open: boolean;
  titulos: TituloCompat[];
  workspaceNome: string;
  onClose: () => void;
}

export function AutorizacaoPagamentoModal({
  open,
  titulos,
  workspaceNome,
  onClose,
}: AutorizacaoPagamentoModalProps) {
  const [copiado, setCopiado] = useState(false);

  const resumo = useMemo(() => {
    const porMeio = new Map<string, { qtd: number; valor: number }>();
    let total = 0;
    for (const t of titulos) {
      const v = Number(t.valor || 0);
      total += v;
      const meio = t.meio_pgto || "OUTROS";
      const cur = porMeio.get(meio) || { qtd: 0, valor: 0 };
      cur.qtd += 1;
      cur.valor += v;
      porMeio.set(meio, cur);
    }
    return {
      total,
      meios: Array.from(porMeio.entries()).sort((a, b) => b[1].valor - a[1].valor),
    };
  }, [titulos]);

  if (!open) return null;

  const agoraStr = new Date().toLocaleString("pt-BR");

  function handleCopiarWhatsApp() {
    const linhas = [
      `*AUTORIZAÇÃO DE PAGAMENTOS — ${workspaceNome}*`,
      `Emitido em: ${agoraStr}`,
      `Total: *${formatBRL(resumo.total)}* (${titulos.length} título(s))`,
      "",
      "*Resumo por Meio de Pagamento:*",
      ...resumo.meios.map(([m, info]) => `• ${m}: ${formatBRL(info.valor)} (${info.qtd})`),
      "",
      "*Relação de Títulos:*",
      ...titulos.map(
        (t, i) =>
          `${i + 1}. ${t.favorecido} | Doc ${t.doc || "—"} | Venc ${formatDateBR(t.vencimento)} | *${formatBRL(t.valor)}*`
      ),
    ];
    navigator.clipboard.writeText(linhas.join("\n")).then(() => {
      setCopiado(true);
      setTimeout(() => setCopiado(false), 2500);
    });
  }

  function handleImprimir() {
    const win = window.open("", "_blank", "width=1024,height=768");
    if (!win) return;
    const rowsHtml = titulos
      .map(
        (t, idx) => `
        <tr>
          <td>${idx + 1}</td>
          <td><strong>${t.doc || "—"}</strong><br/><span class="muted">${t.tipo || ""}</span></td>
          <td><strong>${t.favorecido}</strong><br/><span class="muted">${formatDocBr(t.cnpj)}</span></td>
          <td>${t.descricao || "—"}${t.ccusto ? `<br/><span class="muted">${t.ccusto}</span>` : ""}</td>
          <td>${t.meio_pgto || "—"}</td>
          <td class="nowrap">${formatDateBR(t.vencimento)}</td>
          <td class="right nowrap"><strong>${formatBRL(t.valor)}</strong></td>
        </tr>`
      )
      .join("");

    const meiosHtml = resumo.meios
      .map(([m, info]) => `<span class="chip">${m}: <strong>${formatBRL(info.valor)}</strong> (${info.qtd})</span>`)
      .join(" ");

    win.document.write(`<!doctype html>
<html lang="pt-BR">
<head>
  <meta charset="utf-8" />
  <title>Autorização de Pagamentos — ${workspaceNome}</title>
  <style>
    body { font-family: Arial, Helvetica, sans-serif; color: #0f172a; margin: 24px; font-size: 11px; }
    .head { display: flex; justify-content: space-between; align-items: flex-start; border-bottom: 2px solid #0f172a; padding-bottom: 10px; margin-bottom: 14px; }
    .title { font-size: 16px; font-weight: 700; color: #065f46; }
    .sub { font-size: 11px; color: #475569; margin-top: 2px; }
    .total-box { text-align: right; }
    .total-val { font-size: 18px; font-weight: 700; color: #0f172a; }
    .chips { margin-bottom: 12px; display: flex; flex-wrap: wrap; gap: 6px; }
    .chip { background: #f1f5f9; border: 1px solid #cbd5e1; border-radius: 6px; padding: 4px 8px; font-size: 10px; }
    table { width: 100%; border-collapse: collapse; margin-top: 6px; }
    th { background: #0f172a; color: #fff; text-align: left; padding: 6px 8px; font-size: 10px; text-transform: uppercase; }
    td { border-bottom: 1px solid #e2e8f0; padding: 6px 8px; vertical-align: top; }
    .muted { color: #64748b; font-size: 10px; }
    .right { text-align: right; }
    .nowrap { white-space: nowrap; }
    .tfoot td { background: #f8fafc; font-weight: 700; border-top: 2px solid #0f172a; }
    .sigs { display: flex; justify-content: space-between; gap: 40px; margin-top: 48px; }
    .sig { flex: 1; border-top: 1px solid #334155; padding-top: 6px; text-align: center; font-size: 11px; color: #334155; }
    @media print { body { margin: 12px; } }
  </style>
</head>
<body>
  <div class="head">
    <div>
      <div class="title">RELATÓRIO EXECUTIVO DE AUTORIZAÇÃO DE PAGAMENTOS</div>
      <div class="sub">${workspaceNome} • Emitido em ${agoraStr}</div>
    </div>
    <div class="total-box">
      <div class="sub">TOTAL DO LOTE (${titulos.length} TÍTULO(S))</div>
      <div class="total-val">${formatBRL(resumo.total)}</div>
    </div>
  </div>
  <div class="chips">${meiosHtml}</div>
  <table>
    <thead>
      <tr>
        <th>#</th>
        <th>Doc / Tipo</th>
        <th>Favorecido / CNPJ</th>
        <th>Descrição / Centro de Custo</th>
        <th>Meio Pgto</th>
        <th>Vencimento</th>
        <th class="right">Valor (R$)</th>
      </tr>
    </thead>
    <tbody>${rowsHtml}</tbody>
    <tfoot>
      <tr class="tfoot">
        <td colspan="6" class="right">TOTAL GERAL AUTORIZADO</td>
        <td class="right nowrap">${formatBRL(resumo.total)}</td>
      </tr>
    </tfoot>
  </table>
  <div class="sigs">
    <div class="sig">Elaborado por (Financeiro)</div>
    <div class="sig">Autorizado por (Diretoria)</div>
  </div>
  <script>window.onload = function() { window.print(); };</script>
</body>
</html>`);
    win.document.close();
  }

  return (
    <div className="fixed inset-0 z-50 bg-slate-950/60 backdrop-blur-xs flex items-center justify-center p-4">
      <div className="w-full max-w-4xl bg-white rounded-2xl shadow-2xl border border-slate-200 overflow-hidden flex flex-col max-h-[88vh]">
        <div className="bg-slate-900 px-6 py-4 flex items-center justify-between text-white">
          <div className="flex items-center gap-2.5">
            <FileCheck2 className="w-5 h-5 text-emerald-400" />
            <div>
              <h2 className="text-base font-bold">Autorização de Pagamentos — Diretoria</h2>
              <p className="text-xs text-slate-400">
                {workspaceNome} • {titulos.length} título(s) • Total:{" "}
                <strong className="text-emerald-400">{formatBRL(resumo.total)}</strong>
              </p>
            </div>
          </div>
          <button
            type="button"
            onClick={onClose}
            className="p-1.5 rounded-lg text-slate-400 hover:text-white hover:bg-slate-800 cursor-pointer"
          >
            <X className="w-4 h-4" />
          </button>
        </div>

        <div className="p-5 space-y-4 overflow-y-auto flex-1">
          <div className="flex flex-wrap gap-2">
            {resumo.meios.map(([meio, info]) => (
              <div key={meio} className="rounded-lg bg-slate-50 border border-slate-200 px-3 py-1.5 text-xs">
                <span className="font-semibold text-slate-600">{meio}:</span>{" "}
                <strong className="text-slate-900 tabular-nums">{formatBRL(info.valor)}</strong>{" "}
                <span className="text-slate-400">({info.qtd})</span>
              </div>
            ))}
          </div>

          <div className="border border-slate-200 rounded-xl overflow-hidden">
            <table className="w-full text-left border-collapse text-xs">
              <thead>
                <tr className="bg-slate-50 border-b border-slate-200 text-[11px] font-semibold uppercase text-slate-500">
                  <th className="px-3 py-2.5">Doc</th>
                  <th className="px-3 py-2.5">Favorecido</th>
                  <th className="px-3 py-2.5">Meio</th>
                  <th className="px-3 py-2.5">Vencimento</th>
                  <th className="px-3 py-2.5 text-right">Valor</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-slate-100">
                {titulos.map((t) => (
                  <tr key={t.id}>
                    <td className="px-3 py-2 font-semibold text-emerald-700">{t.doc || "—"}</td>
                    <td className="px-3 py-2">
                      <div className="font-semibold text-slate-900">{t.favorecido}</div>
                      <div className="text-[11px] text-slate-500 truncate max-w-md">{t.descricao}</div>
                    </td>
                    <td className="px-3 py-2 text-slate-600">{t.meio_pgto || "—"}</td>
                    <td className="px-3 py-2 tabular-nums">{formatDateBR(t.vencimento)}</td>
                    <td className="px-3 py-2 text-right font-bold tabular-nums">{formatBRL(t.valor)}</td>
                  </tr>
                ))}
              </tbody>
              <tfoot>
                <tr className="bg-slate-50 border-t border-slate-200 font-bold">
                  <td colSpan={4} className="px-3 py-2.5 text-right uppercase text-slate-500">
                    Total Autorizado ({titulos.length} título(s))
                  </td>
                  <td className="px-3 py-2.5 text-right text-emerald-700 tabular-nums">{formatBRL(resumo.total)}</td>
                </tr>
              </tfoot>
            </table>
          </div>
        </div>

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
              onClick={handleImprimir}
              className="inline-flex items-center gap-1.5 px-4 py-2 rounded-lg bg-emerald-600 hover:bg-emerald-700 text-white text-xs font-semibold cursor-pointer"
            >
              <Printer className="w-3.5 h-3.5" />
              Imprimir / Salvar PDF
            </button>
          </div>
        </div>
      </div>
    </div>
  );
}
