import { useState, type FormEvent } from "react";
import { useMutation, useQueryClient } from "@tanstack/react-query";
import { Save, X } from "lucide-react";
import { editarTitulo } from "../lib/api";
import type { TituloCompat } from "../types/api";

interface EditarTituloModalProps {
  titulo: TituloCompat;
  tenantId: string;
  onClose: () => void;
}

export function EditarTituloModal({ titulo, tenantId, onClose }: EditarTituloModalProps) {
  const queryClient = useQueryClient();
  const [numeroDoc, setNumeroDoc] = useState(titulo.doc || "");
  const [favorecido, setFavorecido] = useState(titulo.favorecido || "");
  const [vencimento, setVencimento] = useState(titulo.vencimento || "");
  const [valor, setValor] = useState(String(titulo.valor ?? 0));
  const [formaPgto, setFormaPgto] = useState(titulo.meio_pgto || "PIX");
  const [ccusto, setCcusto] = useState(titulo.ccusto || "");
  const [descricao, setDescricao] = useState(titulo.descricao || "");
  const [erro, setErro] = useState("");

  const mutation = useMutation({
    mutationFn: () =>
      editarTitulo(titulo.id, {
        numero_doc: numeroDoc.trim(),
        favorecido: favorecido.trim(),
        vencimento,
        valor: Number(valor.replace(",", ".")),
        forma_pgto: formaPgto,
        ccusto: ccusto.trim(),
        descricao: descricao.trim(),
        historico: descricao.trim(),
      }),
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: ["titulos", tenantId] });
      onClose();
    },
    onError: (err) => setErro(err instanceof Error ? err.message : "Erro ao salvar alterações."),
  });

  function handleSubmit(e: FormEvent) {
    e.preventDefault();
    setErro("");
    mutation.mutate();
  }

  return (
    <div className="fixed inset-0 z-50 bg-slate-950/60 backdrop-blur-xs flex items-center justify-center p-4">
      <div className="w-full max-w-xl bg-white rounded-2xl shadow-2xl border border-slate-200 overflow-hidden">
        <div className="bg-slate-900 px-6 py-4 flex items-center justify-between text-white">
          <div>
            <h2 className="text-base font-bold">Editar Título #{titulo.doc || titulo.id.slice(0, 8)}</h2>
            <p className="text-xs text-slate-400">Alteração imediata com trilha de auditoria</p>
          </div>
          <button
            type="button"
            onClick={onClose}
            className="p-1.5 rounded-lg text-slate-400 hover:text-white hover:bg-slate-800 cursor-pointer"
          >
            <X className="w-4 h-4" />
          </button>
        </div>

        <form onSubmit={handleSubmit} className="p-6 space-y-4">
          {erro && (
            <div className="rounded-lg bg-red-50 border border-red-200 px-3.5 py-2 text-xs text-red-700">{erro}</div>
          )}

          <div className="grid grid-cols-1 sm:grid-cols-3 gap-3">
            <div>
              <label className="block text-[11px] font-semibold uppercase text-slate-600 mb-1">Nº Documento</label>
              <input
                type="text"
                value={numeroDoc}
                onChange={(e) => setNumeroDoc(e.target.value)}
                className="w-full rounded-lg border border-slate-300 px-3 py-2 text-xs"
              />
            </div>
            <div>
              <label className="block text-[11px] font-semibold uppercase text-slate-600 mb-1">Vencimento</label>
              <input
                type="date"
                required
                value={vencimento}
                onChange={(e) => setVencimento(e.target.value)}
                className="w-full rounded-lg border border-slate-300 px-3 py-2 text-xs"
              />
            </div>
            <div>
              <label className="block text-[11px] font-semibold uppercase text-slate-600 mb-1">Valor (R$)</label>
              <input
                type="text"
                required
                value={valor}
                onChange={(e) => setValor(e.target.value)}
                className="w-full rounded-lg border border-slate-300 px-3 py-2 text-xs tabular-nums"
              />
            </div>
          </div>

          <div>
            <label className="block text-[11px] font-semibold uppercase text-slate-600 mb-1">Favorecido</label>
            <input
              type="text"
              required
              value={favorecido}
              onChange={(e) => setFavorecido(e.target.value)}
              className="w-full rounded-lg border border-slate-300 px-3 py-2 text-xs"
            />
          </div>

          <div className="grid grid-cols-1 sm:grid-cols-2 gap-3">
            <div>
              <label className="block text-[11px] font-semibold uppercase text-slate-600 mb-1">Meio de Pagamento</label>
              <select
                value={formaPgto}
                onChange={(e) => setFormaPgto(e.target.value)}
                className="w-full rounded-lg border border-slate-300 px-3 py-2 text-xs"
              >
                <option value="PIX">PIX</option>
                <option value="BOLETO">BOLETO</option>
                <option value="BOLETO OUTROS BANCOS">BOLETO OUTROS BANCOS</option>
                <option value="TRANSFERENCIA">TRANSFERÊNCIA</option>
                <option value="DEBITO AUTOMATICO">DÉBITO AUTOMÁTICO</option>
              </select>
            </div>
            <div>
              <label className="block text-[11px] font-semibold uppercase text-slate-600 mb-1">Centro de Custo</label>
              <input
                type="text"
                value={ccusto}
                onChange={(e) => setCcusto(e.target.value)}
                className="w-full rounded-lg border border-slate-300 px-3 py-2 text-xs"
              />
            </div>
          </div>

          <div>
            <label className="block text-[11px] font-semibold uppercase text-slate-600 mb-1">Descrição / Histórico</label>
            <textarea
              rows={2}
              value={descricao}
              onChange={(e) => setDescricao(e.target.value)}
              className="w-full rounded-lg border border-slate-300 px-3 py-2 text-xs"
            />
          </div>

          <div className="pt-3 border-t border-slate-100 flex justify-end gap-2">
            <button
              type="button"
              onClick={onClose}
              className="px-4 py-2 rounded-lg border border-slate-300 text-xs font-semibold text-slate-700 cursor-pointer"
            >
              Cancelar
            </button>
            <button
              type="submit"
              disabled={mutation.isPending}
              className="inline-flex items-center gap-1.5 px-4 py-2 rounded-lg bg-emerald-600 hover:bg-emerald-700 text-white text-xs font-semibold cursor-pointer"
            >
              <Save className="w-3.5 h-3.5" />
              {mutation.isPending ? "Salvando..." : "Salvar Alterações"}
            </button>
          </div>
        </form>
      </div>
    </div>
  );
}
