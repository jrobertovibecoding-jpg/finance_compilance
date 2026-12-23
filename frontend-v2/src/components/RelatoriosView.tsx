import { useMemo, useState } from "react";
import { useQuery } from "@tanstack/react-query";
import { Download, FileArchive, FileSpreadsheet, Layers, Printer, Search } from "lucide-react";
import {
  baixarFechamentoContabilZip,
  fetchDrePorCentroCusto,
  fetchTitulos,
} from "../lib/api";
import { formatBRL, formatDateBR, todayISO } from "../lib/format";

export function RelatoriosView({ tenantId }: { tenantId: string }) {
  const hoje = todayISO();
  const [aba, setAba] = useState<"GERENCIAL" | "CCUSTO">("GERENCIAL");
  const [dataIni, setDataIni] = useState(`${hoje.slice(0, 7)}-01`);
  const [dataFim, setDataFim] = useState(hoje);
  const [statusFiltro, setStatusFiltro] = useState<"TODOS" | "ABERTOS" | "PAGOS">("TODOS");
  const [busca, setBusca] = useState("");
  const [baixandoZip, setBaixandoZip] = useState(false);
  const [msg, setMsg] = useState("");

  const now = new Date();
  const [anoCc, setAnoCc] = useState(now.getFullYear());
  const [mesCc, setMesCc] = useState(now.getMonth() + 1);

  const { data: titulos = [], isLoading } = useQuery({
    queryKey: ["titulos", tenantId],
    queryFn: fetchTitulos,
    staleTime: 30_000,
  });

  const { data: dreCc, isLoading: loadingCc } = useQuery({
    queryKey: ["dre-ccusto", tenantId, anoCc, mesCc],
    queryFn: () => fetchDrePorCentroCusto(anoCc, mesCc),
    enabled: aba === "CCUSTO",
    staleTime: 30_000,
  });

  const filtrados = useMemo(() => {
    const q = busca.trim().toLowerCase();
    return titulos.filter((t) => {
      const st = (t.status || "").toUpperCase();
      const isPago = st === "PAGO" || st === "CONCILIADO";
      if (statusFiltro === "ABERTOS" && isPago) return false;
      if (statusFiltro === "PAGOS" && !isPago) return false;
      const dt = t.vencimento || "";
      if (dataIni && dt && dt < dataIni) return false;
      if (dataFim && dt && dt > dataFim) return false;
      if (!q) return true;
      return (
        t.favorecido.toLowerCase().includes(q) ||
        (t.ccusto || "").toLowerCase().includes(q) ||
        t.doc.toLowerCase().includes(q) ||
        t.descricao.toLowerCase().includes(q)
      );
    });
  }, [titulos, dataIni, dataFim, statusFiltro, busca]);

  const totais = useMemo(() => {
    let total = 0;
    let pagos = 0;
    let abertos = 0;
    for (const t of filtrados) {
      const v = Number(t.valor || 0);
      total += v;
      const st = (t.status || "").toUpperCase();
      if (st === "PAGO" || st === "CONCILIADO") pagos += v;
      else abertos += v;
    }
    return { qtd: filtrados.length, total, pagos, abertos };
  }, [filtrados]);

  function exportarCsv() {
    const header = "Vencimento;Documento;Favorecido;CNPJ;Centro de Custo;Meio Pgto;Status;Valor\n";
    const rows = filtrados
      .map((t) =>
        [
          formatDateBR(t.vencimento),
          t.doc,
          t.favorecido.replace(/;/g, ","),
          t.cnpj,
          (t.ccusto || "").replace(/;/g, ","),
          t.meio_pgto,
          t.status,
          Number(t.valor || 0).toFixed(2).replace(".", ","),
        ].join(";")
      )
      .join("\n");
    const blob = new Blob(["\uFEFF" + header + rows], { type: "text/csv;charset=utf-8" });
    const url = URL.createObjectURL(blob);
    const a = document.createElement("a");
    a.href = url;
    a.download = `relatorio_financeiro_${dataIni}_a_${dataFim}.csv`;
    document.body.appendChild(a);
    a.click();
    a.remove();
    URL.revokeObjectURL(url);
  }

  return (
    <div className="space-y-5">
      <div className="bg-white rounded-xl border border-slate-200 p-4 shadow-xs flex flex-wrap items-center justify-between gap-3 print:hidden">
        <div className="flex items-center gap-1.5 bg-slate-100 p-1 rounded-lg">
          <button
            type="button"
            onClick={() => setAba("GERENCIAL")}
            className={`inline-flex items-center gap-1.5 px-3 py-1.5 rounded-md text-xs font-semibold cursor-pointer ${
              aba === "GERENCIAL" ? "bg-emerald-600 text-white" : "text-slate-600 hover:text-slate-900"
            }`}
          >
            <FileSpreadsheet className="w-3.5 h-3.5" />
            Relatório Analítico & Impressão
          </button>
          <button
            type="button"
            onClick={() => setAba("CCUSTO")}
            className={`inline-flex items-center gap-1.5 px-3 py-1.5 rounded-md text-xs font-semibold cursor-pointer ${
              aba === "CCUSTO" ? "bg-emerald-600 text-white" : "text-slate-600 hover:text-slate-900"
            }`}
          >
            <Layers className="w-3.5 h-3.5" />
            DRE por Centro de Custo
          </button>
        </div>

        <div className="flex flex-wrap items-center gap-2">
          <button
            type="button"
            disabled={baixandoZip}
            onClick={async () => {
              setBaixandoZip(true);
              setMsg("");
              try {
                await baixarFechamentoContabilZip(dataIni, dataFim);
                setMsg("Pacote de Fechamento Contábil (.ZIP) baixado com sucesso!");
              } catch (e) {
                setMsg(e instanceof Error ? e.message : "Erro ao gerar ZIP.");
              } finally {
                setBaixandoZip(false);
              }
            }}
            className="inline-flex items-center gap-1.5 px-3 py-2 rounded-lg bg-slate-900 hover:bg-slate-800 text-white text-xs font-semibold cursor-pointer"
          >
            <FileArchive className="w-3.5 h-3.5" />
            {baixandoZip ? "Gerando ZIP..." : "Pacote Fechamento Contábil (.ZIP)"}
          </button>
          {aba === "GERENCIAL" && (
            <>
              <button
                type="button"
                onClick={exportarCsv}
                className="inline-flex items-center gap-1.5 px-3 py-2 rounded-lg border border-slate-300 bg-white hover:bg-slate-50 text-xs font-semibold text-slate-700 cursor-pointer"
              >
                <Download className="w-3.5 h-3.5" />
                Exportar Excel/CSV
              </button>
              <button
                type="button"
                onClick={() => window.print()}
                className="inline-flex items-center gap-1.5 px-3 py-2 rounded-lg bg-emerald-600 hover:bg-emerald-700 text-white text-xs font-semibold cursor-pointer"
              >
                <Printer className="w-3.5 h-3.5" />
                Imprimir / PDF
              </button>
            </>
          )}
        </div>
      </div>

      {msg && (
        <div className="rounded-xl bg-emerald-50 border border-emerald-200 px-4 py-2.5 text-xs font-semibold text-emerald-800 print:hidden">
          {msg}
        </div>
      )}

      {aba === "GERENCIAL" && (
        <>
          <div className="bg-white rounded-xl border border-slate-200 p-4 shadow-xs flex flex-wrap items-center gap-3 print:hidden">
            <input type="date" value={dataIni} onChange={(e) => setDataIni(e.target.value)} className="rounded-lg border border-slate-300 px-2.5 py-1.5 text-xs" />
            <span className="text-xs text-slate-400">até</span>
            <input type="date" value={dataFim} onChange={(e) => setDataFim(e.target.value)} className="rounded-lg border border-slate-300 px-2.5 py-1.5 text-xs" />
            <select
              value={statusFiltro}
              onChange={(e) => setStatusFiltro(e.target.value as "TODOS" | "ABERTOS" | "PAGOS")}
              className="rounded-lg border border-slate-300 bg-white px-2.5 py-1.5 text-xs font-semibold"
            >
              <option value="TODOS">Todos os Status</option>
              <option value="ABERTOS">Somente Em Aberto</option>
              <option value="PAGOS">Somente Pagos / Baixados</option>
            </select>
            <div className="relative flex-1 min-w-52">
              <Search className="w-3.5 h-3.5 text-slate-400 absolute left-3 top-1/2 -translate-y-1/2" />
              <input
                type="search"
                value={busca}
                onChange={(e) => setBusca(e.target.value)}
                placeholder="Filtrar fornecedor, centro de custo, doc..."
                className="w-full pl-8 pr-3 py-1.5 rounded-lg border border-slate-300 text-xs"
              />
            </div>
          </div>

          <div className="grid grid-cols-1 sm:grid-cols-4 gap-4">
            <div className="bg-white rounded-xl border border-slate-200 p-4 shadow-xs">
              <div className="text-[11px] font-semibold uppercase text-slate-500">Títulos no Período</div>
              <div className="mt-1 text-xl font-bold text-slate-900 tabular-nums">{totais.qtd}</div>
            </div>
            <div className="bg-white rounded-xl border border-slate-200 p-4 shadow-xs">
              <div className="text-[11px] font-semibold uppercase text-slate-500">Total Geral</div>
              <div className="mt-1 text-xl font-bold text-slate-900 tabular-nums">{formatBRL(totais.total)}</div>
            </div>
            <div className="bg-white rounded-xl border border-slate-200 p-4 shadow-xs">
              <div className="text-[11px] font-semibold uppercase text-emerald-700">Total Pago / Baixado</div>
              <div className="mt-1 text-xl font-bold text-emerald-700 tabular-nums">{formatBRL(totais.pagos)}</div>
            </div>
            <div className="bg-white rounded-xl border border-slate-200 p-4 shadow-xs">
              <div className="text-[11px] font-semibold uppercase text-amber-700">Total Em Aberto</div>
              <div className="mt-1 text-xl font-bold text-amber-700 tabular-nums">{formatBRL(totais.abertos)}</div>
            </div>
          </div>

          <div className="bg-white rounded-xl border border-slate-200 shadow-xs overflow-hidden">
            {isLoading ? (
              <div className="p-8 text-center text-xs text-slate-500">Carregando lançamentos...</div>
            ) : filtrados.length === 0 ? (
              <div className="p-8 text-center text-xs text-slate-500">Nenhum lançamento encontrado no período selecionado.</div>
            ) : (
              <div className="overflow-x-auto">
                <table className="w-full text-left text-xs border-collapse">
                  <thead>
                    <tr className="bg-slate-50 border-b border-slate-200 text-[10px] uppercase text-slate-500">
                      <th className="px-3 py-2.5">Vencimento</th>
                      <th className="px-3 py-2.5">Doc</th>
                      <th className="px-3 py-2.5">Favorecido</th>
                      <th className="px-3 py-2.5">Centro de Custo</th>
                      <th className="px-3 py-2.5">Status</th>
                      <th className="px-3 py-2.5 text-right">Valor</th>
                    </tr>
                  </thead>
                  <tbody className="divide-y divide-slate-100">
                    {filtrados.slice(0, 300).map((t) => (
                      <tr key={t.id}>
                        <td className="px-3 py-2 tabular-nums whitespace-nowrap">{formatDateBR(t.vencimento)}</td>
                        <td className="px-3 py-2 font-mono text-[11px] text-slate-600">{t.doc}</td>
                        <td className="px-3 py-2 font-semibold text-slate-900">{t.favorecido}</td>
                        <td className="px-3 py-2 text-slate-600">{t.ccusto || "—"}</td>
                        <td className="px-3 py-2 text-[11px] font-semibold">{t.status}</td>
                        <td className="px-3 py-2 text-right font-bold tabular-nums">{formatBRL(t.valor)}</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            )}
          </div>
        </>
      )}

      {aba === "CCUSTO" && (
        <div className="space-y-4">
          <div className="bg-white rounded-xl border border-slate-200 p-4 shadow-xs flex items-center gap-3">
            <select value={anoCc} onChange={(e) => setAnoCc(Number(e.target.value))} className="rounded-lg border border-slate-300 bg-white px-3 py-1.5 text-xs font-semibold">
              {[2025, 2026, 2027].map((y) => (
                <option key={y} value={y}>{y}</option>
              ))}
            </select>
            <select value={mesCc} onChange={(e) => setMesCc(Number(e.target.value))} className="rounded-lg border border-slate-300 bg-white px-3 py-1.5 text-xs font-semibold">
              {Array.from({ length: 12 }, (_, i) => i + 1).map((m) => (
                <option key={m} value={m}>Mês {String(m).padStart(2, "0")}</option>
              ))}
            </select>
            {dreCc && (
              <span className="ml-auto text-xs font-bold text-slate-800">
                Total Competência {dreCc.competencia}: <span className="text-emerald-700">{formatBRL(Number(dreCc.total_geral || 0))}</span>
              </span>
            )}
          </div>

          <div className="bg-white rounded-xl border border-slate-200 shadow-xs overflow-hidden">
            {loadingCc ? (
              <div className="p-8 text-center text-xs text-slate-500">Calculando DRE por Centro de Custo...</div>
            ) : !dreCc || (dreCc.centros_custo || []).length === 0 ? (
              <div className="p-8 text-center text-xs text-slate-500">Sem despesas classificadas nesta competência.</div>
            ) : (
              <div className="divide-y divide-slate-100">
                {dreCc.centros_custo.map((cc) => (
                  <div key={cc.centro_custo_nome} className="p-4 space-y-2">
                    <div className="flex items-center justify-between text-xs font-bold text-slate-900">
                      <span>{cc.centro_custo_nome}</span>
                      <span className="tabular-nums text-emerald-700">{formatBRL(Number(cc.total || 0))}</span>
                    </div>
                    <div className="flex flex-wrap gap-2">
                      {Object.entries(cc.rubricas || {}).map(([rub, val]) => (
                        <span key={rub} className="px-2.5 py-1 rounded-md bg-slate-50 border border-slate-200 text-[11px] text-slate-700">
                          {rub}: <strong className="tabular-nums">{formatBRL(Number(val || 0))}</strong>
                        </span>
                      ))}
                    </div>
                  </div>
                ))}
              </div>
            )}
          </div>
        </div>
      )}
    </div>
  );
}
