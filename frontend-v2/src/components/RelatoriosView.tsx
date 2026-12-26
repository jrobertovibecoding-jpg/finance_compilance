import { Fragment, useMemo, useState } from "react";
import { useQuery } from "@tanstack/react-query";
import {
  ChevronDown,
  ChevronRight,
  Download,
  FileArchive,
  FileText,
  Paperclip,
  Printer,
  Search,
  ShieldAlert,
} from "lucide-react";
import {
  baixarAnexoTitulo,
  baixarFechamentoContabilZip,
  fetchDrePorCentroCusto,
  fetchReceber,
  fetchTitulos,
} from "../lib/api";
import { formatBRL, formatDateBR, todayISO } from "../lib/format";
import {
  agregarAuditoriaDossie,
  agregarComparativoMensal,
  agregarExtratoFornecedor,
  agregarItensNfe,
  agregarRaioX,
  agregarRelatorioFaccao,
  agregarRelatorioPessoal,
  isTituloPago,
  temComprovanteTitulo,
  type PessoalNatureza,
  type RaioXZoom,
  type RelatorioTipo,
} from "../lib/relatoriosEngine";
import { AnexosTituloModal } from "./AnexosTituloModal";
import logoBrocollis from "../assets/logo-brocollis.webp";

const NAT_LABELS: Record<Exclude<PessoalNatureza, "TODAS">, string> = {
  SALARIOS: "Salários",
  BONIFICACOES: "Bonificações / Comissões",
  DOMINGOS: "Domingos / Feriados",
  VT: "Vale Transporte",
  ALIMENTACAO: "Alimentação",
  FERIAS_RESC: "Férias / Rescisão",
  ENCARGOS: "Encargos / Outros",
};

const TITULOS_RELATORIO: Record<RelatorioTipo, string> = {
  GERENCIAL: "RELATÓRIO COMPLETO DE CONTAS A PAGAR",
  FECHAMENTO_CAIXA: "RELATÓRIO DE FECHAMENTO DE CAIXA (DIÁRIO / MENSAL)",
  PESSOAL: "GASTOS COM EQUIPE & SALÁRIOS",
  EXTRATO_FORNECEDOR: "EXTRATO CONSOLIDADO POR FORNECEDOR",
  FACCAO: "PRODUÇÃO & TERCEIRIZAÇÃO",
  DOSSIE: "PAGAMENTOS SEM COMPROVANTE (PENDÊNCIAS)",
  RAIOX: "MAIORES GASTOS — PARA ONDE VAI O DINHEIRO",
  EVOLUCAO: "EVOLUÇÃO MENSAL & VARIAÇÃO (6 MESES)",
  ITENS_NFE: "COMPRAS & PRODUTOS POR NOTA FISCAL (NF-e)",
  CCUSTO: "LUCRO & GASTOS POR CATEGORIA",
};

