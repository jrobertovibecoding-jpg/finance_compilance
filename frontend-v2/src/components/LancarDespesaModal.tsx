import { useEffect, useRef, useState, type FormEvent } from "react";
import { useMutation, useQueryClient } from "@tanstack/react-query";
import { FileCode2, Plus, Save, Sparkles, Trash2, X } from "lucide-react";
import { fetchMemoriaFornecedor, gravarDocumento } from "../lib/api";
import { formatBRL, todayISO } from "../lib/format";
import { parseXmlFiscal, type XmlImpostoParsed, type XmlParcelaParsed } from "../lib/xmlParser";
import { CentroCustoSelect } from "./CentroCustoSelect";

interface LancarDespesaModalProps {
  open: boolean;
  tenantId: string;
  onClose: () => void;
}

export function LancarDespesaModal({ open, tenantId, onClose }: LancarDespesaModalProps) {
  const queryClient = useQueryClient();
  const xmlInputRef = useRef<HTMLInputElement | null>(null);
  const hoje = todayISO();

  const [tipoDoc, setTipoDoc] = useState("FATURA");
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
  const [mostrarRetencoes, setMostrarRetencoes] = useState(false);
  const [impostos, setImpostos] = useState<XmlImpostoParsed[]>([]);
  const [parcelas, setParcelas] = useState<XmlParcelaParsed[]>([]);
  const [xmlInfo, setXmlInfo] = useState("");
  const [memoriaInfo, setMemoriaInfo] = useState("");
  const [erro, setErro] = useState("");

  // Limpa formulário ao fechar e permite fechar com tecla Escape
  useEffect(() => {
    if (!open) {
      setTipoDoc("FATURA");
      setNumeroDoc("");
      setFavorecido("");
      setCnpj("");
      setValorBruto("");
      setCategoriaDre("AUTO");
      setDescricao("");
      setPixOuBarras("");
      setMostrarRetencoes(false);
      setImpostos([]);
      setParcelas([]);
      setXmlInfo("");
      setMemoriaInfo("");
      setErro("");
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
      if (parsed.impostos.length > 0) {
        setMostrarRetencoes(true);
      }
      setXmlInfo(
        `XML ${parsed.tipo_doc} #${parsed.numero_doc} lido (${parsed.parcelas.length} parcela(s)${parsed.impostos.length > 0 ? `, ${parsed.impostos.length} retenção(ões)` : ""}).`
      );
    } catch (e) {
      setErro(e instanceof Error ? e.message : "Erro ao ler XML.");
    } finally {
      if (xmlInputRef.current) xmlInputRef.current.value = "";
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
    const descBase = descricao.trim();
    const numDocFinal = numeroDoc.trim() || `DOC-${Date.now().toString().slice(-6)}`;

    mutation.mutate({
      tipo_doc: tipoDoc,
      numero_doc: numDocFinal,
      favorecido: favorecido.trim(),
      cnpj: cnpj.replace(/\D/g, "") || "00000000000000",
      data_emissao: dataEmissao || hoje,
      vencimento,
      valor_bruto: valorNum,
      descricao: descBase.slice(0, 260),
      historico: descBase.slice(0, 480),
      ccusto: ccusto.trim() || "Geral",
      categoria_dre: categoriaDre !== "AUTO" ? categoriaDre : undefined,
      forma_pgto: formaPgto,
      linha_dig: isBoleto ? pixOuBarras.trim() : "",
      pix_chave: !isBoleto ? pixOuBarras.trim() : "",
      modo_retencao_parcelas: modoRetencao,
      impostos: impostos.filter((i) => i.valor > 0),
      parcelas: parcelas.filter((p) => p.valor > 0),
    });
  }

  return (
    <div className="fixed inset-0 z-50 bg-slate-950/60 backdrop-blur-xs flex items-center justify-center p-4 overflow-y-auto">
      <div className="w-full max-w-3xl bg-white rounded-2xl shadow-2xl border border-slate-200 overflow-hidden my-auto">
        <div className="bg-slate-900 px-6 py-4 flex items-center justify-between text-white">
          <div>
            <h2 className="text-base font-bold">Lançar Despesa / Nota Fiscal</h2>
            <p className="text-xs text-slate-400">Importe o XML da nota fiscal ou preencha manualmente com múltiplas parcelas</p>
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
                onChange={(e) => setTipoDoc(e.target.value)}
                className="w-full rounded-lg border border-slate-300 px-3 py-2 text-xs"
              >
                <option value="FATURA">Fatura / Boleto</option>
                <option value="NFE">NF-e (Mercadoria / Produto)</option>
                <option value="NFSE">NFS-e (Serviço)</option>
                <option value="RECIBO">Recibo / Pagamento Avulso</option>
                <option value="TRIBUTO">Imposto / Guia (DAS, DARF, Taxa)</option>
                <option value="CTE">Frete / Transporte (CT-e)</option>
                <option value="DESPESA_INTERNA">Despesa da Loja</option>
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
                <option value="DINHEIRO">DINHEIRO (CAIXA)</option>
                <option value="CARTAO">CARTÃO / DÉBITO</option>
                <option value="TRANSFERENCIA">TRANSFERÊNCIA</option>
                <option value="DEBITO AUTOMATICO">DÉBITO AUTOMÁTICO</option>
              </select>
            </div>
            <div>
              <label className="block text-[11px] font-semibold uppercase text-slate-600 mb-1">Categoria / Conta</label>
              <CentroCustoSelect tenantId={tenantId} value={ccusto} onChange={setCcusto} />
            </div>
            <div>
              <label className="block text-[11px] font-semibold uppercase text-slate-600 mb-1">Tipo de Gasto (Lucro)</label>
              <select
                value={categoriaDre}
                onChange={(e) => setCategoriaDre(e.target.value)}
                className="w-full rounded-lg border border-slate-300 bg-white px-3 py-2 text-xs"
              >
                <option value="AUTO">Automático (pela categoria)</option>
                <option value="CMV_PRODUCAO">Mercadorias / Compras (CMV)</option>
                <option value="DEDUCOES_IMPOSTOS">Impostos (Simples / ICMS)</option>
                <option value="VARIAVEIS_VENDAS">Entregas / Vendas / Maquininha</option>
                <option value="PESSOAL_FIXO">Equipe & Salários</option>
                <option value="FIXAS_OPERACIONAIS">Gastos Fixos (Aluguel / Luz / Adm.)</option>
                <option value="FINANCEIRAS">Taxas / Juros Bancários</option>
                <option value="INVESTIMENTOS">Investimentos / Equipamentos</option>
                <option value="RETIRADA_SOCIOS">Retirada de Sócios (Pró-Labore)</option>
              </select>
            </div>
          </div>

          {/* Retenções na Fonte — oculto por padrão para manter o formulário enxuto */}
          {!mostrarRetencoes && impostos.length === 0 ? (
            <div className="flex justify-end">
              <button
                type="button"
                onClick={() => setMostrarRetencoes(true)}
                className="text-[11px] font-semibold text-slate-500 hover:text-emerald-700 hover:underline cursor-pointer"
              >
                + Adicionar retenção de imposto na fonte (opcional)
              </button>
            </div>
          ) : (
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
                {impostos.length === 0 && (
                  <button
                    type="button"
                    onClick={() => setMostrarRetencoes(false)}
                    className="text-[11px] text-slate-400 hover:text-slate-700 px-1.5 cursor-pointer"
                  >
                    Ocultar
                  </button>
                )}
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
          )}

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
