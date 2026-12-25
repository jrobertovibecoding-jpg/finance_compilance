import { useState } from "react";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import {
  AlertTriangle,
  ArrowRight,
  CalendarClock,
  CheckCircle2,
  Landmark,
  RefreshCw,
  ShieldAlert,
  TrendingDown,
  TrendingUp,
} from "lucide-react";
import { calibrarSaldoCaixa, fetchCockpitCfo, fetchConsolidadoHolding } from "../lib/api";
import { formatBRL, formatDateBR } from "../lib/format";

interface CockpitCfoViewProps {
  tenantId: string;
  onNavigate: (tab: string) => void;
}

export function CockpitCfoView({ tenantId, onNavigate }: CockpitCfoViewProps) {
  const queryClient = useQueryClient();
  const [editSaldo, setEditSaldo] = useState(false);
  const [saldoInput, setSaldoInput] = useState("");
  const [salvandoSaldo, setSalvandoSaldo] = useState(false);

  const { data, isLoading, isFetching, refetch } = useQuery({
    queryKey: ["cockpit-cfo", tenantId],
    queryFn: fetchCockpitCfo,
    staleTime: 30_000,
  });

  const { data: holding } = useQuery({
    queryKey: ["consolidado-holding", tenantId],
    queryFn: () => fetchConsolidadoHolding(),
    staleTime: 60_000,
  });

  if (isLoading || !data) {
    return (
      <div className="bg-white rounded-xl border border-slate-200 p-10 text-center text-sm text-slate-500">
        Carregando Cockpit Executivo CFO...
      </div>
    );
  }

  const { kpis, alertas, proximos_vencimentos, resultado_mes } = data;
  const totalAlertas =
    alertas.nfe_canceladas_abertas +
    alertas.aguardando_aprovacao +
    alertas.ofx_pendentes;
  const contaNova =
    kpis.vence_hoje_valor === 0 &&
    kpis.pagar_7d_valor === 0 &&
    kpis.receber_7d_valor === 0 &&
    proximos_vencimentos.length === 0;

  return (
    <div className="space-y-5">
      {contaNova && (
        <div className="rounded-xl bg-emerald-50 border border-emerald-200 p-5 space-y-3">
          <div className="flex items-center justify-between gap-2">
            <div>
              <h2 className="text-sm font-bold text-emerald-950">Primeiros 5 Minutos — Comece por aqui</h2>
              <p className="text-xs text-emerald-800 mt-0.5">
                Dê 3 passos rápidos para ver o caixa e o lucro real da sua empresa no painel:
              </p>
            </div>
          </div>
          <div className="grid grid-cols-1 md:grid-cols-3 gap-3">
            <button
              type="button"
              onClick={() => onNavigate("bancos-ofx")}
              className="text-left p-3.5 rounded-xl bg-white border border-emerald-200 hover:border-emerald-400 transition-colors cursor-pointer"
            >
              <div className="text-xs font-bold text-slate-900">1. Suba seu 1º Extrato (OFX)</div>
              <div className="text-[11px] text-slate-500 mt-1">Importe o extrato do banco e concilie em 1 clique.</div>
            </button>
            <button
              type="button"
              onClick={() => onNavigate("contas-a-pagar")}
              className="text-left p-3.5 rounded-xl bg-white border border-emerald-200 hover:border-emerald-400 transition-colors cursor-pointer"
            >
              <div className="text-xs font-bold text-slate-900">2. Lance sua 1ª Conta ou XML</div>
              <div className="text-[11px] text-slate-500 mt-1">Suba uma NF-e/NFS-e ou lance uma despesa manual.</div>
            </button>
            <button
              type="button"
              onClick={() => onNavigate("dre")}
              className="text-left p-3.5 rounded-xl bg-white border border-emerald-200 hover:border-emerald-400 transition-colors cursor-pointer"
            >
              <div className="text-xs font-bold text-slate-900">3. Confira seu DRE & Lucro</div>
              <div className="text-[11px] text-slate-500 mt-1">Veja margem, despesas por área e resultado do mês.</div>
            </button>
          </div>
        </div>
      )}
      {/* Alerta crítico de caixa negativo ou NF-e cancelada */}
      {(kpis.alerta_caixa_negativo || alertas.nfe_canceladas_abertas > 0) && (
        <div className="space-y-2">
          {alertas.nfe_canceladas_abertas > 0 && (
            <div className="rounded-xl bg-red-50 border border-red-200 px-4 py-3 flex items-center justify-between gap-3">
              <div className="flex items-center gap-2.5 text-xs font-semibold text-red-800">
                <ShieldAlert className="w-4 h-4 text-red-600 shrink-0" />
                <span>
                  Atenção Fiscal: {alertas.nfe_canceladas_abertas} título(s) em aberto com NF-e CANCELADA na SEFAZ! Revise antes de pagar.
                </span>
              </div>
              <button
                type="button"
                onClick={() => onNavigate("contas-a-pagar")}
                className="text-xs font-bold text-red-700 hover:underline whitespace-nowrap cursor-pointer"
              >
                Ver títulos →
              </button>
            </div>
          )}

          {kpis.alerta_caixa_negativo && (
            <div className="rounded-xl bg-amber-50 border border-amber-200 px-4 py-3 flex items-center justify-between gap-3">
              <div className="flex items-center gap-2.5 text-xs font-semibold text-amber-900">
                <TrendingDown className="w-4 h-4 text-amber-600 shrink-0" />
                <span>
                  Alerta de Caixa (7 dias): projeção negativa em {formatBRL(kpis.caixa_projetado_7d)}. Confira o Fluxo de Caixa Diário.
                </span>
              </div>
              <button
                type="button"
                onClick={() => onNavigate("fluxo-caixa")}
                className="text-xs font-bold text-amber-800 hover:underline whitespace-nowrap cursor-pointer"
              >
                Abrir Fluxo →
              </button>
            </div>
          )}
        </div>
      )}

      {/* Termômetro de Lucro / Prejuízo & Margem Real do Mês (DRE Unificado) */}
      {resultado_mes && (
        <div className="bg-white rounded-xl border border-slate-200 p-4 shadow-xs space-y-3">
          <div className="flex flex-wrap items-center justify-between gap-2">
            <div className="flex items-center gap-2">
              <span className="text-[11px] font-bold uppercase text-slate-500">
                Termômetro de Resultado ({resultado_mes.competencia})
              </span>
              <span
                className={`px-2 py-0.5 rounded-full text-[10px] font-extrabold ${
                  resultado_mes.status_resultado === "LUCRO"
                    ? "bg-emerald-100 text-emerald-800"
                    : resultado_mes.status_resultado === "PREJUIZO"
                      ? "bg-red-100 text-red-800"
                      : "bg-slate-100 text-slate-600"
                }`}
              >
                {resultado_mes.status_resultado === "LUCRO"
                  ? "NO AZUL (LUCRO)"
                  : resultado_mes.status_resultado === "PREJUIZO"
                    ? "NO VERMELHO (PREJUÍZO)"
                    : "LANÇAR RECEITA NO DRE"}
              </span>
            </div>
            <button
              type="button"
              onClick={() => onNavigate("dre")}
              className="inline-flex items-center gap-1 text-xs font-semibold text-emerald-700 hover:underline cursor-pointer"
            >
              Abrir DRE Completo <ArrowRight className="w-3.5 h-3.5" />
            </button>
          </div>

          <div className="grid grid-cols-2 lg:grid-cols-5 gap-3">
            <div className="rounded-lg bg-slate-50 p-3 border border-slate-100">
              <div className="text-[10px] font-semibold uppercase text-slate-500">Vendas do Mês</div>
              <div className="text-base font-extrabold text-slate-900 tabular-nums mt-0.5">
                {formatBRL(resultado_mes.receita_bruta)}
              </div>
            </div>
            <div className="rounded-lg bg-slate-50 p-3 border border-slate-100" title="Quanto sobra das vendas depois de pagar mercadorias, taxas e impostos diretos">
              <div className="text-[10px] font-semibold uppercase text-slate-500">Sobra após Mercadoria</div>
              <div className="text-base font-extrabold text-slate-900 tabular-nums mt-0.5">
                {formatBRL(resultado_mes.margem_contribuicao)}{" "}
                <span className="text-xs font-bold text-emerald-700">({resultado_mes.margem_contribuicao_pct}%)</span>
              </div>
            </div>
            <div className="rounded-lg bg-slate-50 p-3 border border-slate-100" title="Resultado operacional da loja antes de juros e investimentos">
              <div className="text-[10px] font-semibold uppercase text-slate-500">Resultado Operacional</div>
              <div
                className={`text-base font-extrabold tabular-nums mt-0.5 ${
                  resultado_mes.ebitda < 0 ? "text-red-600" : "text-slate-900"
                }`}
              >
                {formatBRL(resultado_mes.ebitda)}
              </div>
            </div>
            <div
              className={`rounded-lg p-3 border ${
                resultado_mes.lucro_liquido < 0
                  ? "bg-red-50/70 border-red-200"
                  : resultado_mes.lucro_liquido > 0
                    ? "bg-emerald-50/70 border-emerald-200"
                    : "bg-slate-50 border-slate-100"
              }`}
            >
              <div className="text-[10px] font-semibold uppercase text-slate-600">Lucro Real do Mês</div>
              <div
                className={`text-base font-extrabold tabular-nums mt-0.5 ${
                  resultado_mes.lucro_liquido < 0 ? "text-red-700" : "text-emerald-700"
                }`}
              >
                {formatBRL(resultado_mes.lucro_liquido)}{" "}
                <span className="text-xs font-bold">({resultado_mes.margem_liquida_pct}%)</span>
              </div>
            </div>
            <div className="rounded-lg bg-slate-50 p-3 border border-slate-100" title="Mínimo que a loja precisa vender no mês para empatar as contas">
              <div className="text-[10px] font-semibold uppercase text-slate-500">Meta Mínima (Empate)</div>
              <div className="text-base font-extrabold text-slate-900 tabular-nums mt-0.5">
                {resultado_mes.ponto_equilibrio > 0 ? formatBRL(resultado_mes.ponto_equilibrio) : "—"}
              </div>
            </div>
          </div>
        </div>
      )}

      {/* Gráfico Visual Vendas × Gastos + Saúde do Prazo (e Consolidado só quando houver 2+ lojas) */}
      {holding && (
        <div className="grid grid-cols-1 lg:grid-cols-2 gap-4">
          {/* Gráfico Visual: Vendas × Gastos do Mês */}
          {(() => {
            const vendasMes = Math.max(0, resultado_mes?.receita_bruta ?? holding.consolidado.receita_mes ?? 0);
            const gastosMes = Math.max(0, holding.consolidado.despesa_mes ?? 0);
            const maxBar = Math.max(vendasMes, gastosMes, 1);
            const pctVendas = Math.min(100, Math.round((vendasMes / maxBar) * 100));
            const pctGastos = Math.min(100, Math.round((gastosMes / maxBar) * 100));
            const pe = resultado_mes?.ponto_equilibrio || 0;
            const pctPe = pe > 0 ? Math.min(150, Math.round((vendasMes / pe) * 100)) : 0;

            return (
              <div className="bg-white rounded-xl border border-slate-200 p-4 shadow-xs space-y-3">
                <div className="flex items-center justify-between">
                  <span className="text-[11px] font-bold uppercase text-slate-500">
                    Raio-X Visual do Mês (Entradas × Saídas)
                  </span>
                  {pe > 0 && (
                    <span
                      className={`text-[10px] font-bold px-2 py-0.5 rounded-full ${
                        pctPe >= 100 ? "bg-emerald-100 text-emerald-800" : "bg-amber-100 text-amber-800"
                      }`}
                    >
                      {pctPe >= 100 ? `Meta de empate batida (${pctPe}%)` : `${pctPe}% da meta mínima`}
                    </span>
                  )}
                </div>

                <div className="space-y-2.5">
                  <div>
                    <div className="flex justify-between text-xs mb-1">
                      <span className="font-semibold text-emerald-800">Vendas / Entradas</span>
                      <span className="font-bold text-slate-900 tabular-nums">{formatBRL(vendasMes)}</span>
                    </div>
                    <div className="h-3 rounded-full bg-slate-100 overflow-hidden">
                      <div
                        className="h-full rounded-full bg-emerald-500 transition-all duration-500"
                        style={{ width: `${pctVendas}%` }}
                      />
                    </div>
                  </div>

                  <div>
                    <div className="flex justify-between text-xs mb-1">
                      <span className="font-semibold text-rose-700">Compras & Despesas</span>
                      <span className="font-bold text-slate-900 tabular-nums">{formatBRL(gastosMes)}</span>
                    </div>
                    <div className="h-3 rounded-full bg-slate-100 overflow-hidden">
                      <div
                        className="h-full rounded-full bg-rose-500 transition-all duration-500"
                        style={{ width: `${pctGastos}%` }}
                      />
                    </div>
                  </div>
                </div>
              </div>
            );
          })()}

          <div className="bg-white rounded-xl border border-slate-200 p-4 shadow-xs space-y-2">
            <div className="text-[11px] font-bold uppercase text-slate-500">
              Saúde do Prazo (Receber × Pagar)
            </div>
            <div className="grid grid-cols-3 gap-3 pt-1">
              <div className="rounded-lg bg-slate-50 p-2.5 border border-slate-100">
                <div className="text-[10px] font-semibold text-slate-500">Prazo p/ Receber</div>
                <div className="text-lg font-extrabold text-slate-900 tabular-nums">{holding.kpis_cfo.pmr_dias}d</div>
              </div>
              <div className="rounded-lg bg-slate-50 p-2.5 border border-slate-100">
                <div className="text-[10px] font-semibold text-slate-500">Prazo p/ Pagar</div>
                <div className="text-lg font-extrabold text-slate-900 tabular-nums">{holding.kpis_cfo.pmp_dias}d</div>
              </div>
              <div className="rounded-lg bg-slate-50 p-2.5 border border-slate-100">
                <div className="text-[10px] font-semibold text-slate-500">Fôlego de Caixa</div>
                <div
                  className={`text-lg font-extrabold tabular-nums ${
                    holding.kpis_cfo.ciclo_financeiro_dias <= 0 ? "text-emerald-700" : "text-amber-700"
                  }`}
                >
                  {holding.kpis_cfo.ciclo_financeiro_dias}d
                </div>
              </div>
            </div>
            <p className="text-[11px] text-slate-500">{holding.kpis_cfo.diagnostico_ciclo}</p>
          </div>

          {holding.consolidado.qtd_empresas > 1 && (
            <div className="lg:col-span-2 bg-white rounded-xl border border-slate-200 p-4 shadow-xs space-y-2">
              <div className="flex items-center justify-between">
                <span className="text-[11px] font-bold uppercase text-slate-500">
                  Visão Consolidada do Grupo ({holding.consolidado.qtd_empresas} empresas)
                </span>
                <span className="text-xs font-bold text-emerald-700">
                  Caixa Total: {formatBRL(holding.consolidado.saldo_caixa_total)}
                </span>
              </div>
              <div className="grid grid-cols-3 gap-3 pt-1 text-xs">
                <div>
                  <div className="text-[10px] text-slate-500">Receita Mês</div>
                  <div className="font-bold text-slate-900 tabular-nums">{formatBRL(holding.consolidado.receita_mes)}</div>
                </div>
                <div>
                  <div className="text-[10px] text-slate-500">Despesa Mês</div>
                  <div className="font-bold text-rose-700 tabular-nums">{formatBRL(holding.consolidado.despesa_mes)}</div>
                </div>
                <div>
                  <div className="text-[10px] text-slate-500">Resultado ({holding.consolidado.margem_pct}%)</div>
                  <div className={`font-bold tabular-nums ${holding.consolidado.resultado_mes < 0 ? "text-red-700" : "text-emerald-700"}`}>
                    {formatBRL(holding.consolidado.resultado_mes)}
                  </div>
                </div>
              </div>
            </div>
          )}
        </div>
      )}

      {/* KPIs Financeiros */}
      <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-4 gap-4">
        <div className="bg-white rounded-xl border border-slate-200 p-4 shadow-xs">
          <div className="flex items-center justify-between text-[11px] font-bold uppercase text-slate-500">
            <span>Vence Hoje ({kpis.vence_hoje_qtd})</span>
            <CalendarClock className="w-4 h-4 text-amber-500" />
          </div>
          <div className="text-2xl font-extrabold text-slate-900 mt-1.5 tabular-nums">
            {formatBRL(kpis.vence_hoje_valor)}
          </div>
          <button
            type="button"
            onClick={() => onNavigate("contas-a-pagar")}
            className="mt-2 inline-flex items-center gap-1 text-[11px] font-semibold text-emerald-700 hover:underline cursor-pointer"
          >
            Ir para Contas a Pagar <ArrowRight className="w-3 h-3" />
          </button>
        </div>

        <div className="bg-white rounded-xl border border-slate-200 p-4 shadow-xs">
          <div className="flex items-center justify-between text-[11px] font-bold uppercase text-slate-500">
            <span>Em Atraso ({kpis.vencidos_qtd})</span>
            <AlertTriangle className={`w-4 h-4 ${kpis.vencidos_qtd > 0 ? "text-red-500" : "text-emerald-500"}`} />
          </div>
          <div className={`text-2xl font-extrabold mt-1.5 tabular-nums ${kpis.vencidos_qtd > 0 ? "text-red-600" : "text-slate-900"}`}>
            {formatBRL(kpis.vencidos_valor)}
          </div>
          <div className="mt-2 text-[11px] text-slate-500">
            Compromissos vencidos antes de {formatDateBR(data.referencia)}
          </div>
        </div>

        <div className="bg-white rounded-xl border border-slate-200 p-4 shadow-xs">
          <div className="flex items-center justify-between text-[11px] font-bold uppercase text-slate-500">
            <span>Pagar Próx. 7 Dias</span>
            <TrendingDown className="w-4 h-4 text-rose-500" />
          </div>
          <div className="text-2xl font-extrabold text-slate-900 mt-1.5 tabular-nums">
            {formatBRL(kpis.pagar_7d_valor)}
          </div>
          <div className="mt-2 text-[11px] text-slate-500">
            Receber 7d: <strong className="text-emerald-700">{formatBRL(kpis.receber_7d_valor)}</strong>
          </div>
        </div>

        <div className="bg-white rounded-xl border border-slate-200 p-4 shadow-xs">
          <div className="flex items-center justify-between text-[11px] font-bold uppercase text-slate-500">
            <span>Caixa Projetado (7d)</span>
            <TrendingUp className={`w-4 h-4 ${kpis.alerta_caixa_negativo ? "text-red-500" : "text-emerald-600"}`} />
          </div>
          <div className={`text-2xl font-extrabold mt-1.5 tabular-nums ${kpis.alerta_caixa_negativo ? "text-red-600" : "text-emerald-700"}`}>
            {formatBRL(kpis.caixa_projetado_7d)}
          </div>
          <div className="mt-2 text-[11px] text-slate-500 flex items-center justify-between gap-2">
            <span>Saldo base: {formatBRL(kpis.saldo_bancos)}</span>
            {!editSaldo && (
              <button
                type="button"
                onClick={() => {
                  setSaldoInput(String(Math.round(kpis.saldo_bancos * 100) / 100));
                  setEditSaldo(true);
                }}
                className="text-emerald-700 font-semibold hover:underline cursor-pointer shrink-0"
              >
                Calibrar saldo
              </button>
            )}
          </div>
          {editSaldo && (
            <form
              onSubmit={async (e) => {
                e.preventDefault();
                const num = Number(saldoInput.replace(/\./g, "").replace(",", "."));
                if (!Number.isFinite(num)) return;
                setSalvandoSaldo(true);
                try {
                  await calibrarSaldoCaixa(num);
                  setEditSaldo(false);
                  queryClient.invalidateQueries({ queryKey: ["cockpit-cfo", tenantId] });
                  queryClient.invalidateQueries({ queryKey: ["consolidado-holding", tenantId] });
                  queryClient.invalidateQueries({ queryKey: ["fluxo-caixa", tenantId] });
                } finally {
                  setSalvandoSaldo(false);
                }
              }}
              className="mt-2 flex items-center gap-1.5"
            >
              <input
                type="text"
                value={saldoInput}
                onChange={(e) => setSaldoInput(e.target.value)}
                placeholder="Saldo real Itaú hoje"
                className="w-full rounded border border-slate-300 px-2 py-1 text-[11px]"
              />
              <button
                type="submit"
                disabled={salvandoSaldo}
                className="px-2 py-1 rounded bg-emerald-600 text-white text-[11px] font-semibold cursor-pointer disabled:opacity-50"
              >
                {salvandoSaldo ? "..." : "OK"}
              </button>
              <button
                type="button"
                onClick={() => setEditSaldo(false)}
                className="px-1.5 py-1 rounded border border-slate-200 text-slate-500 text-[11px] cursor-pointer"
              >
                ×
              </button>
            </form>
          )}
        </div>
      </div>

      {/* Central de Pendências Operacionais */}
      <div className="grid grid-cols-1 lg:grid-cols-3 gap-4">
        <div className="bg-white rounded-xl border border-slate-200 p-4 shadow-xs space-y-3">
          <div className="flex items-center justify-between">
            <h3 className="text-xs font-bold uppercase tracking-wide text-slate-700">
              Radar Operacional ({totalAlertas})
            </h3>
            <button
              type="button"
              onClick={() => refetch()}
              disabled={isFetching}
              className="p-1.5 rounded-lg border border-slate-200 text-slate-500 hover:bg-slate-50 cursor-pointer"
            >
              <RefreshCw className={`w-3.5 h-3.5 ${isFetching ? "animate-spin" : ""}`} />
            </button>
          </div>

          <div className="space-y-2 text-xs">
            <button
              type="button"
              onClick={() => onNavigate("bancos-ofx")}
              className="w-full flex items-center justify-between p-2.5 rounded-lg border border-slate-200 hover:bg-slate-50 cursor-pointer"
            >
              <span className="inline-flex items-center gap-2 font-medium text-slate-700">
                <Landmark className="w-3.5 h-3.5 text-indigo-600" />
                OFX aguardando conciliação
              </span>
              <span className="font-bold text-slate-900">{alertas.ofx_pendentes}</span>
            </button>

            <button
              type="button"
              onClick={() => onNavigate("contas-a-pagar")}
              className="w-full flex items-center justify-between p-2.5 rounded-lg border border-slate-200 hover:bg-slate-50 cursor-pointer"
            >
              <span className="inline-flex items-center gap-2 font-medium text-slate-700">
                <CheckCircle2 className="w-3.5 h-3.5 text-emerald-600" />
                Contas aguardando aprovação
              </span>
              <span className="font-bold text-slate-900">{alertas.aguardando_aprovacao}</span>
            </button>

            <button
              type="button"
              onClick={() => onNavigate("contas-a-pagar")}
              className="w-full flex items-center justify-between p-2.5 rounded-lg border border-slate-200 hover:bg-slate-50 cursor-pointer"
            >
              <span className="inline-flex items-center gap-2 font-medium text-slate-700">
                <CheckCircle2 className="w-3.5 h-3.5 text-blue-600" />
                Aguardando aprovação diretoria
              </span>
              <span className="font-bold text-slate-900">{alertas.aguardando_aprovacao}</span>
            </button>
          </div>
        </div>

        {/* Próximos Vencimentos */}
        <div className="lg:col-span-2 bg-white rounded-xl border border-slate-200 shadow-xs overflow-hidden">
          <div className="px-4 py-3 border-b border-slate-100 flex items-center justify-between">
            <h3 className="text-xs font-bold uppercase tracking-wide text-slate-700">
              Próximos Compromissos em Aberto
            </h3>
            <button
              type="button"
              onClick={() => onNavigate("contas-a-pagar")}
              className="text-xs font-semibold text-emerald-700 hover:underline cursor-pointer"
            >
              Ver agenda completa →
            </button>
          </div>
          {proximos_vencimentos.length === 0 ? (
            <div className="p-8 text-center text-xs text-slate-500">Nenhum título em aberto no momento.</div>
          ) : (
            <div className="overflow-x-auto">
              <table className="w-full text-left border-collapse text-xs">
                <thead>
                  <tr className="bg-slate-50 border-b border-slate-200 text-[10px] uppercase text-slate-500">
                    <th className="px-4 py-2">Vencimento</th>
                    <th className="px-4 py-2">Favorecido / Doc</th>
                    <th className="px-4 py-2">Forma</th>
                    <th className="px-4 py-2 text-right">Valor</th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-slate-100">
                  {proximos_vencimentos.map((t) => (
                    <tr key={t.id} className="hover:bg-slate-50/70">
                      <td className="px-4 py-2 tabular-nums whitespace-nowrap font-medium">
                        {formatDateBR(t.vencimento)}
                      </td>
                      <td className="px-4 py-2">
                        <div className="font-semibold text-slate-900 truncate max-w-xs">{t.favorecido}</div>
                        <div className="text-[10px] text-slate-500 flex items-center gap-1.5">
                          <span>Doc {t.numero_doc || "—"}</span>
                          {t.cancelada_sefaz && (
                            <span className="rounded bg-red-100 text-red-700 px-1.5 py-0.2 font-bold">
                              NF-e CANCELADA
                            </span>
                          )}
                        </div>
                      </td>
                      <td className="px-4 py-2 text-slate-600">{t.forma_pgto || "—"}</td>
                      <td className="px-4 py-2 text-right font-bold text-slate-900 tabular-nums whitespace-nowrap">
                        {formatBRL(t.valor)}
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}
        </div>
      </div>
    </div>
  );
}
