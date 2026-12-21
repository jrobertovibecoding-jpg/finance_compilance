import { useMemo, useRef, useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { CheckCircle2, FileUp, RefreshCw, Sparkles, Unlink } from "lucide-react";
import {
  deduplicarExtrato,
  desvincularExtratoTx,
  fetchExtratoTransacoes,
  importarOfxArquivo,
} from "../lib/api";
import { formatBRL, formatDateBR } from "../lib/format";

export function BancosOfxView({ tenantId }: { tenantId: string }) {
  const queryClient = useQueryClient();
  const fileRef = useRef<HTMLInputElement | null>(null);
  const [filtro, setFiltro] = useState<"TODOS" | "PENDENTES" | "CONCILIADOS">("TODOS");
  const [banner, setBanner] = useState<{ tipo: "ok" | "erro"; texto: string } | null>(null);
  const [importando, setImportando] = useState(false);

  const { data: itens = [], isLoading, isFetching, refetch } = useQuery({
    queryKey: ["extrato-ofx", tenantId],
    queryFn: fetchExtratoTransacoes,
    staleTime: 20_000,
  });

  const dedupMut = useMutation({
    mutationFn: deduplicarExtrato,
    onSuccess: (res) => {
      setBanner({ tipo: "ok", texto: `Deduplicação concluída: ${res.removidas} duplicata(s) removida(s).` });
      refetch();
    },
  });

  const desvincMut = useMutation({
    mutationFn: desvincularExtratoTx,
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: ["extrato-ofx", tenantId] });
      queryClient.invalidateQueries({ queryKey: ["titulos", tenantId] });
    },
  });

  async function handleUploadOfx(files: FileList | null) {
    if (!files || !files[0]) return;
    setImportando(true);
    setBanner(null);
    try {
      const res = await importarOfxArquivo(files[0]);
      setBanner({
        tipo: "ok",
        texto: `OFX importado: ${res.total_debitos_ofx} débito(s) lido(s), ${res.novas_transacoes} nova(s) transação(ões).`,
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
          <input
            ref={fileRef}
            type="file"
            accept=".ofx,.OFX"
            className="hidden"
            onChange={(e) => handleUploadOfx(e.target.files)}
          />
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
                      {tx.conciliado && (
                        <button
                          type="button"
                          onClick={() => desvincMut.mutate(tx.id)}
                          className="inline-flex items-center gap-1 rounded-lg border border-slate-200 bg-white hover:bg-red-50 hover:text-red-700 px-2.5 py-1 text-xs font-semibold text-slate-600 cursor-pointer"
                        >
                          <Unlink className="w-3 h-3" />
                          Desvincular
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
    </div>
  );
}
