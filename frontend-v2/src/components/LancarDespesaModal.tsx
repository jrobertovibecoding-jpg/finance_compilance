import { useEffect, useRef, useState, type FormEvent } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { FileCode2, Plus, Save, Scissors, Sparkles, Trash2, Upload, X } from "lucide-react";
import { fetchCentrosCusto, fetchMemoriaFornecedor, gravarDocumento, importarArquivoFaccao } from "../lib/api";
import { formatBRL, todayISO } from "../lib/format";
import { parseXmlFiscal, type XmlImpostoParsed, type XmlParcelaParsed } from "../lib/xmlParser";

interface LancarDespesaModalProps {
  open: boolean;
  tenantId: string;
  onClose: () => void;
}

export function LancarDespesaModal({ open, tenantId, onClose }: LancarDespesaModalProps) {
  const queryClient = useQueryClient();
  const xmlInputRef = useRef<HTMLInputElement | null>(null);
  const hoje = todayISO();

  const [tipoDoc, setTipoDoc] = useState("NFSE");
  const [numeroDoc, setNumeroDoc] = useState("");
  const [dataEmissao, setDataEmissao] = useState(hoje);
  const [favorecido, setFavorecido] = useState("");
  const [cnpj, setCnpj] = useState("");
  const [vencimento, setVencimento] = useState(hoje);
  const [valorBruto, setValorBruto] = useState("");
  const [formaPgto, setFormaPgto] = useState("PIX");
  const [ccusto, setCcusto] = useState("Geral");
  const [categoriaDre, setCategoriaDre] = useState("AUTO");
  const [descricao, setDescricao] = useState("");
  const [pixOuBarras, setPixOuBarras] = useState("");
  const [modoRetencao, setModoRetencao] = useState<"PROPORCIONAL" | "PRIMEIRA">("PROPORCIONAL");
  const [impostos, setImpostos] = useState<XmlImpostoParsed[]>([]);
  const [parcelas, setParcelas] = useState<XmlParcelaParsed[]>([]);
  const [xmlInfo, setXmlInfo] = useState("");
  const [memoriaInfo, setMemoriaInfo] = useState("");
  const [erro, setErro] = useState("");

  // Bloco Facção / NF de Industrialização (5901) — aparece só quando Romaneio ou ativado
  const [mostrarFaccao, setMostrarFaccao] = useState(false);
  const [facNf5901, setFacNf5901] = useState("");
  const [facModelo, setFacModelo] = useState("");
  const [facQtdPecas, setFacQtdPecas] = useState("");
  const [facVlrPeca, setFacVlrPeca] = useState("");
  const [facVlrMp, setFacVlrMp] = useState("");
  const [importando5901, setImportando5901] = useState(false);
  const remessa5901Ref = useRef<HTMLInputElement | null>(null);

  const { data: centrosCusto = [] } = useQuery({
    queryKey: ["centros-custo", tenantId],
    queryFn: fetchCentrosCusto,
    enabled: open,
    staleTime: 60_000,
  });

  // Limpa formulário ao fechar e permite fechar com tecla Escape
  useEffect(() => {
    if (!open) {
      setNumeroDoc("");
      setFavorecido("");
      setCnpj("");
      setValorBruto("");
      setCategoriaDre("AUTO");
      setDescricao("");
      setPixOuBarras("");
      setImpostos([]);
      setParcelas([]);
      setXmlInfo("");
      setMemoriaInfo("");
      setErro("");
      setMostrarFaccao(false);
      setFacNf5901("");
      setFacModelo("");
      setFacQtdPecas("");
      setFacVlrPeca("");
      setFacVlrMp("");
      return;
    }
    const onKey = (ev: KeyboardEvent) => {
      if (ev.key === "Escape") onClose();
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [open, onClose]);

  useEffect(() => {
    const dig = cnpj.replace(/\D/g, "");
    if (!open || (dig.length !== 11 && dig.length !== 14)) return;
    let cancelado = false;
    fetchMemoriaFornecedor(dig).then((mem) => {
      if (cancelado || !mem.encontrado) return;
      if (mem.favorecido && !favorecido.trim()) setFavorecido(mem.favorecido);
      if (mem.ccusto && (ccusto === "Geral" || !ccusto.trim())) setCcusto(mem.ccusto);
      if (mem.categoria_dre && categoriaDre === "AUTO") setCategoriaDre(mem.categoria_dre);
      if (mem.forma_pgto) setFormaPgto(mem.forma_pgto);
      if (mem.pix_chave && !pixOuBarras.trim()) setPixOuBarras(mem.pix_chave);
      setMemoriaInfo(
        `Memória do fornecedor aplicada (${mem.qtd_historico || 1} lançamento(s)): ${[mem.ccusto, mem.forma_pgto].filter(Boolean).join(" • ")}`
      );
    });
    return () => {
      cancelado = true;
    };
  }, [cnpj, open]);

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

  const valorNum = Number(valorBruto.replace(",", ".")) || 0;
  const totalRetencoes = impostos.reduce((acc, i) => acc + (Number(i.valor) || 0), 0);
  const valorLiquido = Math.max(0, valorNum - totalRetencoes);

  async function handleXmlUpload(file: File | undefined) {
    if (!file) return;
    setErro("");
    setXmlInfo("");
    try {
      const txt = await file.text();
      const parsed = parseXmlFiscal(txt, hoje);
      setTipoDoc(parsed.tipo_doc);
      setNumeroDoc(parsed.numero_doc);
      setDataEmissao(parsed.data_emissao);
      setVencimento(parsed.vencimento);
      setFavorecido(parsed.favorecido);
      setCnpj(parsed.cnpj);
      setValorBruto(parsed.valor_bruto.toFixed(2));
      setDescricao(parsed.descricao);
      setImpostos(parsed.impostos);
      setParcelas(parsed.parcelas);
      if (parsed.eh_faccao) {
        setMostrarFaccao(true);
        setCategoriaDre("CMV_PRODUCAO");
        if (parsed.qtd_pecas) setFacQtdPecas(String(parsed.qtd_pecas));
        if (parsed.nf_remessa_ref) setFacNf5901(parsed.nf_remessa_ref);
      }
      setXmlInfo(
        `XML ${parsed.tipo_doc} #${parsed.numero_doc} lido (${parsed.parcelas.length} parcela(s), ${parsed.impostos.length} retenção(ões))${parsed.eh_faccao ? " • CFOP Facção detectado!" : ""}.`
      );
    } catch (e) {
      setErro(e instanceof Error ? e.message : "Erro ao ler XML.");
    } finally {
      if (xmlInputRef.current) xmlInputRef.current.value = "";
    }
  }

  const facAtivo = tipoDoc === "FACCAO_ROMANEIO" || mostrarFaccao;
  const facPecasNum = Number(facQtdPecas.replace(",", ".")) || 0;
  const facVlrPecaNum = Number(facVlrPeca.replace(",", ".")) || 0;
  const facMpNum = Number(facVlrMp.replace(",", ".")) || 0;
  const facCmvUnit = facPecasNum > 0 ? (facMpNum + valorNum) / facPecasNum : 0;

  async function handleUploadRemessa5901(file: File | undefined) {
    if (!file) return;
    setImportando5901(true);
    setErro("");
    try {
      const res = await importarArquivoFaccao(file);
      const nfe = res.nfe || {};
      if (nfe.numero_nf) setFacNf5901(String(nfe.numero_nf));
      if (nfe.destinatario_nome && !favorecido.trim()) setFavorecido(nfe.destinatario_nome);
      if (nfe.destinatario_cnpj && !cnpj.trim()) setCnpj(nfe.destinatario_cnpj);
      if (nfe.valor_total) setFacVlrMp(Number(nfe.valor_total).toFixed(2));
      setXmlInfo(`Remessa 5901 #${nfe.numero_nf || "—"} vinculada (MP ${formatBRL(nfe.valor_total || 0)}).`);
    } catch (e) {
      setErro(e instanceof Error ? e.message : "Falha ao ler arquivo da remessa 5901.");
    } finally {
      setImportando5901(false);
      if (remessa5901Ref.current) remessa5901Ref.current.value = "";
    }
  }

  function handleTipoDocChange(novoTipo: string) {
    setTipoDoc(novoTipo);
    if (novoTipo === "FACCAO_ROMANEIO") {
      setMostrarFaccao(true);
      setCategoriaDre("CMV_PRODUCAO");
      if (ccusto === "Geral") {
        const ccFac = centrosCusto.find((c) => /facc|prod/i.test(c.nome));
        setCcusto(ccFac ? ccFac.nome : "12111 - Faccionista - Mão de Obra");
      }
    }
  }

  function handleSubmit(e: FormEvent) {
    e.preventDefault();
    setErro("");
    if (!Number.isFinite(valorNum) || valorNum <= 0) {
      setErro("Informe um valor bruto maior que zero.");
      return;
    }
    const isBoleto = formaPgto.includes("BOLETO");
    const moCalc = facVlrPecaNum > 0 ? facVlrPecaNum : facPecasNum > 0 ? valorNum / facPecasNum : 0;
    const tagFac =
      facAtivo && (facNf5901.trim() || facModelo.trim() || facPecasNum > 0)
        ? ` [FACCAO|modelo=${facModelo.trim() || "Geral"}|pecas=${facPecasNum}|mo=${moCalc.toFixed(2)}|mp=${facMpNum.toFixed(2)}|nf5901=${facNf5901.trim()}]`
        : "";
    const descBase =
      descricao.trim() ||
      (facAtivo
        ? `Facção ${facModelo.trim() || "Produção"}${facPecasNum > 0 ? ` — ${facPecasNum} pçs` : ""}${facNf5901.trim() ? ` (Ref. NF Ind. ${facNf5901.trim()})` : ""}`
        : "");
    const numDocFinal =
      numeroDoc.trim() ||
      (tipoDoc === "FACCAO_ROMANEIO"
        ? facNf5901.trim()
          ? `ROM-${facNf5901.trim()}`
          : `ROM-${Date.now().toString().slice(-6)}`
        : `DOC-${Date.now().toString().slice(-6)}`);

    mutation.mutate({
      tipo_doc: tipoDoc,
      numero_doc: numDocFinal,
      favorecido: favorecido.trim(),
      cnpj: cnpj.replace(/\D/g, "") || "00000000000000",
      data_emissao: dataEmissao || hoje,
      vencimento,
      valor_bruto: valorNum,
      descricao: descBase.slice(0, 260),
      historico: `${descBase}${tagFac}`.slice(0, 480),
      ccusto: ccusto.trim() || (facAtivo ? "12111 - Faccionista - Mão de Obra" : "Geral"),
      categoria_dre: categoriaDre !== "AUTO" ? categoriaDre : facAtivo ? "CMV_PRODUCAO" : undefined,
      cod_operacao: facAtivo ? "1.124 - Industrialização efetuada por outra empresa" : undefined,
      forma_pgto: formaPgto,
      linha_dig: isBoleto ? pixOuBarras.trim() : "",
      pix_chave: !isBoleto ? pixOuBarras.trim() : "",
      modo_retencao_parcelas: modoRetencao,
      impostos: impostos.filter((i) => i.valor > 0),
      itens:
        facAtivo && facPecasNum > 0
          ? [
              {
                numero_item: 1,
                descricao: facModelo.trim() || "Mão de Obra Facção",
                cfop: "1124",
                unidade: "PC",
                quantidade: facPecasNum,
                valor_unitario: moCalc,
                valor_total: valorNum,
              },
            ]
          : undefined,
      parcelas: parcelas.filter((p) => p.valor > 0),
    });
  }

  return (
    <div className="fixed inset-0 z-50 bg-slate-950/60 backdrop-blur-xs flex items-center justify-center p-4 overflow-y-auto">
      <div className="w-full max-w-3xl bg-white rounded-2xl shadow-2xl border border-slate-200 overflow-hidden my-auto">
        <div className="bg-slate-900 px-6 py-4 flex items-center justify-between text-white">
          <div>
            <h2 className="text-base font-bold">Lançar Despesa / Nota Fiscal (XML ou Manual)</h2>
            <p className="text-xs text-slate-400">Suporta NF-e, NFS-e com retenções editáveis e múltiplas parcelas</p>
          </div>
          <div className="flex items-center gap-2">
            <input
              ref={xmlInputRef}
              type="file"
              accept=".xml"
              className="hidden"
              onChange={(e) => handleXmlUpload(e.target.files?.[0])}
            />
            <button
              type="button"
              onClick={() => xmlInputRef.current?.click()}
              className="inline-flex items-center gap-1.5 px-3 py-1.5 rounded-lg bg-emerald-600 hover:bg-emerald-500 text-white text-xs font-semibold cursor-pointer"
            >
              <FileCode2 className="w-3.5 h-3.5" />
              Importar XML
            </button>
            <button
              type="button"
              onClick={onClose}
              className="p-1.5 rounded-lg text-slate-400 hover:text-white hover:bg-slate-800 cursor-pointer"
            >
              <X className="w-4 h-4" />
            </button>
          </div>
        </div>

        <form onSubmit={handleSubmit} className="p-6 space-y-4 max-h-[82vh] overflow-y-auto">
          {xmlInfo && (
            <div className="rounded-lg bg-emerald-50 border border-emerald-200 px-3.5 py-2 text-xs font-semibold text-emerald-800">
              {xmlInfo}
            </div>
          )}
          {memoriaInfo && (
            <div className="rounded-lg bg-indigo-50 border border-indigo-200 px-3.5 py-2 text-xs font-medium text-indigo-800 flex items-center gap-1.5">
              <Sparkles className="w-3.5 h-3.5 text-indigo-600 shrink-0" />
              <span>{memoriaInfo}</span>
            </div>
          )}
          {erro && (
            <div className="rounded-lg bg-red-50 border border-red-200 px-3.5 py-2 text-xs text-red-700">
              {erro}
            </div>
          )}

          <div className="grid grid-cols-1 sm:grid-cols-4 gap-3">
            <div>
              <label className="block text-[11px] font-semibold uppercase text-slate-600 mb-1">Tipo</label>
              <select
                value={tipoDoc}
                onChange={(e) => handleTipoDocChange(e.target.value)}
                className="w-full rounded-lg border border-slate-300 px-3 py-2 text-xs"
              >
                <option value="NFSE">NFS-e (Serviço)</option>
                <option value="NFE">NF-e (Produto)</option>
                <option value="FACCAO_ROMANEIO">Romaneio de Facção (Sem NF)</option>
                <option value="CTE">CT-e (Frete / Transporte)</option>
                <option value="FATURA">Fatura / Boleto</option>
                <option value="TRIBUTO">Imposto / Tributo (DARF, Guia, Taxa)</option>
                <option value="RECIBO">Recibo / RPA</option>
                <option value="DESPESA_INTERNA">Despesa Interna</option>
              </select>
            </div>
            <div>
              <label className="block text-[11px] font-semibold uppercase text-slate-600 mb-1">Nº Documento (opcional)</label>
              <input
                type="text"
                value={numeroDoc}
                onChange={(e) => setNumeroDoc(e.target.value)}
                placeholder="Automático se vazio"
                className="w-full rounded-lg border border-slate-300 px-3 py-2 text-xs"
              />
            </div>
            <div>
              <label className="block text-[11px] font-semibold uppercase text-slate-600 mb-1">Emissão</label>
              <input
                type="date"
                value={dataEmissao}
                onChange={(e) => setDataEmissao(e.target.value)}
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
                className="w-full rounded-lg border border-slate-300 px-3 py-2 text-xs"
              />
            </div>
            <div>
              <label className="block text-[11px] font-semibold uppercase text-slate-600 mb-1">CPF / CNPJ (opcional)</label>
              <input
                type="text"
                value={cnpj}
                onChange={(e) => setCnpj(e.target.value)}
                placeholder="00.000.000/0001-00"
                className="w-full rounded-lg border border-slate-300 px-3 py-2 text-xs"
              />
            </div>
          </div>

          <div className="grid grid-cols-1 sm:grid-cols-4 gap-3">
            <div>
              <label className="block text-[11px] font-semibold uppercase text-slate-600 mb-1">Valor Bruto (R$)</label>
              <input
                type="text"
                required
                value={valorBruto}
                onChange={(e) => setValorBruto(e.target.value)}
                placeholder="0,00"
                className="w-full rounded-lg border border-slate-300 px-3 py-2 text-xs tabular-nums"
              />
            </div>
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
              {centrosCusto.length > 0 ? (
                <select
                  value={ccusto}
                  onChange={(e) => setCcusto(e.target.value)}
                  className="w-full rounded-lg border border-slate-300 bg-white px-3 py-2 text-xs"
                >
                  <option value="Geral">Geral</option>
                  {centrosCusto.map((c) => (
                    <option key={c.id} value={c.nome}>
                      {c.codigo ? `${c.codigo} — ${c.nome}` : c.nome}
                    </option>
                  ))}
                </select>
              ) : (
                <input
                  type="text"
                  value={ccusto}
                  onChange={(e) => setCcusto(e.target.value)}
                  placeholder="Marketing, Produção, Adm..."
                  className="w-full rounded-lg border border-slate-300 px-3 py-2 text-xs"
                />
              )}
            </div>
            <div>
              <label className="block text-[11px] font-semibold uppercase text-slate-600 mb-1">Linha DRE (Margem)</label>
              <select
                value={categoriaDre}
                onChange={(e) => setCategoriaDre(e.target.value)}
                className="w-full rounded-lg border border-slate-300 bg-white px-3 py-2 text-xs"
              >
                <option value="AUTO">Automático (pelo CC)</option>
                <option value="CMV_PRODUCAO">CMV / Produção / Facção</option>
                <option value="DEDUCOES_IMPOSTOS">Impostos s/ Vendas</option>
                <option value="VARIAVEIS_VENDAS">Despesa Variável / Vendas</option>
                <option value="PESSOAL_FIXO">Pessoal & Folha</option>
                <option value="FIXAS_OPERACIONAIS">Despesa Fixa / Adm.</option>
                <option value="FINANCEIRAS">Financeira / Bancária</option>
                <option value="INVESTIMENTOS">Investimento / CAPEX</option>
                <option value="RETIRADA_SOCIOS">Retirada de Sócios</option>
              </select>
            </div>
          </div>

          {/* Facção & NF de Industrialização (5901) — compacto e opcional */}
          {!facAtivo ? (
            <div className="flex justify-end">
              <button
                type="button"
                onClick={() => {
                  setMostrarFaccao(true);
                  setCategoriaDre("CMV_PRODUCAO");
                }}
                className="inline-flex items-center gap-1.5 text-[11px] font-semibold text-emerald-700 hover:text-emerald-800 hover:underline cursor-pointer"
              >
                <Scissors className="w-3.5 h-3.5" />
                + Referenciar NF de Industrialização / Facção (5901)
              </button>
            </div>
          ) : (
            <div className="rounded-xl border border-emerald-200 bg-emerald-50/50 p-3.5 space-y-2.5">
              <div className="flex flex-wrap items-center justify-between gap-2">
                <div className="flex items-center gap-1.5 text-xs font-bold text-emerald-900">
                  <Scissors className="w-3.5 h-3.5 text-emerald-600" />
                  <span>Facção & NF de Industrialização (Remessa 5901)</span>
                  {facCmvUnit > 0 && (
                    <span className="ml-1 px-2 py-0.5 rounded-full bg-emerald-100 text-emerald-800 text-[10px] font-bold">
                      CMV/pç: {formatBRL(facCmvUnit)}
                    </span>
                  )}
                </div>
                <div className="flex items-center gap-2">
                  <input
                    ref={remessa5901Ref}
                    type="file"
                    accept=".xml,.pdf"
                    className="hidden"
                    onChange={(e) => handleUploadRemessa5901(e.target.files?.[0])}
                  />
                  <button
                    type="button"
                    disabled={importando5901}
                    onClick={() => remessa5901Ref.current?.click()}
                    className="inline-flex items-center gap-1 px-2.5 py-1 rounded-md bg-white border border-emerald-300 text-emerald-800 hover:bg-emerald-100 text-[11px] font-semibold cursor-pointer"
                  >
                    <Upload className="w-3 h-3" />
                    {importando5901 ? "Lendo..." : "Ler XML/PDF 5901"}
                  </button>
                  {tipoDoc !== "FACCAO_ROMANEIO" && (
                    <button
                      type="button"
                      onClick={() => setMostrarFaccao(false)}
                      className="text-[11px] text-slate-500 hover:text-slate-700 cursor-pointer"
                    >
                      Ocultar
                    </button>
                  )}
                </div>
              </div>
              <div className="grid grid-cols-2 sm:grid-cols-5 gap-2.5">
                <div>
                  <label className="block text-[10px] font-semibold uppercase text-emerald-900/80 mb-1">NF Ind. / 5901</label>
                  <input
                    type="text"
                    value={facNf5901}
                    onChange={(e) => setFacNf5901(e.target.value)}
                    placeholder="Ex: 54711"
                    className="w-full rounded-lg border border-emerald-200 bg-white px-2.5 py-1.5 text-xs font-mono"
                  />
                </div>
                <div className="sm:col-span-2">
                  <label className="block text-[10px] font-semibold uppercase text-emerald-900/80 mb-1">Modelo / Peça</label>
                  <input
                    type="text"
                    value={facModelo}
                    onChange={(e) => setFacModelo(e.target.value)}
                    placeholder="Ex: Vestido Midi Linho"
                    className="w-full rounded-lg border border-emerald-200 bg-white px-2.5 py-1.5 text-xs"
                  />
                </div>
                <div>
                  <label className="block text-[10px] font-semibold uppercase text-emerald-900/80 mb-1">Qtd. Peças</label>
                  <input
                    type="text"
                    value={facQtdPecas}
                    onChange={(e) => {
                      const v = e.target.value;
                      setFacQtdPecas(v);
                      const q = Number(v.replace(",", ".")) || 0;
                      const mo = Number(facVlrPeca.replace(",", ".")) || 0;
                      if (q > 0 && mo > 0) setValorBruto((q * mo).toFixed(2));
                    }}
                    placeholder="Ex: 120"
                    className="w-full rounded-lg border border-emerald-200 bg-white px-2.5 py-1.5 text-xs tabular-nums"
                  />
                </div>
                <div>
                  <label className="block text-[10px] font-semibold uppercase text-emerald-900/80 mb-1">MO / Peça (R$)</label>
                  <input
                    type="text"
                    value={facVlrPeca}
                    onChange={(e) => {
                      const v = e.target.value;
                      setFacVlrPeca(v);
                      const mo = Number(v.replace(",", ".")) || 0;
                      const q = Number(facQtdPecas.replace(",", ".")) || 0;
                      if (q > 0 && mo > 0) setValorBruto((q * mo).toFixed(2));
                    }}
                    placeholder="0,00"
                    className="w-full rounded-lg border border-emerald-200 bg-white px-2.5 py-1.5 text-xs tabular-nums"
                  />
                </div>
              </div>
              <div className="flex items-center gap-2 text-[11px] text-emerald-800">
                <label className="font-semibold whitespace-nowrap">Matéria-Prima (MP) R$ (opcional):</label>
                <input
                  type="text"
                  value={facVlrMp}
                  onChange={(e) => setFacVlrMp(e.target.value)}
                  placeholder="0,00"
                  className="w-28 rounded-md border border-emerald-200 bg-white px-2 py-1 text-xs tabular-nums"
                />
                <span className="text-[10px] text-emerald-700/80">Alimenta automaticamente o Relatório Facção & Produção, BI e DRE (CMV).</span>
              </div>
            </div>
          )}

          {/* Retenções na Fonte */}
          <div className="rounded-xl border border-slate-200 bg-slate-50/70 p-3.5 space-y-2.5">
            <div className="flex flex-wrap items-center justify-between gap-2">
              <div className="text-xs font-bold text-slate-800">
                Retenções na Fonte ({impostos.length}) • Líquido: <span className="text-emerald-700">{formatBRL(valorLiquido)}</span>
              </div>
              <div className="flex items-center gap-2">
                <select
                  value={modoRetencao}
                  onChange={(e) => setModoRetencao(e.target.value as "PROPORCIONAL" | "PRIMEIRA")}
                  className="text-[11px] rounded-md border border-slate-300 bg-white px-2 py-1"
                >
                  <option value="PROPORCIONAL">Ratear retenção proporcional nas parcelas</option>
                  <option value="PRIMEIRA">Deduzir retenção na 1ª parcela</option>
                </select>
                <button
                  type="button"
                  onClick={() => setImpostos((prev) => [...prev, { tipo: "IRRF", aliquota: 0, valor: 0 }])}
                  className="inline-flex items-center gap-1 px-2.5 py-1 rounded-md border border-slate-300 bg-white hover:bg-slate-100 text-[11px] font-semibold cursor-pointer"
                >
                  <Plus className="w-3 h-3" />
                  Retenção
                </button>
              </div>
            </div>

            {impostos.map((imp, idx) => (
              <div key={idx} className="grid grid-cols-12 gap-2 items-center">
                <select
                  value={imp.tipo}
                  onChange={(e) =>
                    setImpostos((prev) => prev.map((x, i) => (i === idx ? { ...x, tipo: e.target.value } : x)))
                  }
                  className="col-span-5 rounded-lg border border-slate-300 bg-white px-2.5 py-1.5 text-xs"
                >
                  {["IRRF", "ISS", "PIS", "COFINS", "CSLL", "INSS", "CSRF"].map((t) => (
                    <option key={t} value={t}>{t}</option>
                  ))}
                </select>
                <input
                  type="number"
                  step="0.01"
                  value={imp.valor}
                  onChange={(e) =>
                    setImpostos((prev) =>
                      prev.map((x, i) => (i === idx ? { ...x, valor: Number(e.target.value) || 0 } : x))
                    )
                  }
                  placeholder="Valor R$"
                  className="col-span-5 rounded-lg border border-slate-300 bg-white px-2.5 py-1.5 text-xs tabular-nums"
                />
                <button
                  type="button"
                  onClick={() => setImpostos((prev) => prev.filter((_, i) => i !== idx))}
                  className="col-span-2 inline-flex justify-center p-1.5 rounded-lg text-red-600 hover:bg-red-50 cursor-pointer"
                >
                  <Trash2 className="w-3.5 h-3.5" />
                </button>
              </div>
            ))}
          </div>

          {/* Parcelas */}
          <div className="rounded-xl border border-slate-200 bg-slate-50/70 p-3.5 space-y-2.5">
            <div className="flex items-center justify-between">
              <div className="text-xs font-bold text-slate-800">
                Parcelas ({parcelas.length || 1}x)
              </div>
              <button
                type="button"
                onClick={() =>
                  setParcelas((prev) => [
                    ...prev,
                    { numero: String(prev.length + 1).padStart(2, "0"), vencimento, valor: valorLiquido },
                  ])
                }
                className="inline-flex items-center gap-1 px-2.5 py-1 rounded-md border border-slate-300 bg-white hover:bg-slate-100 text-[11px] font-semibold cursor-pointer"
              >
                <Plus className="w-3 h-3" />
                Parcela
              </button>
            </div>

            {parcelas.map((p, idx) => (
              <div key={idx} className="grid grid-cols-12 gap-2 items-center">
                <input
                  type="text"
                  value={p.numero}
                  onChange={(e) =>
                    setParcelas((prev) => prev.map((x, i) => (i === idx ? { ...x, numero: e.target.value } : x)))
                  }
                  className="col-span-2 rounded-lg border border-slate-300 bg-white px-2 py-1.5 text-xs"
                  placeholder="01"
                />
                <input
                  type="date"
                  value={p.vencimento}
                  onChange={(e) =>
                    setParcelas((prev) => prev.map((x, i) => (i === idx ? { ...x, vencimento: e.target.value } : x)))
                  }
                  className="col-span-4 rounded-lg border border-slate-300 bg-white px-2 py-1.5 text-xs"
                />
                <input
                  type="number"
                  step="0.01"
                  value={p.valor}
                  onChange={(e) =>
                    setParcelas((prev) =>
                      prev.map((x, i) => (i === idx ? { ...x, valor: Number(e.target.value) || 0 } : x))
                    )
                  }
                  className="col-span-4 rounded-lg border border-slate-300 bg-white px-2 py-1.5 text-xs tabular-nums"
                />
                <button
                  type="button"
                  onClick={() => setParcelas((prev) => prev.filter((_, i) => i !== idx))}
                  className="col-span-2 inline-flex justify-center p-1.5 rounded-lg text-red-600 hover:bg-red-50 cursor-pointer"
                >
                  <Trash2 className="w-3.5 h-3.5" />
                </button>
              </div>
            ))}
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
              className="w-full rounded-lg border border-slate-300 px-3 py-2 text-xs font-mono"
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
              className="w-full rounded-lg border border-slate-300 px-3 py-2 text-xs"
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
