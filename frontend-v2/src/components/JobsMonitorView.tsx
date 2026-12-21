import { useQuery } from "@tanstack/react-query";
import { Activity, CheckCircle2, Clock, RefreshCw, XCircle } from "lucide-react";
import { fetchJobs } from "../lib/api";

export function JobsMonitorView({ tenantId }: { tenantId: string }) {
  const { data: jobs = [], isLoading, isFetching, refetch } = useQuery({
    queryKey: ["jobs", tenantId],
    queryFn: fetchJobs,
    refetchInterval: 4000,
  });

  return (
    <div className="space-y-4">
      <div className="bg-white rounded-xl border border-slate-200 p-4 shadow-xs flex items-center justify-between">
        <div>
          <h2 className="text-sm font-bold text-slate-900">Fila de Processamento Assíncrono (Onda 2)</h2>
          <p className="text-xs text-slate-500 mt-0.5">
            Acompanhamento em tempo real de lotes GNRE / DUA-ES e rotinas pesadas em segundo plano.
          </p>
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

      <div className="bg-white rounded-xl border border-slate-200 shadow-xs overflow-hidden">
        {isLoading ? (
          <div className="p-8 text-center text-sm text-slate-500">Carregando jobs...</div>
        ) : jobs.length === 0 ? (
          <div className="p-10 text-center text-sm text-slate-500">
            Nenhum job em segundo plano registrado para este workspace ainda.
          </div>
        ) : (
          <div className="divide-y divide-slate-100">
            {jobs.map((job) => (
              <div key={job.id} className="p-4 flex flex-col gap-2">
                <div className="flex items-center justify-between gap-3">
                  <div className="flex items-center gap-2">
                    {job.status === "DONE" && <CheckCircle2 className="w-4 h-4 text-emerald-600" />}
                    {job.status === "FAILED" && <XCircle className="w-4 h-4 text-red-600" />}
                    {(job.status === "RUNNING" || job.status === "PENDING") && (
                      <Activity className="w-4 h-4 text-blue-600 animate-pulse" />
                    )}
                    <span className="text-xs font-bold text-slate-900">{job.tipo_job}</span>
                    <span className="text-[11px] font-mono text-slate-400">#{job.id.slice(0, 8)}</span>
                  </div>
                  <div className="flex items-center gap-2 text-xs text-slate-500">
                    <Clock className="w-3.5 h-3.5" />
                    <span>{job.criado_em ? new Date(job.criado_em).toLocaleString("pt-BR") : "—"}</span>
                  </div>
                </div>

                <div className="w-full bg-slate-100 rounded-full h-2 overflow-hidden">
                  <div
                    className={`h-full transition-all duration-300 ${
                      job.status === "FAILED"
                        ? "bg-red-500"
                        : job.status === "DONE"
                          ? "bg-emerald-600"
                          : "bg-blue-600"
                    }`}
                    style={{ width: `${Math.max(4, Math.min(100, job.progresso_pct || 0))}%` }}
                  />
                </div>

                <div className="flex items-center justify-between text-xs">
                  <span className="text-slate-600">{job.etapa_atual || job.status}</span>
                  <span className="font-semibold tabular-nums text-slate-700">{job.progresso_pct}%</span>
                </div>

                {job.erro_msg && (
                  <div className="text-xs text-red-700 bg-red-50 border border-red-200 rounded-lg px-3 py-2">
                    {job.erro_msg}
                  </div>
                )}
              </div>
            ))}
          </div>
        )}
      </div>
    </div>
  );
}
