import { useState, type FormEvent } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { CheckCircle2, Plus, RefreshCw, RotateCcw, Trash2 } from "lucide-react";
import {
  criarPrevisao,
  efetivarPrevisao,
  excluirPrevisao,
  fetchPrevisoes,
  reabrirPrevisao,
} from "../lib/api";
import { formatBRL, formatDateBR, todayISO } from "../lib/format";

export function FixasRecorrenciasView({ tenantId }: { tenantId: string }) {
  const queryClient = useQueryClient();
  const hoje = todayISO();
  const [nome, setNome] = useState("");
  const [favorecido, setFavorecido] = useState("");
  const [vencimento, setVencimento] = useState(hoje);
  const [valor, setValor] = useState("");
  const ccusto = "Administrativo";

  const { data: previsoes = [], isLoading, isFetching, refetch } = useQuery({
    queryKey: ["previsoes", tenantId],
    queryFn: fetchPrevisoes,
    staleTime: 30_000,
  });

  const criarMut = useMutation({
    mutationFn: criarPrevisao,
    onSuccess: () => {
      setNome("");
      setFavorecido("");
      setValor("");
      queryClient.invalidateQueries({ queryKey: ["previsoes", tenantId] });
    },
  });

  const efetivarMut = useMutation({
    mutationFn: ({ id, val }: { id: string; val: number }) => efetivarPrevisao(id, val),
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: ["previsoes", tenantId] });
      queryClient.invalidateQueries({ queryKey: ["titulos", tenantId] });
    },
  });

  const reabrirMut = useMutation({
    mutationFn: reabrirPrevisao,
    onSuccess: () => queryClient.invalidateQueries({ queryKey: ["previsoes", tenantId] }),
  });

  const excluirMut = useMutation({
    mutationFn: excluirPrevisao,
    onSuccess: () => queryClient.invalidateQueries({ queryKey: ["previsoes", tenantId] }),
  });

  function handleCriar(e: FormEvent) {
    e.preventDefault();
    const num = Number(valor.replace(",", "."));
    if (!nome.trim() || !Number.isFinite(num) || num <= 0) return;
    const [y, m] = vencimento.split("-");
    criarMut.mutate({
      nome: nome.trim(),
      favorecido: favorecido.trim() || nome.trim(),
      mesRef: `${m}/${y}`,
      vencimento,
      valor: num,
      ccusto,
    });
  }

  return (
    <div className="space-y-4">
      <form
        onSubmit={handleCriar}
        className="bg-white rounded-xl border border-slate-200 p-4 shadow-xs grid grid-cols-1 sm:grid-cols-6 gap-2.5 items-end"
      >
        <div className="sm:col-span-2">
          <label className="block text-[11px] font-semibold uppercase text-slate-500 mb-1">Despesa Fixa / Previsão</label>
          <input
            type="text"
            required
            value={nome}
            onChange={(e) => setNome(e.target.value)}
            placeholder="Ex: Aluguel Loja Barra"
            className="w-full rounded-lg border border-slate-300 px-3 py-2 text-xs"
          />
        </div>
        <div>
          <label className="block text-[11px] font-semibold uppercase text-slate-500 mb-1">Favorecido</label>
          <input
            type="text"
            value={favorecido}
            onChange={(e) => setFavorecido(e.target.value)}
            placeholder="Opcional"
            className="w-full rounded-lg border border-slate-300 px-3 py-2 text-xs"
          />
        </div>
        <div>
          <label className="block text-[11px] font-semibold uppercase text-slate-500 mb-1">Vencimento</label>
          <input
            type="date"
            required
            value={vencimento}
            onChange={(e) => setVencimento(e.target.value)}
            className="w-full rounded-lg border border-slate-300 px-3 py-2 text-xs"
          />
        </div>
        <div>
          <label className="block text-[11px] font-semibold uppercase text-slate-500 mb-1">Valor Estimado</label>
          <input
            type="text"
            required
            value={valor}
            onChange={(e) => setValor(e.target.value)}
            placeholder="0,00"
            className="w-full rounded-lg border border-slate-300 px-3 py-2 text-xs tabular-nums"
          />
        </div>
        <button
          type="submit"
          disabled={criarMut.isPending}
          className="inline-flex items-center justify-center gap-1.5 bg-emerald-600 hover:bg-emerald-700 text-white font-semibold text-xs py-2 px-3 rounded-lg cursor-pointer"
        >
          <Plus className="w-3.5 h-3.5" />
          Adicionar
        </button>
      </form>

      <div className="bg-white rounded-xl border border-slate-200 shadow-xs overflow-hidden">
        <div className="px-4 py-3 border-b border-slate-100 flex items-center justify-between">
          <span className="text-xs font-bold text-slate-700">
            Previsões cadastradas ({previsoes.length})
          </span>
          <button
            type="button"
            onClick={() => refetch()}
            disabled={isFetching}
            className="inline-flex items-center gap-1 text-xs font-semibold text-slate-600 hover:text-slate-900 cursor-pointer"
          >
            <RefreshCw className={`w-3.5 h-3.5 ${isFetching ? "animate-spin" : ""}`} />
            Atualizar
          </button>
        </div>

        {isLoading ? (
          <div className="p-10 text-center text-sm text-slate-500">Carregando previsões...</div>
        ) : previsoes.length === 0 ? (
          <div className="p-10 text-center text-sm text-slate-500">Nenhuma despesa recorrente cadastrada.</div>
        ) : (
          <div className="overflow-x-auto">
            <table className="w-full text-left border-collapse">
              <thead>
                <tr className="bg-slate-50 border-b border-slate-200 text-[11px] font-semibold uppercase text-slate-500">
                  <th className="px-4 py-3">Descrição / Favorecido</th>
                  <th className="px-4 py-3">Centro de Custo</th>
                  <th className="px-4 py-3">Vencimento</th>
                  <th className="px-4 py-3 text-right">Valor</th>
                  <th className="px-4 py-3">Status</th>
                  <th className="px-4 py-3 text-right">Ações</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-slate-100 text-xs">
                {previsoes.map((p) => (
                  <tr key={p.id} className="hover:bg-slate-50/80">
                    <td className="px-4 py-2.5">
                      <div className="font-semibold text-slate-900">{p.nome}</div>
                      <div className="text-[11px] text-slate-500">{p.favorecido}</div>
                    </td>
                    <td className="px-4 py-2.5 text-slate-600">{p.ccusto}</td>
                    <td className="px-4 py-2.5 tabular-nums">{formatDateBR(p.vencimento)}</td>
                    <td className="px-4 py-2.5 text-right font-bold tabular-nums">{formatBRL(p.valor)}</td>
                    <td className="px-4 py-2.5">
                      <span
                        className={`inline-flex items-center rounded-full px-2.5 py-0.5 text-[11px] font-semibold border ${
                          p.status === "EFETIVADA"
                            ? "bg-emerald-50 border-emerald-200 text-emerald-700"
                            : "bg-slate-100 border-slate-200 text-slate-700"
                        }`}
                      >
                        {p.status}
                      </span>
                    </td>
                    <td className="px-4 py-2.5 text-right whitespace-nowrap space-x-1.5">
                      {p.status !== "EFETIVADA" ? (
                        <button
                          type="button"
                          onClick={() => efetivarMut.mutate({ id: p.id, val: p.valor })}
                          className="inline-flex items-center gap-1 rounded-lg border border-emerald-200 bg-emerald-50 hover:bg-emerald-100 px-2.5 py-1 text-xs font-semibold text-emerald-700 cursor-pointer"
                        >
                          <CheckCircle2 className="w-3.5 h-3.5" />
                          Efetivar
                        </button>
                      ) : (
                        <button
                          type="button"
                          onClick={() => reabrirMut.mutate(p.id)}
                          className="inline-flex items-center gap-1 rounded-lg border border-slate-200 bg-white hover:bg-slate-50 px-2.5 py-1 text-xs font-semibold text-slate-600 cursor-pointer"
                        >
                          <RotateCcw className="w-3.5 h-3.5" />
                          Reabrir
                        </button>
                      )}
                      <button
                        type="button"
                        onClick={() => excluirMut.mutate(p.id)}
                        title="Excluir previsão"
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
