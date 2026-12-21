import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { CheckCircle2, ExternalLink, RefreshCw, Trash2 } from "lucide-react";
import { excluirVndaAuditoria, fetchVndaAuditorias, lancarVndaNoCp } from "../lib/api";
import { formatBRL, formatDateBR } from "../lib/format";

export function VndaAuditoriaView({ tenantId }: { tenantId: string }) {
  const queryClient = useQueryClient();

  const { data, isLoading, isFetching, refetch } = useQuery({
    queryKey: ["vnda-auditorias", tenantId],
    queryFn: fetchVndaAuditorias,
    staleTime: 30_000,
  });

  const lancarMut = useMutation({
    mutationFn: lancarVndaNoCp,
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: ["vnda-auditorias", tenantId] });
      queryClient.invalidateQueries({ queryKey: ["titulos", tenantId] });
    },
  });

  const excluirMut = useMutation({
    mutationFn: excluirVndaAuditoria,
    onSuccess: () => queryClient.invalidateQueries({ queryKey: ["vnda-auditorias", tenantId] }),
  });

  const resumo = data?.resumo || { total: 0, aprovadas: 0, atencao: 0, divergentes: 0, lancadas_cp: 0 };
  const auditorias = data?.auditorias || [];

  return (
    <div className="space-y-4">
      <div className="grid grid-cols-2 sm:grid-cols-5 gap-3">
        <div className="bg-white rounded-xl border border-slate-200 p-3.5 shadow-xs">
          <div className="text-[11px] font-semibold text-slate-500 uppercase">Total</div>
          <div className="mt-1 text-xl font-bold text-slate-900 tabular-nums">{resumo.total}</div>
        </div>
        <div className="bg-white rounded-xl border border-slate-200 p-3.5 shadow-xs border-l-4 border-l-emerald-600">
          <div className="text-[11px] font-semibold text-emerald-700 uppercase">Aprovadas</div>
          <div className="mt-1 text-xl font-bold text-emerald-700 tabular-nums">{resumo.aprovadas}</div>
        </div>
        <div className="bg-white rounded-xl border border-slate-200 p-3.5 shadow-xs border-l-4 border-l-amber-500">
          <div className="text-[11px] font-semibold text-amber-700 uppercase">Atenção</div>
          <div className="mt-1 text-xl font-bold text-amber-700 tabular-nums">{resumo.atencao}</div>
        </div>
        <div className="bg-white rounded-xl border border-slate-200 p-3.5 shadow-xs border-l-4 border-l-red-500">
          <div className="text-[11px] font-semibold text-red-700 uppercase">Divergentes</div>
          <div className="mt-1 text-xl font-bold text-red-700 tabular-nums">{resumo.divergentes}</div>
        </div>
        <div className="bg-white rounded-xl border border-slate-200 p-3.5 shadow-xs border-l-4 border-l-blue-600">
          <div className="text-[11px] font-semibold text-blue-700 uppercase">Lançadas CP</div>
          <div className="mt-1 text-xl font-bold text-blue-700 tabular-nums">{resumo.lancadas_cp}</div>
        </div>
      </div>

      <div className="bg-white rounded-xl border border-slate-200 shadow-xs overflow-hidden">
        <div className="px-4 py-3 border-b border-slate-100 flex items-center justify-between">
          <span className="text-xs font-bold text-slate-700">Auditorias de Fatura Olist / Vnda</span>
          <button
            type="button"
            onClick={() => refetch()}
            disabled={isFetching}
            className="inline-flex items-center gap-1.5 text-xs font-semibold text-slate-600 hover:text-slate-900 cursor-pointer"
          >
            <RefreshCw className={`w-3.5 h-3.5 ${isFetching ? "animate-spin" : ""}`} />
            Atualizar
          </button>
        </div>

        {isLoading ? (
          <div className="p-10 text-center text-sm text-slate-500">Carregando auditorias...</div>
        ) : auditorias.length === 0 ? (
          <div className="p-10 text-center text-sm text-slate-500">
            Nenhuma auditoria Olist/Vnda registrada neste workspace ainda.
          </div>
        ) : (
          <div className="overflow-x-auto">
            <table className="w-full text-left border-collapse">
              <thead>
                <tr className="bg-slate-50 border-b border-slate-200 text-[11px] font-semibold uppercase text-slate-500">
                  <th className="px-4 py-3">Competência / Fatura</th>
                  <th className="px-4 py-3">Vencimento</th>
                  <th className="px-4 py-3 text-right">Fatura (R$)</th>
                  <th className="px-4 py-3">Status</th>
                  <th className="px-4 py-3 text-right">Ações</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-slate-100 text-xs">
                {auditorias.map((a) => (
                  <tr key={a.id} className="hover:bg-slate-50/80">
                    <td className="px-4 py-3">
                      <div className="font-semibold text-slate-900">{a.competencia || "—"}</div>
                      <div className="text-[11px] text-slate-500">Fatura {a.numero_fatura || a.id.slice(0, 8)}</div>
                    </td>
                    <td className="px-4 py-3 tabular-nums">{formatDateBR(a.dt_vencimento)}</td>
                    <td className="px-4 py-3 text-right font-bold tabular-nums">{formatBRL(a.valor_fatura)}</td>
                    <td className="px-4 py-3">
                      <span className="inline-flex items-center rounded-full bg-slate-100 px-2.5 py-0.5 text-[11px] font-semibold text-slate-700">
                        {a.status_auditoria}
                      </span>
                    </td>
                    <td className="px-4 py-3 text-right whitespace-nowrap space-x-1.5">
                      <a
                        href={`/api/v2/vnda/auditorias/${encodeURIComponent(a.id)}/relatorio-html`}
                        target="_blank"
                        rel="noreferrer"
                        className="inline-flex items-center gap-1 rounded-lg border border-slate-200 bg-white hover:bg-slate-50 px-2.5 py-1 text-xs font-semibold text-slate-700"
                      >
                        <ExternalLink className="w-3 h-3" />
                        Relatório
                      </a>
                      {!a.titulo_id && (
                        <button
                          type="button"
                          onClick={() => lancarMut.mutate(a.id)}
                          className="inline-flex items-center gap-1 rounded-lg border border-emerald-200 bg-emerald-50 hover:bg-emerald-100 px-2.5 py-1 text-xs font-semibold text-emerald-700 cursor-pointer"
                        >
                          <CheckCircle2 className="w-3 h-3" />
                          Lançar CP
                        </button>
                      )}
                      <button
                        type="button"
                        onClick={() => excluirMut.mutate(a.id)}
                        className="inline-flex items-center rounded-lg border border-red-200 bg-red-50 hover:bg-red-100 p-1 text-red-700 cursor-pointer"
                      >
                        <Trash2 className="w-3.5 h-3.5" />
                      </button>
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