export function RelatoriosView({
  tenantId,
  workspaceNome = "Brocollis Gestão",
  workspaceCnpj,
}: {
  tenantId: string;
  workspaceNome?: string;
  workspaceCnpj?: string | null;
}) {
  const hoje = todayISO();
  const [tipo, setTipo] = useState<RelatorioTipo>("GERENCIAL");
  const [dataIni, setDataIni] = useState(`${hoje.slice(0, 7)}-01`);
  const [dataFim, setDataFim] = useState(hoje);
  const [statusFiltro, setStatusFiltro] = useState<"TODOS" | "ABERTOS" | "PAGOS">("TODOS");
  const [busca, setBusca] = useState("");
  const [baixandoZip, setBaixandoZip] = useState(false);
  const [msg, setMsg] = useState("");

  // Filtros específicos — Pessoal
  const [pesModo, setPesModo] = useState<"COLABORADOR" | "FILIAL" | "CUSTO_REAL" | "PROVISAO">("COLABORADOR");
  const [pesFilial, setPesFilial] = useState("TODAS");
  const [pesNat, setPesNat] = useState<PessoalNatureza>("TODAS");

  // Filtros específicos — Facção
  const [facOficina, setFacOficina] = useState("TODAS");
  const [facRegime, setFacRegime] = useState<"TODOS" | "COM_NF" | "SEM_NF">("TODOS");

  // Filtros específicos — Raio-X
  const [raioxZoom, setRaioxZoom] = useState<RaioXZoom>("TODOS");

  // DRE por Centro de Custo
  const now = new Date();
  const [anoCc, setAnoCc] = useState(now.getFullYear());
  const [mesCc, setMesCc] = useState(now.getMonth() + 1);

  // Acordeões expandidos (por colaborador, fornecedor ou oficina)
  const [expandidos, setExpandidos] = useState<Record<string, boolean>>({});
  const [anexoModal, setAnexoModal] = useState<{ id: string; rotulo: string } | null>(null);

  const { data: titulos = [], isLoading } = useQuery({
    queryKey: ["titulos", tenantId],
    queryFn: fetchTitulos,
    staleTime: 30_000,
  });

  const { data: dreCc, isLoading: loadingCc } = useQuery({
    queryKey: ["dre-ccusto", tenantId, anoCc, mesCc],
    queryFn: () => fetchDrePorCentroCusto(anoCc, mesCc),
    enabled: tipo === "CCUSTO",
    staleTime: 30_000,
  });

  const { data: receberData, isLoading: loadingReceber } = useQuery({
    queryKey: ["receber", tenantId],
    queryFn: fetchReceber,
    enabled: tipo === "FECHAMENTO_CAIXA",
    staleTime: 30_000,
  });

  function toggleExpand(key: string) {
    setExpandidos((prev) => ({ ...prev, [key]: !prev[key] }));
  }

  function definirPeriodo(preset: "mes" | "30d" | "ano") {
    const d = new Date();
    const y = d.getFullYear();
    const m = String(d.getMonth() + 1).padStart(2, "0");
    if (preset === "mes") {
      const ult = new Date(y, d.getMonth() + 1, 0).getDate();
      setDataIni(`${y}-${m}-01`);
      setDataFim(`${y}-${m}-${String(ult).padStart(2, "0")}`);
    } else if (preset === "30d") {
      const fim = new Date(d.getTime() + 30 * 86400_000).toISOString().slice(0, 10);
      setDataIni(hoje);
      setDataFim(fim);
    } else {
      setDataIni(`${y}-01-01`);
      setDataFim(`${y}-12-31`);
    }
  }

  // Base filtrada por período + status (usada por todos os relatórios baseados em títulos)
  const basePeriodo = useMemo(() => {
    return titulos.filter((t) => {
      const pago = isTituloPago(t);
      if (statusFiltro === "ABERTOS" && pago) return false;
      if (statusFiltro === "PAGOS" && !pago) return false;
      const dt = t.vencimento || "";
      if (tipo !== "EVOLUCAO") {
        if (dataIni && dt && dt < dataIni) return false;
        if (dataFim && dt && dt > dataFim) return false;
      }
      return true;
    });
  }, [titulos, dataIni, dataFim, statusFiltro, tipo]);

  const filtradosGerencial = useMemo(() => {
    const q = busca.trim().toLowerCase();
    if (!q) return basePeriodo;
    return basePeriodo.filter(
      (t) =>
        t.favorecido.toLowerCase().includes(q) ||
        (t.ccusto || "").toLowerCase().includes(q) ||
        t.doc.toLowerCase().includes(q) ||
        t.descricao.toLowerCase().includes(q)
    );
  }, [basePeriodo, busca]);

  const totaisGerencial = useMemo(() => {
    let total = 0;
    let pagos = 0;
    let abertos = 0;
    for (const t of filtradosGerencial) {
      const v = Number(t.valor || 0);
      total += v;
      if (isTituloPago(t)) pagos += v;
      else abertos += v;
    }
    return { qtd: filtradosGerencial.length, total, pagos, abertos };
  }, [filtradosGerencial]);

  const dadosPessoal = useMemo(
    () =>
      tipo === "PESSOAL"
        ? agregarRelatorioPessoal(basePeriodo, { filialFiltro: pesFilial, natFiltro: pesNat, busca })
        : null,
    [tipo, basePeriodo, pesFilial, pesNat, busca]
  );

  const dadosFornecedores = useMemo(() => {
    if (tipo !== "EXTRATO_FORNECEDOR") return [];
    const q = busca.trim().toLowerCase();
    const grupos = agregarExtratoFornecedor(basePeriodo);
    if (!q) return grupos;
    return grupos.filter(
      (g) => g.nome.toLowerCase().includes(q) || g.cnpj.toLowerCase().includes(q)
    );
  }, [tipo, basePeriodo, busca]);

  const dadosFaccao = useMemo(
    () =>
      tipo === "FACCAO"
        ? agregarRelatorioFaccao(basePeriodo, { oficinaFiltro: facOficina, regime: facRegime, busca })
        : null,
    [tipo, basePeriodo, facOficina, facRegime, busca]
  );

  const dadosDossie = useMemo(
    () => (tipo === "DOSSIE" ? agregarAuditoriaDossie(basePeriodo) : null),
    [tipo, basePeriodo]
  );

  const dadosRaioX = useMemo(
    () => (tipo === "RAIOX" ? agregarRaioX(basePeriodo, raioxZoom) : null),
    [tipo, basePeriodo, raioxZoom]
  );

  const dadosEvolucao = useMemo(
    () => (tipo === "EVOLUCAO" ? agregarComparativoMensal(basePeriodo) : null),
    [tipo, basePeriodo]
  );

  const dadosItens = useMemo(
    () => (tipo === "ITENS_NFE" ? agregarItensNfe(basePeriodo, busca) : []),
    [tipo, basePeriodo, busca]
  );

  const dadosFechamentoCaixa = useMemo(() => {
    if (tipo !== "FECHAMENTO_CAIXA") return null;
    const mapa = new Map<
      string,
      {
        data: string;
        dinheiro: number;
        pix: number;
        debito: number;
        credito: number;
        outros: number;
        taxas: number;
        sangrias: number;
        bruto: number;
        liquido: number;
        qtd: number;
        observacoes: string[];
      }
    >();
    const ensure = (dt: string) => {
      let row = mapa.get(dt);
      if (!row) {
        row = {
          data: dt,
          dinheiro: 0,
          pix: 0,
          debito: 0,
          credito: 0,
          outros: 0,
          taxas: 0,
          sangrias: 0,
          bruto: 0,
          liquido: 0,
          qtd: 0,
          observacoes: [],
        };
        mapa.set(dt, row);
      }
      return row;
    };

    const recList = receberData?.titulos || [];
    for (const r of recList) {
      const dt = (r.dt_emissao || r.dt_vencimento || "").slice(0, 10);
      if (!dt) continue;
      if (dataIni && dt < dataIni) continue;
      if (dataFim && dt > dataFim) continue;
      const row = ensure(dt);
      const forma = (r.forma_pgto || "").toUpperCase();
      const bruto = Number(r.valor_bruto || 0);
      const taxa = Number(r.desconto_taxa || 0);
      if (forma.includes("DINHEIRO") || forma.includes("ESPECIE")) row.dinheiro += bruto;
      else if (forma.includes("PIX")) row.pix += bruto;
      else if (forma.includes("DEBITO")) row.debito += bruto;
      else if (forma.includes("CREDITO")) row.credito += bruto;
      else row.outros += bruto;
      row.taxas += taxa;
      row.bruto += bruto;
      row.qtd += 1;
      if (r.observacao && !row.observacoes.includes(r.observacao)) {
        row.observacoes.push(r.observacao);
      }
    }

    for (const t of titulos) {
      const ehSangria =
        (t.tipo || "").toUpperCase() === "SANGRIA_CAIXA" ||
        (t.doc || "").toUpperCase().startsWith("SANG-");
      if (!ehSangria) continue;
      const dt = (t.vencimento || "").slice(0, 10);
      if (!dt) continue;
      if (dataIni && dt < dataIni) continue;
      if (dataFim && dt > dataFim) continue;
      const row = ensure(dt);
      row.sangrias += Number(t.valor || 0);
    }

    const linhas = Array.from(mapa.values())
      .map((r) => ({ ...r, liquido: r.bruto - r.taxas - r.sangrias }))
      .sort((a, b) => b.data.localeCompare(a.data));

    const totais = linhas.reduce(
      (acc, r) => ({
        dinheiro: acc.dinheiro + r.dinheiro,
        pix: acc.pix + r.pix,
        debito: acc.debito + r.debito,
        credito: acc.credito + r.credito,
        outros: acc.outros + r.outros,
        taxas: acc.taxas + r.taxas,
        sangrias: acc.sangrias + r.sangrias,
        bruto: acc.bruto + r.bruto,
        liquido: acc.liquido + r.liquido,
      }),
      { dinheiro: 0, pix: 0, debito: 0, credito: 0, outros: 0, taxas: 0, sangrias: 0, bruto: 0, liquido: 0 }
    );
    return { linhas, totais };
  }, [tipo, receberData, titulos, dataIni, dataFim]);

  function exportarCsv() {
    let header = "";
    let rows: string[] = [];
    if (tipo === "FECHAMENTO_CAIXA" && dadosFechamentoCaixa) {
      header = "Data;Dinheiro;PIX;Cartao_Debito;Cartao_Credito;Outros;Total_Bruto;Taxas_Cartao;Sangrias;Liquido_Caixa;Observacoes\n";
      rows = dadosFechamentoCaixa.linhas.map((r) =>
        [
          formatDateBR(r.data),
          r.dinheiro.toFixed(2).replace(".", ","),
          r.pix.toFixed(2).replace(".", ","),
          r.debito.toFixed(2).replace(".", ","),
          r.credito.toFixed(2).replace(".", ","),
          r.outros.toFixed(2).replace(".", ","),
          r.bruto.toFixed(2).replace(".", ","),
          r.taxas.toFixed(2).replace(".", ","),
          r.sangrias.toFixed(2).replace(".", ","),
          r.liquido.toFixed(2).replace(".", ","),
          r.observacoes.join(" | ").replace(/;/g, ","),
        ].join(";")
      );
    } else if (tipo === "PESSOAL" && dadosPessoal) {
      header = "Colaborador;CPF;Filial;Salarios;Bonificacoes;Domingos;VT;Alimentacao;Ferias_Resc;Encargos;Total\n";
      rows = dadosPessoal.colaboradores.map((c) =>
        [
          c.nome.replace(/;/g, ","),
          c.cpf,
          c.filial,
          c.salarios.toFixed(2).replace(".", ","),
          c.bonificacoes.toFixed(2).replace(".", ","),
          c.domingos.toFixed(2).replace(".", ","),
          c.vt.toFixed(2).replace(".", ","),
          c.alimentacao.toFixed(2).replace(".", ","),
          c.feriasResc.toFixed(2).replace(".", ","),
          c.encargos.toFixed(2).replace(".", ","),
          c.total.toFixed(2).replace(".", ","),
        ].join(";")
      );
    } else if (tipo === "EXTRATO_FORNECEDOR") {
      header = "Fornecedor;CNPJ;Qtd_NFs;Comprovantes;Pago;Em_Aberto;Total\n";
      rows = dadosFornecedores.map((g) =>
        [
          g.nome.replace(/;/g, ","),
          g.cnpj,
          g.itens.length,
          `${g.comComp}/${g.itens.length}`,
          g.pago.toFixed(2).replace(".", ","),
          g.aberto.toFixed(2).replace(".", ","),
          g.total.toFixed(2).replace(".", ","),
        ].join(";")
      );
    } else if (tipo === "FACCAO" && dadosFaccao) {
      header = "Oficina;CNPJ;Docs;Com_NF;Romaneio;Pecas;Custo_Medio_Peca;Total\n";
      rows = dadosFaccao.oficinas.map((o) =>
        [
          o.nome.replace(/;/g, ","),
          o.cnpj,
          o.qtdDocs,
          o.qtdComNf,
          o.qtdSemNf,
          o.totalPecas,
          o.custoMedioPeca.toFixed(2).replace(".", ","),
          o.totalValor.toFixed(2).replace(".", ","),
        ].join(";")
      );
    } else if (tipo === "ITENS_NFE") {
      header = "Vencimento;Doc;Fornecedor;Codigo;Produto;NCM;CFOP;Qtd;Unitario;Total\n";
      rows = dadosItens.map((it) =>
        [
          formatDateBR(it.vencimento),
          it.doc,
          it.fornecedor.replace(/;/g, ","),
          it.codigo,
          it.descricao.replace(/;/g, ","),
          it.ncm,
          it.cfop,
          it.quantidade.toFixed(2).replace(".", ","),
          it.valorUnitario.toFixed(2).replace(".", ","),
          it.valorTotal.toFixed(2).replace(".", ","),
        ].join(";")
      );
    } else {
      header = "Vencimento;Documento;Favorecido;CNPJ;Centro de Custo;Meio Pgto;Status;Valor\n";
      rows = filtradosGerencial.map((t) =>
        [
          formatDateBR(t.vencimento),
          t.doc,
          t.favorecido.replace(/;/g, ","),
          t.cnpj,
          (t.ccusto || "").replace(/;/g, ","),
          t.meio_pgto || "",
          t.status,
          Number(t.valor || 0).toFixed(2).replace(".", ","),
        ].join(";")
      );
    }
    const blob = new Blob(["\uFEFF" + header + rows.join("\n")], { type: "text/csv;charset=utf-8" });
    const url = URL.createObjectURL(blob);
    const a = document.createElement("a");
    a.href = url;
    a.download = `relatorio_${tipo.toLowerCase()}_${dataIni}_a_${dataFim}.csv`;
    document.body.appendChild(a);
    a.click();
    a.remove();
    URL.revokeObjectURL(url);
  }

  function renderBotaoComprovante(tituloId: string, doc: string, temAnx: boolean, primeiroId?: string, primeiroNome?: string) {
    if (temAnx && primeiroId) {
      return (
        <div className="inline-flex items-center gap-1 print:hidden">
          <button
            type="button"
            onClick={(e) => {
              e.stopPropagation();
              baixarAnexoTitulo(primeiroId, primeiroNome || "comprovante.pdf").catch((err) =>
                setMsg(err instanceof Error ? err.message : "Erro ao abrir comprovante.")
              );
            }}
            className="inline-flex items-center gap-1 px-2 py-0.5 rounded-md bg-emerald-50 border border-emerald-200 text-emerald-700 hover:bg-emerald-100 text-[11px] font-semibold cursor-pointer"
          >
            <Paperclip className="w-3 h-3" />
            Abrir
          </button>
          <button
            type="button"
            onClick={(e) => {
              e.stopPropagation();
              setAnexoModal({ id: tituloId, rotulo: `Doc: ${doc || tituloId}` });
            }}
            className="px-1.5 py-0.5 rounded-md border border-slate-200 text-slate-500 hover:bg-slate-100 text-[10px] font-semibold cursor-pointer"
            title="Gerenciar anexos"
          >
            +
          </button>
        </div>
      );
    }
    return (
      <button
        type="button"
        onClick={(e) => {
          e.stopPropagation();
          setAnexoModal({ id: tituloId, rotulo: `Doc: ${doc || tituloId}` });
        }}
        className="inline-flex items-center gap-1 px-2 py-0.5 rounded-md bg-slate-50 border border-slate-200 text-slate-600 hover:bg-slate-100 text-[11px] font-medium cursor-pointer print:hidden"
      >
        + Anexar
      </button>
    );
  }

  return (
    <div className="space-y-4">
      {/* CABEÇALHO OFICIAL PARA IMPRESSÃO A4 / PDF */}
      <div className="hidden print:flex items-center justify-between border-b-2 border-slate-900 pb-3 mb-3">
        <div className="flex items-center gap-3">
          <img
            src={logoBrocollis}
            alt="Brocollis Gestão"
            className="w-9 h-9 rounded-lg object-cover border border-emerald-700/30 bg-[#06382B]"
          />
          <div>
            <div className="text-sm font-extrabold text-slate-900 uppercase tracking-tight">
              {TITULOS_RELATORIO[tipo]}
            </div>
            <div className="text-[11px] font-semibold text-slate-600">
              {workspaceNome}
              {workspaceCnpj ? ` • CNPJ ${workspaceCnpj}` : ""}
            </div>
          </div>
        </div>
        <div className="text-right text-[10px] text-slate-600">
          <div className="font-bold text-slate-900">
            Período: {formatDateBR(dataIni)} até {formatDateBR(dataFim)}
          </div>
          <div>Emitido em {new Date().toLocaleString("pt-BR")}</div>
        </div>
      </div>

      {/* BARRA SUPERIOR — SELETOR DE RELATÓRIO + AÇÕES */}
      <div className="bg-white rounded-xl border border-slate-200 p-4 shadow-xs flex flex-wrap items-center justify-between gap-3 print:hidden">
        <div className="flex flex-wrap items-center gap-2.5">
          <label className="text-[11px] font-bold uppercase text-slate-500 flex items-center gap-1.5">
            <FileText className="w-3.5 h-3.5 text-emerald-600" />
            Relatório:
          </label>
          <select
            value={tipo}
            onChange={(e) => {
              setTipo(e.target.value as RelatorioTipo);
              setExpandidos({});
            }}
            className="rounded-lg border-2 border-emerald-600/30 bg-slate-50 px-3 py-1.5 text-xs font-bold text-slate-900 min-w-72 cursor-pointer focus:border-emerald-600 focus:outline-none"
          >
            <optgroup label="Financeiro & Lucro">
              <option value="FECHAMENTO_CAIXA">Fechamento de Caixa (Diário / Mensal)</option>
              <option value="GERENCIAL">Relatório Completo de Contas a Pagar</option>
              <option value="CCUSTO">Lucro & Gastos por Categoria</option>
              <option value="RAIOX">Maiores Gastos (Para Onde Vai o Dinheiro)</option>
              <option value="EVOLUCAO">Evolução Mensal (Últimos 6 Meses)</option>
            </optgroup>
            <optgroup label="Fornecedores, Equipe & Compras">
              <option value="EXTRATO_FORNECEDOR">Extrato por Fornecedor (c/ Comprovantes)</option>
              <option value="PESSOAL">Gastos com Equipe & Salários</option>
              <option value="ITENS_NFE">Compras & Produtos por Nota Fiscal (NF-e)</option>
              <option value="DOSSIE">Pagamentos sem Comprovante (Pendências)</option>
            </optgroup>
          </select>
        </div>

        <div className="flex flex-wrap items-center gap-2">
          <button
            type="button"
            disabled={baixandoZip}
            onClick={async () => {
              setBaixandoZip(true);
              setMsg("");
              try {
                await baixarFechamentoContabilZip(dataIni, dataFim);
                setMsg("Pacote de Fechamento Contábil (.ZIP) baixado com sucesso!");
              } catch (e) {
                setMsg(e instanceof Error ? e.message : "Erro ao gerar ZIP.");
              } finally {
                setBaixandoZip(false);
              }
            }}
            className="inline-flex items-center gap-1.5 px-3 py-2 rounded-lg bg-slate-900 hover:bg-slate-800 text-white text-xs font-semibold cursor-pointer"
          >
            <FileArchive className="w-3.5 h-3.5" />
            {baixandoZip ? "Gerando ZIP..." : "Pacote .ZIP"}
          </button>
          {tipo !== "CCUSTO" && (
            <button
              type="button"
              onClick={exportarCsv}
              className="inline-flex items-center gap-1.5 px-3 py-2 rounded-lg border border-slate-300 bg-white hover:bg-slate-50 text-xs font-semibold text-slate-700 cursor-pointer"
            >
              <Download className="w-3.5 h-3.5" />
              Excel/CSV
            </button>
          )}
          <button
            type="button"
            onClick={() => window.print()}
            className="inline-flex items-center gap-1.5 px-3 py-2 rounded-lg bg-emerald-600 hover:bg-emerald-700 text-white text-xs font-semibold cursor-pointer"
          >
            <Printer className="w-3.5 h-3.5" />
            Imprimir / PDF
          </button>
        </div>
      </div>

      {msg && (
        <div className="rounded-xl bg-emerald-50 border border-emerald-200 px-4 py-2.5 text-xs font-semibold text-emerald-800 print:hidden">
          {msg}
        </div>
      )}

      {/* BARRA DE FILTROS GERAIS (quando não for CCUSTO) */}
      {tipo !== "CCUSTO" && (
        <div className="bg-white rounded-xl border border-slate-200 p-3.5 shadow-xs space-y-3 print:hidden">
          <div className="flex flex-wrap items-center gap-2.5">
            {tipo !== "EVOLUCAO" && (
              <>
                <input
                  type="date"
                  value={dataIni}
                  onChange={(e) => setDataIni(e.target.value)}
                  className="rounded-lg border border-slate-300 px-2.5 py-1.5 text-xs"
                />
                <span className="text-xs text-slate-400">até</span>
                <input
                  type="date"
                  value={dataFim}
                  onChange={(e) => setDataFim(e.target.value)}
                  className="rounded-lg border border-slate-300 px-2.5 py-1.5 text-xs"
                />
                <div className="inline-flex items-center gap-1">
                  <button type="button" onClick={() => definirPeriodo("mes")} className="px-2 py-1 rounded-md border border-slate-200 text-[11px] font-semibold text-slate-600 hover:bg-slate-100 cursor-pointer">
                    Mês Atual
                  </button>
                  <button type="button" onClick={() => definirPeriodo("30d")} className="px-2 py-1 rounded-md border border-slate-200 text-[11px] font-semibold text-slate-600 hover:bg-slate-100 cursor-pointer">
                    Próx. 30d
                  </button>
                  <button type="button" onClick={() => definirPeriodo("ano")} className="px-2 py-1 rounded-md border border-slate-200 text-[11px] font-semibold text-slate-600 hover:bg-slate-100 cursor-pointer">
                    Ano Todo
                  </button>
                </div>
              </>
            )}

            {tipo !== "DOSSIE" && (
              <select
                value={statusFiltro}
                onChange={(e) => setStatusFiltro(e.target.value as "TODOS" | "ABERTOS" | "PAGOS")}
                className="rounded-lg border border-slate-300 bg-white px-2.5 py-1.5 text-xs font-semibold"
              >
                <option value="TODOS">Todos os Status</option>
                <option value="ABERTOS">Somente Em Aberto</option>
                <option value="PAGOS">Somente Pagos / Baixados</option>
              </select>
            )}

            {["GERENCIAL", "PESSOAL", "EXTRATO_FORNECEDOR", "FACCAO", "ITENS_NFE"].includes(tipo) && (
              <div className="relative flex-1 min-w-52">
                <Search className="w-3.5 h-3.5 text-slate-400 absolute left-3 top-1/2 -translate-y-1/2" />
                <input
                  type="search"
                  value={busca}
                  onChange={(e) => setBusca(e.target.value)}
                  placeholder={
                    tipo === "PESSOAL"
                      ? "Buscar colaborador, CPF ou fornecedor..."
                      : tipo === "ITENS_NFE"
                        ? "Buscar produto, mercadoria, marca ou NCM..."
                        : "Filtrar fornecedor, categoria ou documento..."
                  }
                  className="w-full pl-8 pr-3 py-1.5 rounded-lg border border-slate-300 text-xs"
                />
              </div>
            )}
          </div>

          {/* Filtros contextuais — PESSOAL */}
          {tipo === "PESSOAL" && dadosPessoal && (
            <div className="flex flex-wrap items-center gap-2.5 pt-2 border-t border-slate-100">
              <div className="inline-flex bg-slate-100 p-0.5 rounded-lg">
                {(
                  [
                    ["COLABORADOR", "Por Colaborador (Clique p/ Histórico)"],
                    ["FILIAL", "Resumo por Filial"],
                    ["CUSTO_REAL", "Custo Real (VT 6% / VR 20%)"],
                    ["PROVISAO", "Provisão (13º / Férias / FGTS)"],
                  ] as const
                ).map(([val, lbl]) => (
                  <button
                    key={val}
                    type="button"
                    onClick={() => setPesModo(val)}
                    className={`px-2.5 py-1 rounded-md text-[11px] font-semibold cursor-pointer ${
                      pesModo === val ? "bg-emerald-600 text-white" : "text-slate-600 hover:text-slate-900"
                    }`}
                  >
                    {lbl}
                  </button>
                ))}
              </div>
              <select
                value={pesFilial}
                onChange={(e) => setPesFilial(e.target.value)}
                className="rounded-lg border border-slate-300 bg-white px-2.5 py-1 text-xs font-semibold"
              >
                <option value="TODAS">Todas as Filiais</option>
                {dadosPessoal.filiaisDisponiveis.map((f) => (
                  <option key={f} value={f}>{f}</option>
                ))}
              </select>
              <select
                value={pesNat}
                onChange={(e) => setPesNat(e.target.value as PessoalNatureza)}
                className="rounded-lg border border-slate-300 bg-white px-2.5 py-1 text-xs font-semibold"
              >
                <option value="TODAS">Todas as Naturezas</option>
                {Object.entries(NAT_LABELS).map(([k, v]) => (
                  <option key={k} value={k}>{v}</option>
                ))}
              </select>
            </div>
          )}

          {/* Filtros contextuais — FACÇÃO */}
          {tipo === "FACCAO" && dadosFaccao && (
            <div className="flex flex-wrap items-center gap-2.5 pt-2 border-t border-slate-100">
              <select
                value={facOficina}
                onChange={(e) => setFacOficina(e.target.value)}
                className="rounded-lg border border-slate-300 bg-white px-2.5 py-1 text-xs font-semibold"
              >
                <option value="TODAS">Todas as Faccionistas / Oficinas</option>
                {dadosFaccao.oficinasDisponiveis.map((o) => (
                  <option key={o} value={o}>{o}</option>
                ))}
              </select>
              <select
                value={facRegime}
                onChange={(e) => setFacRegime(e.target.value as "TODOS" | "COM_NF" | "SEM_NF")}
                className="rounded-lg border border-slate-300 bg-white px-2.5 py-1 text-xs font-semibold"
              >
                <option value="TODOS">Todos (Com NF + Romaneio)</option>
                <option value="COM_NF">Somente Com NF (1.124)</option>
                <option value="SEM_NF">Somente Romaneio (Sem NF)</option>
              </select>
            </div>
          )}

          {/* Filtros contextuais — RAIO-X */}
          {tipo === "RAIOX" && (
            <div className="flex flex-wrap items-center gap-1.5 pt-2 border-t border-slate-100">
              <span className="text-[11px] font-bold text-slate-500 mr-1">Zoom de Consumo:</span>
              {(
                [
                  ["TODOS", "Visão Geral"],
                  ["PRODUCAO", "Mercadorias & Compras"],
                  ["OCUPACAO", "Ponto (Aluguel/Luz/Net)"],
                  ["FRETES", "Entregas & Fretes"],
                  ["OPERACIONAL", "Manutenção, TI & Adm."],
                ] as const
              ).map(([z, lbl]) => (
                <button
                  key={z}
                  type="button"
                  onClick={() => setRaioxZoom(z)}
                  className={`px-2.5 py-1 rounded-md text-[11px] font-semibold cursor-pointer ${
                    raioxZoom === z
                      ? "bg-slate-900 text-white"
                      : "bg-slate-100 text-slate-700 hover:bg-slate-200"
                  }`}
                >
                  {lbl}
                </button>
              ))}
            </div>
          )}
        </div>
      )}

      {/* ================================================================= */}
      {/* 1. DESPESAS COM PESSOAL (CLIQUE NO NOME -> HISTÓRICO COMPLETO)    */}
      {/* ================================================================= */}
      {tipo === "PESSOAL" && dadosPessoal && (
        <div className="space-y-4">
          <div className="grid grid-cols-1 sm:grid-cols-4 gap-4">
            <div className="bg-white rounded-xl border border-slate-200 p-4 shadow-xs">
              <div className="text-[11px] font-semibold uppercase text-slate-500">Colaboradores / Benef.</div>
              <div className="mt-1 text-xl font-bold text-slate-900 tabular-nums">{dadosPessoal.colaboradores.length}</div>
            </div>
            <div className="bg-white rounded-xl border border-slate-200 p-4 shadow-xs">
              <div className="text-[11px] font-semibold uppercase text-slate-500">Total Pessoal</div>
              <div className="mt-1 text-xl font-bold text-slate-900 tabular-nums">{formatBRL(dadosPessoal.totalGeral)}</div>
            </div>
            <div className="bg-white rounded-xl border border-slate-200 p-4 shadow-xs">
              <div className="text-[11px] font-semibold uppercase text-emerald-700">Pago / Baixado</div>
              <div className="mt-1 text-xl font-bold text-emerald-700 tabular-nums">{formatBRL(dadosPessoal.totalPago)}</div>
            </div>
            <div className="bg-white rounded-xl border border-slate-200 p-4 shadow-xs">
              <div className="text-[11px] font-semibold uppercase text-amber-700">Em Aberto</div>
              <div className="mt-1 text-xl font-bold text-amber-700 tabular-nums">{formatBRL(dadosPessoal.totalAberto)}</div>
            </div>
          </div>

          {pesModo === "FILIAL" ? (
            <div className="bg-white rounded-xl border border-slate-200 shadow-xs overflow-x-auto">
              <table className="w-full text-left text-xs border-collapse">
                <thead>
                  <tr className="bg-slate-50 border-b border-slate-200 text-[10px] uppercase text-slate-500">
                    <th className="px-3 py-2.5">Filial / Unidade</th>
                    <th className="px-3 py-2.5 text-right">Salários</th>
                    <th className="px-3 py-2.5 text-right">Bonif.</th>
                    <th className="px-3 py-2.5 text-right">Domingos</th>
                    <th className="px-3 py-2.5 text-right">VT</th>
                    <th className="px-3 py-2.5 text-right">Alimentação</th>
                    <th className="px-3 py-2.5 text-right">Férias/Resc.</th>
                    <th className="px-3 py-2.5 text-right">Encargos</th>
                    <th className="px-3 py-2.5 text-right">Total</th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-slate-100">
                  {dadosPessoal.filiais.map((f) => (
                    <tr key={f.filial} className="hover:bg-slate-50">
                      <td className="px-3 py-2.5 font-bold text-slate-900">{f.filial}</td>
                      <td className="px-3 py-2.5 text-right tabular-nums">{formatBRL(f.salarios)}</td>
                      <td className="px-3 py-2.5 text-right tabular-nums">{formatBRL(f.bonificacoes)}</td>
                      <td className="px-3 py-2.5 text-right tabular-nums">{formatBRL(f.domingos)}</td>
                      <td className="px-3 py-2.5 text-right tabular-nums">{formatBRL(f.vt)}</td>
                      <td className="px-3 py-2.5 text-right tabular-nums">{formatBRL(f.alimentacao)}</td>
                      <td className="px-3 py-2.5 text-right tabular-nums">{formatBRL(f.feriasResc)}</td>
                      <td className="px-3 py-2.5 text-right tabular-nums">{formatBRL(f.encargos)}</td>
                      <td className="px-3 py-2.5 text-right font-extrabold text-slate-900 tabular-nums">{formatBRL(f.total)}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          ) : (
            <div className="bg-white rounded-xl border border-slate-200 shadow-xs overflow-x-auto">
              <div className="px-4 py-2.5 bg-slate-50 border-b border-slate-200 text-[11px] text-slate-600 flex items-center justify-between print:hidden">
                <span>
                  {pesModo === "COLABORADOR" && "Clique no nome do colaborador para abrir todo o histórico de pagamentos e comprovantes."}
                  {pesModo === "CUSTO_REAL" && "Custo Real Empresa: desconta automaticamente 6% de VT sobre salário (limitado ao VT) e 20% de coparticipação VR."}
                  {pesModo === "PROVISAO" && "Provisão Mensal Trabalhista: 13º (1/12), Férias + 1/3 (1/9) e FGTS 8% sobre base salarial."}
                </span>
              </div>
              {dadosPessoal.colaboradores.length === 0 ? (
                <div className="p-8 text-center text-xs text-slate-500">Nenhuma despesa de pessoal encontrada neste período.</div>
              ) : (
                <table className="w-full text-left text-xs border-collapse">
                  <thead>
                    <tr className="bg-slate-900 text-white text-[10px] uppercase">
                      <th className="px-3 py-2.5">
                        Colaborador <span className="print:hidden">(clique p/ histórico)</span>
                      </th>
                      <th className="px-3 py-2.5">Filial</th>
                      {pesModo === "COLABORADOR" && (
                        <>
                          <th className="px-3 py-2.5 text-right">Salários</th>
                          <th className="px-3 py-2.5 text-right">Bonif./Dom.</th>
                          <th className="px-3 py-2.5 text-right">VT / VR</th>
                          <th className="px-3 py-2.5 text-right">Outros</th>
                          <th className="px-3 py-2.5 text-center">Pgtos</th>
                          <th className="px-3 py-2.5 text-right">Total</th>
                        </>
                      )}
                      {pesModo === "CUSTO_REAL" && (
                        <>
                          <th className="px-3 py-2.5 text-right">Bruto Pago</th>
                          <th className="px-3 py-2.5 text-right">Desc. VT (6%)</th>
                          <th className="px-3 py-2.5 text-right">Desc. VR (20%)</th>
                          <th className="px-3 py-2.5 text-right">Custo Real Empresa</th>
                        </>
                      )}
                      {pesModo === "PROVISAO" && (
                        <>
                          <th className="px-3 py-2.5 text-right">Base Salarial</th>
                          <th className="px-3 py-2.5 text-right">13º (1/12)</th>
                          <th className="px-3 py-2.5 text-right">Férias + 1/3</th>
                          <th className="px-3 py-2.5 text-right">FGTS (8%)</th>
                          <th className="px-3 py-2.5 text-right">Total Provisão</th>
                        </>
                      )}
                    </tr>
                  </thead>
                  <tbody className="divide-y divide-slate-100">
                    {dadosPessoal.colaboradores.map((c) => {
                      const aberto = Boolean(expandidos[c.key]);
                      const descVt = Math.min(c.vt, c.salarios * 0.06);
                      const descVr = c.alimentacao * 0.2;
                      const custoReal = Math.max(0, c.total - descVt - descVr);
                      const baseSal = c.salarios;
                      const prov13 = baseSal / 12;
                      const provFerias = (baseSal / 12) * (4 / 3);
                      const provFgts = (baseSal + prov13 + provFerias) * 0.08;
                      const totProv = prov13 + provFerias + provFgts;
                      const colSpan = pesModo === "COLABORADOR" ? 8 : pesModo === "CUSTO_REAL" ? 6 : 7;

                      return (
                        <Fragment key={c.key}>
                          <tr
                            onClick={() => toggleExpand(c.key)}
                            className="hover:bg-emerald-50/50 cursor-pointer transition-colors"
                          >
                            <td className="px-3 py-2.5 font-bold text-slate-900">
                              <div className="flex items-center gap-1.5">
                                {aberto ? (
                                  <ChevronDown className="w-3.5 h-3.5 text-emerald-600 shrink-0" />
                                ) : (
                                  <ChevronRight className="w-3.5 h-3.5 text-slate-400 shrink-0" />
                                )}
                                <span>{c.nome}</span>
                                {c.cpf && c.cpf !== "—" && (
                                  <span className="text-[10px] font-mono text-slate-400 font-normal">({c.cpf})</span>
                                )}
                              </div>
                            </td>
                            <td className="px-3 py-2.5 text-slate-600">{c.filial}</td>
                            {pesModo === "COLABORADOR" && (
                              <>
                                <td className="px-3 py-2.5 text-right tabular-nums">{formatBRL(c.salarios)}</td>
                                <td className="px-3 py-2.5 text-right tabular-nums">{formatBRL(c.bonificacoes + c.domingos)}</td>
                                <td className="px-3 py-2.5 text-right tabular-nums">{formatBRL(c.vt + c.alimentacao)}</td>
                                <td className="px-3 py-2.5 text-right tabular-nums">{formatBRL(c.feriasResc + c.encargos)}</td>
                                <td className="px-3 py-2.5 text-center font-semibold text-slate-600">{c.pagamentos.length}</td>
                                <td className="px-3 py-2.5 text-right font-extrabold text-slate-900 tabular-nums">{formatBRL(c.total)}</td>
                              </>
                            )}
                            {pesModo === "CUSTO_REAL" && (
                              <>
                                <td className="px-3 py-2.5 text-right tabular-nums">{formatBRL(c.total)}</td>
                                <td className="px-3 py-2.5 text-right tabular-nums text-emerald-700">-{formatBRL(descVt)}</td>
                                <td className="px-3 py-2.5 text-right tabular-nums text-emerald-700">-{formatBRL(descVr)}</td>
                                <td className="px-3 py-2.5 text-right font-extrabold text-slate-900 tabular-nums">{formatBRL(custoReal)}</td>
                              </>
                            )}
                            {pesModo === "PROVISAO" && (
                              <>
                                <td className="px-3 py-2.5 text-right tabular-nums">{formatBRL(baseSal)}</td>
                                <td className="px-3 py-2.5 text-right tabular-nums">{formatBRL(prov13)}</td>
                                <td className="px-3 py-2.5 text-right tabular-nums">{formatBRL(provFerias)}</td>
                                <td className="px-3 py-2.5 text-right tabular-nums">{formatBRL(provFgts)}</td>
                                <td className="px-3 py-2.5 text-right font-extrabold text-emerald-700 tabular-nums">{formatBRL(totProv)}</td>
                              </>
                            )}
                          </tr>
                          {aberto && (
                            <tr className="bg-slate-50/90">
                              <td colSpan={colSpan} className="px-6 py-3 border-b border-emerald-200">
                                <div className="text-[11px] font-bold text-emerald-800 mb-2">
                                  Histórico Completo de Pagamentos — {c.nome} ({c.pagamentos.length} lançamento(s))
                                </div>
                                <table className="w-full text-left text-[11px] bg-white rounded-lg border border-slate-200 overflow-hidden">
                                  <thead>
                                    <tr className="bg-slate-100 text-slate-600 text-[10px] uppercase">
                                      <th className="px-2.5 py-1.5">Vencimento</th>
                                      <th className="px-2.5 py-1.5">Pago em</th>
                                      <th className="px-2.5 py-1.5">Doc</th>
                                      <th className="px-2.5 py-1.5">Natureza</th>
                                      <th className="px-2.5 py-1.5">Descrição</th>
                                      <th className="px-2.5 py-1.5 text-center">Situação</th>
                                      <th className="px-2.5 py-1.5 text-right">Valor</th>
                                      <th className="px-2.5 py-1.5 text-center print:hidden">Comprovante</th>
                                    </tr>
                                  </thead>
                                  <tbody className="divide-y divide-slate-100">
                                    {c.pagamentos.map((p, i) => (
                                      <tr key={`${p.tituloId}-${i}`}>
                                        <td className="px-2.5 py-1.5 tabular-nums">{formatDateBR(p.vencimento)}</td>
                                        <td className="px-2.5 py-1.5 tabular-nums text-emerald-700">{p.dataPagamento ? formatDateBR(p.dataPagamento) : "—"}</td>
                                        <td className="px-2.5 py-1.5 font-mono text-slate-600">{p.doc || "—"}</td>
                                        <td className="px-2.5 py-1.5 font-semibold text-slate-700">{NAT_LABELS[p.natureza]}</td>
                                        <td className="px-2.5 py-1.5 text-slate-600">{p.descricao.slice(0, 60)}</td>
                                        <td className="px-2.5 py-1.5 text-center">
                                          <span className={`font-bold ${p.pago ? "text-emerald-700" : "text-amber-700"}`}>
                                            {p.pago ? "Pago" : "Aberto"}
                                          </span>
                                        </td>
                                        <td className="px-2.5 py-1.5 text-right font-bold tabular-nums">{formatBRL(p.valor)}</td>
                                        <td className="px-2.5 py-1.5 text-center print:hidden">
                                          {renderBotaoComprovante(p.tituloId, p.doc, Boolean(p.comprovanteId), p.comprovanteId, p.comprovanteNome)}
                                        </td>
                                      </tr>
                                    ))}
                                  </tbody>
                                </table>
                              </td>
                            </tr>
                          )}
                        </Fragment>
                      );
                    })}
                  </tbody>
                </table>
              )}
            </div>
          )}
        </div>
      )}

      {/* ================================================================= */}
      {/* 2. EXTRATO POR FORNECEDOR & FACCIONISTA (COM COMPROVANTES)        */}
      {/* ================================================================= */}
      {tipo === "EXTRATO_FORNECEDOR" && (
        <div className="space-y-4">
          <div className="grid grid-cols-1 sm:grid-cols-4 gap-4">
            <div className="bg-white rounded-xl border border-slate-200 p-4 shadow-xs">
              <div className="text-[11px] font-semibold uppercase text-slate-500">Fornecedores</div>
              <div className="mt-1 text-xl font-bold text-slate-900 tabular-nums">{dadosFornecedores.length}</div>
            </div>
            <div className="bg-white rounded-xl border border-slate-200 p-4 shadow-xs">
              <div className="text-[11px] font-semibold uppercase text-slate-500">Total no Período</div>
              <div className="mt-1 text-xl font-bold text-slate-900 tabular-nums">
                {formatBRL(dadosFornecedores.reduce((s, g) => s + g.total, 0))}
              </div>
            </div>
            <div className="bg-white rounded-xl border border-slate-200 p-4 shadow-xs">
              <div className="text-[11px] font-semibold uppercase text-emerald-700">Total Pago</div>
              <div className="mt-1 text-xl font-bold text-emerald-700 tabular-nums">
                {formatBRL(dadosFornecedores.reduce((s, g) => s + g.pago, 0))}
              </div>
            </div>
            <div className="bg-white rounded-xl border border-slate-200 p-4 shadow-xs">
              <div className="text-[11px] font-semibold uppercase text-amber-700">Em Aberto</div>
              <div className="mt-1 text-xl font-bold text-amber-700 tabular-nums">
                {formatBRL(dadosFornecedores.reduce((s, g) => s + g.aberto, 0))}
              </div>
            </div>
          </div>

          <div className="bg-white rounded-xl border border-slate-200 shadow-xs overflow-x-auto">
            <table className="w-full text-left text-xs border-collapse">
              <thead>
                <tr className="bg-slate-900 text-white text-[10px] uppercase">
                  <th className="px-3 py-2.5">
                    Fornecedor <span className="print:hidden">(clique para expandir NFs)</span>
                  </th>
                  <th className="px-3 py-2.5">CNPJ / CPF</th>
                  <th className="px-3 py-2.5 text-center">Qtd NFs</th>
                  <th className="px-3 py-2.5 text-center">Comprovantes</th>
                  <th className="px-3 py-2.5 text-right">Pago</th>
                  <th className="px-3 py-2.5 text-right">Em Aberto</th>
                  <th className="px-3 py-2.5 text-right">Total</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-slate-100">
                {dadosFornecedores.map((g) => {
                  const aberto = Boolean(expandidos[g.key]);
                  return (
                    <Fragment key={g.key}>
                      <tr onClick={() => toggleExpand(g.key)} className="hover:bg-emerald-50/50 cursor-pointer">
                        <td className="px-3 py-2.5 font-bold text-slate-900">
                          <div className="flex items-center gap-1.5">
                            {aberto ? (
                              <ChevronDown className="w-3.5 h-3.5 text-emerald-600 shrink-0" />
                            ) : (
                              <ChevronRight className="w-3.5 h-3.5 text-slate-400 shrink-0" />
                            )}
                            <span>{g.nome}</span>
                          </div>
                        </td>
                        <td className="px-3 py-2.5 font-mono text-[11px] text-slate-500">{g.cnpj}</td>
                        <td className="px-3 py-2.5 text-center font-semibold">{g.itens.length}</td>
                        <td className="px-3 py-2.5 text-center">
                          <span
                            className={`px-2 py-0.5 rounded-full text-[10px] font-bold ${
                              g.comComp === g.itens.length
                                ? "bg-emerald-100 text-emerald-800"
                                : "bg-amber-100 text-amber-800"
                            }`}
                          >
                            {g.comComp}/{g.itens.length}
                          </span>
                        </td>
                        <td className="px-3 py-2.5 text-right tabular-nums text-emerald-700 font-semibold">{formatBRL(g.pago)}</td>
                        <td className="px-3 py-2.5 text-right tabular-nums text-amber-700 font-semibold">{formatBRL(g.aberto)}</td>
                        <td className="px-3 py-2.5 text-right tabular-nums font-extrabold text-slate-900">{formatBRL(g.total)}</td>
                      </tr>
                      {aberto && (
                        <tr className="bg-slate-50/90">
                          <td colSpan={7} className="px-6 py-3 border-b border-emerald-200">
                            <table className="w-full text-left text-[11px] bg-white rounded-lg border border-slate-200 overflow-hidden">
                              <thead>
                                <tr className="bg-slate-100 text-slate-600 text-[10px] uppercase">
                                  <th className="px-2.5 py-1.5">Vencimento</th>
                                  <th className="px-2.5 py-1.5">Pago em</th>
                                  <th className="px-2.5 py-1.5">Doc / NF</th>
                                  <th className="px-2.5 py-1.5">Categoria / Descrição</th>
                                  <th className="px-2.5 py-1.5 text-center">Situação</th>
                                  <th className="px-2.5 py-1.5 text-right">Valor</th>
                                  <th className="px-2.5 py-1.5 text-center print:hidden">Comprovante</th>
                                </tr>
                              </thead>
                              <tbody className="divide-y divide-slate-100">
                                {g.itens.map((t) => {
                                  const pago = isTituloPago(t);
                                  return (
                                    <tr key={t.id}>
                                      <td className="px-2.5 py-1.5 tabular-nums">{formatDateBR(t.vencimento)}</td>
                                      <td className="px-2.5 py-1.5 tabular-nums text-emerald-700">
                                        {t.data_pagamento ? formatDateBR(t.data_pagamento) : "—"}
                                      </td>
                                      <td className="px-2.5 py-1.5 font-mono text-indigo-700">{t.doc || "—"}</td>
                                      <td className="px-2.5 py-1.5 text-slate-600">
                                        {t.ccusto || "—"} • {(t.descricao || "").slice(0, 65)}
                                      </td>
                                      <td className="px-2.5 py-1.5 text-center">
                                        <span className={`font-bold ${pago ? "text-emerald-700" : "text-amber-700"}`}>
                                          {pago ? "Pago" : "Aberto"}
                                        </span>
                                      </td>
                                      <td className="px-2.5 py-1.5 text-right font-bold tabular-nums">{formatBRL(t.valor)}</td>
                                      <td className="px-2.5 py-1.5 text-center print:hidden">
                                        {renderBotaoComprovante(
                                          t.id,
                                          t.doc,
                                          temComprovanteTitulo(t),
                                          t.primeiro_anexo_id,
                                          t.primeiro_anexo_nome
                                        )}
                                      </td>
                                    </tr>
                                  );
                                })}
                              </tbody>
                            </table>
                          </td>
                        </tr>
                      )}
                    </Fragment>
                  );
                })}
              </tbody>
            </table>
          </div>
        </div>
      )}

      {/* ================================================================= */}
      {/* 3. FACÇÃO & PRODUÇÃO (OFICINAS, ROMANEIOS, PEÇAS E COMPROVANTES)  */}
      {/* ================================================================= */}
      {tipo === "FACCAO" && dadosFaccao && (
        <div className="space-y-4">
          <div className="grid grid-cols-1 sm:grid-cols-4 gap-4">
            <div className="bg-white rounded-xl border border-slate-200 p-4 shadow-xs">
              <div className="text-[11px] font-semibold uppercase text-slate-500">Total Facção ({dadosFaccao.qtdTitulos} docs)</div>
              <div className="mt-1 text-xl font-bold text-slate-900 tabular-nums">{formatBRL(dadosFaccao.totalValor)}</div>
            </div>
            <div className="bg-white rounded-xl border border-slate-200 p-4 shadow-xs">
              <div className="text-[11px] font-semibold uppercase text-emerald-700">Com NF (CFOP 1.124)</div>
              <div className="mt-1 text-xl font-bold text-emerald-700 tabular-nums">{formatBRL(dadosFaccao.totalComNf)}</div>
            </div>
            <div className="bg-white rounded-xl border border-slate-200 p-4 shadow-xs">
              <div className="text-[11px] font-semibold uppercase text-amber-700">Romaneio (Sem NF)</div>
              <div className="mt-1 text-xl font-bold text-amber-700 tabular-nums">{formatBRL(dadosFaccao.totalSemNf)}</div>
            </div>
            <div className="bg-white rounded-xl border border-slate-200 p-4 shadow-xs">
              <div className="text-[11px] font-semibold uppercase text-slate-500">Peças / Custo Médio</div>
              <div className="mt-1 text-xl font-bold text-slate-900 tabular-nums">
                {dadosFaccao.totalPecas > 0
                  ? `${dadosFaccao.totalPecas.toLocaleString("pt-BR")} pç (${formatBRL(dadosFaccao.totalValor / dadosFaccao.totalPecas)}/pç)`
                  : "—"}
              </div>
            </div>
          </div>

          <div className="bg-white rounded-xl border border-slate-200 shadow-xs overflow-x-auto">
            {dadosFaccao.oficinas.length === 0 ? (
              <div className="p-8 text-center text-xs text-slate-500">Nenhum lançamento de facção encontrado neste período.</div>
            ) : (
              <table className="w-full text-left text-xs border-collapse">
                <thead>
                  <tr className="bg-slate-900 text-white text-[10px] uppercase">
                    <th className="px-3 py-2.5">
                      Faccionista / Oficina <span className="print:hidden">(clique p/ ver NFs e comprovantes)</span>
                    </th>
                    <th className="px-3 py-2.5 text-center">Docs (NF / Rom.)</th>
                    <th className="px-3 py-2.5 text-center">Comprov.</th>
                    <th className="px-3 py-2.5 text-right">Peças</th>
                    <th className="px-3 py-2.5 text-right">Custo Médio/Pç</th>
                    <th className="px-3 py-2.5 text-right">Total</th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-slate-100">
                  {dadosFaccao.oficinas.map((o) => {
                    const aberto = Boolean(expandidos[o.nome]);
                    return (
                      <Fragment key={o.nome}>
                        <tr onClick={() => toggleExpand(o.nome)} className="hover:bg-emerald-50/50 cursor-pointer">
                          <td className="px-3 py-2.5 font-bold text-slate-900">
                            <div className="flex items-center gap-1.5">
                              {aberto ? <ChevronDown className="w-3.5 h-3.5 text-emerald-600" /> : <ChevronRight className="w-3.5 h-3.5 text-slate-400" />}
                              <span>{o.nome}</span>
                            </div>
                          </td>
                          <td className="px-3 py-2.5 text-center text-slate-600">
                            {o.qtdDocs} <span className="text-[10px] text-slate-400">({o.qtdComNf} NF / {o.qtdSemNf} Rom.)</span>
                          </td>
                          <td className="px-3 py-2.5 text-center">
                            <span className={`px-2 py-0.5 rounded-full text-[10px] font-bold ${o.comComp === o.qtdDocs ? "bg-emerald-100 text-emerald-800" : "bg-amber-100 text-amber-800"}`}>
                              {o.comComp}/{o.qtdDocs}
                            </span>
                          </td>
                          <td className="px-3 py-2.5 text-right tabular-nums">{o.totalPecas > 0 ? o.totalPecas.toLocaleString("pt-BR") : "—"}</td>
                          <td className="px-3 py-2.5 text-right tabular-nums text-slate-600">
                            {o.custoMedioPeca > 0 ? formatBRL(o.custoMedioPeca) : "—"}
                          </td>
                          <td className="px-3 py-2.5 text-right font-extrabold text-slate-900 tabular-nums">{formatBRL(o.totalValor)}</td>
                        </tr>
                        {aberto && (
                          <tr className="bg-slate-50/90">
                            <td colSpan={6} className="px-6 py-3 border-b border-emerald-200">
                              <table className="w-full text-left text-[11px] bg-white rounded-lg border border-slate-200 overflow-hidden">
                                <thead>
                                  <tr className="bg-slate-100 text-slate-600 text-[10px] uppercase">
                                    <th className="px-2.5 py-1.5">Vencimento</th>
                                    <th className="px-2.5 py-1.5">Doc / NF</th>
                                    <th className="px-2.5 py-1.5">Descrição / Modelos</th>
                                    <th className="px-2.5 py-1.5 text-center">Status</th>
                                    <th className="px-2.5 py-1.5 text-right">Valor</th>
                                    <th className="px-2.5 py-1.5 text-center print:hidden">Comprovante</th>
                                  </tr>
                                </thead>
                                <tbody className="divide-y divide-slate-100">
                                  {o.titulos.map((t) => (
                                    <tr key={t.id}>
                                      <td className="px-2.5 py-1.5 tabular-nums">{formatDateBR(t.vencimento)}</td>
                                      <td className="px-2.5 py-1.5 font-mono text-indigo-700">{t.doc || "—"}</td>
                                      <td className="px-2.5 py-1.5 text-slate-600">{t.descricao || "—"}</td>
                                      <td className="px-2.5 py-1.5 text-center">
                                        <span className={`font-bold ${isTituloPago(t) ? "text-emerald-700" : "text-amber-700"}`}>
                                          {isTituloPago(t) ? "Pago" : "Aberto"}
                                        </span>
                                      </td>
                                      <td className="px-2.5 py-1.5 text-right font-bold tabular-nums">{formatBRL(t.valor)}</td>
                                      <td className="px-2.5 py-1.5 text-center print:hidden">
                                        {renderBotaoComprovante(t.id, t.doc, temComprovanteTitulo(t), t.primeiro_anexo_id, t.primeiro_anexo_nome)}
                                      </td>
                                    </tr>
                                  ))}
                                </tbody>
                              </table>
                            </td>
                          </tr>
                        )}
                      </Fragment>
                    );
                  })}
                </tbody>
              </table>
            )}
          </div>
        </div>
      )}

      {/* ================================================================= */}
      {/* 4. AUDITORIA DE DOSSIÊ (PAGOS SEM COMPROVANTE)                    */}
      {/* ================================================================= */}
      {tipo === "DOSSIE" && dadosDossie && (
        <div className="space-y-4">
          <div className="grid grid-cols-1 sm:grid-cols-4 gap-4">
            <div className="bg-white rounded-xl border border-slate-200 p-4 shadow-xs">
              <div className="text-[11px] font-semibold uppercase text-slate-500">Pagos no Período</div>
              <div className="mt-1 text-xl font-bold text-slate-900 tabular-nums">{formatBRL(dadosDossie.totalPago)}</div>
              <div className="text-[11px] text-slate-400">{dadosDossie.qtdPagos} título(s) baixado(s)</div>
            </div>
            <div className="bg-white rounded-xl border border-slate-200 p-4 shadow-xs">
              <div className="text-[11px] font-semibold uppercase text-emerald-700">100% Documentados</div>
              <div className="mt-1 text-xl font-bold text-emerald-700 tabular-nums">{dadosDossie.qtdComComp}</div>
            </div>
            <div className="bg-white rounded-xl border border-red-200 p-4 shadow-xs">
              <div className="text-[11px] font-semibold uppercase text-red-700">Pagos SEM Comprovante</div>
              <div className="mt-1 text-xl font-bold text-red-700 tabular-nums">
                {dadosDossie.semCompTitulos.length} ({formatBRL(dadosDossie.totSemComp)})
              </div>
            </div>
            <div className="bg-white rounded-xl border border-amber-200 p-4 shadow-xs">
              <div className="text-[11px] font-semibold uppercase text-amber-700">Colaboradores Folha s/ Comp.</div>
              <div className="mt-1 text-xl font-bold text-amber-700 tabular-nums">{dadosDossie.colabsSemComp.length}</div>
            </div>
          </div>

          <div className="bg-white rounded-xl border border-slate-200 shadow-xs overflow-x-auto">
            {dadosDossie.semCompTitulos.length === 0 ? (
              <div className="p-8 text-center text-xs font-semibold text-emerald-700">
                Excelente! Todos os títulos pagos neste período estão com comprovante anexado.
              </div>
            ) : (
              <table className="w-full text-left text-xs border-collapse">
                <thead>
                  <tr className="bg-red-950 text-white text-[10px] uppercase">
                    <th className="px-3 py-2.5">Vencimento</th>
                    <th className="px-3 py-2.5">Doc</th>
                    <th className="px-3 py-2.5">Favorecido</th>
                    <th className="px-3 py-2.5">Centro de Custo</th>
                    <th className="px-3 py-2.5 text-right">Valor</th>
                    <th className="px-3 py-2.5 text-center print:hidden">Ação</th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-slate-100">
                  {dadosDossie.semCompTitulos.map((t) => (
                    <tr key={t.id} className="hover:bg-red-50/40">
                      <td className="px-3 py-2 tabular-nums">{formatDateBR(t.vencimento)}</td>
                      <td className="px-3 py-2 font-mono text-[11px] text-slate-600">{t.doc}</td>
                      <td className="px-3 py-2 font-semibold text-slate-900">{t.favorecido}</td>
                      <td className="px-3 py-2 text-slate-600">{t.ccusto || "—"}</td>
                      <td className="px-3 py-2 text-right font-bold tabular-nums">{formatBRL(t.valor)}</td>
                      <td className="px-3 py-2 text-center print:hidden">
                        {renderBotaoComprovante(t.id, t.doc, false)}
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            )}
          </div>

          {dadosDossie.colabsSemComp.length > 0 && (
            <div className="bg-white rounded-xl border border-amber-200 shadow-xs overflow-x-auto">
              <div className="px-4 py-2.5 bg-amber-50 border-b border-amber-200 text-xs font-bold text-amber-900 flex items-center gap-1.5">
                <ShieldAlert className="w-4 h-4 text-amber-600" />
                Colaboradores de Folha sem comprovante individual ({dadosDossie.colabsSemComp.length})
              </div>
              <table className="w-full text-left text-xs border-collapse">
                <thead>
                  <tr className="bg-slate-50 border-b border-slate-200 text-[10px] uppercase text-slate-500">
                    <th className="px-3 py-2">Vencimento</th>
                    <th className="px-3 py-2">Doc</th>
                    <th className="px-3 py-2">Colaborador</th>
                    <th className="px-3 py-2">Filial</th>
                    <th className="px-3 py-2 text-right">Valor</th>
                    <th className="px-3 py-2 text-center print:hidden">Anexar no Lote</th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-slate-100">
                  {dadosDossie.colabsSemComp.slice(0, 100).map((c, idx) => (
                    <tr key={`${c.tituloId}-${idx}`}>
                      <td className="px-3 py-2 tabular-nums">{formatDateBR(c.vencimento)}</td>
                      <td className="px-3 py-2 font-mono text-[11px] text-slate-600">{c.doc}</td>
                      <td className="px-3 py-2 font-semibold text-slate-900">{c.nome}</td>
                      <td className="px-3 py-2 text-slate-600">{c.filial}</td>
                      <td className="px-3 py-2 text-right font-bold tabular-nums">{formatBRL(c.valor)}</td>
                      <td className="px-3 py-2 text-center print:hidden">
                        {renderBotaoComprovante(c.tituloId, c.doc, false)}
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}
        </div>
      )}

      {/* ================================================================= */}
      {/* 5. RAIO-X DE GASTOS & MAIORES OFENSORES                           */}
      {/* ================================================================= */}
      {tipo === "RAIOX" && dadosRaioX && (
        <div className="grid grid-cols-1 lg:grid-cols-2 gap-4">
          <div className="bg-white rounded-xl border border-slate-200 p-4 shadow-xs space-y-3">
            <div className="flex items-center justify-between">
              <h3 className="text-xs font-bold uppercase text-slate-700">Top 15 Categorias (Pareto)</h3>
              <span className="text-xs font-extrabold text-emerald-700 tabular-nums">{formatBRL(dadosRaioX.total)}</span>
            </div>
            <div className="space-y-2">
              {dadosRaioX.topCategorias.map((c) => (
                <div key={c.nome} className="space-y-1">
                  <div className="flex items-center justify-between text-xs">
                    <span className="font-semibold text-slate-800 truncate pr-2">{c.nome}</span>
                    <span className="tabular-nums font-bold text-slate-900 whitespace-nowrap">
                      {formatBRL(c.valor)} <span className="text-[10px] text-slate-400">({c.pct.toFixed(1)}%)</span>
                    </span>
                  </div>
                  <div className="h-1.5 rounded-full bg-slate-100 overflow-hidden">
                    <div className="h-full bg-emerald-600 rounded-full" style={{ width: `${Math.min(100, c.pct)}%` }} />
                  </div>
                </div>
              ))}
            </div>
          </div>

          <div className="bg-white rounded-xl border border-slate-200 p-4 shadow-xs space-y-3">
            <div className="flex items-center justify-between">
              <h3 className="text-xs font-bold uppercase text-slate-700">Top 15 Fornecedores Ofensores</h3>
              <span className="text-[11px] text-slate-500">{dadosRaioX.qtd} lançamento(s)</span>
            </div>
            <div className="space-y-2">
              {dadosRaioX.topFornecedores.map((f) => (
                <div key={f.nome} className="space-y-1">
                  <div className="flex items-center justify-between text-xs">
                    <span className="font-semibold text-slate-800 truncate pr-2">{f.nome}</span>
                    <span className="tabular-nums font-bold text-slate-900 whitespace-nowrap">
                      {formatBRL(f.valor)} <span className="text-[10px] text-slate-400">({f.pct.toFixed(1)}%)</span>
                    </span>
                  </div>
                  <div className="h-1.5 rounded-full bg-slate-100 overflow-hidden">
                    <div className="h-full bg-slate-800 rounded-full" style={{ width: `${Math.min(100, f.pct)}%` }} />
                  </div>
                </div>
              ))}
            </div>
          </div>
        </div>
      )}

      {/* ================================================================= */}
      {/* 6. COMPARATIVO MENSAL & VARIAÇÃO (ÚLTIMOS 6 MESES)                */}
      {/* ================================================================= */}
      {tipo === "EVOLUCAO" && dadosEvolucao && (
        <div className="bg-white rounded-xl border border-slate-200 shadow-xs overflow-x-auto">
          {dadosEvolucao.meses.length === 0 ? (
            <div className="p-8 text-center text-xs text-slate-500">Sem dados suficientes para comparativo mensal.</div>
          ) : (
            <table className="w-full text-left text-xs border-collapse">
              <thead>
                <tr className="bg-slate-900 text-white text-[10px] uppercase">
                  <th className="px-3 py-2.5">Categoria / Centro de Custo</th>
                  {dadosEvolucao.meses.map((m) => (
                    <th key={m} className="px-3 py-2.5 text-right">{m}</th>
                  ))}
                  <th className="px-3 py-2.5 text-right">Total 6m</th>
                  <th className="px-3 py-2.5 text-right">Var. Últ. Mês</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-slate-100">
                {dadosEvolucao.linhas.slice(0, 40).map((l) => (
                  <tr key={l.categoria} className="hover:bg-slate-50">
                    <td className="px-3 py-2 font-semibold text-slate-900">{l.categoria}</td>
                    {l.valores.map((v, idx) => (
                      <td key={idx} className="px-3 py-2 text-right tabular-nums text-slate-700">
                        {v > 0 ? formatBRL(v) : "—"}
                      </td>
                    ))}
                    <td className="px-3 py-2 text-right font-extrabold tabular-nums text-slate-900">{formatBRL(l.total)}</td>
                    <td className="px-3 py-2 text-right tabular-nums font-bold">
                      {l.variacaoPct === null ? (
                        <span className="text-slate-400">—</span>
                      ) : (
                        <span className={l.variacaoPct > 15 ? "text-red-600" : l.variacaoPct < -10 ? "text-emerald-700" : "text-slate-600"}>
                          {l.variacaoPct > 0 ? "+" : ""}{l.variacaoPct.toFixed(1)}%
                        </span>
                      )}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          )}
        </div>
      )}

      {/* ================================================================= */}
      {/* 7. COMPRAS & ITENS DE NF-e                                        */}
      {/* ================================================================= */}
      {tipo === "ITENS_NFE" && (
        <div className="bg-white rounded-xl border border-slate-200 shadow-xs overflow-x-auto">
          {dadosItens.length === 0 ? (
            <div className="p-8 text-center text-xs text-slate-500">
              Nenhum item de NF-e encontrado neste período (importe XMLs de NF-e para auditar preços e produtos).
            </div>
          ) : (
            <table className="w-full text-left text-xs border-collapse">
              <thead>
                <tr className="bg-slate-900 text-white text-[10px] uppercase">
                  <th className="px-3 py-2.5">Vencimento</th>
                  <th className="px-3 py-2.5">NF</th>
                  <th className="px-3 py-2.5">Fornecedor</th>
                  <th className="px-3 py-2.5">Produto / Descrição</th>
                  <th className="px-3 py-2.5">NCM</th>
                  <th className="px-3 py-2.5 text-right">Qtd</th>
                  <th className="px-3 py-2.5 text-right">Unitário</th>
                  <th className="px-3 py-2.5 text-right">Total</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-slate-100">
                {dadosItens.slice(0, 300).map((it, idx) => (
                  <tr key={`${it.tituloId}-${idx}`} className="hover:bg-slate-50">
                    <td className="px-3 py-2 tabular-nums">{formatDateBR(it.vencimento)}</td>
                    <td className="px-3 py-2 font-mono text-[11px] text-indigo-700">{it.doc}</td>
                    <td className="px-3 py-2 font-semibold text-slate-800">{it.fornecedor}</td>
                    <td className="px-3 py-2 text-slate-700">{it.descricao}</td>
                    <td className="px-3 py-2 font-mono text-[11px] text-slate-500">{it.ncm}</td>
                    <td className="px-3 py-2 text-right tabular-nums">{it.quantidade.toLocaleString("pt-BR")} {it.unidade}</td>
                    <td className="px-3 py-2 text-right tabular-nums">{formatBRL(it.valorUnitario)}</td>
                    <td className="px-3 py-2 text-right font-bold tabular-nums">{formatBRL(it.valorTotal)}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          )}
        </div>
      )}

      {/* ================================================================= */}
      {/* 8. RELATÓRIO ANALÍTICO & IMPRESSÃO (CONTAS A PAGAR)               */}
      {/* ================================================================= */}
      {tipo === "GERENCIAL" && (
        <>
          <div className="grid grid-cols-1 sm:grid-cols-4 gap-4">
            <div className="bg-white rounded-xl border border-slate-200 p-4 shadow-xs">
              <div className="text-[11px] font-semibold uppercase text-slate-500">Títulos no Período</div>
              <div className="mt-1 text-xl font-bold text-slate-900 tabular-nums">{totaisGerencial.qtd}</div>
            </div>
            <div className="bg-white rounded-xl border border-slate-200 p-4 shadow-xs">
              <div className="text-[11px] font-semibold uppercase text-slate-500">Total Geral</div>
              <div className="mt-1 text-xl font-bold text-slate-900 tabular-nums">{formatBRL(totaisGerencial.total)}</div>
            </div>
            <div className="bg-white rounded-xl border border-slate-200 p-4 shadow-xs">
              <div className="text-[11px] font-semibold uppercase text-emerald-700">Total Pago / Baixado</div>
              <div className="mt-1 text-xl font-bold text-emerald-700 tabular-nums">{formatBRL(totaisGerencial.pagos)}</div>
            </div>
            <div className="bg-white rounded-xl border border-slate-200 p-4 shadow-xs">
              <div className="text-[11px] font-semibold uppercase text-amber-700">Total Em Aberto</div>
              <div className="mt-1 text-xl font-bold text-amber-700 tabular-nums">{formatBRL(totaisGerencial.abertos)}</div>
            </div>
          </div>

          <div className="bg-white rounded-xl border border-slate-200 shadow-xs overflow-hidden">
            {isLoading ? (
              <div className="p-8 text-center text-xs text-slate-500">Carregando lançamentos...</div>
            ) : filtradosGerencial.length === 0 ? (
              <div className="p-8 text-center text-xs text-slate-500">Nenhum lançamento encontrado no período selecionado.</div>
            ) : (
              <div className="overflow-x-auto">
                <table className="w-full text-left text-xs border-collapse">
                  <thead>
                    <tr className="bg-slate-50 border-b border-slate-200 text-[10px] uppercase text-slate-500">
                      <th className="px-3 py-2.5">Vencimento</th>
                      <th className="px-3 py-2.5">Doc</th>
                      <th className="px-3 py-2.5">Favorecido</th>
                      <th className="px-3 py-2.5">Centro de Custo</th>
                      <th className="px-3 py-2.5">Status</th>
                      <th className="px-3 py-2.5 text-right">Valor</th>
                      <th className="px-3 py-2.5 text-center print:hidden">Comprovante</th>
                    </tr>
                  </thead>
                  <tbody className="divide-y divide-slate-100">
                    {filtradosGerencial.slice(0, 300).map((t) => (
                      <tr key={t.id} className="hover:bg-slate-50">
                        <td className="px-3 py-2 tabular-nums whitespace-nowrap">{formatDateBR(t.vencimento)}</td>
                        <td className="px-3 py-2 font-mono text-[11px] text-slate-600">{t.doc}</td>
                        <td className="px-3 py-2 font-semibold text-slate-900">{t.favorecido}</td>
                        <td className="px-3 py-2 text-slate-600">{t.ccusto || "—"}</td>
                        <td className="px-3 py-2 text-[11px] font-semibold">{t.status}</td>
                        <td className="px-3 py-2 text-right font-bold tabular-nums">{formatBRL(t.valor)}</td>
                        <td className="px-3 py-2 text-center print:hidden">
                          {renderBotaoComprovante(t.id, t.doc, temComprovanteTitulo(t), t.primeiro_anexo_id, t.primeiro_anexo_nome)}
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            )}
          </div>
        </>
      )}

      {/* ================================================================= */}
      {/* 9. DRE POR CENTRO DE CUSTO                                        */}
      {/* ================================================================= */}
      {tipo === "CCUSTO" && (
        <div className="space-y-4">
          <div className="bg-white rounded-xl border border-slate-200 p-4 shadow-xs flex items-center gap-3">
            <select value={anoCc} onChange={(e) => setAnoCc(Number(e.target.value))} className="rounded-lg border border-slate-300 bg-white px-3 py-1.5 text-xs font-semibold">
              {[2025, 2026, 2027].map((y) => (
                <option key={y} value={y}>{y}</option>
              ))}
            </select>
            <select value={mesCc} onChange={(e) => setMesCc(Number(e.target.value))} className="rounded-lg border border-slate-300 bg-white px-3 py-1.5 text-xs font-semibold">
              {Array.from({ length: 12 }, (_, i) => i + 1).map((m) => (
                <option key={m} value={m}>Mês {String(m).padStart(2, "0")}</option>
              ))}
            </select>
            {dreCc && (
              <span className="ml-auto text-xs font-bold text-slate-800">
                Total Competência {dreCc.competencia}: <span className="text-emerald-700">{formatBRL(Number(dreCc.total_geral || 0))}</span>
              </span>
            )}
          </div>

          <div className="bg-white rounded-xl border border-slate-200 shadow-xs overflow-hidden">
            {loadingCc ? (
              <div className="p-8 text-center text-xs text-slate-500">Calculando DRE por Centro de Custo...</div>
            ) : !dreCc || (dreCc.centros_custo || []).length === 0 ? (
              <div className="p-8 text-center text-xs text-slate-500">Sem despesas classificadas nesta competência.</div>
            ) : (
              <div className="divide-y divide-slate-100">
                {dreCc.centros_custo.map((cc) => (
                  <div key={cc.centro_custo_nome} className="p-4 space-y-2">
                    <div className="flex items-center justify-between text-xs font-bold text-slate-900">
                      <span>{cc.centro_custo_nome}</span>
                      <span className="tabular-nums text-emerald-700">{formatBRL(Number(cc.total || 0))}</span>
                    </div>
                    <div className="flex flex-wrap gap-2">
                      {Object.entries(cc.rubricas || {}).map(([rub, val]) => (
                        <span key={rub} className="px-2.5 py-1 rounded-md bg-slate-50 border border-slate-200 text-[11px] text-slate-700">
                          {rub}: <strong className="tabular-nums">{formatBRL(Number(val || 0))}</strong>
                        </span>
                      ))}
                    </div>
                  </div>
                ))}
              </div>
            )}
          </div>
        </div>
      )}

      {/* ================================================================= */}
      {/* 10. RELATÓRIO DE FECHAMENTO DE CAIXA (DIÁRIO / MENSAL)            */}
      {/* ================================================================= */}
      {tipo === "FECHAMENTO_CAIXA" && (
        <div className="space-y-4">
          {loadingReceber ? (
            <div className="bg-white rounded-xl border border-slate-200 p-8 text-center text-xs text-slate-500">
              Carregando fechamentos de caixa...
            </div>
          ) : !dadosFechamentoCaixa || dadosFechamentoCaixa.linhas.length === 0 ? (
            <div className="bg-white rounded-xl border border-slate-200 p-8 text-center text-xs text-slate-500">
              Nenhum fechamento de caixa encontrado no período selecionado. Use o botão <strong>Fechar Caixa do Dia</strong> no menu lateral para registrar as vendas do dia.
            </div>
          ) : (
            <>
              <div className="grid grid-cols-2 sm:grid-cols-4 gap-3">
                <div className="bg-white rounded-xl border border-slate-200 p-4">
                  <div className="text-[11px] font-semibold uppercase text-slate-500">Total Vendido (Bruto)</div>
                  <div className="text-xl font-extrabold text-slate-900 mt-1 tabular-nums">
                    {formatBRL(dadosFechamentoCaixa.totais.bruto)}
                  </div>
                  <div className="text-[11px] text-slate-400">{dadosFechamentoCaixa.linhas.length} dia(s) com movimento</div>
                </div>
                <div className="bg-white rounded-xl border border-slate-200 p-4">
                  <div className="text-[11px] font-semibold uppercase text-slate-500">Dinheiro + PIX</div>
                  <div className="text-xl font-extrabold text-emerald-700 mt-1 tabular-nums">
                    {formatBRL(dadosFechamentoCaixa.totais.dinheiro + dadosFechamentoCaixa.totais.pix)}
                  </div>
                  <div className="text-[11px] text-slate-400">
                    Din: {formatBRL(dadosFechamentoCaixa.totais.dinheiro)} • PIX: {formatBRL(dadosFechamentoCaixa.totais.pix)}
                  </div>
                </div>
                <div className="bg-white rounded-xl border border-slate-200 p-4">
                  <div className="text-[11px] font-semibold uppercase text-slate-500">Cartões (Déb + Créd)</div>
                  <div className="text-xl font-extrabold text-indigo-700 mt-1 tabular-nums">
                    {formatBRL(dadosFechamentoCaixa.totais.debito + dadosFechamentoCaixa.totais.credito)}
                  </div>
                  <div className="text-[11px] text-slate-400">
                    Taxas: -{formatBRL(dadosFechamentoCaixa.totais.taxas)}
                  </div>
                </div>
                <div className="bg-white rounded-xl border border-emerald-200 bg-emerald-50/40 p-4">
                  <div className="text-[11px] font-semibold uppercase text-emerald-800">Líquido do Caixa</div>
                  <div className="text-xl font-extrabold text-emerald-700 mt-1 tabular-nums">
                    {formatBRL(dadosFechamentoCaixa.totais.liquido)}
                  </div>
                  <div className="text-[11px] text-slate-500">
                    Sangrias: -{formatBRL(dadosFechamentoCaixa.totais.sangrias)}
                  </div>
                </div>
              </div>

              <div className="bg-white rounded-xl border border-slate-200 shadow-xs overflow-x-auto">
                <table className="w-full text-left text-xs border-collapse">
                  <thead>
                    <tr className="bg-slate-900 text-white text-[10px] uppercase">
                      <th className="px-3 py-2.5">Data</th>
                      <th className="px-3 py-2.5 text-right">Dinheiro</th>
                      <th className="px-3 py-2.5 text-right">PIX</th>
                      <th className="px-3 py-2.5 text-right">Débito</th>
                      <th className="px-3 py-2.5 text-right">Crédito</th>
                      <th className="px-3 py-2.5 text-right">Taxas</th>
                      <th className="px-3 py-2.5 text-right">Sangrias</th>
                      <th className="px-3 py-2.5 text-right">Bruto</th>
                      <th className="px-3 py-2.5 text-right">Líquido</th>
                    </tr>
                  </thead>
                  <tbody className="divide-y divide-slate-100">
                    {dadosFechamentoCaixa.linhas.map((r) => (
                      <tr key={r.data} className="hover:bg-slate-50">
                        <td className="px-3 py-2.5 font-semibold text-slate-900 whitespace-nowrap">
                          <div>{formatDateBR(r.data)}</div>
                          {r.observacoes.length > 0 && (
                            <div className="text-[10px] font-normal text-slate-500 max-w-44 truncate" title={r.observacoes.join(" • ")}>
                              {r.observacoes.join(" • ")}
                            </div>
                          )}
                        </td>
                        <td className="px-3 py-2.5 text-right tabular-nums">{formatBRL(r.dinheiro)}</td>
                        <td className="px-3 py-2.5 text-right tabular-nums">{formatBRL(r.pix)}</td>
                        <td className="px-3 py-2.5 text-right tabular-nums">{formatBRL(r.debito)}</td>
                        <td className="px-3 py-2.5 text-right tabular-nums">{formatBRL(r.credito)}</td>
                        <td className="px-3 py-2.5 text-right tabular-nums text-rose-600">
                          {r.taxas > 0 ? `-${formatBRL(r.taxas)}` : "—"}
                        </td>
                        <td className="px-3 py-2.5 text-right tabular-nums text-amber-700">
                          {r.sangrias > 0 ? `-${formatBRL(r.sangrias)}` : "—"}
                        </td>
                        <td className="px-3 py-2.5 text-right tabular-nums font-semibold">{formatBRL(r.bruto)}</td>
                        <td className="px-3 py-2.5 text-right tabular-nums font-extrabold text-emerald-700">
                          {formatBRL(r.liquido)}
                        </td>
                      </tr>
                    ))}
                  </tbody>
                  <tfoot>
                    <tr className="bg-slate-100 font-extrabold text-slate-900 border-t-2 border-slate-300">
                      <td className="px-3 py-2.5">TOTAL DO PERÍODO</td>
                      <td className="px-3 py-2.5 text-right tabular-nums">{formatBRL(dadosFechamentoCaixa.totais.dinheiro)}</td>
                      <td className="px-3 py-2.5 text-right tabular-nums">{formatBRL(dadosFechamentoCaixa.totais.pix)}</td>
                      <td className="px-3 py-2.5 text-right tabular-nums">{formatBRL(dadosFechamentoCaixa.totais.debito)}</td>
                      <td className="px-3 py-2.5 text-right tabular-nums">{formatBRL(dadosFechamentoCaixa.totais.credito)}</td>
                      <td className="px-3 py-2.5 text-right tabular-nums text-rose-700">
                        -{formatBRL(dadosFechamentoCaixa.totais.taxas)}
                      </td>
                      <td className="px-3 py-2.5 text-right tabular-nums text-amber-700">
                        -{formatBRL(dadosFechamentoCaixa.totais.sangrias)}
                      </td>
                      <td className="px-3 py-2.5 text-right tabular-nums">{formatBRL(dadosFechamentoCaixa.totais.bruto)}</td>
                      <td className="px-3 py-2.5 text-right tabular-nums text-emerald-700">
                        {formatBRL(dadosFechamentoCaixa.totais.liquido)}
                      </td>
                    </tr>
                  </tfoot>
                </table>
              </div>
            </>
          )}
        </div>
      )}

      {/* MODAL REUTILIZÁVEL DE COMPROVANTES & ANEXOS */}
      <AnexosTituloModal
        tituloId={anexoModal?.id || null}
        rotulo={anexoModal?.rotulo || ""}
        tenantId={tenantId}
        onClose={() => setAnexoModal(null)}
      />
    </div>
  );
}
