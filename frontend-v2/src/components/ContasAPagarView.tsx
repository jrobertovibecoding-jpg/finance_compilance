import { useMemo, useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import {
  AlertCircle,
  CalendarClock,
  CheckCircle2,
  Clock,
  RefreshCw,
  Search,
  Wallet,
} from "lucide-react";
import { baixarTitulo, fetchTitulos } from "../lib/api";
import {
  addDaysISO,
  endOfMonthISO,
  formatBRL,
  formatDateBR,
  formatDocBr,
  isTituloAberto,
  todayISO,
} from "../lib/format";
import type { TituloCompat } from "../types/api";

type TabStatus = "ABERTOS" | "PAGOS" | "TODOS";

export function ContasAPagarView({ tenantId }: { tenantId: string }) {
  const queryClient = useQueryClient();
  const [tab, setTab] = useState<TabStatus>("ABERTOS");
  const [busca, setBusca] = useState("");
  const [meioFiltro, setMeioFiltro] = useState("TODOS");
  const [baixandoId, setBaixandoId] = useState<string | null>(null);

  const { data: titulos = [], isLoading, isFetching, error, refetch } = useQuery({
    queryKey: ["titulos", tenantId],
    queryFn: fetchTitulos,
    staleTime: 30_000,
  });

  const baixaMutation = useMutation({
    mutationFn: (id: string) => baixarTitulo(id),
    onMutate: (id) => setBaixandoId(id),
    onSettled: () => setBaixandoId(null),
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: ["titulos", tenantId] });
    },
  });

  const hoje = todayISO();
  const em7Dias = addDaysISO(hoje, 7);
  const fimMes = endOfMonthISO(hoje);

  const kpis = useMemo(() => {
    let vencidosVal = 0;
    let vencidosQtd = 0;
    let hojeVal = 0;
    let hojeQtd = 0;
    let prox7Val = 0;
    let prox7Qtd = 0;
    let mesVal = 0;
    let mesQtd = 0;
    let abertosQtd = 0;
    let pagosQtd = 0;

    for (const t of titulos) {
      if (!isTituloAberto(t.status)) {
        pagosQtd += 1;
        continue;
      }
      abertosQtd += 1;
      const v = Number(t.valor || 0);
      const venc = t.vencimento || "";
      if (venc && venc < hoje) {
        vencidosVal += v;
        vencidosQtd += 1;
      } else if (venc === hoje) {
        hojeVal += v;
        hojeQtd += 1;
      } else if (venc > hoje && venc <= em7Dias) {
        prox7Val += v;
        prox7Qtd += 1;
      }
      if (venc && venc <= fimMes) {
        mesVal += v;
        mesQtd += 1;
      }
    }
    return {
      vencidosVal,
      vencidosQtd,
      hojeVal,
      hojeQtd,
      prox7Val,
      prox7Qtd,
      mesVal,
      mesQtd,
      abertosQtd,
      pagosQtd,
    };
  }, [titulos, hoje, em7Dias, fimMes]);

  const meiosDisponiveis = useMemo(() => {
    const s = new Set<string>();
    for (const t of titulos) {
      if (t.meio_pgto) s.add(t.meio_pgto);
    }
    return Array.from(s).sort();
  }, [titulos]);

  const filtrados = useMemo(() => {
    const q = busca.trim().toLowerCase();
    return titulos
      .filter((t) => {
        if (tab === "ABERTOS" && !isTituloAberto(t.status)) return false;
        if (tab === "PAGOS" && isTituloAberto(t.status)) return false;
        if (meioFiltro !== "TODOS" && (t.meio_pgto || "") !== meioFiltro) return false;
        if (!q) return true;
        return (
          t.favorecido.toLowerCase().includes(q) ||
          t.cnpj.toLowerCase().includes(q) ||
          t.doc.toLowerCase().includes(q) ||
          t.descricao.toLowerCase().includes(q)
        );
      })
      .sort((a, b) => (a.vencimento || "").localeCompare(b.vencimento || ""));
  }, [titulos, tab, busca, meioFiltro]);

  const subtotalFiltrado = useMemo(
    () => filtrados.reduce((acc, t) => acc + Number(t.valor || 0), 0),
    [filtrados]
  );

  function renderSituacao(t: TituloCompat) {
    if (!isTituloAberto(t.status)) {
      return (
        <span className="inline-flex items-center gap-1 rounded-full bg-emerald-50 border border-emerald-200 px-2.5 py-0.5 text-xs font-semibold text-emerald-700">
          <CheckCircle2 className="w-3.5 h-3.5" />
          PAGO
        </span>
      );
    }
    if (t.vencimento && t.vencimento < hoje) {
      return (
        <span className="inline-flex items-center gap-1 rounded-full bg-red-50 border border-red-200 px-2.5 py-0.5 text-xs font-semibold text-red-700">
          <AlertCircle className="w-3.5 h-3.5" />
          VENCIDO
        </span>
      );
    }
    if (t.vencimento === hoje) {
      return (
        <span className="inline-flex items-center gap-1 rounded-full bg-amber-50 border border-amber-200 px-2.5 py-0.5 text-xs font-semibold text-amber-700">
          <Clock className="w-3.5 h-3.5" />
          VENCE HOJE
        </span>
      );
    }
    return (
      <span className="inline-flex items-center gap-1 rounded-full bg-slate-100 border border-slate-200 px-2.5 py-0.5 text-xs font-semibold text-slate-700">
        ABERTO
      </span>
    );
  }

  return (
    <div className="space-y-5">
      {/* KPI Cards */}
      <div className="grid grid-cols-1 sm:grid-cols-2 xl:grid-cols-4 gap-4">
        <div className="bg-white rounded-xl border border-slate-200 p-4 shadow-xs border-l-4 border-l-red-500">
          <div className="flex items-center justify-between text-xs font-semibold text-red-600 uppercase tracking-wide">
            <span>Vencidos (Atraso)</span>
            <AlertCircle className="w-4 h-4" />
          </div>
          <div className="mt-2 text-2xl font-bold text-red-700 tabular-nums">
            {formatBRL(kpis.vencidosVal)}
          </div>
          <div className="mt-1 text-xs text-slate-500">{kpis.vencidosQtd} conta(s)</div>
        </div>

        <div className="bg-white rounded-xl border border-slate-200 p-4 shadow-xs border-l-4 border-l-amber-500">
          <div className="flex items-center justify-between text-xs font-semibold text-amber-700 uppercase tracking-wide">
            <span>Vence Hoje</span>
            <Clock className="w-4 h-4" />
          </div>
          <div className="mt-2 text-2xl font-bold text-amber-700 tabular-nums">
            {formatBRL(kpis.hojeVal)}
          </div>
          <div className="mt-1 text-xs text-slate-500">{kpis.hojeQtd} conta(s)</div>
        </div>

        <div className="bg-white rounded-xl border border-slate-200 p-4 shadow-xs border-l-4 border-l-blue-600">
          <div className="flex items-center justify-between text-xs font-semibold text-blue-700 uppercase tracking-wide">
            <span>Próximos 7 Dias</span>
            <CalendarClock className="w-4 h-4" />
          </div>
          <div className="mt-2 text-2xl font-bold text-slate-900 tabular-nums">
            {formatBRL(kpis.prox7Val)}
          </div>
          <div className="mt-1 text-xs text-slate-500">{kpis.prox7Qtd} conta(s)</div>
        </div>

        <div className="bg-white rounded-xl border border-slate-200 p-4 shadow-xs border-l-4 border-l-emerald-600">
          <div className="flex items-center justify-between text-xs font-semibold text-emerald-700 uppercase tracking-wide">
            <span>Restante do Mês</span>
            <Wallet className="w-4 h-4" />
          </div>
          <div className="mt-2 text-2xl font-bold text-slate-900 tabular-nums">
            {formatBRL(kpis.mesVal)}
          </div>
          <div className="mt-1 text-xs text-slate-500">{kpis.mesQtd} conta(s)</div>
        </div>
      </div>

      {/* Filter Bar */}
      <div className="bg-white rounded-xl border border-slate-200 p-4 shadow-xs flex flex-wrap items-center justify-between gap-3">
        <div className="flex items-center gap-1.5 bg-slate-100 p-1 rounded-lg">
          <button
            type="button"
            onClick={() => setTab("ABERTOS")}
            className={`px-3 py-1.5 rounded-md text-xs font-semibold transition-colors cursor-pointer ${
              tab === "ABERTOS"
                ? "bg-emerald-600 text-white shadow-xs"
                : "text-slate-600 hover:text-slate-900"
            }`}
          >
            Em Aberto ({kpis.abertosQtd})
          </button>
          <button
            type="button"
            onClick={() => setTab("PAGOS")}
            className={`px-3 py-1.5 rounded-md text-xs font-semibold transition-colors cursor-pointer ${
              tab === "PAGOS"
                ? "bg-emerald-600 text-white shadow-xs"
                : "text-slate-600 hover:text-slate-900"
            }`}
          >
            Baixados ({kpis.pagosQtd})
          </button>
          <button
            type="button"
            onClick={() => setTab("TODOS")}
            className={`px-3 py-1.5 rounded-md text-xs font-semibold transition-colors cursor-pointer ${
              tab === "TODOS"
                ? "bg-emerald-600 text-white shadow-xs"
                : "text-slate-600 hover:text-slate-900"
            }`}
          >
            Todos ({titulos.length})
          </button>
        </div>

        <div className="flex flex-wrap items-center gap-2.5 flex-1 justify-end">
          <select
            value={meioFiltro}
            onChange={(e) => setMeioFiltro(e.target.value)}
            className="text-xs rounded-lg border border-slate-300 bg-white px-3 py-2 text-slate-700 focus:outline-none focus:ring-2 focus:ring-emerald-500"
          >
            <option value="TODOS">Meio Pgto: Todos</option>
            {meiosDisponiveis.map((m) => (
              <option key={m} value={m}>
                {m}
              </option>
            ))}
          </select>

          <div className="relative min-w-60 max-w-sm flex-1">
            <Search className="w-4 h-4 text-slate-400 absolute left-3 top-1/2 -translate-y-1/2" />
            <input
              type="search"
              value={busca}
              onChange={(e) => setBusca(e.target.value)}
              placeholder="Buscar favorecido, CNPJ, doc..."
              className="w-full pl-9 pr-3 py-2 text-xs rounded-lg border border-slate-300 focus:outline-none focus:ring-2 focus:ring-emerald-500"
            />
          </div>

          <button
            type="button"
            onClick={() => refetch()}
            disabled={isFetching}
            className="inline-flex items-center gap-1.5 px-3 py-2 rounded-lg border border-slate-300 bg-white hover:bg-slate-50 text-xs font-semibold text-slate-700 cursor-pointer disabled:opacity-50"
          >
            <RefreshCw className={`w-3.5 h-3.5 ${isFetching ? "animate-spin" : ""}`} />
            Atualizar
          </button>
        </div>
      </div>

      {/* Table */}
      <div className="bg-white rounded-xl border border-slate-200 shadow-xs overflow-hidden">
        {error ? (
          <div className="p-6 text-sm text-red-700 bg-red-50">
            Erro ao carregar títulos: {error instanceof Error ? error.message : "Falha na API"}
          </div>
        ) : isLoading ? (
          <div className="p-10 text-center text-sm text-slate-500">Carregando títulos do workspace...</div>
        ) : filtrados.length === 0 ? (
          <div className="p-10 text-center text-sm text-slate-500">
            Nenhum título encontrado para os filtros aplicados.
          </div>
        ) : (
          <div className="overflow-x-auto">
            <table className="w-full text-left border-collapse">
              <thead>
                <tr className="bg-slate-50 border-b border-slate-200 text-[11px] font-semibold uppercase tracking-wider text-slate-500">
                  <th className="px-4 py-3">Doc / Tipo</th>
                  <th className="px-4 py-3">Favorecido / CNPJ</th>
                  <th className="px-4 py-3">Descrição & Pgto</th>
                  <th className="px-4 py-3">Vencimento</th>
                  <th className="px-4 py-3 text-right">Valor (R$)</th>
                  <th className="px-4 py-3">Situação</th>
                  <th className="px-4 py-3 text-right">Ações</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-slate-100 text-sm">
                {filtrados.slice(0, 200).map((t) => (
                  <tr key={t.id} className="hover:bg-slate-50/80 transition-colors">
                    <td className="px-4 py-3 align-top">
                      <div className="font-semibold text-emerald-700 text-xs">{t.doc || "—"}</div>
                      <div className="text-[11px] text-slate-500 mt-0.5">{t.tipo || "OUTROS"}</div>
                    </td>
                    <td className="px-4 py-3 align-top">
                      <div className="font-semibold text-slate-900 text-xs">{t.favorecido}</div>
                      <div className="text-[11px] text-slate-500 tabular-nums">{formatDocBr(t.cnpj)}</div>
                    </td>
                    <td className="px-4 py-3 align-top max-w-md">
                      {t.meio_pgto && (
                        <span className="inline-block rounded bg-blue-50 text-blue-700 px-1.5 py-0.5 text-[10px] font-semibold mr-1.5">
                          {t.meio_pgto}
                        </span>
                      )}
                      <span className="text-xs text-slate-700">{t.descricao || "—"}</span>
                      {(t.plano || t.ccusto) && (
                        <div className="text-[11px] text-slate-400 mt-0.5 truncate">
                          {[t.plano, t.ccusto].filter(Boolean).join(" • ")}
                        </div>
                      )}
                    </td>
                    <td className="px-4 py-3 align-top text-xs text-slate-700 tabular-nums whitespace-nowrap">
                      {formatDateBR(t.vencimento)}
                    </td>
                    <td className="px-4 py-3 align-top text-right font-bold text-slate-900 text-xs tabular-nums whitespace-nowrap">
                      {formatBRL(t.valor)}
                    </td>
                    <td className="px-4 py-3 align-top whitespace-nowrap">{renderSituacao(t)}</td>
                    <td className="px-4 py-3 align-top text-right whitespace-nowrap">
                      {isTituloAberto(t.status) && (
                        <button
                          type="button"
                          disabled={baixandoId === t.id}
                          onClick={() => baixaMutation.mutate(t.id)}
                          title="Dar baixa neste título"
                          className="inline-flex items-center gap-1 rounded-lg border border-emerald-200 bg-emerald-50 hover:bg-emerald-100 px-2.5 py-1 text-xs font-semibold text-emerald-700 transition-colors cursor-pointer disabled:opacity-50"
                        >
                          <CheckCircle2 className="w-3.5 h-3.5" />
                          {baixandoId === t.id ? "..." : "Baixar"}
                        </button>
                      )}
                    </td>
                  </tr>
                ))}
              </tbody>
              <tfoot>
                <tr className="bg-slate-50 border-t border-slate-200 text-xs font-bold text-slate-800">
                  <td colSpan={4} className="px-4 py-3 text-right uppercase tracking-wide text-slate-500">
                    Subtotal do filtro ({filtrados.length} título(s)
                    {filtrados.length > 200 ? " • exibindo 200" : ""})
                  </td>
                  <td className="px-4 py-3 text-right text-emerald-700 tabular-nums">
                    {formatBRL(subtotalFiltrado)}
                  </td>
                  <td colSpan={2} />
                </tr>
              </tfoot>
            </table>
          </div>
        )}
      </div>
    </div>
  );
}
