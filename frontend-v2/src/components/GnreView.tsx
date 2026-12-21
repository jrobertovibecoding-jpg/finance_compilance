import { useMemo, useRef, useState } from "react";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { CheckCircle2, Download, FileCode2, FileText, FileUp, RefreshCw, Search, Trash2, Zap } from "lucide-react";
import {
  baixarLoteSpXml,
  baixarPacoteGnreZip,
  consultarProcessandoGnre,
  emitirGnreAsync,
  fetchGnreGuias,
  fetchJobById,
  importarGnreXmls,
  importarRetornoDareSp,
  limparFilaGnre,
  sincronizarGnrePdfMicrovix,
} from "../lib/api";
import { formatBRL, formatDateBR, todayISO } from "../lib/format";

export function GnreView({ tenantId }: { tenantId: string }) {
  const queryClient = useQueryClient();
  const xmlRef = useRef<HTMLInputElement | null>(null);
  const pdfMicrovixRef = useRef<HTMLInputElement | null>(null);
  const retornoSpRef = useRef<HTMLInputElement | null>(null);

  const [dtVenc, setDtVenc] = useState(todayISO());
  const [filtro, setFiltro] = useState<"TODAS" | "PENDENTES" | "EMITIDAS" | "ERROS">("PENDENTES");
  const [busca, setBusca] = useState("");
  const [statusBanner, setStatusBanner] = useState<{ msg: string; tipo: "info" | "ok" | "erro" } | null>(null);
  const [progressoPct, setProgressoPct] = useState<number | null>(null);
  const [ocupado, setOcupado] = useState(false);

  const { data: guias = [], isLoading, isFetching, refetch } = useQuery({
    queryKey: ["gnre", tenantId],
    queryFn: fetchGnreGuias,
    staleTime: 20_000,
  });

  const emitiveis = useMemo(
    () => guias.filter((g) => ["PENDENTE_EMISSAO", "ERRO"].includes(g.status) && g.uf_favorecida !== "SP"),
    [guias]
  );
  const processando = useMemo(() => guias.filter((g) => g.status === "PROCESSANDO"), [guias]);
  const guiasSp = useMemo(
    () => guias.filter((g) => g.uf_favorecida === "SP" && !["EMITIDA", "LANCADO"].includes(g.status)),
    [guias]
  );
  const emitidas = useMemo(() => guias.filter((g) => ["EMITIDA", "LANCADO"].includes(g.status)), [guias]);

  const filtradas = useMemo(() => {
    const q = busca.trim().toLowerCase();
    return guias.filter((g) => {
      if (filtro === "PENDENTES" && !["PENDENTE_EMISSAO", "PROCESSANDO", "AGUARDANDO_DARE_SP"].includes(g.status)) return false;
      if (filtro === "EMITIDAS" && !["EMITIDA", "LANCADO"].includes(g.status)) return false;
      if (filtro === "ERROS" && g.status !== "ERRO") return false;
      if (!q) return true;
      return (
        g.numero_nf.toLowerCase().includes(q) ||
        g.dest_nome.toLowerCase().includes(q) ||
        g.uf_favorecida.toLowerCase().includes(q)
      );
    });
  }, [guias, filtro, busca]);

  async function runAction(fn: () => Promise<void>) {
    setOcupado(true);
    try {
      await fn();
    } catch (err) {
      setStatusBanner({ msg: err instanceof Error ? err.message : "Erro na operação.", tipo: "erro" });
    } finally {
      setOcupado(false);
    }
  }

  async function handleEmitirAsync() {
    if (!emitiveis.length) return;
    setOcupado(true);
    setProgressoPct(5);
    setStatusBanner({ msg: `Enfileirando ${emitiveis.length} guia(s) na SEFAZ (fila assíncrona)...`, tipo: "info" });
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
      {/* Hidden inputs */}
      <input
        ref={pdfMicrovixRef}
        type="file"
        accept=".pdf"
        className="hidden"
        onChange={(e) => {
          const f = e.target.files?.[0];
          if (f) {
            runAction(async () => {
              setStatusBanner({ msg: "Sincronizando NF-es do PDF Microvix B2C...", tipo: "info" });
              const res = await sincronizarGnrePdfMicrovix(f, dtVenc);
              setStatusBanner({ msg: res.mensagem || "PDF Microvix sincronizado com sucesso!", tipo: "ok" });
              await refetch();
            });
          }
          if (pdfMicrovixRef.current) pdfMicrovixRef.current.value = "";
        }}
      />
      <input
        ref={xmlRef}
        type="file"
        multiple
        accept=".xml,.zip"
        className="hidden"
        onChange={(e) => {
          const fl = e.target.files;
          if (fl && fl.length) {
            runAction(async () => {
              const res = await importarGnreXmls(Array.from(fl), dtVenc);
              setStatusBanner({
                msg: `${res.importadas} guia(s) importada(s)${res.erros ? ` • ${res.erros} erro(s)` : ""}.`,
                tipo: "ok",
              });
              await refetch();
            });
          }
          if (xmlRef.current) xmlRef.current.value = "";
        }}
      />
      <input
        ref={retornoSpRef}
        type="file"
        accept=".zip,.pdf"
        className="hidden"
        onChange={(e) => {
          const f = e.target.files?.[0];
          if (f) {
            runAction(async () => {
              const res = await importarRetornoDareSp(f);
              setStatusBanner({ msg: res.mensagem || "Retorno DARE-SP importado e lançado no CP!", tipo: "ok" });
              await refetch();
              queryClient.invalidateQueries({ queryKey: ["titulos", tenantId] });
            });
          }
          if (retornoSpRef.current) retornoSpRef.current.value = "";
        }}
      />

      {/* Toolbar enxuta */}
      <div className="bg-white rounded-xl border border-slate-200 p-4 shadow-xs space-y-3">
        <div className="flex flex-wrap items-center justify-between gap-2.5">
          <div className="flex flex-wrap items-center gap-2">
            <button
              type="button"
              disabled={ocupado}
              onClick={() => pdfMicrovixRef.current?.click()}
              className="inline-flex items-center gap-1.5 px-3.5 py-2 rounded-lg bg-slate-900 hover:bg-slate-800 text-white text-xs font-semibold cursor-pointer"
            >
              <FileText className="w-3.5 h-3.5 text-emerald-400" />
              Carregar PDF Microvix
            </button>

            <button
              type="button"
              disabled={ocupado}
              onClick={() => xmlRef.current?.click()}
              className="inline-flex items-center gap-1.5 px-3 py-2 rounded-lg border border-slate-300 bg-white hover:bg-slate-50 text-xs font-semibold text-slate-700 cursor-pointer"
            >
              <FileUp className="w-3.5 h-3.5 text-emerald-600" />
              XML / .ZIP
            </button>

            <input
              type="date"
              value={dtVenc}
              onChange={(e) => setDtVenc(e.target.value)}
              className="text-xs rounded-lg border border-slate-300 px-2.5 py-2"
            />
          </div>

          <div className="flex flex-wrap items-center gap-2">
            <button
              type="button"
              disabled={ocupado || !emitiveis.length}
              onClick={handleEmitirAsync}
              className="inline-flex items-center gap-1.5 px-4 py-2 rounded-lg bg-emerald-600 hover:bg-emerald-700 disabled:opacity-50 text-white text-xs font-semibold cursor-pointer"
            >
              <Zap className="w-3.5 h-3.5" />
              Emitir ({emitiveis.length})
            </button>

            {processando.length > 0 && (
              <button
                type="button"
                disabled={ocupado}
                onClick={() =>
                  runAction(async () => {
                    const res = await consultarProcessandoGnre(processando.map((g) => g.id));
                    setStatusBanner({
                      msg: `Consulta SEFAZ: ${res.emitidas?.length || 0} emitida(s), ${res.erros?.length || 0} erro(s).`,
                      tipo: "ok",
                    });
                    await refetch();
                  })
                }
                className="inline-flex items-center gap-1.5 px-3 py-2 rounded-lg bg-blue-600 hover:bg-blue-700 text-white text-xs font-semibold cursor-pointer"
              >
                Consultar ({processando.length})
              </button>
            )}

            {guiasSp.length > 0 && (
              <>
                <button
                  type="button"
                  disabled={ocupado}
                  onClick={() =>
                    runAction(async () => {
                      await baixarLoteSpXml(guiasSp.map((g) => g.id), dtVenc);
                      setStatusBanner({ msg: `Lote XML SP gerado para ${guiasSp.length} guia(s).`, tipo: "ok" });
                    })
                  }
                  className="inline-flex items-center gap-1.5 px-3 py-2 rounded-lg bg-indigo-600 hover:bg-indigo-700 text-white text-xs font-semibold cursor-pointer"
                >
                  <FileCode2 className="w-3.5 h-3.5" />
                  XML SP ({guiasSp.length})
                </button>
                <button
                  type="button"
                  disabled={ocupado}
                  onClick={() => retornoSpRef.current?.click()}
                  className="inline-flex items-center gap-1.5 px-3 py-2 rounded-lg bg-amber-600 hover:bg-amber-700 text-white text-xs font-semibold cursor-pointer"
                >
                  Retorno SP
                </button>
              </>
            )}

            {emitidas.length > 0 && (
              <button
                type="button"
                disabled={ocupado}
                onClick={() =>
                  runAction(async () => {
                    await baixarPacoteGnreZip(emitidas.map((g) => g.id));
                    setStatusBanner({ msg: `Pacote .ZIP baixado com ${emitidas.length} guia(s) + DANFEs.`, tipo: "ok" });
                  })
                }
                className="inline-flex items-center gap-1.5 px-3 py-2 rounded-lg border border-slate-300 bg-white hover:bg-slate-50 text-xs font-semibold text-slate-700 cursor-pointer"
              >
                <Download className="w-3.5 h-3.5" />
                Pacote .ZIP
              </button>
            )}
          </div>
        </div>

        <div className="flex flex-wrap items-center justify-between gap-2 pt-2 border-t border-slate-100">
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

          <div className="flex items-center gap-2">
            <div className="relative w-56">
              <Search className="w-3.5 h-3.5 text-slate-400 absolute left-3 top-1/2 -translate-y-1/2" />
              <input
                type="search"
                value={busca}
                onChange={(e) => setBusca(e.target.value)}
                placeholder="Buscar NF, cliente ou UF..."
                className="w-full pl-8 pr-2.5 py-1.5 text-xs rounded-lg border border-slate-300"
              />
            </div>

            <button
              type="button"
              onClick={() => {
                if (window.confirm("Zerar guias pendentes/erro da fila?")) {
                  runAction(async () => {
                    await limparFilaGnre();
                    setStatusBanner({ msg: "Fila limpa com sucesso.", tipo: "ok" });
                    await refetch();
                  });
                }
              }}
              title="Zerar fila pendente"
              className="p-1.5 rounded-lg border border-red-200 bg-red-50 hover:bg-red-100 text-red-700 cursor-pointer"
            >
              <Trash2 className="w-3.5 h-3.5" />
            </button>

            <button
              type="button"
              onClick={() => refetch()}
              disabled={isFetching}
              className="p-1.5 rounded-lg border border-slate-300 bg-white hover:bg-slate-50 text-slate-700 cursor-pointer"
            >
              <RefreshCw className={`w-3.5 h-3.5 ${isFetching ? "animate-spin" : ""}`} />
            </button>
          </div>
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
