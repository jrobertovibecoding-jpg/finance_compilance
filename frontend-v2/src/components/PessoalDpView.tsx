import { useRef, useState } from "react";
import { useQueryClient } from "@tanstack/react-query";
import { CheckCircle2, FileUp, Save, Users } from "lucide-react";
import { gravarLotesFolhaDp, parseFolhaDpArquivo } from "../lib/api";
import { formatBRL, formatDateBR } from "../lib/format";
import type { FolhaDpLote } from "../types/api";

export function PessoalDpView({ tenantId }: { tenantId: string }) {
  const queryClient = useQueryClient();
  const fileRef = useRef<HTMLInputElement | null>(null);
  const [lotes, setLotes] = useState<FolhaDpLote[]>([]);
  const [ocupado, setOcupado] = useState(false);
  const [banner, setBanner] = useState<{ tipo: "ok" | "erro" | "info"; texto: string } | null>(null);

  async function handleUpload(files: FileList | null) {
    if (!files || !files[0]) return;
    setOcupado(true);
    setBanner({ tipo: "info", texto: `Lendo pacote de folha DP (${files[0].name})...` });
    try {
      const parsed = await parseFolhaDpArquivo(files[0]);
      setLotes(parsed);
      setBanner({ tipo: "ok", texto: `${parsed.length} lote(s) extraído(s) com sucesso. Confira e grave no Contas a Pagar.` });
    } catch (err) {
      setBanner({ tipo: "erro", texto: err instanceof Error ? err.message : "Erro ao processar folha DP." });
    } finally {
      setOcupado(false);
      if (fileRef.current) fileRef.current.value = "";
    }
  }

  async function handleGravar() {
    if (!lotes.length) return;
    setOcupado(true);
    try {
      await gravarLotesFolhaDp(lotes);
      setBanner({ tipo: "ok", texto: `${lotes.length} lote(s) gravado(s) no Contas a Pagar com sucesso!` });
      setLotes([]);
      queryClient.invalidateQueries({ queryKey: ["titulos", tenantId] });
    } catch (err) {
      setBanner({ tipo: "erro", texto: err instanceof Error ? err.message : "Erro ao gravar lotes." });
    } finally {
      setOcupado(false);
    }
  }

  return (
    <div className="space-y-4">
      <div className="bg-white rounded-xl border border-slate-200 p-5 shadow-xs flex flex-wrap items-center justify-between gap-4">
        <div>
          <h2 className="text-sm font-bold text-slate-900">Importador Inteligente de Folha DP (Salários, 13º, Férias e Exames)</h2>
          <p className="text-xs text-slate-500 mt-0.5">
            Envie o PDF ou .ZIP da contabilidade para extrair os colaboradores, validar conta bancária Itaú e gerar os lotes no CP.
          </p>
        </div>

        <div className="flex items-center gap-2">
          <input
            ref={fileRef}
            type="file"
            accept=".pdf,.zip"
            className="hidden"
            onChange={(e) => handleUpload(e.target.files)}
          />
          <button
            type="button"
            disabled={ocupado}
            onClick={() => fileRef.current?.click()}
            className="inline-flex items-center gap-1.5 px-4 py-2 rounded-lg bg-emerald-600 hover:bg-emerald-700 disabled:opacity-50 text-white text-xs font-semibold cursor-pointer"
          >
            <FileUp className="w-3.5 h-3.5" />
            {ocupado ? "Processando..." : "Carregar PDF / .ZIP do DP"}
          </button>

          {lotes.length > 0 && (
            <button
              type="button"
              disabled={ocupado}
              onClick={handleGravar}
              className="inline-flex items-center gap-1.5 px-4 py-2 rounded-lg bg-slate-900 hover:bg-slate-800 text-white text-xs font-semibold cursor-pointer"
            >
              <Save className="w-3.5 h-3.5 text-emerald-400" />
              Gravar Lotes no CP ({lotes.length})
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

      {lotes.length === 0 ? (
        <div className="bg-white rounded-xl border border-dashed border-slate-300 p-12 text-center text-sm text-slate-500">
          Envie um PDF ou .ZIP da folha de pagamento para conferência automática antes de gravar.
        </div>
      ) : (
        <div className="space-y-3">
          {lotes.map((lote, idx) => (
            <div key={idx} className="bg-white rounded-xl border border-slate-200 p-4 shadow-xs space-y-2.5">
              <div className="flex flex-wrap items-center justify-between gap-2">
                <div>
                  <div className="text-sm font-bold text-slate-900">{lote.titulo || lote.favorecido}</div>
                  <div className="text-xs text-slate-500">
                    Vencimento: {formatDateBR(lote.vencimento)} • {lote.forma_pgto || "Folha C/C"} •{" "}
                    <span className="text-emerald-700 font-semibold">
                      {lote.qtd_com_conta || 0}/{lote.qtd_total || lote.colaboradores.length} com conta bancária
                    </span>
                  </div>
                </div>
                <div className="text-base font-bold text-emerald-700 tabular-nums">{formatBRL(lote.valor_total)}</div>
              </div>

              {lote.colaboradores.length > 0 && (
                <div className="border-t border-slate-100 pt-2 grid grid-cols-1 md:grid-cols-2 gap-1.5 text-xs">
                  {lote.colaboradores.map((c, ci) => (
                    <div key={ci} className="flex items-center justify-between bg-slate-50 rounded-lg px-3 py-1.5">
                      <div className="flex items-center gap-2 min-w-0">
                        {c.conta_ok ? (
                          <CheckCircle2 className="w-3.5 h-3.5 text-emerald-600 shrink-0" />
                        ) : (
                          <Users className="w-3.5 h-3.5 text-amber-500 shrink-0" />
                        )}
                        <span className="truncate font-medium text-slate-800">{c.nome}</span>
                      </div>
                      <span className="font-bold tabular-nums text-slate-900 ml-2">{formatBRL(c.valor)}</span>
                    </div>
                  ))}
                </div>
              )}
            </div>
          ))}
        </div>
      )}
    </div>
  );
}
