import { useRef, useState } from "react";
import { useQueryClient } from "@tanstack/react-query";
import { CheckCircle2, FileUp, ShieldCheck } from "lucide-react";
import { analisarGuiasRetencao, confirmarAssociacaoRetencoes } from "../lib/api";
import { formatBRL, formatDateBR } from "../lib/format";
import type { GuiaRetencaoAnalisada } from "../types/api";

export function RetencoesView({ tenantId }: { tenantId: string }) {
  const queryClient = useQueryClient();
  const fileRef = useRef<HTMLInputElement | null>(null);
  const [guias, setGuias] = useState<GuiaRetencaoAnalisada[]>([]);
  const [totalAbertas, setTotalAbertas] = useState<number | null>(null);
  const [ocupado, setOcupado] = useState(false);
  const [banner, setBanner] = useState<{ tipo: "ok" | "erro" | "info"; texto: string } | null>(null);

  async function handleAnalisar(files: FileList | null) {
    if (!files || !files.length) return;
    setOcupado(true);
    setBanner({ tipo: "info", texto: `Analisando ${files.length} guia(s) PDF (DARF, DAM ISS, INSS, IBS/CBS)...` });
    try {
      const res = await analisarGuiasRetencao(Array.from(files));
      setGuias(res.guias || []);
      setTotalAbertas(res.total_retencoes_abertas);
      setBanner({
        tipo: "ok",
        texto: `${res.qtd_guias} guia(s) lida(s) e cruzada(s) com ${res.total_retencoes_abertas} retenção(ões) em aberto.`,
      });
    } catch (err) {
      setBanner({ tipo: "erro", texto: err instanceof Error ? err.message : "Erro ao ler guias." });
    } finally {
      setOcupado(false);
      if (fileRef.current) fileRef.current.value = "";
    }
  }

  async function handleConfirmar() {
    if (!guias.length) return;
    setOcupado(true);
    try {
      await confirmarAssociacaoRetencoes(guias);
      setBanner({ tipo: "ok", texto: "Guias associadas às retenções e lançadas no Contas a Pagar com sucesso!" });
      setGuias([]);
      queryClient.invalidateQueries({ queryKey: ["titulos", tenantId] });
    } catch (err) {
      setBanner({ tipo: "erro", texto: err instanceof Error ? err.message : "Erro ao confirmar associação." });
    } finally {
      setOcupado(false);
    }
  }

  return (
    <div className="space-y-4">
      <div className="bg-white rounded-xl border border-slate-200 p-5 shadow-xs flex flex-wrap items-center justify-between gap-4">
        <div>
          <h2 className="text-sm font-bold text-slate-900">Associação Automática de Guias de Retenção</h2>
          <p className="text-xs text-slate-500 mt-0.5">
            Envie PDFs de DARF (1708/5952), DAM ISS, INSS ou IBS/CBS para cruzar automaticamente com as retenções das NFS-e.
          </p>
        </div>

        <div className="flex items-center gap-2">
          <input
            ref={fileRef}
            type="file"
            multiple
            accept=".pdf"
            className="hidden"
            onChange={(e) => handleAnalisar(e.target.files)}
          />
          <button
            type="button"
            disabled={ocupado}
            onClick={() => fileRef.current?.click()}
            className="inline-flex items-center gap-1.5 px-4 py-2 rounded-lg bg-emerald-600 hover:bg-emerald-700 disabled:opacity-50 text-white text-xs font-semibold cursor-pointer"
          >
            <FileUp className="w-3.5 h-3.5" />
            {ocupado ? "Processando..." : "Enviar PDFs de Guias"}
          </button>

          {guias.length > 0 && (
            <button
              type="button"
              disabled={ocupado}
              onClick={handleConfirmar}
              className="inline-flex items-center gap-1.5 px-4 py-2 rounded-lg bg-slate-900 hover:bg-slate-800 text-white text-xs font-semibold cursor-pointer"
            >
              <ShieldCheck className="w-3.5 h-3.5 text-emerald-400" />
              Confirmar e Lançar no CP ({guias.length})
            </button>
          )}
        </div>
      </div>

      {banner && (
        <div
          className={`rounded-xl border px-4 py-3 text-xs font-semibold ${
            banner.tipo === "ok"
              ? "bg-emerald-50 border-emerald-200 text-emerald-800"
              : banner.tipo === "erro"
                ? "bg-red-50 border-red-200 text-red-700"
                : "bg-blue-50 border-blue-200 text-blue-800"
          }`}
        >
          {banner.texto}
        </div>
      )}

      {guias.length === 0 ? (
        <div className="bg-white rounded-xl border border-dashed border-slate-300 p-12 text-center text-sm text-slate-500">
          Clique em <strong>Enviar PDFs de Guias</strong> para iniciar o cruzamento automático.
          {totalAbertas !== null && (
            <div className="mt-1 text-xs text-slate-400">Retenções em aberto no workspace: {totalAbertas}</div>
          )}
        </div>
      ) : (
        <div className="bg-white rounded-xl border border-slate-200 shadow-xs overflow-hidden">
          <table className="w-full text-left border-collapse">
            <thead>
              <tr className="bg-slate-50 border-b border-slate-200 text-[11px] font-semibold uppercase text-slate-500">
                <th className="px-4 py-3">Arquivo / Tributo</th>
                <th className="px-4 py-3">Vencimento</th>
                <th className="px-4 py-3 text-right">Valor Guia</th>
                <th className="px-4 py-3">Match com Retenções</th>
                <th className="px-4 py-3">Status</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-slate-100 text-xs">
              {guias.map((g, idx) => (
                <tr key={idx}>
                  <td className="px-4 py-3">
                    <div className="font-semibold text-slate-900">{g.tipo_tributo || "Guia"} {g.codigo_receita || ""}</div>
                    <div className="text-[11px] text-slate-500">{g.nome_arquivo}</div>
                  </td>
                  <td className="px-4 py-3 tabular-nums">{formatDateBR(g.vencimento)}</td>
                  <td className="px-4 py-3 text-right font-bold tabular-nums">{formatBRL(g.valor_guia)}</td>
                  <td className="px-4 py-3 text-slate-600">
                    {(g.retencoes_vinculadas?.length || 0)} retenção(ões) vinculada(s)
                  </td>
                  <td className="px-4 py-3">
                    <span
                      className={`inline-flex items-center gap-1 rounded-full px-2.5 py-0.5 text-[11px] font-semibold border ${
                        g.status_match === "EXATO"
                          ? "bg-emerald-50 border-emerald-200 text-emerald-700"
                          : "bg-amber-50 border-amber-200 text-amber-700"
                      }`}
                    >
                      {g.status_match === "EXATO" && <CheckCircle2 className="w-3 h-3" />}
                      {g.status_match}
                    </span>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
    </div>
  );
}
