import { Fragment, useMemo, useRef, useState, type FormEvent } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import {
  AlertCircle,
  ArrowDown,
  ArrowUp,
  ArrowUpDown,
  CalendarClock,
  CheckCircle2,
  ChevronDown,
  ChevronRight,
  Clock,
  CreditCard,
  FileSpreadsheet,
  Landmark,
  Layers,
  Plus,
  RefreshCw,
  Save,
  Search,
  Trash2,
  TrendingUp,
  Upload,
  X,
} from "lucide-react";
import {
  auditarCartoesMdr,
  baixarRecebivel,
  conciliarOfxReceber,
  excluirRecebivel,
  fetchCentrosCusto,
  fetchReceber,
  importarAdquirenteReceber,
  importarCartoesAuditados,
  lancarRecebivel,
  type AuditoriaCartoesResponse,
  type ConciliarOfxReceberResponse,
} from "../lib/api";
import { formatBRL, formatDateBR, todayISO } from "../lib/format";
import { ConciliacaoReceberModal } from "./ConciliacaoReceberModal";

type SortCol = "DOC" | "CLIENTE" | "FORMA" | "VENC" | "VALOR" | "STATUS";
type SortDir = "ASC" | "DESC";

interface OfxRefTag {
  dt: string;
  val: string;
  memo: string;
  ref?: string;
}

function parseOfxRef(obs?: string): OfxRefTag | null {
  if (!obs) return null;
  const m = obs.match(/\[OFX\|([^\]]+)\]/);
  if (!m) return null;
  const parts: Record<string, string> = {};
  for (const seg of m[1].split("|")) {
    const idx = seg.indexOf("=");
    if (idx > 0) parts[seg.slice(0, idx)] = seg.slice(idx + 1);
  }
  if (!parts.dt && !parts.memo) return null;
  return {
    dt: parts.dt || "",
    val: parts.val || "",
    memo: parts.memo || "OFX",
    ref: parts.ref,
  };
}

