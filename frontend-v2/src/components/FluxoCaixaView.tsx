import { useMemo, useState } from "react";
import { useQuery } from "@tanstack/react-query";
import { AlertTriangle, ArrowDownRight, ArrowUpRight, RefreshCw, TrendingUp, Wallet } from "lucide-react";
import { fetchDfcDireto, fetchFluxoCaixaDiario } from "../lib/api";
import { formatBRL, formatDateBR } from "../lib/format";

export function FluxoCaixaView({ tenantId }: { tenantId: string }) {
  const hoje = new Date();
  const [dias, setDias] = useState<30 | 60 | 90>(30);
  const [saldoInput, setSaldoInput] = useState("");
  const [saldoAplicado, setSaldoAplicado] = useState<number | undefined>(undefined);
  const [somenteComMov, setSomenteComMov] = useState(true);

  const { data, isLoading, isFetching, refetch } = useQuery({
    queryKey: ["fluxo-caixa", tenantId, dias, saldoAplicado],
    queryFn: () => fetchFluxoCaixaDiario(dias, saldoAplicado),
    staleTime: 30_000,
  });

  const { data: dfc } = useQuery({
    queryKey: ["dfc-direto", tenantId, hoje.getFullYear(), hoje.getMonth() + 1],
    queryFn: () => fetchDfcDireto(hoje.getFullYear(), hoje.getMonth() + 1),
    staleTime: 60_000,
  });

  const resumo = data?.resumo;
  const linhas = data?.linhas || [];

  const linhasExibidas = useMemo(() => {
    if (!somenteComMov) return linhas;
    return linhas.filter((l) => l.entradas > 0 || l.saidas > 0);
  }, [linhas, somenteComMov]);

  const maxAbsSaldo = useMemo(() => {
    let m = 1;
    for (const l of linhas) {
      const a = Math.abs(l.saldo_acumulado);
      if (a > m) m = a;
    }
    return m;
  }, [linhas]);

  function aplicarSaldo() {
    const clean = saldoInput.trim().replace(/\./g, "").replace(",", ".");
    if (!clean) {
      setSaldoAplicado(undefined);
      return;
    }
    const n = Number(clean);
    if (Number.isFinite(n)) setSaldoAplicado(n);
  }

  return (
    <div className="space-y-4">
      {/* DFC — Demonstração dos Fluxos de Caixa (Método Direto) */}
      {dfc && (
        <div className="bg-white rounded-xl border border-slate-200 p-4 shadow-xs space-y-3">
          <div className="flex flex-wrap items-center justify-between gap-2">
            <h3 className="text-xs font-bold uppercase tracking-wide text-slate-700">
              DFC (Método Direto — Mês Atual)
            </h3>
            <span className="text-xs font-semibold text-slate-600">
              Variação Líquida:{" "}
              <strong className={dfc.variacao_liquida < 0 ? "text-red-700" : "text-emerald-700"}>
                {formatBRL(dfc.variacao_liquida)}
              </strong>
            </span>
          </div>
          <div className="grid grid-cols-1 sm:grid-cols-3 gap-3 text-xs">
            <div className="rounded-lg bg-slate-50 border border-slate-200 p-3">
              <div className="text-[10px] font-semibold uppercase text-slate-500">Atividades Operacionais</div>
              <div className={`text-base font-bold mt-0.5 tabular-nums ${dfc.operacional.geracao < 0 ? "text-red-700" : "text-emerald-700"}`}>
                {formatBRL(dfc.operacional.geracao)}
              </div>
              <div className="text-[11px] text-slate-500 mt-0.5">
                Entradas {formatBRL(dfc.operacional.entradas)} • Saídas {formatBRL(dfc.operacional.saidas)}
              </div>
            </div>
            <div className="rounded-lg bg-slate-50 border border-slate-200 p-3">
              <div className="text-[10px] font-semibold uppercase text-slate-500">Investimentos (CAPEX)</div>
              <div className="text-base font-bold mt-0.5 tabular-nums text-slate-900">
                {formatBRL(dfc.investimento.geracao)}
              </div>
              <div className="text-[11px] text-slate-500 mt-0.5">
                Entradas {formatBRL(dfc.investimento.entradas)} • Saídas {formatBRL(dfc.investimento.saidas)}
              </div>
            </div>
            <div className="rounded-lg bg-slate-50 border border-slate-200 p-3">
              <div className="text-[10px] font-semibold uppercase text-slate-500">Financiamentos / Mútuo</div>
              <div className="text-base font-bold mt-0.5 tabular-nums text-slate-900">
                {formatBRL(dfc.financiamento.geracao)}
              </div>
              <div className="text-[11px] text-slate-500 mt-0.5">
                Entradas {formatBRL(dfc.financiamento.entradas)} • Saídas {formatBRL(dfc.financiamento.saidas)}
              </div>
            </div>
          </div>
        </div>
      )}

      {/* Toolbar */}
      <div className="bg-white rounded-xl border border-slate-200 p-4 shadow-xs flex flex-wrap items-center justify-between gap-3">
        <div className="flex flex-wrap items-center gap-2.5">
          <div className="flex items-center bg-slate-100 p-1 rounded-lg">
            {([30, 60, 90] as const).map((d) => (
              <button
                key={d}
                type="button"
                onClick={() => setDias(d)}
                className={`px-3 py-1.5 rounded-md text-xs font-semibold cursor-pointer ${
                  dias === d ? "bg-emerald-600 text-white" : "text-slate-600 hover:text-slate-900"
                }`}
              >
                {d} dias
              </button>
            ))}
          </div>

          <div className="flex items-center gap-1.5">
            <input
              type="text"
              value={saldoInput}
              onChange={(e) => setSaldoInput(e.target.value)}
              onKeyDown={(e) => e.key === "Enter" && aplicarSaldo()}
              placeholder="Simular saldo inicial (R$)"
              className="w-48 rounded-lg border border-slate-300 px-3 py-1.5 text-xs tabular-nums"
            />
            <button
              type="button"
              onClick={aplicarSaldo}
              className="px-3 py-1.5 rounded-lg bg-slate-900 hover:bg-slate-800 text-white text-xs font-semibold cursor-pointer"
            >
              Simular
            </button>
          </div>
        </div>

        <div className="flex items-center gap-3">
          <label className="inline-flex items-center gap-1.5 text-xs font-medium text-slate-600 cursor-pointer">
            <input
              type="checkbox"
              checked={somenteComMov}
              onChange={(e) => setSomenteComMov(e.target.checked)}
              className="rounded border-slate-300"
            />
            Apenas dias com movimento
          </label>
          <button
            type="button"
            onClick={() => refetch()}
            disabled={isFetching}
            className="inline-flex items-center gap-1.5 px-3 py-1.5 rounded-lg border border-slate-300 bg-white hover:bg-slate-50 text-xs font-semibold text-slate-700 cursor-pointer"
          >
            <RefreshCw className={`w-3.5 h-3.5 ${isFetching ? "animate-spin" : ""}`} />
            Atualizar
          </button>
        </div>
      </div>

      {/* KPIs */}
      {resumo && (
        <div className="grid grid-cols-1 sm:grid-cols-2 xl:grid-cols-5 gap-3">
          <div className="bg-white rounded-xl border border-slate-200 p-4 shadow-xs">
            <div className="flex items-center justify-between text-[11px] font-semibold uppercase text-slate-500">
              <span>Saldo Inicial</span>
              <Wallet className="w-4 h-4 text-slate-400" />
            </div>
            <div className="mt-1.5 text-lg font-bold text-slate-900 tabular-nums">{formatBRL(resumo.saldo_inicial)}</div>
          </div>

          <div className="bg-white rounded-xl border border-slate-200 p-4 shadow-xs border-l-4 border-l-emerald-600">
            <div className="flex items-center justify-between text-[11px] font-semibold uppercase text-emerald-700">
              <span>Entradas ({dias}d)</span>
              <ArrowUpRight className="w-4 h-4" />
            </div>
            <div className="mt-1.5 text-lg font-bold text-emerald-700 tabular-nums">{formatBRL(resumo.total_entradas)}</div>
          </div>

          <div className="bg-white rounded-xl border border-slate-200 p-4 shadow-xs border-l-4 border-l-red-500">
            <div className="flex items-center justify-between text-[11px] font-semibold uppercase text-red-600">
              <span>Saídas ({dias}d)</span>
              <ArrowDownRight className="w-4 h-4" />
            </div>
            <div className="mt-1.5 text-lg font-bold text-red-700 tabular-nums">{formatBRL(resumo.total_saidas)}</div>
          </div>

          <div className="bg-white rounded-xl border border-slate-200 p-4 shadow-xs border-l-4 border-l-blue-600">
            <div className="flex items-center justify-between text-[11px] font-semibold uppercase text-blue-700">
              <span>Saldo Final Projetado</span>
              <TrendingUp className="w-4 h-4" />
            </div>
            <div
              className={`mt-1.5 text-lg font-bold tabular-nums ${
                resumo.saldo_final_projetado >= 0 ? "text-emerald-700" : "text-red-700"
              }`}
            >
              {formatBRL(resumo.saldo_final_projetado)}
            </div>
          </div>

          <div className="bg-white rounded-xl border border-slate-200 p-4 shadow-xs border-l-4 border-l-amber-500">
            <div className="flex items-center justify-between text-[11px] font-semibold uppercase text-amber-700">
              <span>Menor Saldo / Risco</span>
              <AlertTriangle className="w-4 h-4" />
            </div>
            <div className={`mt-1.5 text-lg font-bold tabular-nums ${resumo.menor_saldo < 0 ? "text-red-700" : "text-slate-900"}`}>
              {formatBRL(resumo.menor_saldo)}
            </div>
            <div className="text-[11px] text-slate-500 mt-0.5">
              {resumo.dias_negativos > 0 ? `${resumo.dias_negativos} dia(s) no vermelho` : "Sem dias negativos"}
            </div>
          </div>
        </div>
      )}

      {/* Visual Balance Bar Chart */}
      {linhas.length > 0 && (
        <div className="bg-white rounded-xl border border-slate-200 p-4 shadow-xs">
          <div className="text-xs font-bold text-slate-700 mb-3">Curva de Saldo Acumulado ({dias} dias)</div>
          <div className="h-32 flex items-end gap-1 overflow-x-auto pb-1">
            {linhas.map((l) => {
              const hPct = Math.max(4, Math.round((Math.abs(l.saldo_acumulado) / maxAbsSaldo) * 100));
              const neg = l.saldo_acumulado < 0;
              return (
                <div
                  key={l.data}
                  title={`${formatDateBR(l.data)} • Saldo: ${formatBRL(l.saldo_acumulado)} (Ent: ${formatBRL(l.entradas)} | Sai: ${formatBRL(l.saidas)})`}
                  className="flex-1 min-w-1.5 h-full flex items-end"
                >
                  <div
                    className={`w-full rounded-t transition-all ${neg ? "bg-red-500/80 hover:bg-red-600" : "bg-emerald-500/80 hover:bg-emerald-600"}`}
                    style={{ height: `${hPct}%` }}
                  />
                </div>
              );
            })}
          </div>
        </div>
      )}

      {/* Daily Table */}
      <div className="bg-white rounded-xl border border-slate-200 shadow-xs overflow-hidden">
        {isLoading ? (
          <div className="p-10 text-center text-sm text-slate-500">Projetando fluxo de caixa diário...</div>
        ) : linhasExibidas.length === 0 ? (
          <div className="p-10 text-center text-sm text-slate-500">
            Nenhuma movimentação prevista neste horizonte de {dias} dias.
          </div>
        ) : (
          <div className="overflow-x-auto">
            <table className="w-full text-left border-collapse">
              <thead>
                <tr className="bg-slate-50 border-b border-slate-200 text-[11px] font-semibold uppercase text-slate-500">
                  <th className="px-4 py-3">Data</th>
                  <th className="px-4 py-3 text-right">Entradas (CR)</th>
                  <th className="px-4 py-3 text-right">Saídas (CP)</th>
                  <th className="px-4 py-3 text-right">Resultado do Dia</th>
                  <th className="px-4 py-3 text-right">Saldo Acumulado</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-slate-100 text-xs">
                {linhasExibidas.map((l) => (
                  <tr key={l.data} className="hover:bg-slate-50/80">
                    <td className="px-4 py-2.5 font-semibold text-slate-800 tabular-nums">{formatDateBR(l.data)}</td>
                    <td className="px-4 py-2.5 text-right text-emerald-700 font-semibold tabular-nums">
                      {l.entradas > 0 ? formatBRL(l.entradas) : "—"}
                    </td>
                    <td className="px-4 py-2.5 text-right text-red-700 font-semibold tabular-nums">
                      {l.saidas > 0 ? formatBRL(l.saidas) : "—"}
                    </td>
                    <td
                      className={`px-4 py-2.5 text-right font-semibold tabular-nums ${
                        l.resultado_dia >= 0 ? "text-emerald-700" : "text-red-700"
                      }`}
                    >
                      {formatBRL(l.resultado_dia)}
                    </td>
                    <td
                      className={`px-4 py-2.5 text-right font-bold tabular-nums ${
                        l.saldo_acumulado >= 0 ? "text-slate-900" : "text-red-700 bg-red-50/50"
                      }`}
                    >
                      {formatBRL(l.saldo_acumulado)}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </div>
    </div>
  );
}
