import { useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { CheckCircle2, Download, FileCheck2, RefreshCw, Search, ShieldCheck } from "lucide-react";
import {
  exportarSefazLote,
  fetchSefazDocumentos,
  gravarDocumento,
  manifestarSefazNfe,
  marcarSefazImportados,
  sincronizarSefazDfe,
  type SefazDocumentoItem,
} from "../lib/api";
import { formatBRL, formatDateBR, formatDocBr, todayISO } from "../lib/format";
import { parseXmlFiscal } from "../lib/xmlParser";

export function SefazInboxView({ tenantId }: { tenantId: string }) {
  const queryClient = useQueryClient();
  const [tipoDoc, setTipoDoc] = useState("TODOS");
  const [apenasPendentes, setApenasPendentes] = useState(true);
  const [busca, setBusca] = useState("");
  const [banner, setBanner] = useState<{ tipo: "ok" | "erro"; texto: string } | null>(null);
  const [processandoId, setProcessandoId] = useState<string | null>(null);

  const { data: docs = [], isLoading, isFetching, refetch } = useQuery({
    queryKey: ["sefaz-docs", tenantId, tipoDoc, apenasPendentes, busca],
    queryFn: () => fetchSefazDocumentos({ tipo_doc: tipoDoc, apenas_nao_importados: apenasPendentes, busca }),
    staleTime: 30_000,
  });

  const syncMut = useMutation({
    mutationFn: () => sincronizarSefazDfe(),
    onSuccess: (res) => {
      setBanner({
        tipo: "ok",
        texto: res.mensagem || `SEFAZ sincronizada! ${res.novos ?? 0} novo(s) documento(s) encontrado(s).`,
      });
      queryClient.invalidateQueries({ queryKey: ["sefaz-docs", tenantId] });
    },
    onError: (e) => setBanner({ tipo: "erro", texto: e instanceof Error ? e.message : "Erro ao sincronizar SEFAZ A1." }),
  });

  async function handleManifestar(doc: SefazDocumentoItem, tpEvento: "210210" | "210200" | "210220") {
    setProcessandoId(doc.id);
    setBanner(null);
    try {
      const res = await manifestarSefazNfe(doc.chave_acesso, tpEvento);
      setBanner({
        tipo: "ok",
        texto: res.xMotivo || `Evento ${tpEvento} enviado à SEFAZ para NF ${doc.numero_doc}.`,
      });
      queryClient.invalidateQueries({ queryKey: ["sefaz-docs", tenantId] });
    } catch (e) {
      setBanner({ tipo: "erro", texto: e instanceof Error ? e.message : "Erro na manifestação SEFAZ." });
    } finally {
      setProcessandoId(null);
    }
  }

  async function handleLancarNoContasAPagar(doc: SefazDocumentoItem) {
    setProcessandoId(doc.id);
    setBanner(null);
    try {
      const arqs = await exportarSefazLote([doc.id]);
      const xml = arqs[0]?.xml || "";
      const hoje = todayISO();

      if (xml && doc.xml_completo_disponivel) {
        const parsed = parseXmlFiscal(xml, hoje);
        await gravarDocumento({
          tipo_doc: parsed.tipo_doc,
          numero_doc: parsed.numero_doc || doc.numero_doc || doc.nsu,
          favorecido: parsed.favorecido || doc.nome_emitente,
          cnpj: parsed.cnpj || doc.cnpj_emitente,
          data_emissao: parsed.data_emissao || doc.data_emissao || hoje,
          vencimento: parsed.vencimento || doc.data_emissao || hoje,
          valor_bruto: parsed.valor_bruto || doc.valor_total,
          descricao: parsed.descricao,
          historico: parsed.descricao,
          ccusto: "Geral",
          forma_pgto: "BOLETO",
          impostos: parsed.impostos,
          parcelas: parsed.parcelas,
        });
      } else {
        await gravarDocumento({
          tipo_doc: doc.tipo_doc || "NFE",
          numero_doc: doc.numero_doc || doc.nsu,
          favorecido: doc.nome_emitente || "Fornecedor SEFAZ",
          cnpj: doc.cnpj_emitente || "00000000000000",
          data_emissao: doc.data_emissao || hoje,
          vencimento: doc.data_emissao || hoje,
          valor_bruto: doc.valor_total,
          descricao: `${doc.tipo_doc} #${doc.numero_doc} (SEFAZ DF-e)`,
          historico: `${doc.tipo_doc} #${doc.numero_doc} Chave ${doc.chave_acesso}`,
          ccusto: "Geral",
          forma_pgto: "BOLETO",
        });
      }
      await marcarSefazImportados([doc.id]);
      setBanner({ tipo: "ok", texto: `${doc.tipo_doc} #${doc.numero_doc} lançada no Contas a Pagar!` });
      queryClient.invalidateQueries({ queryKey: ["sefaz-docs", tenantId] });
      queryClient.invalidateQueries({ queryKey: ["titulos", tenantId] });
    } catch (e) {
      setBanner({ tipo: "erro", texto: e instanceof Error ? e.message : "Erro ao lançar nota da SEFAZ." });
    } finally {
      setProcessandoId(null);
    }
  }

  return (
    <div className="space-y-5">
      <div className="bg-white rounded-xl border border-slate-200 p-4 shadow-xs flex flex-wrap items-center justify-between gap-3">
        <div className="flex flex-wrap items-center gap-2">
          <div className="flex items-center gap-1 bg-slate-100 p-1 rounded-lg">
            {(["TODOS", "NFE", "CTE", "NFSE"] as const).map((t) => (
              <button
                key={t}
                type="button"
                onClick={() => setTipoDoc(t)}
                className={`px-2.5 py-1 rounded-md text-xs font-semibold cursor-pointer ${
                  tipoDoc === t ? "bg-emerald-600 text-white" : "text-slate-600 hover:text-slate-900"
                }`}
              >
                {t}
              </button>
            ))}
          </div>

          <label className="inline-flex items-center gap-1.5 text-xs font-medium text-slate-600 cursor-pointer ml-1">
            <input
              type="checkbox"
              checked={apenasPendentes}
              onChange={(e) => setApenasPendentes(e.target.checked)}
              className="rounded border-slate-300"
            />
            Somente não lançadas
          </label>
        </div>

        <div className="flex flex-wrap items-center gap-2">
          <div className="relative min-w-52">
            <Search className="w-3.5 h-3.5 text-slate-400 absolute left-3 top-1/2 -translate-y-1/2" />
            <input
              type="search"
              value={busca}
              onChange={(e) => setBusca(e.target.value)}
              placeholder="Fornecedor, CNPJ ou nº nota..."
              className="w-full pl-8 pr-3 py-1.5 rounded-lg border border-slate-300 text-xs"
            />
          </div>
          <button
            type="button"
            onClick={() => refetch()}
            disabled={isFetching}
            className="inline-flex items-center gap-1.5 px-3 py-2 rounded-lg border border-slate-300 bg-white hover:bg-slate-50 text-xs font-semibold cursor-pointer"
          >
            <RefreshCw className={`w-3.5 h-3.5 ${isFetching ? "animate-spin" : ""}`} />
            Atualizar
          </button>
          <button
            type="button"
            disabled={syncMut.isPending}
            onClick={() => syncMut.mutate()}
            className="inline-flex items-center gap-1.5 px-3.5 py-2 rounded-lg bg-emerald-600 hover:bg-emerald-700 disabled:opacity-60 text-white text-xs font-semibold cursor-pointer"
          >
            <Download className="w-3.5 h-3.5" />
            {syncMut.isPending ? "Consultando SEFAZ..." : "Buscar Notas na SEFAZ (A1)"}
          </button>
        </div>
      </div>

      {banner && (
        <div
          className={`rounded-xl border px-4 py-2.5 text-xs font-semibold ${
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
          <div className="p-10 text-center text-xs text-slate-500">Carregando caixa de entrada SEFAZ...</div>
        ) : docs.length === 0 ? (
          <div className="p-10 text-center text-xs text-slate-500 space-y-1">
            <div className="font-semibold text-slate-700">Nenhuma nota pendente na caixa SEFAZ.</div>
            <div>Configure o Certificado Digital A1 em Configurações e clique em "Buscar Notas na SEFAZ (A1)".</div>
          </div>
        ) : (
          <div className="overflow-x-auto">
            <table className="w-full text-left text-xs border-collapse">
              <thead>
                <tr className="bg-slate-50 border-b border-slate-200 text-[10px] uppercase text-slate-500">
                  <th className="px-4 py-3">Tipo / Nº</th>
                  <th className="px-4 py-3">Emitente / CNPJ</th>
                  <th className="px-4 py-3">Emissão</th>
                  <th className="px-4 py-3 text-right">Valor</th>
                  <th className="px-4 py-3">XML / Status</th>
                  <th className="px-4 py-3 text-right">Ações</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-slate-100">
                {docs.map((d) => (
                  <tr key={d.id} className="hover:bg-slate-50/70">
                    <td className="px-4 py-2.5">
                      <span className="inline-block rounded bg-slate-100 px-1.5 py-0.5 text-[10px] font-bold text-slate-700 mr-1.5">
                        {d.tipo_doc}
                      </span>
                      <span className="font-mono font-semibold text-slate-900">{d.numero_doc || d.nsu}</span>
                    </td>
                    <td className="px-4 py-2.5">
                      <div className="font-semibold text-slate-900">{d.nome_emitente || "—"}</div>
                      <div className="text-[11px] font-mono text-slate-500">{formatDocBr(d.cnpj_emitente)}</div>
                    </td>
                    <td className="px-4 py-2.5 tabular-nums whitespace-nowrap">{formatDateBR(d.data_emissao)}</td>
                    <td className="px-4 py-2.5 text-right font-bold tabular-nums">{formatBRL(d.valor_total)}</td>
                    <td className="px-4 py-2.5">
                      {d.importado_erp ? (
                        <span className="inline-flex items-center gap-1 rounded-full bg-emerald-50 border border-emerald-200 px-2 py-0.5 text-[10px] font-semibold text-emerald-700">
                          <CheckCircle2 className="w-3 h-3" /> Lançada
                        </span>
                      ) : d.xml_completo_disponivel ? (
                        <span className="inline-flex items-center gap-1 rounded-full bg-blue-50 border border-blue-200 px-2 py-0.5 text-[10px] font-semibold text-blue-700">
                          <FileCheck2 className="w-3 h-3" /> XML Completo
                        </span>
                      ) : (
                        <span className="inline-flex items-center gap-1 rounded-full bg-amber-50 border border-amber-200 px-2 py-0.5 text-[10px] font-semibold text-amber-700">
                          Resumo (Manifestar)
                        </span>
                      )}
                    </td>
                    <td className="px-4 py-2.5 text-right whitespace-nowrap space-x-1.5">
                      {d.tipo_doc === "NFE" && (
                        <>
                          <button
                            type="button"
                            disabled={processandoId === d.id}
                            onClick={() => handleManifestar(d, "210210")}
                            className="px-2 py-1 rounded border border-slate-300 bg-white hover:bg-slate-50 text-[11px] font-semibold text-slate-700 cursor-pointer"
                            title="Manifestar Ciência da Operação (baixa XML completo)"
                          >
                            Ciência
                          </button>
                          <button
                            type="button"
                            disabled={processandoId === d.id}
                            onClick={() => handleManifestar(d, "210200")}
                            className="px-2 py-1 rounded border border-emerald-200 bg-emerald-50 hover:bg-emerald-100 text-[11px] font-semibold text-emerald-800 cursor-pointer"
                            title="Confirmar Operação na SEFAZ"
                          >
                            <ShieldCheck className="w-3 h-3 inline mr-0.5" />
                            Confirmar
                          </button>
                        </>
                      )}
                      {!d.importado_erp && (
                        <button
                          type="button"
                          disabled={processandoId === d.id}
                          onClick={() => handleLancarNoContasAPagar(d)}
                          className="px-2.5 py-1 rounded bg-emerald-600 hover:bg-emerald-700 text-white text-[11px] font-semibold cursor-pointer"
                        >
                          {processandoId === d.id ? "..." : "Lançar no CP"}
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
