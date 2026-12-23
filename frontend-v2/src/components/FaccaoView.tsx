import { useState, type FormEvent } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { BarChart3, CheckCircle2, Factory, Package, RefreshCw, Scissors, Upload } from "lucide-react";
import {
  fetchFaccaoBiProducao,
  fetchFaccaoModelos,
  gravarDocumento,
  importarArquivoFaccao,
} from "../lib/api";
import { formatBRL, todayISO } from "../lib/format";

export function FaccaoView({ tenantId }: { tenantId: string }) {
  const queryClient = useQueryClient();
  const hoje = todayISO();
  const [aba, setAba] = useState<"LANCAR" | "BI" | "MODELOS">("LANCAR");

  // Formulário Lançamento de Faccionista
  const [oficina, setOficina] = useState("");
  const [cnpjOficina, setCnpjOficina] = useState("");
  const [numeroNf, setNumeroNf] = useState("");
  const [modelo, setModelo] = useState("");
  const [qtdPecas, setQtdPecas] = useState("");
  const [vlrPeca, setVlrPeca] = useState("");
  const [vlrMp, setVlrMp] = useState("");
  const [vencimento, setVencimento] = useState(hoje);
  const [formaPgto, setFormaPgto] = useState("PIX");
  const [pixChave, setPixChave] = useState("");
  const [obs, setObs] = useState("");
  const [itensRemessa, setItensRemessa] = useState<Array<{ codigo?: string; descricao?: string; qtd?: number; valor_total?: number }>>([]);
  const [banner, setBanner] = useState<{ tipo: "ok" | "erro"; texto: string } | null>(null);
  const [importando, setImportando] = useState(false);

  // Período BI
  const [dataIni, setDataIni] = useState(() => `${hoje.slice(0, 7)}-01`);
  const [dataFim, setDataFim] = useState(hoje);

  const { data: bi, isFetching: fetchingBi, refetch: refetchBi } = useQuery({
    queryKey: ["faccao-bi", tenantId, dataIni, dataFim],
    queryFn: () => fetchFaccaoBiProducao(dataIni, dataFim),
    enabled: aba === "BI",
    staleTime: 30_000,
  });

  const { data: modelos = [] } = useQuery({
    queryKey: ["faccao-modelos", tenantId],
    queryFn: fetchFaccaoModelos,
    enabled: aba === "MODELOS" || aba === "LANCAR",
    staleTime: 60_000,
  });

  const pecasNum = Number(qtdPecas.replace(",", ".")) || 0;
  const vlrPecaNum = Number(vlrPeca.replace(",", ".")) || 0;
  const vlrMpNum = Number(vlrMp.replace(",", ".")) || 0;
  const totalMaoObra = Math.round(pecasNum * vlrPecaNum * 100) / 100;
  const cmvUnitario = pecasNum > 0 ? (vlrMpNum + totalMaoObra) / pecasNum : 0;

  const lancarMut = useMutation({
    mutationFn: gravarDocumento,
    onSuccess: () => {
      setBanner({
        tipo: "ok",
        texto: `Pagamento de facção (${oficina} — ${formatBRL(totalMaoObra)}) lançado no Contas a Pagar com tag de BI!`,
      });
      setNumeroNf("");
      setModelo("");
      setQtdPecas("");
      setVlrPeca("");
      setVlrMp("");
      setObs("");
      setItensRemessa([]);
      queryClient.invalidateQueries({ queryKey: ["titulos", tenantId] });
      queryClient.invalidateQueries({ queryKey: ["faccao-bi", tenantId] });
    },
    onError: (err) => setBanner({ tipo: "erro", texto: err instanceof Error ? err.message : "Erro ao lançar facção." }),
  });

  async function handleUploadRemessa(file: File | undefined) {
    if (!file) return;
    setImportando(true);
    setBanner(null);
    try {
      const res = await importarArquivoFaccao(file);
      const nfe = res.nfe || {};
      if (nfe.numero_nf) setNumeroNf(String(nfe.numero_nf));
      if (nfe.destinatario_nome) setOficina(nfe.destinatario_nome);
      if (nfe.destinatario_cnpj) setCnpjOficina(nfe.destinatario_cnpj);
      if (nfe.valor_total) setVlrMp(Number(nfe.valor_total).toFixed(2));
      setItensRemessa(Array.isArray(nfe.itens) ? nfe.itens : []);
      setBanner({
        tipo: "ok",
        texto: `Remessa 5901 #${nfe.numero_nf || "—"} importada (${(nfe.itens || []).length} insumo(s), MP ${formatBRL(nfe.valor_total || 0)}).`,
      });
    } catch (e) {
      setBanner({ tipo: "erro", texto: e instanceof Error ? e.message : "Falha ao ler arquivo da remessa." });
    } finally {
      setImportando(false);
    }
  }

  function handleSubmit(e: FormEvent) {
    e.preventDefault();
    setBanner(null);
    if (!oficina.trim() || totalMaoObra <= 0) {
      setBanner({ tipo: "erro", texto: "Informe a oficina/faccionista, quantidade de peças e valor por peça." });
      return;
    }
    const tagBi = `[FACCAO|modelo=${modelo.trim() || "Geral"}|pecas=${pecasNum}|mo=${vlrPecaNum.toFixed(2)}|mp=${vlrMpNum.toFixed(2)}|nf5901=${numeroNf.trim()}]`;
    const desc = `Facção ${modelo.trim() || "Produção"} — ${pecasNum} pçs × ${formatBRL(vlrPecaNum)}${numeroNf ? ` (Remessa ${numeroNf})` : ""}${obs ? ` • ${obs}` : ""}`;
    lancarMut.mutate({
      tipo_doc: "FACCAO_ROMANEIO",
      numero_doc: numeroNf.trim() ? `ROM-${numeroNf.trim()}` : `ROM-${Date.now().toString().slice(-6)}`,
      favorecido: oficina.trim(),
      cnpj: cnpjOficina.replace(/\D/g, "") || "00000000000000",
      data_emissao: hoje,
      vencimento,
      valor_bruto: totalMaoObra,
      descricao: desc.slice(0, 260),
      historico: `${desc} ${tagBi}`.slice(0, 480),
      ccusto: "12111 - Faccionista - Mão de Obra",
      categoria_dre: "CMV_PRODUCAO",
      cod_operacao: "1.124 - Industrialização efetuada por outra empresa",
      forma_pgto: formaPgto,
      pix_chave: formaPgto === "PIX" ? pixChave.trim() : "",
      itens:
        pecasNum > 0
          ? [
              {
                numero_item: 1,
                descricao: modelo.trim() || "Mão de Obra Facção",
                cfop: "1124",
                unidade: "PC",
                quantidade: pecasNum,
                valor_unitario: vlrPecaNum,
                valor_total: totalMaoObra,
              },
            ]
          : undefined,
    });
  }

  return (
    <div className="space-y-5">
      <div className="bg-white rounded-xl border border-slate-200 p-4 shadow-xs flex flex-wrap items-center justify-between gap-3">
        <div className="flex items-center gap-1.5 bg-slate-100 p-1 rounded-lg">
          <button
            type="button"
            onClick={() => setAba("LANCAR")}
            className={`inline-flex items-center gap-1.5 px-3 py-1.5 rounded-md text-xs font-semibold cursor-pointer ${
              aba === "LANCAR" ? "bg-emerald-600 text-white" : "text-slate-600 hover:text-slate-900"
            }`}
          >
            <Scissors className="w-3.5 h-3.5" />
            Lançar Faccionista
          </button>
          <button
            type="button"
            onClick={() => setAba("BI")}
            className={`inline-flex items-center gap-1.5 px-3 py-1.5 rounded-md text-xs font-semibold cursor-pointer ${
              aba === "BI" ? "bg-emerald-600 text-white" : "text-slate-600 hover:text-slate-900"
            }`}
          >
            <BarChart3 className="w-3.5 h-3.5" />
            BI Produção & Oficinas
          </button>
          <button
            type="button"
            onClick={() => setAba("MODELOS")}
            className={`inline-flex items-center gap-1.5 px-3 py-1.5 rounded-md text-xs font-semibold cursor-pointer ${
              aba === "MODELOS" ? "bg-emerald-600 text-white" : "text-slate-600 hover:text-slate-900"
            }`}
          >
            <Package className="w-3.5 h-3.5" />
            Catálogo de Modelos ({modelos.length})
          </button>
        </div>

        {aba === "LANCAR" && (
          <label className="inline-flex items-center gap-1.5 px-3 py-2 rounded-lg bg-slate-900 hover:bg-slate-800 text-white text-xs font-semibold cursor-pointer">
            <Upload className="w-3.5 h-3.5" />
            <span>{importando ? "Lendo NF 5901..." : "Importar XML / PDF Remessa 5901"}</span>
            <input
              type="file"
              accept=".xml,.pdf"
              className="hidden"
              disabled={importando}
              onChange={(e) => {
                const f = e.target.files?.[0];
                e.target.value = "";
                handleUploadRemessa(f);
              }}
            />
          </label>
        )}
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

      {aba === "LANCAR" && (
        <form onSubmit={handleSubmit} className="bg-white rounded-xl border border-slate-200 p-5 shadow-xs space-y-4">
          <div className="grid grid-cols-1 sm:grid-cols-3 gap-3">
            <div className="sm:col-span-2">
              <label className="block text-[11px] font-semibold uppercase text-slate-600 mb-1">Oficina / Faccionista</label>
              <input
                type="text"
                required
                value={oficina}
                onChange={(e) => setOficina(e.target.value)}
                placeholder="Nome da oficina ou faccionista"
                className="w-full rounded-lg border border-slate-300 px-3 py-2 text-xs"
              />
            </div>
            <div>
              <label className="block text-[11px] font-semibold uppercase text-slate-600 mb-1">CPF / CNPJ (opcional)</label>
              <input
                type="text"
                value={cnpjOficina}
                onChange={(e) => setCnpjOficina(e.target.value)}
                placeholder="00.000.000/0001-00"
                className="w-full rounded-lg border border-slate-300 px-3 py-2 text-xs"
              />
            </div>
          </div>

          <div className="grid grid-cols-1 sm:grid-cols-5 gap-3">
            <div className="sm:col-span-2">
              <label className="block text-[11px] font-semibold uppercase text-slate-600 mb-1">Modelo / Peça</label>
              <input
                type="text"
                list="modelos-faccao-list"
                value={modelo}
                onChange={(e) => setModelo(e.target.value)}
                placeholder="Ex: Vestido Midi Linho"
                className="w-full rounded-lg border border-slate-300 px-3 py-2 text-xs"
              />
              <datalist id="modelos-faccao-list">
                {modelos.map((m) => (
                  <option key={m.id} value={m.nome_modelo} />
                ))}
              </datalist>
            </div>
            <div>
              <label className="block text-[11px] font-semibold uppercase text-slate-600 mb-1">Qtd. Peças</label>
              <input
                type="text"
                required
                value={qtdPecas}
                onChange={(e) => setQtdPecas(e.target.value)}
                placeholder="Ex: 120"
                className="w-full rounded-lg border border-slate-300 px-3 py-2 text-xs tabular-nums"
              />
            </div>
            <div>
              <label className="block text-[11px] font-semibold uppercase text-slate-600 mb-1">Mão de Obra / Peça (R$)</label>
              <input
                type="text"
                required
                value={vlrPeca}
                onChange={(e) => setVlrPeca(e.target.value)}
                placeholder="Ex: 28,50"
                className="w-full rounded-lg border border-slate-300 px-3 py-2 text-xs tabular-nums"
              />
            </div>
            <div>
              <label className="block text-[11px] font-semibold uppercase text-slate-600 mb-1">MP Remessa 5901 (R$)</label>
              <input
                type="text"
                value={vlrMp}
                onChange={(e) => setVlrMp(e.target.value)}
                placeholder="Opcional"
                className="w-full rounded-lg border border-slate-300 px-3 py-2 text-xs tabular-nums"
              />
            </div>
          </div>

          <div className="grid grid-cols-1 sm:grid-cols-4 gap-3">
            <div>
              <label className="block text-[11px] font-semibold uppercase text-slate-600 mb-1">Nº NF Remessa / Romaneio</label>
              <input
                type="text"
                value={numeroNf}
                onChange={(e) => setNumeroNf(e.target.value)}
                placeholder="Ex: 5901"
                className="w-full rounded-lg border border-slate-300 px-3 py-2 text-xs"
              />
            </div>
            <div>
              <label className="block text-[11px] font-semibold uppercase text-slate-600 mb-1">Vencimento Pagamento</label>
              <input
                type="date"
                required
                value={vencimento}
                onChange={(e) => setVencimento(e.target.value)}
                className="w-full rounded-lg border border-slate-300 px-3 py-2 text-xs"
              />
            </div>
            <div>
              <label className="block text-[11px] font-semibold uppercase text-slate-600 mb-1">Forma de Pagamento</label>
              <select
                value={formaPgto}
                onChange={(e) => setFormaPgto(e.target.value)}
                className="w-full rounded-lg border border-slate-300 bg-white px-3 py-2 text-xs"
              >
                <option value="PIX">PIX</option>
                <option value="BOLETO">BOLETO</option>
                <option value="TRANSFERENCIA">TRANSFERÊNCIA</option>
              </select>
            </div>
            <div>
              <label className="block text-[11px] font-semibold uppercase text-slate-600 mb-1">Chave PIX (se aplicável)</label>
              <input
                type="text"
                value={pixChave}
                onChange={(e) => setPixChave(e.target.value)}
                placeholder="CNPJ, telefone ou e-mail"
                className="w-full rounded-lg border border-slate-300 px-3 py-2 text-xs"
              />
            </div>
          </div>

          <div>
            <label className="block text-[11px] font-semibold uppercase text-slate-600 mb-1">Observações do Lote</label>
            <input
              type="text"
              value={obs}
              onChange={(e) => setObs(e.target.value)}
              placeholder="Detalhes de corte, piloto, avarias ou prazo..."
              className="w-full rounded-lg border border-slate-300 px-3 py-2 text-xs"
            />
          </div>

          <div className="rounded-xl bg-slate-50 border border-slate-200 p-4 flex flex-wrap items-center justify-between gap-4">
            <div className="flex flex-wrap gap-6 text-xs">
              <div>
                <div className="text-[10px] font-semibold uppercase text-slate-500">Total Mão de Obra (A Pagar)</div>
                <div className="text-lg font-extrabold text-emerald-700 tabular-nums">{formatBRL(totalMaoObra)}</div>
              </div>
              <div>
                <div className="text-[10px] font-semibold uppercase text-slate-500">CMV Estimado / Peça (MP + MO)</div>
                <div className="text-lg font-extrabold text-slate-900 tabular-nums">{formatBRL(cmvUnitario)}</div>
              </div>
            </div>
            <button
              type="submit"
              disabled={lancarMut.isPending || totalMaoObra <= 0}
              className="inline-flex items-center gap-1.5 px-4 py-2.5 rounded-lg bg-emerald-600 hover:bg-emerald-700 disabled:opacity-50 text-white text-xs font-semibold cursor-pointer"
            >
              <CheckCircle2 className="w-4 h-4" />
              {lancarMut.isPending ? "Lançando..." : "Gravar Pagamento no Contas a Pagar"}
            </button>
          </div>

          {itensRemessa.length > 0 && (
            <div className="border border-slate-200 rounded-lg overflow-hidden">
              <div className="bg-slate-50 px-3 py-2 text-[11px] font-bold uppercase text-slate-600">
                Insumos Lidos da Remessa 5901 ({itensRemessa.length})
              </div>
              <div className="max-h-48 overflow-y-auto">
                <table className="w-full text-left text-xs border-collapse">
                  <tbody className="divide-y divide-slate-100">
                    {itensRemessa.map((it, idx) => (
                      <tr key={idx}>
                        <td className="px-3 py-1.5 font-mono text-[11px] text-slate-500">{it.codigo || "—"}</td>
                        <td className="px-3 py-1.5 text-slate-800">{it.descricao}</td>
                        <td className="px-3 py-1.5 text-right tabular-nums">{it.qtd}</td>
                        <td className="px-3 py-1.5 text-right font-semibold tabular-nums">{formatBRL(it.valor_total || 0)}</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            </div>
          )}
        </form>
      )}

      {aba === "BI" && (
        <div className="space-y-4">
          <div className="bg-white rounded-xl border border-slate-200 p-4 shadow-xs flex flex-wrap items-center justify-between gap-3">
            <div className="flex items-center gap-2 text-xs">
              <input type="date" value={dataIni} onChange={(e) => setDataIni(e.target.value)} className="rounded-lg border border-slate-300 px-2.5 py-1.5" />
              <span className="text-slate-400">até</span>
              <input type="date" value={dataFim} onChange={(e) => setDataFim(e.target.value)} className="rounded-lg border border-slate-300 px-2.5 py-1.5" />
            </div>
            <button
              type="button"
              onClick={() => refetchBi()}
              disabled={fetchingBi}
              className="inline-flex items-center gap-1.5 px-3 py-1.5 rounded-lg border border-slate-300 bg-white hover:bg-slate-50 text-xs font-semibold cursor-pointer"
            >
              <RefreshCw className={`w-3.5 h-3.5 ${fetchingBi ? "animate-spin" : ""}`} />
              Atualizar BI
            </button>
          </div>

          {bi && (
            <>
              <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-4 gap-4">
                <div className="bg-white rounded-xl border border-slate-200 p-4 shadow-xs border-l-4 border-l-slate-800">
                  <div className="text-[11px] font-semibold uppercase text-slate-500">Compras Insumos</div>
                  <div className="mt-1 text-xl font-bold text-slate-900 tabular-nums">{formatBRL(bi.macro.total_compras_insumos)}</div>
                  <div className="text-[11px] text-slate-500 mt-0.5">Tecidos + Aviamentos</div>
                </div>
                <div className="bg-white rounded-xl border border-slate-200 p-4 shadow-xs border-l-4 border-l-blue-600">
                  <div className="text-[11px] font-semibold uppercase text-slate-500">MP Remessas 5901</div>
                  <div className="mt-1 text-xl font-bold text-blue-700 tabular-nums">{formatBRL(bi.macro.total_mp_remessas_5901)}</div>
                  <div className="text-[11px] text-slate-500 mt-0.5">{bi.macro.qtd_remessas_auditadas} remessa(s) auditada(s)</div>
                </div>
                <div className="bg-white rounded-xl border border-slate-200 p-4 shadow-xs border-l-4 border-l-emerald-600">
                  <div className="text-[11px] font-semibold uppercase text-slate-500">Mão de Obra Facção</div>
                  <div className="mt-1 text-xl font-bold text-emerald-700 tabular-nums">{formatBRL(bi.macro.total_mao_obra_faccao)}</div>
                  <div className="text-[11px] text-slate-500 mt-0.5">{bi.macro.pct_mo_cmv}% do CMV</div>
                </div>
                <div className="bg-white rounded-xl border border-slate-200 p-4 shadow-xs border-l-4 border-l-amber-500">
                  <div className="text-[11px] font-semibold uppercase text-slate-500">Divergência Remessas</div>
                  <div className="mt-1 text-xl font-bold text-amber-700 tabular-nums">{bi.macro.taxa_divergencia_pct}%</div>
                  <div className="text-[11px] text-slate-500 mt-0.5">{bi.macro.qtd_divergentes} divergente(s)</div>
                </div>
              </div>

              <div className="bg-white rounded-xl border border-slate-200 shadow-xs overflow-hidden">
                <div className="px-4 py-3 border-b border-slate-200 flex items-center gap-2 text-xs font-bold text-slate-800">
                  <Factory className="w-4 h-4 text-emerald-600" />
                  Desempenho por Oficina / Faccionista
                </div>
                {bi.oficinas.length === 0 ? (
                  <div className="p-8 text-center text-xs text-slate-500">Nenhuma oficina registrada no período selecionado.</div>
                ) : (
                  <div className="overflow-x-auto">
                    <table className="w-full text-left text-xs border-collapse">
                      <thead>
                        <tr className="bg-slate-50 border-b border-slate-200 text-[10px] uppercase text-slate-500">
                          <th className="px-4 py-2.5">Oficina</th>
                          <th className="px-4 py-2.5 text-right">Peças</th>
                          <th className="px-4 py-2.5 text-right">MP / Peça</th>
                          <th className="px-4 py-2.5 text-right">MO / Peça</th>
                          <th className="px-4 py-2.5 text-right">CMV / Peça</th>
                          <th className="px-4 py-2.5 text-right">Total MO</th>
                        </tr>
                      </thead>
                      <tbody className="divide-y divide-slate-100">
                        {bi.oficinas.map((o) => (
                          <tr key={o.oficina} className="hover:bg-slate-50/70">
                            <td className="px-4 py-2.5 font-semibold text-slate-900">{o.oficina}</td>
                            <td className="px-4 py-2.5 text-right tabular-nums">{o.pecas}</td>
                            <td className="px-4 py-2.5 text-right tabular-nums">{formatBRL(o.mp_peca)}</td>
                            <td className="px-4 py-2.5 text-right tabular-nums">{formatBRL(o.mo_peca)}</td>
                            <td className="px-4 py-2.5 text-right font-bold tabular-nums">{formatBRL(o.cmv_peca)}</td>
                            <td className="px-4 py-2.5 text-right font-semibold text-emerald-700 tabular-nums">{formatBRL(o.total_mo)}</td>
                          </tr>
                        ))}
                      </tbody>
                    </table>
                  </div>
                )}
              </div>
            </>
          )}
        </div>
      )}

      {aba === "MODELOS" && (
        <div className="bg-white rounded-xl border border-slate-200 shadow-xs overflow-hidden">
          {modelos.length === 0 ? (
            <div className="p-8 text-center text-xs text-slate-500">Nenhum modelo cadastrado ainda no catálogo de facção.</div>
          ) : (
            <table className="w-full text-left text-xs border-collapse">
              <thead>
                <tr className="bg-slate-50 border-b border-slate-200 text-[10px] uppercase text-slate-500">
                  <th className="px-4 py-2.5">Modelo</th>
                  <th className="px-4 py-2.5">Oficina Padrão</th>
                  <th className="px-4 py-2.5 text-right">Custo Alvo / Peça</th>
                  <th className="px-4 py-2.5 text-right">Preço de Venda</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-slate-100">
                {modelos.map((m) => (
                  <tr key={m.id}>
                    <td className="px-4 py-2.5 font-semibold text-slate-900">{m.nome_modelo}</td>
                    <td className="px-4 py-2.5 text-slate-600">{m.oficina_padrao || "—"}</td>
                    <td className="px-4 py-2.5 text-right tabular-nums">{formatBRL(m.custo_esperado_peca || 0)}</td>
                    <td className="px-4 py-2.5 text-right font-semibold text-emerald-700 tabular-nums">{formatBRL(m.preco_venda || 0)}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          )}
        </div>
      )}
    </div>
  );
}
