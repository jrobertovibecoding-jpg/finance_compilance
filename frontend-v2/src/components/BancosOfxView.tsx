import { useMemo, useRef, useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { CheckCircle2, FileUp, Link2, RefreshCw, Sparkles, Unlink, X } from "lucide-react";
import {
  autoMatchOfx,
  conciliarGrupoOfx,
  deduplicarExtrato,
  desvincularExtratoTx,
  fetchExtratoTransacoes,
  fetchTitulos,
  importarOfxArquivo,
  sincronizarExtratoItauApi,
} from "../lib/api";
import { formatBRL, formatDateBR, isTituloAberto } from "../lib/format";
import type { ExtratoTxItem } from "../types/api";

export function BancosOfxView({ tenantId }: { tenantId: string }) {
  const queryClient = useQueryClient();
  const fileRef = useRef<HTMLInputElement | null>(null);
  const [filtro, setFiltro] = useState<"TODOS" | "PENDENTES" | "CONCILIADOS">("TODOS");
  const [banner, setBanner] = useState<{ tipo: "ok" | "erro"; texto: string } | null>(null);
  const [importando, setImportando] = useState(false);

  // Modal Conciliar N:1
  const [txConciliar, setTxConciliar] = useState<ExtratoTxItem | null>(null);
  const [titulosMarcados, setTitulosMarcados] = useState<Set<string>>(new Set());
  const [buscaModal, setBuscaModal] = useState("");

  const { data: itens = [], isLoading, isFetching, refetch } = useQuery({
    queryKey: ["extrato-ofx", tenantId],
    queryFn: fetchExtratoTransacoes,
    staleTime: 20_000,
  });

  const { data: todosTitulos = [] } = useQuery({
    queryKey: ["titulos", tenantId],
    queryFn: fetchTitulos,
    enabled: txConciliar !== null,
    staleTime: 30_000,
  });

  const dedupMut = useMutation({
    mutationFn: deduplicarExtrato,
    onSuccess: (res) => {
      setBanner({ tipo: "ok", texto: `Deduplicação concluída: ${res.removidas} duplicata(s) removida(s).` });
      refetch();
    },
  });

  const autoMatchMut = useMutation({
    mutationFn: () => autoMatchOfx(true),
    onSuccess: (res) => {
      setBanner({
        tipo: "ok",
        texto:
          res.qtd_conciliados > 0
            ? `Auto-Match concluído: ${res.qtd_conciliados} transação(ões) conciliada(s) automaticamente (${formatBRL(res.total_valor)}).`
            : "Nenhuma correspondência automática encontrada com valor exato e data próxima.",
      });
      queryClient.invalidateQueries({ queryKey: ["extrato-ofx", tenantId] });
      queryClient.invalidateQueries({ queryKey: ["titulos", tenantId] });
    },
    onError: (e) => setBanner({ tipo: "erro", texto: e instanceof Error ? e.message : "Erro no Auto-Match OFX." }),
  });

  const syncItauMut = useMutation({
    mutationFn: () => sincronizarExtratoItauApi(7),
    onSuccess: (res) => {
      setBanner({
        tipo: "ok",
        texto: `API Itaú sincronizada: ${res.total_lidos} lançamento(s) lido(s), ${res.novas_transacoes} novo(s).`,
      });
      refetch();
    },
    onError: (e) => setBanner({ tipo: "erro", texto: e instanceof Error ? e.message : "Erro ao sincronizar API Itaú." }),
  });

  const desvincMut = useMutation({
    mutationFn: desvincularExtratoTx,
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: ["extrato-ofx", tenantId] });
      queryClient.invalidateQueries({ queryKey: ["titulos", tenantId] });
    },
  });

  const conciliarMut = useMutation({
    mutationFn: conciliarGrupoOfx,
    onSuccess: (res) => {
      setBanner({ tipo: "ok", texto: `Conciliado com sucesso (${res.qtd_titulos} título(s) baixado(s)).` });
      setTxConciliar(null);
      setTitulosMarcados(new Set());
      queryClient.invalidateQueries({ queryKey: ["extrato-ofx", tenantId] });
      queryClient.invalidateQueries({ queryKey: ["titulos", tenantId] });
    },
    onError: (e) => setBanner({ tipo: "erro", texto: e instanceof Error ? e.message : "Erro ao conciliar." }),
  });

  async function handleUploadOfx(files: FileList | null) {
    if (!files || !files[0]) return;
    setImportando(true);
    setBanner(null);
    try {
      const res = await importarOfxArquivo(files[0]);
      setBanner({
        tipo: "ok",
        texto: `OFX importado: ${res.total_debitos_ofx} débito(s)${res.total_creditos_ofx ? ` e ${res.total_creditos_ofx} crédito(s)` : ""} lido(s), ${res.novas_transacoes} nova(s) transação(ões).`,
      });
      await refetch();
      queryClient.invalidateQueries({ queryKey: ["titulos", tenantId] });
    } catch (err) {
      setBanner({ tipo: "erro", texto: err instanceof Error ? err.message : "Erro ao importar OFX." });
    } finally {
      setImportando(false);
      if (fileRef.current) fileRef.current.value = "";
    }
  }

  const resumo = useMemo(() => {
    let conc = 0;
    let pend = 0;
    for (const it of itens) {
      if (it.conciliado) conc++;
      else pend++;
    }
    return { total: itens.length, conc, pend };
  }, [itens]);

  const filtrados = useMemo(() => {
    return itens.filter((it) => {
      if (filtro === "PENDENTES") return !it.conciliado;
      if (filtro === "CONCILIADOS") return it.conciliado;
      return true;
    });
  }, [itens, filtro]);

  const candidatosConciliacao = useMemo(() => {
    if (!txConciliar) return [];
    const q = buscaModal.trim().toLowerCase();
    const alvoVal = Math.abs(txConciliar.valor);
    return todosTitulos
      .filter((t) => isTituloAberto(t.status))
      .filter((t) => {
        if (!q) return true;
        return t.favorecido.toLowerCase().includes(q) || t.doc.toLowerCase().includes(q) || t.descricao.toLowerCase().includes(q);
      })
      .sort((a, b) => Math.abs(a.valor - alvoVal) - Math.abs(b.valor - alvoVal))
      .slice(0, 60);
  }, [todosTitulos, txConciliar, buscaModal]);

  const somaMarcados = useMemo(() => {
    return todosTitulos
      .filter((t) => titulosMarcados.has(t.id))
      .reduce((acc, t) => acc + Number(t.valor || 0), 0);
  }, [todosTitulos, titulosMarcados]);

  return (
    <div className="space-y-4">
      <div className="grid grid-cols-1 sm:grid-cols-3 gap-4">
        <div className="bg-white rounded-xl border border-slate-200 p-4 shadow-xs">
          <div className="text-xs font-semibold text-slate-500 uppercase">Transações no Extrato</div>
          <div className="mt-1 text-2xl font-bold text-slate-900 tabular-nums">{resumo.total}</div>
        </div>
        <div className="bg-white rounded-xl border border-slate-200 p-4 shadow-xs border-l-4 border-l-emerald-600">
          <div className="text-xs font-semibold text-emerald-700 uppercase">Conciliadas</div>
          <div className="mt-1 text-2xl font-bold text-emerald-700 tabular-nums">{resumo.conc}</div>
        </div>
        <div className="bg-white rounded-xl border border-slate-200 p-4 shadow-xs border-l-4 border-l-amber-500">
          <div className="text-xs font-semibold text-amber-700 uppercase">Pendentes de Vínculo</div>
          <div className="mt-1 text-2xl font-bold text-amber-700 tabular-nums">{resumo.pend}</div>
        </div>
      </div>

      <div className="bg-white rounded-xl border border-slate-200 p-4 shadow-xs flex flex-wrap items-center justify-between gap-3">
        <div className="flex flex-wrap items-center gap-2">
          <input ref={fileRef} type="file" accept=".ofx,.OFX" className="hidden" onChange={(e) => handleUploadOfx(e.target.files)} />
          <button
            type="button"
            disabled={importando}
            onClick={() => fileRef.current?.click()}
            className="inline-flex items-center gap-1.5 px-4 py-2 rounded-lg bg-emerald-600 hover:bg-emerald-700 text-white text-xs font-semibold cursor-pointer"
          >
            <FileUp className="w-3.5 h-3.5" />
            {importando ? "Importando OFX..." : "Importar Extrato (.OFX)"}
          </button>

          <button
            type="button"
            disabled={syncItauMut.isPending}
            onClick={() => syncItauMut.mutate()}
            className="inline-flex items-center gap-1.5 px-3 py-2 rounded-lg border border-orange-300 bg-orange-50 hover:bg-orange-100 text-xs font-semibold text-orange-800 cursor-pointer"
          >
            <RefreshCw className={`w-3.5 h-3.5 ${syncItauMut.isPending ? "animate-spin" : ""}`} />
            {syncItauMut.isPending ? "Sincronizando Itaú..." : "Sincronizar API Itaú"}
          </button>

          <button
            type="button"
            disabled={autoMatchMut.isPending}
            onClick={() => autoMatchMut.mutate()}
            className="inline-flex items-center gap-1.5 px-3 py-2 rounded-lg bg-slate-900 hover:bg-slate-800 text-white text-xs font-semibold cursor-pointer"
          >
            <Sparkles className="w-3.5 h-3.5 text-emerald-400" />
            {autoMatchMut.isPending ? "Conciliando..." : "Auto-Conciliar (1 Clique)"}
          </button>

          <button
            type="button"
            disabled={dedupMut.isPending}
            onClick={() => dedupMut.mutate()}
            className="inline-flex items-center gap-1.5 px-3 py-2 rounded-lg border border-slate-300 bg-white hover:bg-slate-50 text-xs font-semibold text-slate-700 cursor-pointer"
          >
            <Sparkles className="w-3.5 h-3.5 text-amber-600" />
            Deduplicar Extrato
          </button>
        </div>

        <div className="flex items-center gap-2">
          <div className="flex items-center bg-slate-100 p-1 rounded-lg">
            {(["TODOS", "PENDENTES", "CONCILIADOS"] as const).map((f) => (
              <button
                key={f}
                type="button"
                onClick={() => setFiltro(f)}
                className={`px-3 py-1 rounded-md text-xs font-semibold cursor-pointer ${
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

      {banner && (
        <div
          className={`rounded-xl border px-4 py-3 text-xs font-semibold ${
            banner.tipo === "ok"
              ? "bg-emerald-50 border-emerald-200 text-emerald-800"
              : "bg-red-50 border-red-200 text-red-700"
          }`}
        >
          {banner.texto}
        </div>
      )}

      <div className="bg-white rounded-xl border border-slate-200 shadow-xs overflow-hidden">
        {isLoading ? (
          <div className="p-10 text-center text-sm text-slate-500">Carregando extrato bancário...</div>
        ) : filtrados.length === 0 ? (
          <div className="p-10 text-center text-sm text-slate-500">Nenhuma transação encontrada.</div>
        ) : (
          <div className="overflow-x-auto">
            <table className="w-full text-left border-collapse">
              <thead>
                <tr className="bg-slate-50 border-b border-slate-200 text-[11px] font-semibold uppercase text-slate-500">
                  <th className="px-4 py-3">Data</th>
                  <th className="px-4 py-3">Histórico Bancário (MEMO)</th>
                  <th className="px-4 py-3 text-right">Valor</th>
                  <th className="px-4 py-3">Status</th>
                  <th className="px-4 py-3 text-right">Ação</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-slate-100 text-xs">
                {filtrados.slice(0, 200).map((tx) => (
                  <tr key={tx.id} className="hover:bg-slate-50/80">
                    <td className="px-4 py-2.5 tabular-nums whitespace-nowrap">{formatDateBR(tx.data)}</td>
                    <td className="px-4 py-2.5 text-slate-800">
                      <div>{tx.memo}</div>
                      {tx.titulo_numero_id && (
                        <div className="text-[11px] text-emerald-700 font-medium">
                          Vinculado ao título #{tx.titulo_numero_id}
                        </div>
                      )}
                    </td>
                    <td className="px-4 py-2.5 text-right font-bold tabular-nums whitespace-nowrap">
                      {formatBRL(tx.valor)}
                    </td>
                    <td className="px-4 py-2.5 whitespace-nowrap">
                      {tx.conciliado ? (
                        <span className="inline-flex items-center gap-1 rounded-full bg-emerald-50 border border-emerald-200 px-2.5 py-0.5 text-[11px] font-semibold text-emerald-700">
                          <CheckCircle2 className="w-3 h-3" />
                          Conciliado
                        </span>
                      ) : (
                        <span className="inline-flex items-center rounded-full bg-amber-50 border border-amber-200 px-2.5 py-0.5 text-[11px] font-semibold text-amber-700">
                          Pendente
                        </span>
                      )}
                    </td>
                    <td className="px-4 py-2.5 text-right whitespace-nowrap">
                      {tx.conciliado ? (
                        <button
                          type="button"
                          onClick={() => desvincMut.mutate(tx.id)}
                          className="inline-flex items-center gap-1 rounded-lg border border-slate-200 bg-white hover:bg-red-50 hover:text-red-700 px-2.5 py-1 text-xs font-semibold text-slate-600 cursor-pointer"
                        >
                          <Unlink className="w-3 h-3" />
                          Desvincular
                        </button>
                      ) : (
                        <button
                          type="button"
                          onClick={() => {
                            setTxConciliar(tx);
                            setTitulosMarcados(new Set());
                            setBuscaModal("");
                          }}
                          className="inline-flex items-center gap-1 rounded-lg border border-emerald-200 bg-emerald-50 hover:bg-emerald-100 px-2.5 py-1 text-xs font-semibold text-emerald-700 cursor-pointer"
                        >
                          <Link2 className="w-3 h-3" />
                          Conciliar
                        </button>
                      )}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </div>

      {/* Modal Conciliação Assistida N:1 */}
      {txConciliar && (
        <div className="fixed inset-0 z-50 bg-slate-950/60 backdrop-blur-xs flex items-center justify-center p-4">
          <div className="w-full max-w-2xl bg-white rounded-2xl shadow-2xl border border-slate-200 overflow-hidden">
            <div className="bg-slate-900 px-5 py-4 flex items-center justify-between text-white">
              <div>
                <h2 className="text-sm font-bold">Conciliação Assistida (N:1)</h2>
                <p className="text-xs text-slate-300">
                  {formatDateBR(txConciliar.data)} • {txConciliar.memo} •{" "}
                  <strong className="text-emerald-400">{formatBRL(Math.abs(txConciliar.valor))}</strong>
                </p>
              </div>
              <button
                type="button"
                onClick={() => setTxConciliar(null)}
                className="p-1.5 rounded-lg text-slate-400 hover:text-white cursor-pointer"
              >
                <X className="w-4 h-4" />
              </button>
            </div>

            <div className="p-5 space-y-3">
              <input
                type="search"
                value={buscaModal}
                onChange={(e) => setBuscaModal(e.target.value)}
                placeholder="Filtrar títulos em aberto (ordenados pelo valor mais próximo)..."
                className="w-full rounded-lg border border-slate-300 px-3 py-2 text-xs"
              />

              <div className="max-h-72 overflow-y-auto divide-y divide-slate-100 border border-slate-200 rounded-xl">
                {candidatosConciliacao.map((t) => {
                  const marcado = titulosMarcados.has(t.id);
                  const exato = Math.abs(t.valor - Math.abs(txConciliar.valor)) < 0.02;
                  return (
                    <label
                      key={t.id}
                      className={`px-3 py-2.5 flex items-center justify-between gap-3 text-xs cursor-pointer hover:bg-slate-50 ${
                        marcado ? "bg-emerald-50/60" : ""
                      }`}
                    >
                      <div className="flex items-center gap-2.5 min-w-0">
                        <input
                          type="checkbox"
                          checked={marcado}
                          onChange={() =>
                            setTitulosMarcados((prev) => {
                              const next = new Set(prev);
                              if (next.has(t.id)) next.delete(t.id);
                              else next.add(t.id);
                              return next;
                            })
                          }
                          className="rounded border-slate-300"
                        />
                        <div className="min-w-0">
                          <div className="font-semibold text-slate-900 truncate">
                            {t.favorecido}{" "}
                            {exato && (
                              <span className="ml-1 rounded bg-emerald-100 text-emerald-800 px-1.5 py-0.5 text-[10px]">
                                Valor Exato
                              </span>
                            )}
                          </div>
                          <div className="text-[11px] text-slate-500">
                            Doc {t.doc || "—"} • Venc {formatDateBR(t.vencimento)}
                          </div>
                        </div>
                      </div>
                      <span className="font-bold tabular-nums text-slate-900 shrink-0">{formatBRL(t.valor)}</span>
                    </label>
                  );
                })}
              </div>

              <div className="pt-2 border-t border-slate-100 flex flex-wrap items-center justify-between gap-2 text-xs">
                <div>
                  Selecionados: <strong>{formatBRL(somaMarcados)}</strong> • Diferença:{" "}
                  <strong className={Math.abs(Math.abs(txConciliar.valor) - somaMarcados) < 0.02 ? "text-emerald-700" : "text-amber-700"}>
                    {formatBRL(Math.abs(txConciliar.valor) - somaMarcados)}
                  </strong>
                </div>
                <div className="flex items-center gap-2">
                  <button
                    type="button"
                    onClick={() => setTxConciliar(null)}
                    className="px-3 py-2 rounded-lg border border-slate-300 font-semibold text-slate-700 cursor-pointer"
                  >
                    Cancelar
                  </button>
                  <button
                    type="button"
                    disabled={titulosMarcados.size === 0 || conciliarMut.isPending}
                    onClick={() =>
                      conciliarMut.mutate({
                        titulo_ids: Array.from(titulosMarcados),
                        extrato_tx_id: txConciliar.id,
                        extrato_fitid: txConciliar.fitid,
                        extrato_valor: Math.abs(txConciliar.valor),
                        extrato_data: txConciliar.data,
                        extrato_memo: txConciliar.memo,
                      })
                    }
                    className="px-4 py-2 rounded-lg bg-emerald-600 hover:bg-emerald-700 disabled:opacity-50 text-white font-semibold cursor-pointer"
                  >
                    {conciliarMut.isPending ? "Conciliando..." : `Confirmar Vínculo (${titulosMarcados.size})`}
                  </button>
                </div>
              </div>
            </div>
          </div>
        </div>
      )}
    </div>
  );
}
