import { useRef, useState } from "react";
import { useQueryClient } from "@tanstack/react-query";
import { CalendarDays, CheckCircle2, FileUp, Save, Users } from "lucide-react";
import {
  gravarDomingosFeriados,
  gravarLotesFolhaDp,
  parseDomingosFeriados,
  parseFolhaDpArquivo,
} from "../lib/api";
import { formatBRL, formatDateBR, todayISO } from "../lib/format";
import type { FolhaDpLote } from "../types/api";

interface ColabDomingo {
  nome: string;
  cpf?: string;
  filial: string;
  fornecedor_id?: string;
  forma_pgto?: string;
  pix_chave?: string;
  dados_banco?: string;
  valor: number;
  incluir: boolean;
  conta_ok?: boolean;
  pix_ok?: boolean;
  ja_lancado?: boolean;
}

export function PessoalDpView({ tenantId }: { tenantId: string }) {
  const queryClient = useQueryClient();
  const fileRef = useRef<HTMLInputElement | null>(null);
  const pontoRef = useRef<HTMLInputElement | null>(null);

  const [subTab, setSubTab] = useState<"FOLHA" | "DOMINGOS">("FOLHA");
  const [lotes, setLotes] = useState<FolhaDpLote[]>([]);
  const [ocupado, setOcupado] = useState(false);
  const [banner, setBanner] = useState<{ tipo: "ok" | "erro" | "info"; texto: string } | null>(null);

  // Domingos & Feriados state
  const [tipoDia, setTipoDia] = useState<"DOMINGO" | "FERIADO">("DOMINGO");
  const [textoEmail, setTextoEmail] = useState("");
  const [dataRefDf, setDataRefDf] = useState(todayISO());
  const [vencDf, setVencDf] = useState(todayISO());
  const [colabsDf, setColabsDf] = useState<ColabDomingo[]>([]);

  async function handleUploadFolha(files: FileList | null) {
    if (!files || !files[0]) return;
    setOcupado(true);
    setBanner({ tipo: "info", texto: `Lendo pacote de folha DP (${files[0].name})...` });
    try {
      const parsed = await parseFolhaDpArquivo(files[0]);
      setLotes(parsed);
      setBanner({ tipo: "ok", texto: `${parsed.length} lote(s) extraído(s). Confira e grave no Contas a Pagar.` });
    } catch (err) {
      setBanner({ tipo: "erro", texto: err instanceof Error ? err.message : "Erro ao processar folha DP." });
    } finally {
      setOcupado(false);
      if (fileRef.current) fileRef.current.value = "";
    }
  }

  async function handleGravarFolha() {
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

  async function handleAnalisarDomingos(pdfFile?: File) {
    setOcupado(true);
    setBanner({ tipo: "info", texto: "Extraindo colaboradores e valores de Domingos / Feriados..." });
    try {
      const res = await parseDomingosFeriados({
        file: pdfFile,
        texto_email: textoEmail.trim() || undefined,
        tipo_dia: tipoDia,
      });
      setColabsDf(res.colaboradores || []);
      if (res.data_trabalho) setDataRefDf(res.data_trabalho);
      setBanner({
        tipo: "ok",
        texto: `${res.colaboradores?.length || 0} colaborador(es) encontrado(s) para ${formatDateBR(res.data_trabalho)}. Confira e grave no Contas a Pagar.`,
      });
    } catch (err) {
      setBanner({ tipo: "erro", texto: err instanceof Error ? err.message : "Erro ao analisar Domingos/Feriados." });
    } finally {
      setOcupado(false);
      if (pontoRef.current) pontoRef.current.value = "";
    }
  }

  async function handleGravarDomingos() {
    const ativos = colabsDf.filter((c) => c.incluir && c.valor > 0);
    if (!ativos.length) return;
    setOcupado(true);
    try {
      await gravarDomingosFeriados({
        tipo_dia: tipoDia,
        data_trabalho: dataRefDf,
        vencimento: vencDf,
        colaboradores: colabsDf,
      });
      setBanner({ tipo: "ok", texto: `${ativos.length} lançamento(s) de ${tipoDia} gravado(s) no Contas a Pagar!` });
      setColabsDf([]);
      setTextoEmail("");
      queryClient.invalidateQueries({ queryKey: ["titulos", tenantId] });
    } catch (err) {
      setBanner({ tipo: "erro", texto: err instanceof Error ? err.message : "Erro ao gravar Domingos/Feriados." });
    } finally {
      setOcupado(false);
    }
  }

  return (
    <div className="space-y-4">
      <div className="flex items-center gap-1.5 bg-white border border-slate-200 p-1.5 rounded-xl w-fit shadow-xs">
        <button
          type="button"
          onClick={() => {
            setSubTab("FOLHA");
            setBanner(null);
          }}
          className={`inline-flex items-center gap-1.5 px-3.5 py-2 rounded-lg text-xs font-semibold cursor-pointer ${
            subTab === "FOLHA" ? "bg-emerald-600 text-white" : "text-slate-600 hover:text-slate-900"
          }`}
        >
          <Users className="w-3.5 h-3.5" />
          Folha DP (PDF / .ZIP)
        </button>
        <button
          type="button"
          onClick={() => {
            setSubTab("DOMINGOS");
            setBanner(null);
          }}
          className={`inline-flex items-center gap-1.5 px-3.5 py-2 rounded-lg text-xs font-semibold cursor-pointer ${
            subTab === "DOMINGOS" ? "bg-emerald-600 text-white" : "text-slate-600 hover:text-slate-900"
          }`}
        >
          <CalendarDays className="w-3.5 h-3.5" />
          Domingos & Feriados
        </button>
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

      {subTab === "FOLHA" ? (
        <>
          <div className="bg-white rounded-xl border border-slate-200 p-5 shadow-xs flex flex-wrap items-center justify-between gap-4">
            <div>
              <h2 className="text-sm font-bold text-slate-900">Importador Inteligente de Folha DP</h2>
              <p className="text-xs text-slate-500 mt-0.5">
                Salários, 13º, Férias, Recibos e Exames SOC — com conferência automática de conta Itaú.
              </p>
            </div>
            <div className="flex items-center gap-2">
              <input ref={fileRef} type="file" accept=".pdf,.zip" className="hidden" onChange={(e) => handleUploadFolha(e.target.files)} />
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
                  onClick={handleGravarFolha}
                  className="inline-flex items-center gap-1.5 px-4 py-2 rounded-lg bg-slate-900 hover:bg-slate-800 text-white text-xs font-semibold cursor-pointer"
                >
                  <Save className="w-3.5 h-3.5 text-emerald-400" />
                  Gravar Lotes ({lotes.length})
                </button>
              )}
            </div>
          </div>

          {lotes.length > 0 && (
            <div className="space-y-3">
              {lotes.map((lote, idx) => (
                <div key={idx} className="bg-white rounded-xl border border-slate-200 p-4 shadow-xs space-y-2.5">
                  <div className="flex flex-wrap items-center justify-between gap-2">
                    <div>
                      <div className="text-sm font-bold text-slate-900">{lote.titulo || lote.favorecido}</div>
                      <div className="text-xs text-slate-500 flex flex-wrap items-center gap-2 mt-1">
                        <span>Doc: <strong>{lote.numero_doc}</strong></span>
                        <span>•</span>
                        <label className="inline-flex items-center gap-1">
                          <span>Vencimento:</span>
                          <input
                            type="date"
                            value={lote.vencimento}
                            onChange={(e) =>
                              setLotes((prev) =>
                                prev.map((x, i) => (i === idx ? { ...x, vencimento: e.target.value } : x))
                              )
                            }
                            className="rounded border border-slate-300 px-1.5 py-0.5 text-xs text-slate-800"
                          />
                        </label>
                        <span>•</span>
                        <span className="text-emerald-700 font-semibold">
                          {lote.qtd_com_conta || 0}/{lote.qtd_total || lote.colaboradores.length} com conta bancária
                        </span>
                      </div>
                    </div>
                    <div className="text-base font-bold text-emerald-700 tabular-nums">{formatBRL(lote.valor_total)}</div>
                  </div>
                  <div className="border-t border-slate-100 pt-2 grid grid-cols-1 md:grid-cols-2 gap-1.5 text-xs">
                    {lote.colaboradores.map((c, ci) => (
                      <div key={ci} className="flex items-center justify-between bg-slate-50 rounded-lg px-3 py-1.5">
                        <div className="flex items-center gap-2 min-w-0">
                          {c.conta_ok ? <CheckCircle2 className="w-3.5 h-3.5 text-emerald-600 shrink-0" /> : <Users className="w-3.5 h-3.5 text-amber-500 shrink-0" />}
                          <span className="truncate font-medium text-slate-800">{c.nome}</span>
                        </div>
                        <span className="font-bold tabular-nums text-slate-900 ml-2">{formatBRL(c.valor)}</span>
                      </div>
                    ))}
                  </div>
                </div>
              ))}
            </div>
          )}
        </>
      ) : (
        <div className="space-y-4">
          <div className="bg-white rounded-xl border border-slate-200 p-5 shadow-xs space-y-3">
            <div className="flex flex-wrap items-center justify-between gap-3">
              <div className="flex items-center gap-2">
                <select
                  value={tipoDia}
                  onChange={(e) => setTipoDia(e.target.value as "DOMINGO" | "FERIADO")}
                  className="text-xs font-semibold rounded-lg border border-slate-300 px-3 py-2 bg-white"
                >
                  <option value="DOMINGO">Domingo</option>
                  <option value="FERIADO">Feriado</option>
                </select>
                <input
                  type="date"
                  value={vencDf}
                  onChange={(e) => setVencDf(e.target.value)}
                  className="text-xs rounded-lg border border-slate-300 px-3 py-2"
                />
              </div>

              <div className="flex items-center gap-2">
                <input
                  ref={pontoRef}
                  type="file"
                  accept=".pdf"
                  className="hidden"
                  onChange={(e) => handleAnalisarDomingos(e.target.files?.[0])}
                />
                <button
                  type="button"
                  disabled={ocupado}
                  onClick={() => pontoRef.current?.click()}
                  className="inline-flex items-center gap-1.5 px-3.5 py-2 rounded-lg border border-slate-300 bg-white hover:bg-slate-50 text-xs font-semibold text-slate-700 cursor-pointer"
                >
                  <FileUp className="w-3.5 h-3.5 text-emerald-600" />
                  Enviar PDF Ponto
                </button>
                <button
                  type="button"
                  disabled={ocupado || !textoEmail.trim()}
                  onClick={() => handleAnalisarDomingos()}
                  className="inline-flex items-center gap-1.5 px-4 py-2 rounded-lg bg-emerald-600 hover:bg-emerald-700 disabled:opacity-50 text-white text-xs font-semibold cursor-pointer"
                >
                  Processar Texto
                </button>
              </div>
            </div>

            <textarea
              rows={4}
              value={textoEmail}
              onChange={(e) => setTextoEmail(e.target.value)}
              placeholder="Cole aqui o texto do e-mail ou lista de colaboradores que trabalharam no domingo/feriado..."
              className="w-full rounded-lg border border-slate-300 p-3 text-xs"
            />
          </div>

          {colabsDf.length > 0 && (
            <div className="bg-white rounded-xl border border-slate-200 p-4 shadow-xs space-y-3">
              <div className="flex items-center justify-between">
                <span className="text-xs font-bold text-slate-800">
                  {colabsDf.filter((c) => c.incluir).length} colaborador(es) selecionado(s) • Total:{" "}
                  <span className="text-emerald-700">
                    {formatBRL(colabsDf.filter((c) => c.incluir).reduce((a, c) => a + Number(c.valor || 0), 0))}
                  </span>
                </span>
                <button
                  type="button"
                  disabled={ocupado}
                  onClick={handleGravarDomingos}
                  className="inline-flex items-center gap-1.5 px-4 py-2 rounded-lg bg-slate-900 hover:bg-slate-800 text-white text-xs font-semibold cursor-pointer"
                >
                  <Save className="w-3.5 h-3.5 text-emerald-400" />
                  Gravar no Contas a Pagar
                </button>
              </div>

              <div className="divide-y divide-slate-100 text-xs">
                {colabsDf.map((c, idx) => (
                  <div key={idx} className="py-2 flex items-center justify-between gap-3">
                    <label className="flex items-center gap-2.5 flex-1 cursor-pointer">
                      <input
                        type="checkbox"
                        checked={c.incluir}
                        onChange={(e) =>
                          setColabsDf((prev) =>
                            prev.map((x, i) => (i === idx ? { ...x, incluir: e.target.checked } : x))
                          )
                        }
                        className="rounded border-slate-300"
                      />
                      <div>
                        <div className="font-semibold text-slate-900">
                          {c.nome}
                          {c.ja_lancado && (
                            <span className="ml-1.5 rounded bg-amber-100 text-amber-800 px-1.5 py-0.5 text-[10px]">
                              Já lançado
                            </span>
                          )}
                        </div>
                        <div className="text-[11px] text-slate-500">
                          {c.filial || "Boah - Matriz"} • {c.forma_pgto || "PIX"}
                        </div>
                      </div>
                    </label>
                    <input
                      type="number"
                      step="0.01"
                      value={c.valor}
                      onChange={(e) =>
                        setColabsDf((prev) =>
                          prev.map((x, i) => (i === idx ? { ...x, valor: Number(e.target.value) || 0 } : x))
                        )
                      }
                      className="w-28 rounded-lg border border-slate-300 px-2.5 py-1 text-right font-bold tabular-nums"
                    />
                  </div>
                ))}
              </div>
            </div>
          )}
        </div>
      )}
    </div>
  );
}
