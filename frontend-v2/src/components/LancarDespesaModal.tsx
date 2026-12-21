import { useState, type FormEvent } from "react";
import { useMutation, useQueryClient } from "@tanstack/react-query";
import { X, Save } from "lucide-react";
import { gravarDocumento } from "../lib/api";
import { todayISO } from "../lib/format";

interface LancarDespesaModalProps {
  open: boolean;
  tenantId: string;
  onClose: () => void;
}

export function LancarDespesaModal({ open, tenantId, onClose }: LancarDespesaModalProps) {
  const queryClient = useQueryClient();
  const hoje = todayISO();

  const [tipoDoc, setTipoDoc] = useState("NFSE");
  const [numeroDoc, setNumeroDoc] = useState("");
  const [favorecido, setFavorecido] = useState("");
  const [cnpj, setCnpj] = useState("");
  const [vencimento, setVencimento] = useState(hoje);
  const [valorBruto, setValorBruto] = useState("");
  const [formaPgto, setFormaPgto] = useState("PIX");
  const [ccusto, setCcusto] = useState("Geral");
  const [descricao, setDescricao] = useState("");
  const [pixOuBarras, setPixOuBarras] = useState("");
  const [erro, setErro] = useState("");

  const mutation = useMutation({
    mutationFn: gravarDocumento,
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: ["titulos", tenantId] });
      onClose();
    },
    onError: (err) => {
      setErro(err instanceof Error ? err.message : "Erro ao lançar despesa.");
    },
  });

  if (!open) return null;

  function handleSubmit(e: FormEvent) {
    e.preventDefault();
    setErro("");
    const val = Number(valorBruto.replace(",", "."));
    if (!Number.isFinite(val) || val <= 0) {
      setErro("Informe um valor maior que zero.");
      return;
    }
    const isBoleto = formaPgto.includes("BOLETO");
    mutation.mutate({
      tipo_doc: tipoDoc,
      numero_doc: numeroDoc.trim() || `DOC-${Date.now().toString().slice(-6)}`,
      favorecido: favorecido.trim(),
      cnpj: cnpj.replace(/\D/g, "") || "00000000000000",
      data_emissao: hoje,
      vencimento,
      valor_bruto: val,
      descricao: descricao.trim(),
      historico: descricao.trim(),
      ccusto: ccusto.trim() || "Geral",
      forma_pgto: formaPgto,
      linha_dig: isBoleto ? pixOuBarras.trim() : "",
      pix_chave: !isBoleto ? pixOuBarras.trim() : "",
    });
  }

  return (
    <div className="fixed inset-0 z-50 bg-slate-950/60 backdrop-blur-xs flex items-center justify-center p-4">
      <div className="w-full max-w-2xl bg-white rounded-2xl shadow-2xl border border-slate-200 overflow-hidden">
        <div className="bg-slate-900 px-6 py-4 flex items-center justify-between text-white">
          <div>
            <h2 className="text-base font-bold">Lançar Despesa / Nota Fiscal</h2>
            <p className="text-xs text-slate-400">Gravação idempotente direto no Contas a Pagar</p>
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
            <div className="rounded-lg bg-red-50 border border-red-200 px-3.5 py-2.5 text-xs text-red-700">
              {erro}
            </div>
          )}

          <div className="grid grid-cols-1 sm:grid-cols-3 gap-3">
            <div>
              <label className="block text-[11px] font-semibold uppercase text-slate-600 mb-1">Tipo</label>
              <select
                value={tipoDoc}
                onChange={(e) => setTipoDoc(e.target.value)}
                className="w-full rounded-lg border border-slate-300 px-3 py-2 text-xs focus:outline-none focus:ring-2 focus:ring-emerald-500"
              >
                <option value="NFSE">NFS-e (Serviço)</option>
                <option value="NFE">NF-e (Produto)</option>
                <option value="FATURA">Fatura / Boleto</option>
                <option value="RECIBO">Recibo / RPA</option>
                <option value="DESPESA_INTERNA">Despesa Interna</option>
              </select>
            </div>
            <div>
              <label className="block text-[11px] font-semibold uppercase text-slate-600 mb-1">Nº Documento</label>
              <input
                type="text"
                required
                value={numeroDoc}
                onChange={(e) => setNumeroDoc(e.target.value)}
                placeholder="Ex: 14735"
                className="w-full rounded-lg border border-slate-300 px-3 py-2 text-xs focus:outline-none focus:ring-2 focus:ring-emerald-500"
              />
            </div>
            <div>
              <label className="block text-[11px] font-semibold uppercase text-slate-600 mb-1">Vencimento</label>
              <input
                type="date"
                required
                value={vencimento}
                onChange={(e) => setVencimento(e.target.value)}
                className="w-full rounded-lg border border-slate-300 px-3 py-2 text-xs focus:outline-none focus:ring-2 focus:ring-emerald-500"
              />
            </div>
          </div>

          <div className="grid grid-cols-1 sm:grid-cols-3 gap-3">
            <div className="sm:col-span-2">
              <label className="block text-[11px] font-semibold uppercase text-slate-600 mb-1">Favorecido / Razão Social</label>
              <input
                type="text"
                required
                value={favorecido}
                onChange={(e) => setFavorecido(e.target.value)}
                placeholder="Nome do fornecedor ou prestador"
                className="w-full rounded-lg border border-slate-300 px-3 py-2 text-xs focus:outline-none focus:ring-2 focus:ring-emerald-500"
              />
            </div>
            <div>
              <label className="block text-[11px] font-semibold uppercase text-slate-600 mb-1">CPF / CNPJ</label>
              <input
                type="text"
                required
                value={cnpj}
                onChange={(e) => setCnpj(e.target.value)}
                placeholder="00.000.000/0001-00"
                className="w-full rounded-lg border border-slate-300 px-3 py-2 text-xs focus:outline-none focus:ring-2 focus:ring-emerald-500"
              />
            </div>
          </div>

          <div className="grid grid-cols-1 sm:grid-cols-3 gap-3">
            <div>
              <label className="block text-[11px] font-semibold uppercase text-slate-600 mb-1">Valor (R$)</label>
              <input
                type="text"
                required
                value={valorBruto}
                onChange={(e) => setValorBruto(e.target.value)}
                placeholder="0,00"
                className="w-full rounded-lg border border-slate-300 px-3 py-2 text-xs tabular-nums focus:outline-none focus:ring-2 focus:ring-emerald-500"
              />
            </div>
            <div>
              <label className="block text-[11px] font-semibold uppercase text-slate-600 mb-1">Meio de Pagamento</label>
              <select
                value={formaPgto}
                onChange={(e) => setFormaPgto(e.target.value)}
                className="w-full rounded-lg border border-slate-300 px-3 py-2 text-xs focus:outline-none focus:ring-2 focus:ring-emerald-500"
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
                placeholder="Ex: Marketing, Produção, Adm..."
                className="w-full rounded-lg border border-slate-300 px-3 py-2 text-xs focus:outline-none focus:ring-2 focus:ring-emerald-500"
              />
            </div>
          </div>

          <div>
            <label className="block text-[11px] font-semibold uppercase text-slate-600 mb-1">
              {formaPgto.includes("BOLETO") ? "Linha Digitável / Código de Barras" : "Chave PIX (opcional)"}
            </label>
            <input
              type="text"
              value={pixOuBarras}
              onChange={(e) => setPixOuBarras(e.target.value)}
              placeholder={formaPgto.includes("BOLETO") ? "47 ou 48 dígitos" : "CNPJ, e-mail, telefone ou chave aleatória"}
              className="w-full rounded-lg border border-slate-300 px-3 py-2 text-xs font-mono focus:outline-none focus:ring-2 focus:ring-emerald-500"
            />
          </div>

          <div>
            <label className="block text-[11px] font-semibold uppercase text-slate-600 mb-1">Descrição / Histórico</label>
            <input
              type="text"
              required
              value={descricao}
              onChange={(e) => setDescricao(e.target.value)}
              placeholder="Descreva a despesa ou serviço"
              className="w-full rounded-lg border border-slate-300 px-3 py-2 text-xs focus:outline-none focus:ring-2 focus:ring-emerald-500"
            />
          </div>

          <div className="pt-3 border-t border-slate-100 flex items-center justify-end gap-2">
            <button
              type="button"
              onClick={onClose}
              className="px-4 py-2 rounded-lg border border-slate-300 text-xs font-semibold text-slate-700 hover:bg-slate-50 cursor-pointer"
            >
              Cancelar
            </button>
            <button
              type="submit"
              disabled={mutation.isPending}
              className="inline-flex items-center gap-1.5 px-4 py-2 rounded-lg bg-emerald-600 hover:bg-emerald-700 disabled:opacity-60 text-white text-xs font-semibold cursor-pointer"
            >
              <Save className="w-3.5 h-3.5" />
              {mutation.isPending ? "Gravando..." : "Gravar Lançamento"}
            </button>
          </div>
        </form>
      </div>
    </div>
  );
}
