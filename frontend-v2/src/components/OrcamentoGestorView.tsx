import { useState } from "react";
import { useQuery } from "@tanstack/react-query";
import { AlertTriangle, CheckCircle2, RefreshCw } from "lucide-react";
import { fetchOrcamentoPainel } from "../lib/api";
import { formatBRL } from "../lib/format";

export function OrcamentoGestorView({ tenantId }: { tenantId: string }) {
  const now = new Date();
  const [ano, setAno] = useState(now.getFullYear());
  const [mes, setMes] = useState(now.getMonth() + 1);
  const [modo, setModo] = useState<"PREVISTO" | "REALIZADO">("PREVISTO");
  const [gestorAtivo, setGestorAtivo] = useState("Visão Geral");

  const { data, isLoading, isFetching, refetch } = useQuery({
    queryKey: ["orcamento", tenantId, ano, mes, modo, gestorAtivo],
    queryFn: () => fetchOrcamentoPainel(ano, mes, modo, gestorAtivo),
    staleTime: 30_000,
  });

  const abas = Array.isArray(data?.resumo_abas) ? data.resumo_abas : [];
  const painelMes = data?.painel?.mes;
  const compPo = (data as unknown as {
    comprometido_po?: {
      mes_total: number;
      mes_aprovado: number;
      mes_aguardando: number;
      qtd_pedidos_abertos: number;
      orcado_mes: number;
      consumido_titulos_mes: number;
      saldo_livre_mes: number;
      estourou_orcamento: boolean;
    };
  })?.comprometido_po;

  return (
    <div className="space-y-5">
      <div className="bg-white rounded-xl border border-slate-200 p-4 shadow-xs flex flex-wrap items-center justify-between gap-3">
        <div className="flex flex-wrap items-center gap-2.5">
          <select
            value={ano}
            onChange={(e) => setAno(Number(e.target.value))}
            className="text-xs font-semibold rounded-lg border border-slate-300 px-3 py-2 bg-white"
          >
            {[2025, 2026, 2027].map((y) => (
              <option key={y} value={y}>{y}</option>
            ))}
          </select>

          <select
            value={mes}
            onChange={(e) => setMes(Number(e.target.value))}
            className="text-xs font-semibold rounded-lg border border-slate-300 px-3 py-2 bg-white"
          >
            {Array.from({ length: 12 }, (_, i) => i + 1).map((m) => (
              <option key={m} value={m}>Mês {String(m).padStart(2, "0")}</option>
            ))}
          </select>

          <div className="flex items-center bg-slate-100 p-1 rounded-lg">
            {(["PREVISTO", "REALIZADO"] as const).map((m) => (
              <button
                key={m}
                type="button"
                onClick={() => setModo(m)}
                className={`px-3 py-1 rounded-md text-xs font-semibold cursor-pointer ${
                  modo === m ? "bg-emerald-600 text-white" : "text-slate-600"
                }`}
              >
                {m === "PREVISTO" ? "Previsto (Comprometido)" : "Realizado (Pago)"}
              </button>
            ))}
          </div>

          {gestorAtivo !== "Visão Geral" && (
            <button
              type="button"
              onClick={() => setGestorAtivo("Visão Geral")}
              className="px-3 py-1.5 rounded-lg border border-emerald-200 bg-emerald-50 text-emerald-800 text-xs font-semibold cursor-pointer"
            >
              Filtro: {gestorAtivo} ×
            </button>
          )}
        </div>

        <button
          type="button"
          onClick={() => refetch()}
          disabled={isFetching}
          className="inline-flex items-center gap-1.5 px-3 py-2 rounded-lg border border-slate-300 bg-white hover:bg-slate-50 text-xs font-semibold text-slate-700 cursor-pointer"
        >
          <RefreshCw className={`w-3.5 h-3.5 ${isFetching ? "animate-spin" : ""}`} />
          Atualizar
        </button>
      </div>

      {painelMes && (
        <div className="grid grid-cols-1 sm:grid-cols-3 gap-4">
          <div className="bg-white rounded-xl border border-slate-200 p-4 shadow-xs border-l-4 border-l-slate-800">
            <div className="text-[11px] font-semibold uppercase text-slate-500">
              {gestorAtivo} — Total Mês ({data?.mes_label})
            </div>
            <div className="mt-1 text-xl font-bold text-slate-900 tabular-nums">
              {formatBRL(modo === "PREVISTO" ? painelMes.total.previsto : painelMes.total.realizado)}
            </div>
            <div className="text-xs text-slate-500 mt-0.5">
              Orçado: {formatBRL(painelMes.total.orcado)}
            </div>
          </div>
          <div className="bg-white rounded-xl border border-slate-200 p-4 shadow-xs border-l-4 border-l-blue-600">
            <div className="text-[11px] font-semibold uppercase text-slate-500">Despesas Fixas</div>
            <div className="mt-1 text-xl font-bold text-slate-900 tabular-nums">
              {formatBRL(modo === "PREVISTO" ? painelMes.fixas.previsto : painelMes.fixas.realizado)}
            </div>
            <div className="text-xs text-slate-500 mt-0.5">
              Orçado: {formatBRL(painelMes.fixas.orcado)}
            </div>
          </div>
          <div className="bg-white rounded-xl border border-slate-200 p-4 shadow-xs border-l-4 border-l-emerald-600">
            <div className="text-[11px] font-semibold uppercase text-slate-500">Despesas Variáveis</div>
            <div className="mt-1 text-xl font-bold text-slate-900 tabular-nums">
              {formatBRL(modo === "PREVISTO" ? painelMes.variaveis.previsto : painelMes.variaveis.realizado)}
            </div>
            <div className="text-xs text-slate-500 mt-0.5">
              Orçado: {formatBRL(painelMes.variaveis.orcado)}
            </div>
          </div>
        </div>
      )}

      {compPo && (
        <div
          className={`rounded-xl border p-4 shadow-xs flex flex-wrap items-center justify-between gap-4 ${
            compPo.estourou_orcamento
              ? "bg-red-50 border-red-200"
              : "bg-indigo-50/60 border-indigo-200"
          }`}
        >
          <div className="space-y-0.5">
            <div className="flex items-center gap-2 text-xs font-bold uppercase text-slate-800">
              {compPo.estourou_orcamento ? (
                <AlertTriangle className="w-4 h-4 text-red-600" />
              ) : (
                <CheckCircle2 className="w-4 h-4 text-indigo-600" />
              )}
              <span>Controladoria Fechada — Comprometido em Pedidos de Compra (PO)</span>
            </div>
            <div className="text-xs text-slate-600">
              {compPo.qtd_pedidos_abertos} PO(s) aberto(s) no mês (Aprovados: {formatBRL(compPo.mes_aprovado)} • Aguardando: {formatBRL(compPo.mes_aguardando)})
            </div>
          </div>
          <div className="flex flex-wrap items-center gap-5 text-right">
            <div>
              <div className="text-[10px] font-semibold uppercase text-slate-500">Comprometido (PO)</div>
              <div className="text-base font-bold text-indigo-800 tabular-nums">{formatBRL(compPo.mes_total)}</div>
            </div>
            <div>
              <div className="text-[10px] font-semibold uppercase text-slate-500">Saldo Livre do Mês</div>
              <div
                className={`text-base font-bold tabular-nums ${
                  compPo.saldo_livre_mes < 0 ? "text-red-700" : "text-emerald-700"
                }`}
              >
                {formatBRL(compPo.saldo_livre_mes)}
              </div>
            </div>
          </div>
        </div>
      )}

      {isLoading ? (
        <div className="bg-white rounded-xl border border-slate-200 p-10 text-center text-sm text-slate-500">
          Carregando orçamento por gestor...
        </div>
      ) : (
        <div className="grid grid-cols-1 md:grid-cols-2 xl:grid-cols-3 gap-4">
          {abas.map((aba) => {
            const orcadoMes = Number(aba.orcado_mes || 0);
            const gastoMes = Number(modo === "PREVISTO" ? aba.previsto_mes : aba.realizado_mes) || 0;
            const orcadoAno = Number(aba.orcado_ano || 0);
            const gastoAno = Number(modo === "PREVISTO" ? aba.previsto_ano : aba.realizado_ano) || 0;
            const pct = orcadoMes > 0 ? Math.round((gastoMes / orcadoMes) * 1000) / 10 : 0;
            const estourou = orcadoMes > 0 && gastoMes > orcadoMes;
            const ativo = gestorAtivo === aba.gestor;
            return (
              <div
                key={aba.gestor}
                onClick={() => setGestorAtivo(aba.gestor)}
                className={`bg-white rounded-xl border p-4 shadow-xs transition-all cursor-pointer ${
                  ativo ? "border-emerald-500 ring-2 ring-emerald-500/20" : "border-slate-200 hover:border-slate-300"
                }`}
              >
                <div className="flex items-center justify-between gap-2">
                  <h3 className="text-sm font-bold text-slate-900">{aba.gestor}</h3>
                  {estourou ? (
                    <span className="inline-flex items-center gap-1 text-[11px] font-semibold text-red-700 bg-red-50 border border-red-200 rounded-full px-2 py-0.5">
                      <AlertTriangle className="w-3 h-3" />
                      {pct.toFixed(0)}%
                    </span>
                  ) : (
                    <span className="inline-flex items-center gap-1 text-[11px] font-semibold text-emerald-700 bg-emerald-50 border border-emerald-200 rounded-full px-2 py-0.5">
                      <CheckCircle2 className="w-3 h-3" />
                      {pct.toFixed(0)}%
                    </span>
                  )}
                </div>

                <div className="mt-3 grid grid-cols-2 gap-2 text-xs">
                  <div>
                    <div className="text-[11px] text-slate-500">Orçado Mês</div>
                    <div className="font-bold text-slate-900 tabular-nums">{formatBRL(orcadoMes)}</div>
                  </div>
                  <div className="text-right">
                    <div className="text-[11px] text-slate-500">{modo === "PREVISTO" ? "Comprometido" : "Realizado"}</div>
                    <div className={`font-bold tabular-nums ${estourou ? "text-red-700" : "text-emerald-700"}`}>
                      {formatBRL(gastoMes)}
                    </div>
                  </div>
                </div>

                <div className="mt-3 w-full bg-slate-100 rounded-full h-2 overflow-hidden">
                  <div
                    className={`h-full transition-all ${estourou ? "bg-red-500" : "bg-emerald-600"}`}
                    style={{ width: `${Math.min(100, Math.max(0, pct))}%` }}
                  />
                </div>

                <div className="mt-2.5 flex items-center justify-between text-[11px] text-slate-500 tabular-nums">
                  <span>Ano Orçado: {formatBRL(orcadoAno)}</span>
                  <span>Ano Gasto: {formatBRL(gastoAno)}</span>
                </div>
              </div>
            );
          })}
        </div>
      )}
    </div>
  );
}
