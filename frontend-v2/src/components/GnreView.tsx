import { useMemo, useRef, useState } from "react";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { CheckCircle2, FileUp, RefreshCw, Zap } from "lucide-react";
import { emitirGnreAsync, fetchGnreGuias, fetchJobById, importarGnreXmls } from "../lib/api";
import { formatBRL, formatDateBR, todayISO } from "../lib/format";

export function GnreView({ tenantId }: { tenantId: string }) {
  const queryClient = useQueryClient();
  const fileRef = useRef<HTMLInputElement | null>(null);
  const [dtVenc, setDtVenc] = useState(todayISO());
  const [filtro, setFiltro] = useState<"TODAS" | "PENDENTES" | "EMITIDAS" | "ERROS">("PENDENTES");
  const [statusBanner, setStatusBanner] = useState<{ msg: string; tipo: "info" | "ok" | "erro" } | null>(null);
  const [progressoPct, setProgressoPct] = useState<number | null>(null);
  const [ocupado, setOcupado] = useState(false);

  const { data: guias = [], isLoading, isFetching, refetch } = useQuery({
    queryKey: ["gnre", tenantId],
    queryFn: fetchGnreGuias,
    staleTime: 20_000,
  });

  const filtradas = useMemo(() => {
    return guias.filter((g) => {
      if (filtro === "PENDENTES") return ["PENDENTE_EMISSAO", "PROCESSANDO", "AGUARDANDO_DARE_SP"].includes(g.status);
      if (filtro === "EMITIDAS") return ["EMITIDA", "LANCADO"].includes(g.status);
      if (filtro === "ERROS") return g.status === "ERRO";
      return true;
    });
  }, [guias, filtro]);

  const emitiveis = useMemo(
    () => guias.filter((g) => ["PENDENTE_EMISSAO", "ERRO", "PROCESSANDO"].includes(g.status) && g.uf_favorecida !== "SP"),
    [guias]
  );

  async function handleUploadXml(files: FileList | null) {
    if (!files || !files.length) return;
    setOcupado(true);
    setStatusBanner({ msg: `Importando ${files.length} arquivo(s) XML/ZIP...`, tipo: "info" });
    try {
      const res = await importarGnreXmls(Array.from(files), dtVenc);
      setStatusBanner({
        msg: `Importação concluída: ${res.importadas} guia(s) carregada(s)${res.erros ? `, ${res.erros} erro(s)` : ""}.`,
        tipo: "ok",
      });
      await refetch();
    } catch (err) {
      setStatusBanner({ msg: err instanceof Error ? err.message : "Erro ao importar XML.", tipo: "erro" });
    } finally {
      setOcupado(false);
      if (fileRef.current) fileRef.current.value = "";
    }
  }

  async function handleEmitirAsync() {
    if (!emitiveis.length) return;
    setOcupado(true);
    setProgressoPct(5);
    setStatusBanner({ msg: `Enfileirando ${emitiveis.length} guia(s) na SEFAZ (fila assíncrona Onda 2)...`, tipo: "info" });
    try {
      const { job_id } = await emitirGnreAsync(
        emitiveis.map((g) => g.id),
        dtVenc,
        "PRODUCAO"
      );
      for (let i = 0; i < 180; i++) {
        await new Promise((r) => setTimeout(r, 1200));
        const job = await fetchJobById(job_id);
        setProgressoPct(job.progresso_pct);
        setStatusBanner({ msg: `[${job.progresso_pct}%] ${job.etapa_atual}`, tipo: "info" });
        if (job.status === "DONE") {
          setStatusBanner({ msg: job.etapa_atual || "Emissão concluída!", tipo: "ok" });
          await refetch();
          queryClient.invalidateQueries({ queryKey: ["titulos", tenantId] });
          queryClient.invalidateQueries({ queryKey: ["jobs", tenantId] });
          return;
        }
        if (job.status === "FAILED") {
          throw new Error(job.erro_msg || "Falha na emissão em segundo plano.");
        }
      }
      setStatusBanner({ msg: "Emissão continua rodando em segundo plano. Acompanhe em Fila de Jobs.", tipo: "info" });
    } catch (err) {
      setStatusBanner({ msg: err instanceof Error ? err.message : "Erro na emissão.", tipo: "erro" });
    } finally {
      setOcupado(false);
      setProgressoPct(null);
    }
  }

  return (
    <div className="space-y-4">
      <div className="bg-white rounded-xl border border-slate-200 p-4 shadow-xs flex flex-wrap items-center justify-between gap-3">
        <div className="flex flex-wrap items-center gap-2.5">
          <input
            ref={fileRef}
            type="file"
            multiple
            accept=".xml,.zip"
            className="hidden"
            onChange={(e) => handleUploadXml(e.target.files)}
          />
          <button
            type="button"
            disabled={ocupado}
            onClick={() => fileRef.current?.click()}
            className="inline-flex items-center gap-1.5 px-3.5 py-2 rounded-lg border border-slate-300 bg-white hover:bg-slate-50 text-xs font-semibold text-slate-700 cursor-pointer"
          >
            <FileUp className="w-3.5 h-3.5 text-emerald-600" />
            Importar XML / .ZIP
          </button>

          <input
            type="date"
            value={dtVenc}
            onChange={(e) => setDtVenc(e.target.value)}
            className="text-xs rounded-lg border border-slate-300 px-3 py-2"
          />

          <button
            type="button"
            disabled={ocupado || !emitiveis.length}
            onClick={handleEmitirAsync}
            className="inline-flex items-center gap-1.5 px-4 py-2 rounded-lg bg-emerald-600 hover:bg-emerald-700 disabled:opacity-50 text-white text-xs font-semibold cursor-pointer"
          >
            <Zap className="w-3.5 h-3.5" />
            Emitir Pendentes ({emitiveis.length})
          </button>
        </div>

        <div className="flex items-center gap-2">
          <div className="flex items-center bg-slate-100 p-1 rounded-lg">
            {(["PENDENTES", "EMITIDAS", "ERROS", "TODAS"] as const).map((f) => (
              <button
                key={f}
                type="button"
                onClick={() => setFiltro(f)}
                className={`px-2.5 py-1 rounded-md text-xs font-semibold cursor-pointer ${
                  filtro === f ? "bg-emerald-600 text-white" : "text-slate-600"
                }`}
              >
                {f}
              </button>
            ))}
          </div>
          <button
            type="button"
            onClick={() => refetch()}
            disabled={isFetching}
            className="p-2 rounded-lg border border-slate-300 bg-white hover:bg-slate-50 text-slate-700 cursor-pointer"
          >
            <RefreshCw className={`w-3.5 h-3.5 ${isFetching ? "animate-spin" : ""}`} />
          </button>
        </div>
      </div>

      {statusBanner && (
        <div
          className={`rounded-xl border px-4 py-3 text-xs space-y-2 ${
            statusBanner.tipo === "erro"
              ? "bg-red-50 border-red-200 text-red-700"
              : statusBanner.tipo === "ok"
                ? "bg-emerald-50 border-emerald-200 text-emerald-800"
                : "bg-blue-50 border-blue-200 text-blue-800"
          }`}
        >
          <div className="font-semibold">{statusBanner.msg}</div>
          {progressoPct !== null && (
            <div className="w-full bg-white/70 rounded-full h-2 overflow-hidden">
              <div className="h-full bg-emerald-600 transition-all duration-300" style={{ width: `${progressoPct}%` }} />
            </div>
          )}
        </div>
      )}

      <div className="bg-white rounded-xl border border-slate-200 shadow-xs overflow-hidden">
        {isLoading ? (
          <div className="p-10 text-center text-sm text-slate-500">Carregando guias DIFAL...</div>
        ) : filtradas.length === 0 ? (
          <div className="p-10 text-center text-sm text-slate-500">Nenhuma guia neste filtro.</div>
        ) : (
          <div className="overflow-x-auto">
            <table className="w-full text-left border-collapse">
              <thead>
                <tr className="bg-slate-50 border-b border-slate-200 text-[11px] font-semibold uppercase text-slate-500">
                  <th className="px-4 py-3">NF-e</th>
                  <th className="px-4 py-3">UF / Guia</th>
                  <th className="px-4 py-3">Destinatário</th>
                  <th className="px-4 py-3 text-right">Total</th>
                  <th className="px-4 py-3">Vencimento</th>
                  <th className="px-4 py-3">Status</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-slate-100 text-xs">
                {filtradas.slice(0, 200).map((g) => (
                  <tr key={g.id} className="hover:bg-slate-50/80">
                    <td className="px-4 py-3 font-semibold text-slate-900">{g.numero_nf}</td>
                    <td className="px-4 py-3">
                      <span className="inline-block rounded bg-emerald-50 text-emerald-800 font-bold px-2 py-0.5 mr-1.5">
                        {g.uf_favorecida}
                      </span>
                      <span className="text-slate-500">{g.tipo_guia}</span>
                    </td>
                    <td className="px-4 py-3 text-slate-700">{g.dest_nome}</td>
                    <td className="px-4 py-3 text-right font-bold tabular-nums">{formatBRL(g.valor_total)}</td>
                    <td className="px-4 py-3 tabular-nums">{formatDateBR(g.dt_vencimento)}</td>
                    <td className="px-4 py-3">
                      <span className="inline-flex items-center gap-1 rounded-full bg-slate-100 px-2.5 py-0.5 text-[11px] font-semibold text-slate-700">
                        {(g.status === "EMITIDA" || g.status === "LANCADO") && (
                          <CheckCircle2 className="w-3 h-3 text-emerald-600" />
                        )}
                        {g.status}
                      </span>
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