export function ContasAReceberView({ tenantId }: { tenantId: string }) {
  const queryClient = useQueryClient();
  const adqFileRef = useRef<HTMLInputElement | null>(null);
  const hojeIso = todayISO();

  const [busca, setBusca] = useState("");
  const [statusTab, setStatusTab] = useState<"TODOS" | "ABERTOS" | "RECEBIDOS">("ABERTOS");
  const [canalFiltro, setCanalFiltro] = useState("TODOS");
  const [dataIni, setDataIni] = useState("");
  const [dataFim, setDataFim] = useState("");
  const [kpiFiltro, setKpiFiltro] = useState<null | "ATRASADOS" | "HOJE" | "PROX7" | "MES">(null);
  const [sortCol, setSortCol] = useState<SortCol>("VENC");
  const [sortDir, setSortDir] = useState<SortDir>("ASC");
  const [agruparPorDia, setAgruparPorDia] = useState(false);
  const [diasExpandidos, setDiasExpandidos] = useState<Record<string, boolean>>({});

  const [baixandoId, setBaixandoId] = useState<string | null>(null);
  const [banner, setBanner] = useState<{ tipo: "ok" | "erro"; texto: string } | null>(null);

  // Modal Novo Recebível
  const [modalNovoOpen, setModalNovoOpen] = useState(false);
  const [novoCliente, setNovoCliente] = useState("");
  const [novoDoc, setNovoDoc] = useState("");
  const [novoCanal, setNovoCanal] = useState("LOJA");
  const [novaForma, setNovaForma] = useState("CARTAO_CREDITO");
  const [novoBruto, setNovoBruto] = useState("");
  const [novaTaxaMdr, setNovaTaxaMdr] = useState("0");
  const [novasParcelas, setNovasParcelas] = useState("1");
  const [novoVencimento, setNovoVencimento] = useState(hojeIso);
  const [novoCcId, setNovoCcId] = useState("");
  const [novaDesc, setNovaDesc] = useState("");

  // Modal Importar Planilha Adquirente
  const [modalAdqOpen, setModalAdqOpen] = useState(false);
  const [adqCanal, setAdqCanal] = useState("GETNET");
  const [adqCcId, setAdqCcId] = useState("");
  const [importandoAdq, setImportandoAdq] = useState(false);

  // Conciliação OFX Entradas (Modal Espelho)
  const [conciliandoOfx, setConciliandoOfx] = useState(false);
  const [confirmandoOfx, setConfirmandoOfx] = useState(false);
  const [modalOfxOpen, setModalOfxOpen] = useState(false);
  const [ofxEspelho, setOfxEspelho] = useState<ConciliarOfxReceberResponse | null>(null);
  const [ofxErro, setOfxErro] = useState<string | null>(null);

  // Auditoria MDR Cartões
  const [mostrarAuditoria, setMostrarAuditoria] = useState(false);
  const [adquirente, setAdquirente] = useState("STONE");
  const [taxaDeb, setTaxaDeb] = useState("1.49");
  const [taxaCred1, setTaxaCred1] = useState("2.79");
  const [taxaCred26, setTaxaCred26] = useState("3.49");
  const [taxaCred712, setTaxaCred712] = useState("3.99");
  const [auditoriaRes, setAuditoriaRes] = useState<AuditoriaCartoesResponse | null>(null);
  const [auditando, setAuditando] = useState(false);
  const [importandoCartoes, setImportandoCartoes] = useState(false);

  const { data, isLoading, isFetching, refetch } = useQuery({
    queryKey: ["receber", tenantId],
    queryFn: fetchReceber,
    staleTime: 30_000,
  });

  const { data: centrosCusto = [] } = useQuery({
    queryKey: ["centros-custo", tenantId],
    queryFn: fetchCentrosCusto,
    enabled: modalNovoOpen || modalAdqOpen || modalOfxOpen,
    staleTime: 120_000,
  });

  const lancarMut = useMutation({
    mutationFn: lancarRecebivel,
    onSuccess: (res) => {
      setBanner({
        tipo: "ok",
        texto: res.mensagem || `Recebível lançado com sucesso (${res.criados || 1} parcela(s)).`,
      });
      setModalNovoOpen(false);
      setNovoCliente("");
      setNovoDoc("");
      setNovoBruto("");
      setNovaTaxaMdr("0");
      setNovasParcelas("1");
      setNovaDesc("");
      queryClient.invalidateQueries({ queryKey: ["receber", tenantId] });
      queryClient.invalidateQueries({ queryKey: ["cockpit-cfo", tenantId] });
    },
    onError: (e) => setBanner({ tipo: "erro", texto: e instanceof Error ? e.message : "Erro ao lançar recebível." }),
  });

  const baixaMut = useMutation({
    mutationFn: (id: string) => baixarRecebivel(id),
    onMutate: (id) => setBaixandoId(id),
    onSettled: () => setBaixandoId(null),
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: ["receber", tenantId] });
      queryClient.invalidateQueries({ queryKey: ["cockpit-cfo", tenantId] });
    },
    onError: (e) => setBanner({ tipo: "erro", texto: e instanceof Error ? e.message : "Erro ao dar baixa." }),
  });

  const excluirMut = useMutation({
    mutationFn: (id: string) => excluirRecebivel(id),
    onSuccess: () => {
      setBanner({ tipo: "ok", texto: "Recebível excluído com sucesso." });
      queryClient.invalidateQueries({ queryKey: ["receber", tenantId] });
      queryClient.invalidateQueries({ queryKey: ["cockpit-cfo", tenantId] });
    },
    onError: (e) => setBanner({ tipo: "erro", texto: e instanceof Error ? e.message : "Erro ao excluir recebível." }),
  });

  const kpis = data?.kpis || { atrasados: 0, qtd_atrasados: 0, hoje: 0, qtd_hoje: 0, prox_7d: 0, mes: 0 };
  const titulos = data?.titulos || [];

  const em7Iso = useMemo(() => {
    const d = new Date();
    d.setDate(d.getDate() + 7);
    return d.toISOString().slice(0, 10);
  }, []);
  const mesAtualPrefix = hojeIso.slice(0, 7);

  const canaisDisponiveis = useMemo(() => {
    const s = new Set<string>();
    for (const t of titulos) {
      if (t.canal_origem) s.add(t.canal_origem);
    }
    return Array.from(s).sort();
  }, [titulos]);

  const filtrados = useMemo(() => {
    const q = busca.trim().toLowerCase();
    const list = titulos.filter((t) => {
      const isRec = t.status === "RECEBIDO";
      if (statusTab === "ABERTOS" && isRec) return false;
      if (statusTab === "RECEBIDOS" && !isRec) return false;
      if (canalFiltro !== "TODOS" && t.canal_origem !== canalFiltro) return false;
      const venc = (t.dt_vencimento || "").slice(0, 10);
      if (dataIni && (!venc || venc < dataIni)) return false;
      if (dataFim && (!venc || venc > dataFim)) return false;
      if (kpiFiltro) {
        if (isRec) return false;
        if (kpiFiltro === "ATRASADOS" && !(venc && venc < hojeIso)) return false;
        if (kpiFiltro === "HOJE" && venc !== hojeIso) return false;
        if (kpiFiltro === "PROX7" && !(venc >= hojeIso && venc <= em7Iso)) return false;
        if (kpiFiltro === "MES" && !(venc && venc.startsWith(mesAtualPrefix))) return false;
      }
      if (!q) return true;
      return (
        t.cliente_nome.toLowerCase().includes(q) ||
        t.numero_documento.toLowerCase().includes(q) ||
        t.canal_origem.toLowerCase().includes(q) ||
        t.forma_pgto.toLowerCase().includes(q) ||
        t.descricao.toLowerCase().includes(q)
      );
    });

    const mult = sortDir === "ASC" ? 1 : -1;
    return list.sort((a, b) => {
      if (sortCol === "VALOR") return (Number(a.valor_liquido || 0) - Number(b.valor_liquido || 0)) * mult;
      if (sortCol === "CLIENTE") return (a.cliente_nome || "").localeCompare(b.cliente_nome || "", "pt-BR") * mult;
      if (sortCol === "DOC") return (a.numero_documento || "").localeCompare(b.numero_documento || "", "pt-BR", { numeric: true }) * mult;
      if (sortCol === "FORMA") return (a.forma_pgto || "").localeCompare(b.forma_pgto || "", "pt-BR") * mult;
      if (sortCol === "STATUS") return (a.status || "").localeCompare(b.status || "", "pt-BR") * mult;
      return (a.dt_vencimento || "").localeCompare(b.dt_vencimento || "") * mult;
    });
  }, [titulos, busca, statusTab, canalFiltro, dataIni, dataFim, kpiFiltro, hojeIso, em7Iso, mesAtualPrefix, sortCol, sortDir]);

  const subtotalFiltrado = useMemo(
    () => filtrados.reduce((acc, t) => acc + Number(t.valor_liquido || 0), 0),
    [filtrados]
  );

  const gruposPorDia = useMemo(() => {
    if (!agruparPorDia) return [];
    const mapa: Record<
      string,
      {
        key: string;
        data: string;
        canal: string;
        qtd: number;
        qtdRecebidos: number;
        bruto: number;
        taxa: number;
        liquido: number;
        itens: typeof filtrados;
      }
    > = {};
    for (const t of filtrados) {
      const dt = (t.dt_vencimento || "").slice(0, 10) || "Sem data";
      const canal = t.canal_origem || "LOJA";
      const key = `${dt}__${canal}`;
      if (!mapa[key]) {
        mapa[key] = { key, data: dt, canal, qtd: 0, qtdRecebidos: 0, bruto: 0, taxa: 0, liquido: 0, itens: [] };
      }
      const g = mapa[key];
      g.qtd += 1;
      if (t.status === "RECEBIDO") g.qtdRecebidos += 1;
      g.bruto += Number(t.valor_bruto || 0);
      g.taxa += Number(t.desconto_taxa || 0);
      g.liquido += Number(t.valor_liquido || 0);
      g.itens.push(t);
    }
    return Object.values(mapa).sort((a, b) =>
      sortDir === "DESC" ? b.data.localeCompare(a.data) : a.data.localeCompare(b.data)
    );
  }, [agruparPorDia, filtrados, sortDir]);

  function toggleSort(col: SortCol) {
    if (sortCol === col) {
      setSortDir((d) => (d === "ASC" ? "DESC" : "ASC"));
    } else {
      setSortCol(col);
      setSortDir(col === "VALOR" ? "DESC" : "ASC");
    }
  }

  function renderSortHeader(col: SortCol, label: string, alignRight = false) {
    const ativo = sortCol === col;
    return (
      <button
        type="button"
        onClick={() => toggleSort(col)}
        className={`inline-flex items-center gap-1 uppercase tracking-wider cursor-pointer select-none hover:text-emerald-700 ${
          ativo ? "text-emerald-700 font-bold" : "text-slate-500 font-semibold"
        } ${alignRight ? "justify-end w-full" : ""}`}
      >
        <span>{label}</span>
        {ativo ? (
          sortDir === "ASC" ? (
            <ArrowUp className="w-3 h-3 shrink-0" />
          ) : (
            <ArrowDown className="w-3 h-3 shrink-0" />
          )
        ) : (
          <ArrowUpDown className="w-3 h-3 shrink-0 opacity-40" />
        )}
      </button>
    );
  }

  const novoBrutoNum = Number(novoBruto.replace(",", ".")) || 0;
  const novaTaxaNum = Number(novaTaxaMdr.replace(",", ".")) || 0;
  const novoLiqPreview = Math.max(0, novoBrutoNum * (1 - novaTaxaNum / 100));

  function handleSubmitNovo(e: FormEvent) {
    e.preventDefault();
    if (!novoCliente.trim() || novoBrutoNum <= 0) {
      setBanner({ tipo: "erro", texto: "Informe a descrição/cliente e um valor maior que zero." });
      return;
    }
    lancarMut.mutate({
      cliente_nome: novoCliente.trim(),
      numero_documento: novoDoc.trim(),
      canal_origem: novoCanal,
      forma_pgto: novaForma,
      valor_bruto: novoBrutoNum,
      taxa_mdr_pct: novaTaxaNum,
      parcelas: Math.max(1, Number(novasParcelas) || 1),
      intervalo_dias: 30,
      dt_primeiro_vencimento: novoVencimento || hojeIso,
      centro_custo_id: novoCcId || undefined,
      descricao: novaDesc.trim() || `${novoCanal} • ${novaForma}`,
    });
  }

  async function handleConciliarOfx() {
    setModalOfxOpen(true);
    setConciliandoOfx(true);
    setOfxErro(null);
    try {
      const res = await conciliarOfxReceber({ aplicar: false, tolerancia_valor: 1.0, tolerancia_dias: 3 });
      setOfxEspelho(res);
    } catch (err) {
      setOfxErro(err instanceof Error ? err.message : "Erro ao gerar espelho de conciliação OFX.");
    } finally {
      setConciliandoOfx(false);
    }
  }

  async function handleConfirmarConciliacaoOfx() {
    setConfirmandoOfx(true);
    setOfxErro(null);
    try {
      const res = await conciliarOfxReceber({ aplicar: true, tolerancia_valor: 1.0, tolerancia_dias: 3 });
      setOfxEspelho(res);
      const tedsPg = res.qtd_teds_pagarme ?? res.pagarme?.teds_conciliadas ?? 0;
      const lotes = res.qtd_lotes ?? 0;
      const qtd = res.qtd_baixados ?? res.qtd_matches ?? 0;
      setBanner({
        tipo: "ok",
        texto: `Conciliação OFX confirmada: ${tedsPg} TED(s) Pagar.me + ${lotes} lote(s) Getnet/Rede (${qtd} título(s) atualizado(s), total ${formatBRL(Number(res.total_conciliado || 0))}).`,
      });
      queryClient.invalidateQueries({ queryKey: ["receber", tenantId] });
      queryClient.invalidateQueries({ queryKey: ["cockpit-cfo", tenantId] });
    } catch (err) {
      setOfxErro(err instanceof Error ? err.message : "Erro ao confirmar conciliação OFX.");
    } finally {
      setConfirmandoOfx(false);
    }
  }

  return (
    <div className="space-y-5">
      {/* KPI Cards Clicáveis */}
      <div className="grid grid-cols-1 sm:grid-cols-2 xl:grid-cols-4 gap-4">
        <button
          type="button"
          onClick={() => {
            if (kpiFiltro === "ATRASADOS") setKpiFiltro(null);
            else {
              setStatusTab("ABERTOS");
              setKpiFiltro("ATRASADOS");
            }
          }}
          className={`text-left rounded-xl border p-4 shadow-xs border-l-4 border-l-red-500 transition-all cursor-pointer hover:shadow-sm ${
            kpiFiltro === "ATRASADOS" ? "bg-red-50/60 border-red-300 ring-2 ring-red-400/50" : "bg-white border-slate-200"
          }`}
        >
          <div className="flex items-center justify-between text-xs font-semibold text-red-600 uppercase">
            <span>Pendente Liquidação</span>
            <AlertCircle className="w-4 h-4" />
          </div>
          <div className="mt-2 text-2xl font-bold text-red-700 tabular-nums">{formatBRL(kpis.atrasados)}</div>
          <div className="mt-1 text-xs text-slate-500">
            {kpis.qtd_atrasados} recebível(is){kpiFiltro === "ATRASADOS" ? " • Filtro ativo" : ""}
          </div>
        </button>

        <button
          type="button"
          onClick={() => {
            if (kpiFiltro === "HOJE") setKpiFiltro(null);
            else {
              setStatusTab("ABERTOS");
              setKpiFiltro("HOJE");
            }
          }}
          className={`text-left rounded-xl border p-4 shadow-xs border-l-4 border-l-amber-500 transition-all cursor-pointer hover:shadow-sm ${
            kpiFiltro === "HOJE" ? "bg-amber-50/60 border-amber-300 ring-2 ring-amber-400/50" : "bg-white border-slate-200"
          }`}
        >
          <div className="flex items-center justify-between text-xs font-semibold text-amber-700 uppercase">
            <span>Entra Hoje</span>
            <Clock className="w-4 h-4" />
          </div>
          <div className="mt-2 text-2xl font-bold text-amber-700 tabular-nums">{formatBRL(kpis.hoje)}</div>
          <div className="mt-1 text-xs text-slate-500">
            {kpis.qtd_hoje} recebível(is){kpiFiltro === "HOJE" ? " • Filtro ativo" : ""}
          </div>
        </button>

        <button
          type="button"
          onClick={() => {
            if (kpiFiltro === "PROX7") setKpiFiltro(null);
            else {
              setStatusTab("ABERTOS");
              setKpiFiltro("PROX7");
            }
          }}
          className={`text-left rounded-xl border p-4 shadow-xs border-l-4 border-l-blue-600 transition-all cursor-pointer hover:shadow-sm ${
            kpiFiltro === "PROX7" ? "bg-blue-50/60 border-blue-300 ring-2 ring-blue-400/50" : "bg-white border-slate-200"
          }`}
        >
          <div className="flex items-center justify-between text-xs font-semibold text-blue-700 uppercase">
            <span>Próximos 7 Dias</span>
            <CalendarClock className="w-4 h-4" />
          </div>
          <div className="mt-2 text-2xl font-bold text-slate-900 tabular-nums">{formatBRL(kpis.prox_7d)}</div>
          <div className="mt-1 text-xs text-slate-500">
            Previsão de liquidação{kpiFiltro === "PROX7" ? " • Filtro ativo" : ""}
          </div>
        </button>

        <button
          type="button"
          onClick={() => {
            if (kpiFiltro === "MES") setKpiFiltro(null);
            else {
              setStatusTab("ABERTOS");
              setKpiFiltro("MES");
            }
          }}
          className={`text-left rounded-xl border p-4 shadow-xs border-l-4 border-l-emerald-600 transition-all cursor-pointer hover:shadow-sm ${
            kpiFiltro === "MES" ? "bg-emerald-50/60 border-emerald-300 ring-2 ring-emerald-400/50" : "bg-white border-slate-200"
          }`}
        >
          <div className="flex items-center justify-between text-xs font-semibold text-emerald-700 uppercase">
            <span>Total do Mês</span>
            <TrendingUp className="w-4 h-4" />
          </div>
          <div className="mt-2 text-2xl font-bold text-emerald-700 tabular-nums">{formatBRL(kpis.mes)}</div>
          <div className="mt-1 text-xs text-slate-500">
            Receita líquida prevista{kpiFiltro === "MES" ? " • Filtro ativo" : ""}
          </div>
        </button>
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

      {/* Barra de Ações & Filtros */}
      <div className="bg-white rounded-xl border border-slate-200 p-4 shadow-xs space-y-3">
        <div className="flex flex-wrap items-center justify-between gap-2.5">
          <div className="flex items-center gap-1.5 bg-slate-100 p-1 rounded-lg">
            {(["ABERTOS", "RECEBIDOS", "TODOS"] as const).map((t) => (
              <button
                key={t}
                type="button"
                onClick={() => {
                  setStatusTab(t);
                  setKpiFiltro(null);
                }}
                className={`px-3 py-1.5 rounded-md text-xs font-semibold cursor-pointer ${
                  statusTab === t && !(t === "ABERTOS" && kpiFiltro)
                    ? "bg-emerald-600 text-white"
                    : "text-slate-600 hover:text-slate-900"
                }`}
              >
                {t === "ABERTOS" ? "A Receber" : t === "RECEBIDOS" ? "Recebidos" : "Todos"}
              </button>
            ))}
          </div>

          <div className="flex flex-wrap items-center gap-2">
            <button
              type="button"
              onClick={() => setModalNovoOpen(true)}
              className="inline-flex items-center gap-1.5 px-3.5 py-2 rounded-lg bg-emerald-600 hover:bg-emerald-700 text-white text-xs font-semibold cursor-pointer"
            >
              <Plus className="w-3.5 h-3.5" />
              Novo Recebível
            </button>
            <button
              type="button"
              onClick={() => setModalAdqOpen(true)}
              className="inline-flex items-center gap-1.5 px-3 py-2 rounded-lg bg-slate-900 hover:bg-slate-800 text-white text-xs font-semibold cursor-pointer"
            >
              <FileSpreadsheet className="w-3.5 h-3.5" />
              Importar Adquirente
            </button>
            <button
              type="button"
              disabled={conciliandoOfx}
              onClick={handleConciliarOfx}
              className="inline-flex items-center gap-1.5 px-3 py-2 rounded-lg border border-emerald-200 bg-emerald-50 hover:bg-emerald-100 text-emerald-800 text-xs font-semibold cursor-pointer disabled:opacity-50"
            >
              <Landmark className="w-3.5 h-3.5" />
              {conciliandoOfx ? "Conciliando..." : "Conciliar OFX"}
            </button>
            <button
              type="button"
              onClick={() => setMostrarAuditoria((v) => !v)}
              className={`inline-flex items-center gap-1.5 px-3 py-2 rounded-lg border text-xs font-semibold cursor-pointer ${
                mostrarAuditoria
                  ? "border-indigo-600 bg-indigo-600 text-white"
                  : "border-indigo-200 bg-indigo-50 text-indigo-800 hover:bg-indigo-100"
              }`}
            >
              <CreditCard className="w-3.5 h-3.5" />
              Auditar MDR
            </button>
            <button
              type="button"
              onClick={() => refetch()}
              disabled={isFetching}
              className="inline-flex items-center gap-1.5 px-3 py-2 rounded-lg border border-slate-300 bg-white hover:bg-slate-50 text-xs font-semibold text-slate-700 cursor-pointer"
            >
              <RefreshCw className={`w-3.5 h-3.5 ${isFetching ? "animate-spin" : ""}`} />
            </button>
          </div>
        </div>

        <div className="flex flex-wrap items-center gap-2.5 pt-2 border-t border-slate-100">
          <div className="relative flex-1 min-w-52">
            <Search className="w-3.5 h-3.5 text-slate-400 absolute left-3 top-1/2 -translate-y-1/2" />
            <input
              type="search"
              value={busca}
              onChange={(e) => setBusca(e.target.value)}
              placeholder="Buscar loja, adquirente, doc, forma..."
              className="w-full pl-8 pr-3 py-1.5 text-xs rounded-lg border border-slate-300 focus:outline-none focus:ring-2 focus:ring-emerald-500"
            />
          </div>
          <select
            value={canalFiltro}
            onChange={(e) => setCanalFiltro(e.target.value)}
            className="rounded-lg border border-slate-300 bg-white px-2.5 py-1.5 text-xs font-semibold text-slate-700"
          >
            <option value="TODOS">Todos os Canais</option>
            {canaisDisponiveis.map((c) => (
              <option key={c} value={c}>{c}</option>
            ))}
          </select>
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
          <button
            type="button"
            onClick={() => {
              setAgruparPorDia((v) => !v);
              setDiasExpandidos({});
            }}
            className={`inline-flex items-center gap-1.5 px-3 py-1.5 rounded-lg border text-xs font-semibold cursor-pointer ${
              agruparPorDia
                ? "bg-slate-900 border-slate-900 text-white"
                : "bg-slate-50 border-slate-300 text-slate-700 hover:bg-slate-100"
            }`}
          >
            <Layers className="w-3.5 h-3.5" />
            {agruparPorDia ? "Agrupado por Dia" : "Agrupar por Dia"}
          </button>
          {(canalFiltro !== "TODOS" || dataIni || dataFim || busca || kpiFiltro) && (
            <button
              type="button"
              onClick={() => {
                setCanalFiltro("TODOS");
                setDataIni("");
                setDataFim("");
                setBusca("");
                setKpiFiltro(null);
              }}
              className="text-xs font-semibold text-slate-500 hover:text-slate-800 cursor-pointer"
            >
              Limpar filtros
            </button>
          )}
          <span className="ml-auto text-xs font-bold text-slate-700 tabular-nums">
            {filtrados.length} item(ns) • <span className="text-emerald-700">{formatBRL(subtotalFiltrado)}</span>
          </span>
        </div>
      </div>

      {/* Painel Auditoria MDR Cartões */}
      {mostrarAuditoria && (
        <div className="bg-white rounded-xl border border-indigo-200 p-4 shadow-xs space-y-3">
          <div>
            <h3 className="text-sm font-bold text-slate-900">Auditoria de Taxas MDR — Adquirentes (Stone, Getnet, Cielo, Rede, PagSeguro)</h3>
            <p className="text-xs text-slate-500">
              Informe suas taxas contratadas e suba o extrato CSV da maquininha para detectar cobranças acima do combinado.
            </p>
          </div>

          <div className="grid grid-cols-2 sm:grid-cols-6 gap-2 items-end">
            <div>
              <label className="block text-[10px] font-semibold uppercase text-slate-500 mb-1">Adquirente</label>
              <select
                value={adquirente}
                onChange={(e) => setAdquirente(e.target.value)}
                className="w-full rounded-lg border border-slate-300 bg-white px-2.5 py-1.5 text-xs"
              >
                <option value="GETNET">Getnet</option>
                <option value="STONE">Stone</option>
                <option value="CIELO">Cielo</option>
                <option value="REDE">Rede</option>
                <option value="PAGSEGURO">PagSeguro</option>
              </select>
            </div>
            <div>
              <label className="block text-[10px] font-semibold uppercase text-slate-500 mb-1">Débito (%)</label>
              <input value={taxaDeb} onChange={(e) => setTaxaDeb(e.target.value)} className="w-full rounded-lg border border-slate-300 px-2.5 py-1.5 text-xs" />
            </div>
            <div>
              <label className="block text-[10px] font-semibold uppercase text-slate-500 mb-1">Créd. 1x (%)</label>
              <input value={taxaCred1} onChange={(e) => setTaxaCred1(e.target.value)} className="w-full rounded-lg border border-slate-300 px-2.5 py-1.5 text-xs" />
            </div>
            <div>
              <label className="block text-[10px] font-semibold uppercase text-slate-500 mb-1">Créd. 2-6x (%)</label>
              <input value={taxaCred26} onChange={(e) => setTaxaCred26(e.target.value)} className="w-full rounded-lg border border-slate-300 px-2.5 py-1.5 text-xs" />
            </div>
            <div>
              <label className="block text-[10px] font-semibold uppercase text-slate-500 mb-1">Créd. 7-12x (%)</label>
              <input value={taxaCred712} onChange={(e) => setTaxaCred712(e.target.value)} className="w-full rounded-lg border border-slate-300 px-2.5 py-1.5 text-xs" />
            </div>
            <label className="inline-flex items-center justify-center gap-1.5 px-3 py-1.5 rounded-lg bg-indigo-600 hover:bg-indigo-700 text-white text-xs font-semibold cursor-pointer">
              <Upload className="w-3.5 h-3.5" />
              <span>{auditando ? "Auditando..." : "Subir CSV"}</span>
              <input
                type="file"
                accept=".csv,.txt"
                className="hidden"
                disabled={auditando}
                onChange={async (e) => {
                  const f = e.target.files?.[0];
                  e.target.value = "";
                  if (!f) return;
                  setAuditando(true);
                  setBanner(null);
                  try {
                    const res = await auditarCartoesMdr(f, {
                      adquirente,
                      taxa_debito: Number(taxaDeb.replace(",", ".")) || 1.49,
                      taxa_credito_avista: Number(taxaCred1.replace(",", ".")) || 2.79,
                      taxa_credito_2_6: Number(taxaCred26.replace(",", ".")) || 3.49,
                      taxa_credito_7_12: Number(taxaCred712.replace(",", ".")) || 3.99,
                    });
                    setAuditoriaRes(res);
                  } catch (err) {
                    setBanner({ tipo: "erro", texto: err instanceof Error ? err.message : "Erro ao auditar CSV." });
                  } finally {
                    setAuditando(false);
                  }
                }}
              />
            </label>
          </div>

          {auditoriaRes && (
            <div className="space-y-3 pt-2 border-t border-slate-100">
              <div className="flex flex-wrap items-center justify-between gap-3">
                <div className="flex flex-wrap gap-4 text-xs">
                  <span><strong>{auditoriaRes.total_transacoes}</strong> vendas</span>
                  <span>Bruto: <strong>{formatBRL(auditoriaRes.total_bruto)}</strong></span>
                  <span>Líquido: <strong className="text-emerald-700">{formatBRL(auditoriaRes.total_liquido)}</strong></span>
                  <span className={auditoriaRes.qtd_divergentes > 0 ? "text-red-700 font-bold" : "text-emerald-700 font-semibold"}>
                    Divergências MDR: {auditoriaRes.qtd_divergentes} ({formatBRL(auditoriaRes.prejuizo_divergencia_brl)} cobrado a mais)
                  </span>
                </div>
                {auditoriaRes.itens.length > 0 && (
                  <button
                    type="button"
                    disabled={importandoCartoes}
                    onClick={async () => {
                      setImportandoCartoes(true);
                      try {
                        const imp = await importarCartoesAuditados(auditoriaRes.adquirente, auditoriaRes.itens);
                        setBanner({
                          tipo: "ok",
                          texto: `${imp.qtd_importados} recebível(is) de cartão importados (${formatBRL(imp.total_liquido)} líquido).`,
                        });
                        setAuditoriaRes(null);
                        setMostrarAuditoria(false);
                        queryClient.invalidateQueries({ queryKey: ["receber", tenantId] });
                      } catch (err) {
                        setBanner({ tipo: "erro", texto: err instanceof Error ? err.message : "Erro ao importar lote." });
                      } finally {
                        setImportandoCartoes(false);
                      }
                    }}
                    className="px-3 py-1.5 rounded-lg bg-emerald-600 hover:bg-emerald-700 text-white text-xs font-semibold cursor-pointer"
                  >
                    {importandoCartoes ? "Importando..." : `Lançar ${auditoriaRes.itens.length} no Contas a Receber`}
                  </button>
                )}
              </div>

              {auditoriaRes.itens.length > 0 && (
                <div className="overflow-x-auto max-h-56 border border-slate-200 rounded-lg">
                  <table className="w-full text-left border-collapse text-xs">
                    <thead>
                      <tr className="bg-slate-50 border-b border-slate-200 text-[10px] uppercase text-slate-500">
                        <th className="px-3 py-2">NSU / Data</th>
                        <th className="px-3 py-2">Modalidade</th>
                        <th className="px-3 py-2 text-right">Bruto</th>
                        <th className="px-3 py-2 text-right">Taxa Cobrada</th>
                        <th className="px-3 py-2 text-right">Contratada</th>
                        <th className="px-3 py-2 text-right">Diferença</th>
                      </tr>
                    </thead>
                    <tbody className="divide-y divide-slate-100">
                      {auditoriaRes.itens.slice(0, 50).map((it, idx) => (
                        <tr key={`${it.nsu}-${idx}`} className={it.divergente ? "bg-red-50/70" : ""}>
                          <td className="px-3 py-1.5 font-mono text-[11px]">{it.nsu} • {formatDateBR(it.dt_venda)}</td>
                          <td className="px-3 py-1.5">{it.bandeira} ({it.modalidade})</td>
                          <td className="px-3 py-1.5 text-right tabular-nums">{formatBRL(it.valor_bruto)}</td>
                          <td className="px-3 py-1.5 text-right tabular-nums">{it.taxa_cobrada_pct.toFixed(2)}%</td>
                          <td className="px-3 py-1.5 text-right tabular-nums">{it.taxa_esperada_pct.toFixed(2)}%</td>
                          <td className={`px-3 py-1.5 text-right font-semibold tabular-nums ${it.divergente ? "text-red-700" : "text-emerald-700"}`}>
                            {it.divergente ? `+${formatBRL(it.diferenca_brl)}` : "OK"}
                          </td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </div>
              )}
            </div>
          )}
        </div>
      )}

      {/* Tabela Principal com Ordenação Clicável */}
      <div className="bg-white rounded-xl border border-slate-200 shadow-xs overflow-hidden">
        {isLoading ? (
          <div className="p-10 text-center text-sm text-slate-500">Carregando recebíveis...</div>
        ) : filtrados.length === 0 ? (
          <div className="p-10 text-center text-sm text-slate-500">
            Nenhum recebível encontrado. Clique em <strong>+ Novo Recebível</strong> ou <strong>Importar Adquirente</strong> para começar.
          </div>
        ) : agruparPorDia ? (
          <div className="overflow-x-auto">
            <table className="w-full text-left border-collapse">
              <thead>
                <tr className="bg-slate-900 text-white text-[10px] uppercase">
                  <th className="px-4 py-3">Data de Liquidação (clique p/ abrir vendas)</th>
                  <th className="px-4 py-3">Canal / Adquirente</th>
                  <th className="px-4 py-3 text-center">Qtd. Vendas</th>
                  <th className="px-4 py-3 text-right">Total Bruto</th>
                  <th className="px-4 py-3 text-right">Taxas MDR (% médio)</th>
                  <th className="px-4 py-3 text-right">Total Líquido (R$)</th>
                  <th className="px-4 py-3 text-center">Situação</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-slate-100 text-xs">
                {gruposPorDia.map((g) => {
                  const aberto = Boolean(diasExpandidos[g.key]);
                  const taxaPct = g.bruto > 0 ? (g.taxa / g.bruto) * 100 : 0;
                  const todosRec = g.qtdRecebidos === g.qtd;
                  const nenhumRec = g.qtdRecebidos === 0;
                  return (
                    <Fragment key={g.key}>
                      <tr
                        onClick={() => setDiasExpandidos((prev) => ({ ...prev, [g.key]: !prev[g.key] }))}
                        className="hover:bg-emerald-50/50 cursor-pointer"
                      >
                        <td className="px-4 py-3 font-bold text-slate-900 tabular-nums">
                          <div className="flex items-center gap-1.5">
                            {aberto ? (
                              <ChevronDown className="w-3.5 h-3.5 text-emerald-600" />
                            ) : (
                              <ChevronRight className="w-3.5 h-3.5 text-slate-400" />
                            )}
                            <span>{formatDateBR(g.data)}</span>
                          </div>
                        </td>
                        <td className="px-4 py-3 font-semibold text-slate-700">{g.canal}</td>
                        <td className="px-4 py-3 text-center font-bold text-slate-800">{g.qtd}</td>
                        <td className="px-4 py-3 text-right tabular-nums text-slate-700">{formatBRL(g.bruto)}</td>
                        <td className="px-4 py-3 text-right tabular-nums text-rose-600 font-semibold">
                          -{formatBRL(g.taxa)} <span className="text-[10px] text-slate-400">({taxaPct.toFixed(2)}%)</span>
                        </td>
                        <td className="px-4 py-3 text-right font-extrabold text-emerald-700 tabular-nums">
                          {formatBRL(g.liquido)}
                        </td>
                        <td className="px-4 py-3 text-center">
                          {(() => {
                            const ofxDia = g.itens.map((it) => parseOfxRef(it.observacao)).find(Boolean) || null;
                            return (
                              <div className="inline-flex flex-col items-center gap-1">
                                <span
                                  className={`inline-flex rounded-full px-2.5 py-0.5 text-[10px] font-bold border ${
                                    todosRec
                                      ? "bg-emerald-50 border-emerald-200 text-emerald-700"
                                      : nenhumRec
                                        ? "bg-slate-100 border-slate-200 text-slate-700"
                                        : "bg-amber-50 border-amber-200 text-amber-800"
                                  }`}
                                >
                                  {todosRec ? "RECEBIDO" : nenhumRec ? "A RECEBER" : `PARCIAL (${g.qtdRecebidos}/${g.qtd})`}
                                </span>
                                {ofxDia && (
                                  <span
                                    title={`Conciliado no OFX: ${formatDateBR(ofxDia.dt)} • ${ofxDia.memo}${ofxDia.val ? ` • R$ ${ofxDia.val}` : ""}`}
                                    className="inline-flex items-center gap-1 rounded bg-emerald-100/80 text-emerald-800 px-1.5 py-0.5 text-[10px] font-semibold max-w-[160px] truncate"
                                  >
                                    <Landmark className="w-2.5 h-2.5 shrink-0" />
                                    <span className="truncate">
                                      OFX {formatDateBR(ofxDia.dt).slice(0, 5)} • {ofxDia.memo}
                                    </span>
                                  </span>
                                )}
                              </div>
                            );
                          })()}
                        </td>
                      </tr>
                      {aberto && (
                        <tr className="bg-slate-50/90">
                          <td colSpan={7} className="px-6 py-3 border-b border-emerald-200">
                            <table className="w-full text-left text-[11px] bg-white rounded-lg border border-slate-200 overflow-hidden">
                              <thead>
                                <tr className="bg-slate-100 text-slate-600 text-[10px] uppercase">
                                  <th className="px-2.5 py-1.5">Doc</th>
                                  <th className="px-2.5 py-1.5">Origem / Descrição</th>
                                  <th className="px-2.5 py-1.5">Forma</th>
                                  <th className="px-2.5 py-1.5 text-right">Bruto</th>
                                  <th className="px-2.5 py-1.5 text-right">Taxa MDR</th>
                                  <th className="px-2.5 py-1.5 text-right">Líquido</th>
                                  <th className="px-2.5 py-1.5 text-center">Status</th>
                                </tr>
                              </thead>
                              <tbody className="divide-y divide-slate-100">
                                {g.itens.slice(0, 150).map((it) => (
                                  <tr key={it.id}>
                                    <td className="px-2.5 py-1.5 font-mono text-emerald-700">{it.numero_documento}</td>
                                    <td className="px-2.5 py-1.5 text-slate-700">{it.descricao || it.cliente_nome}</td>
                                    <td className="px-2.5 py-1.5 font-semibold text-blue-700">{it.forma_pgto}</td>
                                    <td className="px-2.5 py-1.5 text-right tabular-nums">{formatBRL(it.valor_bruto)}</td>
                                    <td className="px-2.5 py-1.5 text-right tabular-nums text-rose-600">-{formatBRL(it.desconto_taxa)}</td>
                                    <td className="px-2.5 py-1.5 text-right font-bold tabular-nums">{formatBRL(it.valor_liquido)}</td>
                                    <td className="px-2.5 py-1.5 text-center font-semibold">
                                      <span className={it.status === "RECEBIDO" ? "text-emerald-700" : "text-slate-600"}>
                                        {it.status}
                                      </span>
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
          </div>
        ) : (
          <div className="overflow-x-auto">
            <table className="w-full text-left border-collapse">
              <thead>
                <tr className="bg-slate-50 border-b border-slate-200 text-[11px] font-semibold uppercase text-slate-500">
                  <th className="px-4 py-3">{renderSortHeader("DOC", "Doc / Canal")}</th>
                  <th className="px-4 py-3">{renderSortHeader("CLIENTE", "Origem / Lote")}</th>
                  <th className="px-4 py-3">{renderSortHeader("FORMA", "Forma / Loja")}</th>
                  <th className="px-4 py-3">{renderSortHeader("VENC", "Liquidação")}</th>
                  <th className="px-4 py-3 text-right">Bruto / Taxa</th>
                  <th className="px-4 py-3 text-right">{renderSortHeader("VALOR", "Líquido (R$)", true)}</th>
                  <th className="px-4 py-3">{renderSortHeader("STATUS", "Status")}</th>
                  <th className="px-4 py-3 text-right">Ações</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-slate-100 text-xs">
                {filtrados.slice(0, 200).map((t) => (
                  <tr key={t.id} className="hover:bg-slate-50/80">
                    <td className="px-4 py-3">
                      <div className="font-semibold text-emerald-700">{t.numero_documento || "—"}</div>
                      <div className="text-[11px] text-slate-500">{t.canal_origem}</div>
                    </td>
                    <td className="px-4 py-3">
                      <div className="font-semibold text-slate-900">{t.cliente_nome}</div>
                      {t.descricao && <div className="text-[11px] text-slate-400 truncate max-w-xs">{t.descricao}</div>}
                    </td>
                    <td className="px-4 py-3 text-slate-600">
                      <span
                        className={`inline-block rounded px-1.5 py-0.5 text-[10px] font-semibold mr-1.5 ${
                          t.valor_liquido < 0 || t.forma_pgto === "ESTORNO" || t.forma_pgto === "CHARGEBACK"
                            ? "bg-rose-100 text-rose-700"
                            : "bg-blue-50 text-blue-700"
                        }`}
                      >
                        {t.forma_pgto}
                      </span>
                      <span>{t.centro_custo}</span>
                    </td>
                    <td className="px-4 py-3 tabular-nums whitespace-nowrap">{formatDateBR(t.dt_vencimento)}</td>
                    <td className="px-4 py-3 text-right tabular-nums whitespace-nowrap">
                      <div className={t.valor_bruto < 0 ? "text-rose-700 font-semibold" : "text-slate-700"}>
                        {formatBRL(t.valor_bruto)}
                      </div>
                      {Number(t.desconto_taxa || 0) > 0 && (
                        <div className="text-[10px] text-rose-600">-{formatBRL(t.desconto_taxa)} MDR</div>
                      )}
                    </td>
                    <td
                      className={`px-4 py-3 text-right font-bold tabular-nums whitespace-nowrap ${
                        t.valor_liquido < 0 ? "text-rose-700" : "text-slate-900"
                      }`}
                    >
                      {formatBRL(t.valor_liquido)}
                    </td>
                    <td className="px-4 py-3 whitespace-nowrap">
                      {(() => {
                        const ofxRef = parseOfxRef(t.observacao);
                        return (
                          <div className="flex flex-col items-start gap-1">
                            <span
                              className={`inline-flex items-center gap-1 rounded-full px-2.5 py-0.5 text-[11px] font-semibold border ${
                                t.status === "RECEBIDO"
                                  ? "bg-emerald-50 border-emerald-200 text-emerald-700"
                                  : t.status === "ATRASADO"
                                    ? "bg-amber-50 border-amber-200 text-amber-800"
                                    : "bg-slate-100 border-slate-200 text-slate-700"
                              }`}
                            >
                              {t.status === "ATRASADO" ? "PEND. LIQUID." : t.status}
                            </span>
                            {ofxRef && (
                              <span
                                title={`Conciliado no banco: ${formatDateBR(ofxRef.dt)} • ${ofxRef.memo}${ofxRef.val ? ` • R$ ${ofxRef.val}` : ""}`}
                                className="inline-flex items-center gap-1 rounded bg-emerald-100/80 text-emerald-800 px-1.5 py-0.5 text-[10px] font-semibold max-w-[180px] truncate"
                              >
                                <Landmark className="w-2.5 h-2.5 shrink-0" />
                                <span className="truncate">
                                  OFX {formatDateBR(ofxRef.dt).slice(0, 5)} • {ofxRef.memo}
                                </span>
                              </span>
                            )}
                          </div>
                        );
                      })()}
                    </td>
                    <td className="px-4 py-3 text-right whitespace-nowrap">
                      <div className="inline-flex items-center gap-1.5">
                        <button
                          type="button"
                          disabled={excluirMut.isPending}
                          onClick={() => {
                            if (window.confirm(`Excluir recebível "${t.cliente_nome}" (${formatBRL(t.valor_liquido)})?`)) {
                              excluirMut.mutate(t.id);
                            }
                          }}
                          title="Excluir recebível"
                          className="p-1.5 rounded-lg border border-slate-200 bg-white hover:bg-red-50 hover:border-red-200 text-slate-500 hover:text-red-600 cursor-pointer"
                        >
                          <Trash2 className="w-3.5 h-3.5" />
                        </button>
                        {t.status !== "RECEBIDO" && (
                          <button
                            type="button"
                            disabled={baixandoId === t.id}
                            onClick={() => baixaMut.mutate(t.id)}
                            className="inline-flex items-center gap-1 rounded-lg border border-emerald-200 bg-emerald-50 hover:bg-emerald-100 px-2.5 py-1 text-xs font-semibold text-emerald-700 cursor-pointer"
                          >
                            <CheckCircle2 className="w-3.5 h-3.5" />
                            {baixandoId === t.id ? "..." : "Receber"}
                          </button>
                        )}
                      </div>
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </div>

      {/* Modal Novo Recebível */}
      {modalNovoOpen && (
        <div className="fixed inset-0 z-50 bg-slate-950/60 backdrop-blur-xs flex items-center justify-center p-4">
          <div className="w-full max-w-xl bg-white rounded-2xl shadow-2xl border border-slate-200 overflow-hidden">
            <div className="bg-slate-900 px-5 py-3.5 flex items-center justify-between text-white">
              <div>
                <h3 className="text-sm font-bold">Lançar Novo Recebível</h3>
                <p className="text-[11px] text-slate-400">Cartão de Crédito, Débito, PIX ou Dinheiro — alimenta Fluxo de Caixa e DRE</p>
              </div>
              <button
                type="button"
                onClick={() => setModalNovoOpen(false)}
                className="p-1.5 rounded-lg text-slate-400 hover:text-white hover:bg-slate-800 cursor-pointer"
              >
                <X className="w-4 h-4" />
              </button>
            </div>

            <form onSubmit={handleSubmitNovo} className="p-5 space-y-3.5">
              <div className="grid grid-cols-1 sm:grid-cols-3 gap-3">
                <div className="sm:col-span-2">
                  <label className="block text-[11px] font-semibold uppercase text-slate-600 mb-1">Origem / Lote / Cliente</label>
                  <input
                    type="text"
                    required
                    value={novoCliente}
                    onChange={(e) => setNovoCliente(e.target.value)}
                    placeholder="Ex: Vendas Cartão Getnet — Loja Barra"
                    className="w-full rounded-lg border border-slate-300 px-3 py-2 text-xs"
                  />
                </div>
                <div>
                  <label className="block text-[11px] font-semibold uppercase text-slate-600 mb-1">Nº Doc (opcional)</label>
                  <input
                    type="text"
                    value={novoDoc}
                    onChange={(e) => setNovoDoc(e.target.value)}
                    placeholder="Automático"
                    className="w-full rounded-lg border border-slate-300 px-3 py-2 text-xs"
                  />
                </div>
              </div>

              <div className="grid grid-cols-1 sm:grid-cols-3 gap-3">
                <div>
                  <label className="block text-[11px] font-semibold uppercase text-slate-600 mb-1">Canal / Adquirente</label>
                  <select
                    value={novoCanal}
                    onChange={(e) => setNovoCanal(e.target.value)}
                    className="w-full rounded-lg border border-slate-300 bg-white px-3 py-2 text-xs"
                  >
                    <option value="LOJA">Loja Física</option>
                    <option value="ECOMMERCE">E-commerce (Vnda)</option>
                    <option value="GETNET">Getnet</option>
                    <option value="PAGARME">Pagar.me</option>
                    <option value="STONE">Stone</option>
                    <option value="CIELO">Cielo</option>
                    <option value="REDE">Rede</option>
                    <option value="OUTROS">Outros</option>
                  </select>
                </div>
                <div>
                  <label className="block text-[11px] font-semibold uppercase text-slate-600 mb-1">Forma de Recebimento</label>
                  <select
                    value={novaForma}
                    onChange={(e) => setNovaForma(e.target.value)}
                    className="w-full rounded-lg border border-slate-300 bg-white px-3 py-2 text-xs"
                  >
                    <option value="CARTAO_CREDITO">Cartão de Crédito</option>
                    <option value="CARTAO_DEBITO">Cartão de Débito</option>
                    <option value="PIX">PIX</option>
                    <option value="DINHEIRO">Dinheiro</option>
                  </select>
                </div>
                <div>
                  <label className="block text-[11px] font-semibold uppercase text-slate-600 mb-1">Loja / Unidade</label>
                  <select
                    value={novoCcId}
                    onChange={(e) => setNovoCcId(e.target.value)}
                    className="w-full rounded-lg border border-slate-300 bg-white px-3 py-2 text-xs"
                  >
                    <option value="">Geral</option>
                    {centrosCusto.map((c) => (
                      <option key={c.id} value={c.id}>
                        {c.codigo ? `${c.codigo} — ${c.nome}` : c.nome}
                      </option>
                    ))}
                  </select>
                </div>
              </div>

              <div className="grid grid-cols-2 sm:grid-cols-4 gap-3">
                <div>
                  <label className="block text-[11px] font-semibold uppercase text-slate-600 mb-1">Valor Bruto (R$)</label>
                  <input
                    type="text"
                    required
                    value={novoBruto}
                    onChange={(e) => setNovoBruto(e.target.value)}
                    placeholder="0,00"
                    className="w-full rounded-lg border border-slate-300 px-3 py-2 text-xs tabular-nums"
                  />
                </div>
                <div>
                  <label className="block text-[11px] font-semibold uppercase text-slate-600 mb-1">Taxa MDR (%)</label>
                  <input
                    type="text"
                    value={novaTaxaMdr}
                    onChange={(e) => setNovaTaxaMdr(e.target.value)}
                    placeholder="0,00"
                    className="w-full rounded-lg border border-slate-300 px-3 py-2 text-xs tabular-nums"
                  />
                </div>
                <div>
                  <label className="block text-[11px] font-semibold uppercase text-slate-600 mb-1">Parcelas</label>
                  <input
                    type="number"
                    min={1}
                    max={24}
                    value={novasParcelas}
                    onChange={(e) => setNovasParcelas(e.target.value)}
                    className="w-full rounded-lg border border-slate-300 px-3 py-2 text-xs tabular-nums"
                  />
                </div>
                <div>
                  <label className="block text-[11px] font-semibold uppercase text-slate-600 mb-1">1ª Liquidação</label>
                  <input
                    type="date"
                    required
                    value={novoVencimento}
                    onChange={(e) => setNovoVencimento(e.target.value)}
                    className="w-full rounded-lg border border-slate-300 px-3 py-2 text-xs"
                  />
                </div>
              </div>

              <div className="rounded-lg bg-emerald-50 border border-emerald-200 px-3.5 py-2 flex items-center justify-between text-xs">
                <span className="text-emerald-800 font-medium">Líquido previsto no caixa:</span>
                <span className="font-extrabold text-emerald-700 tabular-nums">{formatBRL(novoLiqPreview)}</span>
              </div>

              <div>
                <label className="block text-[11px] font-semibold uppercase text-slate-600 mb-1">Observação (opcional)</label>
                <input
                  type="text"
                  value={novaDesc}
                  onChange={(e) => setNovaDesc(e.target.value)}
                  placeholder="Detalhes do fechamento ou lote..."
                  className="w-full rounded-lg border border-slate-300 px-3 py-2 text-xs"
                />
              </div>

              <div className="pt-2 border-t border-slate-100 flex justify-end gap-2">
                <button
                  type="button"
                  onClick={() => setModalNovoOpen(false)}
                  className="px-4 py-2 rounded-lg border border-slate-300 text-xs font-semibold text-slate-700 cursor-pointer"
                >
                  Cancelar
                </button>
                <button
                  type="submit"
                  disabled={lancarMut.isPending}
                  className="inline-flex items-center gap-1.5 px-4 py-2 rounded-lg bg-emerald-600 hover:bg-emerald-700 disabled:opacity-50 text-white text-xs font-semibold cursor-pointer"
                >
                  <Save className="w-3.5 h-3.5" />
                  {lancarMut.isPending ? "Salvando..." : "Gravar Recebível"}
                </button>
              </div>
            </form>
          </div>
        </div>
      )}

      {/* Modal Importar Planilha Adquirente (Getnet, Pagar.me, Stone, Cielo, Rede) */}
      {modalAdqOpen && (
        <div className="fixed inset-0 z-50 bg-slate-950/60 backdrop-blur-xs flex items-center justify-center p-4">
          <div className="w-full max-w-lg bg-white rounded-2xl shadow-2xl border border-slate-200 overflow-hidden">
            <div className="bg-slate-900 px-5 py-3.5 flex items-center justify-between text-white">
              <div className="flex items-center gap-2">
                <FileSpreadsheet className="w-4 h-4 text-emerald-400" />
                <div>
                  <h3 className="text-sm font-bold">Importar Agenda / Extrato de Cartões</h3>
                  <p className="text-[11px] text-slate-400">Getnet, Pagar.me, Stone, Cielo, Rede, PagSeguro ou Vnda (.csv / .xlsx)</p>
                </div>
              </div>
              <button
                type="button"
                onClick={() => setModalAdqOpen(false)}
                className="p-1.5 rounded-lg text-slate-400 hover:text-white hover:bg-slate-800 cursor-pointer"
              >
                <X className="w-4 h-4" />
              </button>
            </div>

            <div className="p-5 space-y-4">
              <div className="grid grid-cols-1 sm:grid-cols-2 gap-3">
                <div>
                  <label className="block text-[11px] font-semibold uppercase text-slate-600 mb-1">Adquirente / Canal</label>
                  <select
                    value={adqCanal}
                    onChange={(e) => setAdqCanal(e.target.value)}
                    className="w-full rounded-lg border border-slate-300 bg-white px-3 py-2 text-xs font-semibold"
                  >
                    <option value="GETNET">Getnet</option>
                    <option value="PAGARME">Pagar.me</option>
                    <option value="STONE">Stone</option>
                    <option value="CIELO">Cielo</option>
                    <option value="REDE">Rede</option>
                    <option value="PAGSEGURO">PagSeguro</option>
                    <option value="ECOMMERCE">E-commerce (Vnda)</option>
                  </select>
                </div>
                <div>
                  <label className="block text-[11px] font-semibold uppercase text-slate-600 mb-1">Loja / Unidade (opcional)</label>
                  <select
                    value={adqCcId}
                    onChange={(e) => setAdqCcId(e.target.value)}
                    className="w-full rounded-lg border border-slate-300 bg-white px-3 py-2 text-xs"
                  >
                    <option value="">Geral</option>
                    {centrosCusto.map((c) => (
                      <option key={c.id} value={c.id}>
                        {c.codigo ? `${c.codigo} — ${c.nome}` : c.nome}
                      </option>
                    ))}
                  </select>
                </div>
              </div>

              <div className="rounded-xl border-2 border-dashed border-slate-300 bg-slate-50 p-6 text-center space-y-2">
                <input
                  ref={adqFileRef}
                  type="file"
                  accept=".csv,.xlsx,.xlsm,.txt"
                  className="hidden"
                  onChange={async (e) => {
                    const f = e.target.files?.[0];
                    if (!f) return;
                    setImportandoAdq(true);
                    setBanner(null);
                    try {
                      const res = await importarAdquirenteReceber(f, adqCanal, adqCcId || undefined);
                      setBanner({
                        tipo: "ok",
                        texto:
                          res.mensagem ||
                          `Importação ${adqCanal} concluída: ${res.importados || 0} recebível(is) importado(s)${res.duplicados ? `, ${res.duplicados} duplicado(s) ignorado(s)` : ""}.`,
                      });
                      setModalAdqOpen(false);
                      queryClient.invalidateQueries({ queryKey: ["receber", tenantId] });
                      queryClient.invalidateQueries({ queryKey: ["cockpit-cfo", tenantId] });
                    } catch (err) {
                      setBanner({ tipo: "erro", texto: err instanceof Error ? err.message : "Erro ao importar planilha." });
                    } finally {
                      setImportandoAdq(false);
                      if (adqFileRef.current) adqFileRef.current.value = "";
                    }
                  }}
                />
                <button
                  type="button"
                  disabled={importandoAdq}
                  onClick={() => adqFileRef.current?.click()}
                  className="inline-flex items-center gap-1.5 px-4 py-2.5 rounded-lg bg-emerald-600 hover:bg-emerald-700 disabled:opacity-50 text-white text-xs font-semibold cursor-pointer"
                >
                  <Upload className="w-4 h-4" />
                  {importandoAdq ? "Importando planilha..." : "Selecionar Arquivo (.CSV ou .XLSX)"}
                </button>
                <p className="text-[11px] text-slate-500">
                  Importa com deduplicação automática por NSU/data/valor e já calcula as taxas MDR.
                </p>
              </div>
            </div>
          </div>
        </div>
      )}
      <ConciliacaoReceberModal
        open={modalOfxOpen}
        loading={conciliandoOfx}
        confirmando={confirmandoOfx}
        dados={ofxEspelho}
        erro={ofxErro}
        centrosCusto={centrosCusto}
        onClose={() => setModalOfxOpen(false)}
        onAtualizar={handleConciliarOfx}
        onConfirmar={handleConfirmarConciliacaoOfx}
        onResolvidoCredito={(msg) => {
          setBanner({ tipo: "ok", texto: msg });
          queryClient.invalidateQueries({ queryKey: ["receber", tenantId] });
          queryClient.invalidateQueries({ queryKey: ["cockpit-cfo", tenantId] });
          handleConciliarOfx();
        }}
      />
    </div>
  );
}
