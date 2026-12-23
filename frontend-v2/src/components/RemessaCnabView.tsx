import { useMemo, useRef, useState } from "react";
import { useQuery } from "@tanstack/react-query";
import {
  AlertTriangle,
  CheckCircle2,
  Download,
  FileSearch,
  FileSpreadsheet,
  Landmark,
  Plus,
  RefreshCw,
  Upload,
  Users,
  X,
} from "lucide-react";
import {
  baixarArquivoRemessa,
  conferirPdfItau,
  fetchContasBancarias,
  importarFavorecidosItau,
  importarRetornoCnab240,
  previewRemessaCnab,
} from "../lib/api";
import { formatBRL, formatDateBR, todayISO } from "../lib/format";

function isLoteFolha(tipoLote?: string, rotulo?: string): boolean {
  const txt = `${tipoLote || ""} ${rotulo || ""}`.toUpperCase();
  return /SALARIO|FOLHA|CREDITO_CONTA_SALARIO|RH|PESSOAL|COLAB/.test(txt);
}

export function RemessaCnabView({
  tenantId,
  onNavigate,
}: {
  tenantId: string;
  onNavigate?: (tab: string) => void;
}) {
  const pdfItauRef = useRef<HTMLInputElement | null>(null);
  const retornoRef = useRef<HTMLInputElement | null>(null);
  const contasFileRef = useRef<HTMLInputElement | null>(null);

  const [dataPgto, setDataPgto] = useState(todayISO());
  const [todosPendentes, setTodosPendentes] = useState(false);
  const [contaId, setContaId] = useState("");
  const [escopoFolha, setEscopoFolha] = useState<"TODOS" | "FOLHA" | "FORNECEDORES">("TODOS");
  const [tipoFiltro, setTipoFiltro] = useState("TODOS");
  const [finalidadeItau, setFinalidadeItau] = useState(0);
  const [desmarcados, setDesmarcados] = useState<Set<string>>(new Set());
  const [msg, setMsg] = useState<{ tipo: "ok" | "erro"; texto: string } | null>(null);
  const [gerando, setGerando] = useState(false);
  const [confItau, setConfItau] = useState<Awaited<ReturnType<typeof conferirPdfItau>> | null>(null);

  // Modal Importar Contas Itaú (Colar CSV ou Subir Arquivo)
  const [modalContasOpen, setModalContasOpen] = useState(false);
  const [textoContas, setTextoContas] = useState("");
  const [importandoContas, setImportandoContas] = useState(false);

  const { data: contas = [] } = useQuery({
    queryKey: ["contas-bancarias", tenantId],
    queryFn: fetchContasBancarias,
    staleTime: 60_000,
  });

  const contaSelecionada = contaId || contas[0]?.id || undefined;

  const { data: preview, isLoading, isFetching, refetch } = useQuery({
    queryKey: ["remessa-preview", tenantId, contaSelecionada, dataPgto, todosPendentes],
    queryFn: () =>
      previewRemessaCnab({
        conta_bancaria_id: contaSelecionada,
        data_pagamento: dataPgto,
        todos_pendentes: todosPendentes,
      }),
  });

  const validosFiltrados = useMemo(() => {
    const lista = preview?.validos || [];
    return lista.filter((v) => {
      const ehFolha = isLoteFolha(v.tipo_lote, v.rotulo_lote);
      if (escopoFolha === "FOLHA" && !ehFolha) return false;
      if (escopoFolha === "FORNECEDORES" && ehFolha) return false;
      if (tipoFiltro !== "TODOS" && v.tipo_lote !== tipoFiltro) return false;
      return true;
    });
  }, [preview, escopoFolha, tipoFiltro]);

  const selecionadosParaRemessa = useMemo(
    () => validosFiltrados.filter((v) => !desmarcados.has(v.id)),
    [validosFiltrados, desmarcados]
  );

  const valorSelecionado = useMemo(
    () => selecionadosParaRemessa.reduce((acc, v) => acc + Number(v.valor || 0), 0),
    [selecionadosParaRemessa]
  );

  const todosMarcados =
    validosFiltrados.length > 0 && validosFiltrados.every((v) => !desmarcados.has(v.id));

  function toggleLinha(id: string) {
    setDesmarcados((prev) => {
      const next = new Set(prev);
      if (next.has(id)) next.delete(id);
      else next.add(id);
      return next;
    });
  }

  function toggleTodos() {
    if (todosMarcados) {
      setDesmarcados((prev) => {
        const next = new Set(prev);
        for (const v of validosFiltrados) next.add(v.id);
        return next;
      });
    } else {
      setDesmarcados((prev) => {
        const next = new Set(prev);
        for (const v of validosFiltrados) next.delete(v.id);
        return next;
      });
    }
  }

  async function handleBaixar(tipo: "rem" | "xlsx") {
    if (!selecionadosParaRemessa.length) return;
    setMsg(null);
    setGerando(true);
    try {
      const payload = {
        conta_bancaria_id: contaSelecionada,
        data_pagamento: dataPgto,
        todos_pendentes: todosPendentes,
        titulo_ids: selecionadosParaRemessa.map((v) => v.id),
        finalidade_itau: finalidadeItau,
      };
      if (tipo === "rem") {
        await baixarArquivoRemessa("/api/v2/erp/remessa/gerar", payload, `remessa_${dataPgto}.rem`);
        setMsg({ tipo: "ok", texto: `Arquivo CNAB 240 (.REM) gerado com ${selecionadosParaRemessa.length} pagamento(s).` });
      } else {
        await baixarArquivoRemessa("/api/v2/erp/remessa/itau-planilha-salarios", payload, `itau_rh_${dataPgto}.xlsx`);
        setMsg({ tipo: "ok", texto: `Planilha Itaú RH (.xlsx) gerada com ${selecionadosParaRemessa.length} pagamento(s).` });
      }
    } catch (err) {
      setMsg({ tipo: "erro", texto: err instanceof Error ? err.message : "Erro ao gerar arquivo." });
    } finally {
      setGerando(false);
    }
  }

  async function handleImportarContas(file: File) {
    setImportandoContas(true);
    setMsg(null);
    try {
      const res = await importarFavorecidosItau(file);
      const qtd = (res.importados || 0) + (res.atualizados || 0);
      setMsg({
        tipo: "ok",
        texto:
          res.mensagem ||
          `Contas Itaú importadas com sucesso! ${res.importados || 0} nova(s), ${res.atualizados || 0} atualizada(s) (${qtd} total).`,
      });
      setModalContasOpen(false);
      setTextoContas("");
      await refetch();
    } catch (err) {
      setMsg({ tipo: "erro", texto: err instanceof Error ? err.message : "Erro ao importar contas Itaú." });
    } finally {
      setImportandoContas(false);
    }
  }

  const qtdFolha = (preview?.validos || []).filter((v) => isLoteFolha(v.tipo_lote, v.rotulo_lote)).length;
  const qtdForn = (preview?.validos || []).length - qtdFolha;

  return (
    <div className="space-y-4">
      <div className="bg-white rounded-xl border border-slate-200 p-4 shadow-xs space-y-3">
        <div className="flex flex-wrap items-end justify-between gap-3">
          <div className="flex flex-wrap items-end gap-3">
            <div>
              <label className="block text-[11px] font-semibold uppercase text-slate-500 mb-1">
                Conta Bancária Pagadora
              </label>
              <div className="flex items-center gap-1.5">
                <Landmark className="w-4 h-4 text-emerald-600" />
                <select
                  value={contaSelecionada || ""}
                  onChange={(e) => setContaId(e.target.value)}
                  className="text-xs font-semibold rounded-lg border border-slate-300 px-3 py-2 bg-white min-w-60"
                >
                  {contas.length === 0 && <option value="">Conta padrão (configurada)</option>}
                  {contas.map((c) => (
                    <option key={c.id} value={c.id}>
                      {c.banco_codigo} - {c.banco_nome} | Ag {c.agencia} Cc {c.conta}-{c.dac}
                    </option>
                  ))}
                </select>
              </div>
            </div>

            <div>
              <label className="block text-[11px] font-semibold uppercase text-slate-500 mb-1">
                Data do Pagamento
              </label>
              <input
                type="date"
                value={dataPgto}
                onChange={(e) => setDataPgto(e.target.value)}
                className="text-xs rounded-lg border border-slate-300 px-3 py-2"
              />
            </div>

            <label className="inline-flex items-center gap-2 text-xs font-semibold text-slate-700 pb-2 cursor-pointer">
              <input
                type="checkbox"
                checked={todosPendentes}
                onChange={(e) => setTodosPendentes(e.target.checked)}
                className="rounded border-slate-300 text-emerald-600"
              />
              Todos os pendentes
            </label>
          </div>

          <div className="flex flex-wrap items-center gap-2">
            {onNavigate && (
              <button
                type="button"
                onClick={() => onNavigate("pessoal")}
                className="inline-flex items-center gap-1.5 px-3 py-2 rounded-lg border border-slate-300 bg-white hover:bg-slate-50 text-xs font-semibold text-slate-700 cursor-pointer"
              >
                <Plus className="w-3.5 h-3.5 text-emerald-600" />
                Lançar Folha DP
              </button>
            )}

            <button
              type="button"
              onClick={() => setModalContasOpen(true)}
              className="inline-flex items-center gap-1.5 px-3 py-2 rounded-lg border border-emerald-300 bg-emerald-50 hover:bg-emerald-100 text-xs font-semibold text-emerald-800 cursor-pointer"
            >
              <Users className="w-3.5 h-3.5" />
              Importar Contas Itaú
            </button>

            <select
              value={finalidadeItau}
              onChange={(e) => setFinalidadeItau(Number(e.target.value))}
              className="text-xs rounded-lg border border-slate-300 px-2.5 py-2 bg-white"
            >
              <option value={0}>Finalidade Itaú: Automática</option>
              <option value={4}>4 - Salário</option>
              <option value={6}>6 - 13º Salário</option>
              <option value={11}>11 - Férias</option>
              <option value={14}>14 - Bonificação / Extras</option>
              <option value={15}>15 - Rescisão</option>
            </select>

            <button
              type="button"
              onClick={() => refetch()}
              disabled={isFetching}
              className="inline-flex items-center gap-1.5 px-3 py-2 rounded-lg border border-slate-300 bg-white hover:bg-slate-50 text-xs font-semibold text-slate-700 cursor-pointer"
            >
              <RefreshCw className={`w-3.5 h-3.5 ${isFetching ? "animate-spin" : ""}`} />
              Conferir
            </button>

            <input
              ref={retornoRef}
              type="file"
              accept=".ret,.txt,.cnab"
              className="hidden"
              onChange={async (e) => {
                const f = e.target.files?.[0];
                if (!f) return;
                setGerando(true);
                setMsg(null);
                try {
                  const res = await importarRetornoCnab240(f, true);
                  setMsg({
                    tipo: res.resumo.qtd_rejeitados > 0 ? "erro" : "ok",
                    texto: `Retorno CNAB 240 processado: ${res.resumo.qtd_baixados} baixado(s) (${formatBRL(res.resumo.total_baixado)}), ${res.resumo.qtd_agendados} agendado(s), ${res.resumo.qtd_rejeitados} rejeitado(s).`,
                  });
                  await refetch();
                } catch (err) {
                  setMsg({ tipo: "erro", texto: err instanceof Error ? err.message : "Erro ao processar Retorno CNAB 240." });
                } finally {
                  setGerando(false);
                  if (retornoRef.current) retornoRef.current.value = "";
                }
              }}
            />
            <button
              type="button"
              onClick={() => retornoRef.current?.click()}
              disabled={gerando}
              className="inline-flex items-center gap-1.5 px-3 py-2 rounded-lg border border-slate-300 bg-white hover:bg-slate-50 text-xs font-semibold text-slate-700 cursor-pointer"
            >
              <Upload className="w-3.5 h-3.5" />
              Retorno (.RET)
            </button>

            <input
              ref={pdfItauRef}
              type="file"
              accept=".pdf"
              className="hidden"
              onChange={async (e) => {
                const f = e.target.files?.[0];
                if (!f) return;
                setGerando(true);
                setMsg(null);
                try {
                  const res = await conferirPdfItau(f, dataPgto);
                  setConfItau(res);
                  setMsg({
                    tipo: "ok",
                    texto: `PDF Itaú conferido: ${res.resumo.qtd_batidos} batido(s) (${formatBRL(res.resumo.total_batidos)}), ${res.resumo.qtd_so_itau} só no Itaú, ${res.resumo.qtd_so_sistema} só no sistema.`,
                  });
                } catch (err) {
                  setMsg({ tipo: "erro", texto: err instanceof Error ? err.message : "Erro ao conferir PDF Itaú." });
                } finally {
                  setGerando(false);
                  if (pdfItauRef.current) pdfItauRef.current.value = "";
                }
              }}
            />
            <button
              type="button"
              disabled={gerando}
              onClick={() => pdfItauRef.current?.click()}
              className="inline-flex items-center gap-1.5 px-3 py-2 rounded-lg bg-teal-700 hover:bg-teal-800 disabled:opacity-50 text-white text-xs font-semibold cursor-pointer"
            >
              <FileSearch className="w-3.5 h-3.5" />
              PDF Itaú
            </button>

            <button
              type="button"
              disabled={gerando || !selecionadosParaRemessa.length}
              onClick={() => handleBaixar("xlsx")}
              className="inline-flex items-center gap-1.5 px-3 py-2 rounded-lg bg-slate-800 hover:bg-slate-900 disabled:opacity-50 text-white text-xs font-semibold cursor-pointer"
            >
              <FileSpreadsheet className="w-3.5 h-3.5" />
              Itaú RH (.xlsx)
            </button>

            <button
              type="button"
              disabled={gerando || !selecionadosParaRemessa.length}
              onClick={() => handleBaixar("rem")}
              className="inline-flex items-center gap-1.5 px-3.5 py-2 rounded-lg bg-emerald-600 hover:bg-emerald-700 disabled:opacity-50 text-white text-xs font-semibold cursor-pointer"
            >
              <Download className="w-3.5 h-3.5" />
              Gerar .REM ({selecionadosParaRemessa.length})
            </button>
          </div>
        </div>

        {/* Filtro Rápido: Folha vs Fornecedores + Lotes */}
        <div className="flex flex-wrap items-center justify-between gap-2 pt-2 border-t border-slate-100">
          <div className="inline-flex items-center gap-1 bg-slate-100 p-1 rounded-lg">
            <button
              type="button"
              onClick={() => {
                setEscopoFolha("TODOS");
                setTipoFiltro("TODOS");
              }}
              className={`px-3 py-1 rounded-md text-xs font-semibold cursor-pointer ${
                escopoFolha === "TODOS" ? "bg-slate-900 text-white" : "text-slate-600 hover:text-slate-900"
              }`}
            >
              Todos ({preview?.totais.qtd_validos || 0})
            </button>
            <button
              type="button"
              onClick={() => {
                setEscopoFolha("FOLHA");
                setTipoFiltro("TODOS");
              }}
              className={`px-3 py-1 rounded-md text-xs font-semibold cursor-pointer ${
                escopoFolha === "FOLHA" ? "bg-emerald-600 text-white" : "text-slate-600 hover:text-slate-900"
              }`}
            >
              Somente Folha / Salários ({qtdFolha})
            </button>
            <button
              type="button"
              onClick={() => {
                setEscopoFolha("FORNECEDORES");
                setTipoFiltro("TODOS");
              }}
              className={`px-3 py-1 rounded-md text-xs font-semibold cursor-pointer ${
                escopoFolha === "FORNECEDORES" ? "bg-emerald-600 text-white" : "text-slate-600 hover:text-slate-900"
              }`}
            >
              Fornecedores / Não-Folha ({qtdForn})
            </button>
          </div>

          <div className="flex flex-wrap items-center gap-1.5">
            {(preview?.lotes || []).map((l) => (
              <button
                key={l.tipo}
                type="button"
                onClick={() => setTipoFiltro(tipoFiltro === l.tipo ? "TODOS" : l.tipo)}
                className={`px-2.5 py-1 rounded-full text-[11px] font-semibold cursor-pointer ${
                  tipoFiltro === l.tipo ? "bg-emerald-600 text-white" : "bg-slate-100 text-slate-600 hover:bg-slate-200"
                }`}
              >
                {l.rotulo} ({l.qtd}) • {formatBRL(l.valor)}
              </button>
            ))}
          </div>
        </div>
      </div>

      {msg && (
        <div
          className={`rounded-xl border px-4 py-3 text-xs font-semibold ${
            msg.tipo === "ok"
              ? "bg-emerald-50 border-emerald-200 text-emerald-800"
              : "bg-red-50 border-red-200 text-red-700"
          }`}
        >
          {msg.texto}
        </div>
      )}

      {confItau && (
        <div className="bg-white rounded-xl border border-teal-200 p-4 shadow-xs space-y-3 text-xs">
          <div className="flex items-center justify-between">
            <span className="font-bold text-teal-800 flex items-center gap-1.5">
              <CheckCircle2 className="w-4 h-4" />
              Conferência PDF Itaú vs Sistema
            </span>
            <button
              type="button"
              onClick={() => setConfItau(null)}
              className="text-slate-400 hover:text-slate-700 cursor-pointer"
            >
              Fechar
            </button>
          </div>
          <div className="grid grid-cols-1 sm:grid-cols-3 gap-3">
            <div className="rounded-lg bg-emerald-50 border border-emerald-200 p-3">
              <div className="text-[11px] font-semibold text-emerald-700 uppercase">Batidos (OK)</div>
              <div className="text-base font-bold text-emerald-800 tabular-nums">{formatBRL(confItau.resumo.total_batidos)}</div>
              <div className="text-[11px] text-slate-500">{confItau.resumo.qtd_batidos} título(s)</div>
            </div>
            <div className="rounded-lg bg-amber-50 border border-amber-200 p-3">
              <div className="text-[11px] font-semibold text-amber-700 uppercase">Só no PDF Itaú</div>
              <div className="text-base font-bold text-amber-800 tabular-nums">{formatBRL(confItau.resumo.total_so_itau)}</div>
              <div className="text-[11px] text-slate-500">{confItau.resumo.qtd_so_itau} item(ns)</div>
            </div>
            <div className="rounded-lg bg-red-50 border border-red-200 p-3">
              <div className="text-[11px] font-semibold text-red-700 uppercase">Só no Sistema</div>
              <div className="text-base font-bold text-red-800 tabular-nums">{formatBRL(confItau.resumo.total_so_sistema)}</div>
              <div className="text-[11px] text-slate-500">{confItau.resumo.qtd_so_sistema} título(s)</div>
            </div>
          </div>
        </div>
      )}

      {(preview?.rejeitados?.length || 0) > 0 && (
        <details className="bg-amber-50 border border-amber-200 rounded-xl px-4 py-3 text-xs text-amber-900">
          <summary className="font-semibold cursor-pointer flex items-center gap-2">
            <AlertTriangle className="w-4 h-4 text-amber-600" />
            Títulos ignorados nesta remessa ({preview?.rejeitados.length}) — clique para ver o motivo
          </summary>
          <ul className="mt-2 space-y-1 pl-6 list-disc">
            {preview?.rejeitados.slice(0, 50).map((r, i) => (
              <li key={i}>
                <strong>{r.fornecedor || "Sem favorecido"}</strong> (Doc {r.numero_doc || "—"} • {formatBRL(Number(r.valor || 0))}) — {r.motivo}
              </li>
            ))}
          </ul>
        </details>
      )}

      <div className="bg-white rounded-xl border border-slate-200 shadow-xs overflow-hidden">
        {isLoading ? (
          <div className="p-10 text-center text-sm text-slate-500">Conferindo títulos elegíveis para CNAB 240...</div>
        ) : validosFiltrados.length === 0 ? (
          <div className="p-10 text-center text-sm text-slate-500">
            Nenhum título válido para esta data/filtro. Marque "Todos os pendentes" ou ajuste o filtro Folha / Fornecedores.
          </div>
        ) : (
          <div className="overflow-x-auto">
            <table className="w-full text-left border-collapse">
              <thead>
                <tr className="bg-slate-50 border-b border-slate-200 text-[11px] font-semibold uppercase text-slate-500">
                  <th className="px-3 py-3 w-8">
                    <input
                      type="checkbox"
                      checked={todosMarcados}
                      onChange={toggleTodos}
                      className="rounded border-slate-300 text-emerald-600"
                    />
                  </th>
                  <th className="px-4 py-3">Vencimento</th>
                  <th className="px-4 py-3">Doc</th>
                  <th className="px-4 py-3">Favorecido / Filial</th>
                  <th className="px-4 py-3">Tipo Lote / Identificador</th>
                  <th className="px-4 py-3 text-right">Valor</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-slate-100 text-xs">
                {validosFiltrados.map((v) => {
                  const marcado = !desmarcados.has(v.id);
                  return (
                    <tr
                      key={v.id}
                      onClick={() => toggleLinha(v.id)}
                      className={`hover:bg-slate-50/80 cursor-pointer ${!marcado ? "opacity-45" : ""}`}
                    >
                      <td className="px-3 py-2.5" onClick={(e) => e.stopPropagation()}>
                        <input
                          type="checkbox"
                          checked={marcado}
                          onChange={() => toggleLinha(v.id)}
                          className="rounded border-slate-300 text-emerald-600"
                        />
                      </td>
                      <td className="px-4 py-2.5 tabular-nums">{formatDateBR(v.dt_vencimento)}</td>
                      <td className="px-4 py-2.5 font-semibold text-emerald-700">{v.numero_doc}</td>
                      <td className="px-4 py-2.5">
                        <div className="font-semibold text-slate-900">{v.fornecedor}</div>
                        {v.filial && <div className="text-[11px] text-slate-500">{v.filial}</div>}
                      </td>
                      <td className="px-4 py-2.5">
                        <span className="inline-block rounded bg-blue-50 text-blue-700 px-2 py-0.5 text-[10px] font-semibold mr-1.5">
                          {v.rotulo_lote}
                        </span>
                        <span className="font-mono text-[11px] text-slate-500">{v.identificador_pgto}</span>
                      </td>
                      <td className="px-4 py-2.5 text-right font-bold tabular-nums">{formatBRL(v.valor)}</td>
                    </tr>
                  );
                })}
              </tbody>
              <tfoot>
                <tr className="bg-slate-50 border-t border-slate-200 text-xs font-bold">
                  <td colSpan={5} className="px-4 py-3 text-right text-slate-500 uppercase">
                    Total Selecionado ({selecionadosParaRemessa.length} de {validosFiltrados.length} pagamento(s))
                  </td>
                  <td className="px-4 py-3 text-right text-emerald-700 tabular-nums">{formatBRL(valorSelecionado)}</td>
                </tr>
              </tfoot>
            </table>
          </div>
        )}
      </div>

      {/* Modal Importar Contas Itaú (Colar CSV ou Subir Arquivo) */}
      {modalContasOpen && (
        <div className="fixed inset-0 z-50 bg-slate-950/60 backdrop-blur-xs flex items-center justify-center p-4">
          <div className="w-full max-w-2xl bg-white rounded-2xl shadow-2xl border border-slate-200 overflow-hidden">
            <div className="bg-slate-900 px-5 py-3.5 flex items-center justify-between text-white">
              <div className="flex items-center gap-2">
                <Users className="w-4 h-4 text-emerald-400" />
                <div>
                  <h3 className="text-sm font-bold">Importar Contas Bancárias Itaú (Colaboradores / Favorecidos)</h3>
                  <p className="text-[11px] text-slate-400">
                    Aceita lista colada (Agência,Conta,DAC,Nome,CPF) ou arquivo .csv / .xlsx / .xls / .pdf / .zip
                  </p>
                </div>
              </div>
              <button
                type="button"
                onClick={() => setModalContasOpen(false)}
                className="p-1.5 rounded-lg text-slate-400 hover:text-white hover:bg-slate-800 cursor-pointer"
              >
                <X className="w-4 h-4" />
              </button>
            </div>

            <div className="p-5 space-y-4">
              <div className="flex items-center justify-between gap-2 bg-slate-50 border border-slate-200 rounded-xl p-3">
                <span className="text-xs text-slate-600">Ou selecione a planilha / CSV / PDF do Itaú:</span>
                <input
                  ref={contasFileRef}
                  type="file"
                  accept=".csv,.txt,.xlsx,.xls,.pdf,.zip"
                  className="hidden"
                  onChange={(e) => {
                    const f = e.target.files?.[0];
                    if (f) handleImportarContas(f);
                    if (contasFileRef.current) contasFileRef.current.value = "";
                  }}
                />
                <button
                  type="button"
                  disabled={importandoContas}
                  onClick={() => contasFileRef.current?.click()}
                  className="inline-flex items-center gap-1.5 px-3 py-1.5 rounded-lg bg-slate-900 hover:bg-slate-800 text-white text-xs font-semibold cursor-pointer"
                >
                  <Upload className="w-3.5 h-3.5" />
                  Subir Arquivo
                </button>
              </div>

              <div>
                <label className="block text-[11px] font-semibold uppercase text-slate-600 mb-1">
                  Colar lista (Agência,Conta,DAC,Nome,CPF)
                </label>
                <textarea
                  rows={8}
                  value={textoContas}
                  onChange={(e) => setTextoContas(e.target.value)}
                  placeholder={"334.0,81270.0,8.0,Ana Cristina Dos Santos De Menezes,922.082.905-34\n..."}
                  className="w-full rounded-xl border border-slate-300 px-3 py-2 text-xs font-mono"
                />
              </div>

              <div className="flex items-center justify-end gap-2">
                <button
                  type="button"
                  onClick={() => setModalContasOpen(false)}
                  className="px-3.5 py-2 rounded-lg border border-slate-300 text-xs font-semibold text-slate-700 hover:bg-slate-50 cursor-pointer"
                >
                  Cancelar
                </button>
                <button
                  type="button"
                  disabled={importandoContas || !textoContas.trim()}
                  onClick={() => {
                    const f = new File([textoContas.trim()], "contas_itau.csv", { type: "text/csv" });
                    handleImportarContas(f);
                  }}
                  className="inline-flex items-center gap-1.5 px-4 py-2 rounded-lg bg-emerald-600 hover:bg-emerald-700 disabled:opacity-50 text-white text-xs font-semibold cursor-pointer"
                >
                  <CheckCircle2 className="w-3.5 h-3.5" />
                  {importandoContas ? "Importando..." : "Importar Lista Agora"}
                </button>
              </div>
            </div>
          </div>
        </div>
      )}
    </div>
  );
}
