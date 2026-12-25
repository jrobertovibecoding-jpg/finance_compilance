import { useMemo, useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import {
  AlertCircle,
  ArrowDown,
  ArrowUp,
  ArrowUpDown,
  CalendarClock,
  CheckCircle2,
  Clock,
  Download,
  FileCheck2,
  FolderArchive,
  Paperclip,
  Pencil,
  RefreshCw,
  Search,
  Trash2,
  Wallet,
} from "lucide-react";
import {
  alterarTitulosLote,
  baixarFechamentoContabilZip,
  baixarTitulo,
  excluirTitulosLote,
  fetchTitulos,
} from "../lib/api";
import {
  addDaysISO,
  endOfMonthISO,
  formatBRL,
  formatDateBR,
  formatDocBr,
  isTituloAberto,
  todayISO,
} from "../lib/format";
import type { TituloCompat } from "../types/api";
import { AnexosTituloModal } from "./AnexosTituloModal";
import { AutorizacaoPagamentoModal } from "./AutorizacaoPagamentoModal";
import { EditarTituloModal } from "./EditarTituloModal";
import { MicrovixExportModal } from "./MicrovixExportModal";

type TabStatus = "ABERTOS" | "PAGOS" | "TODOS";
type SortMode =
  | "VENC_ASC"
  | "VENC_DESC"
  | "VALOR_DESC"
  | "VALOR_ASC"
  | "FAV_ASC"
  | "FAV_DESC"
  | "DOC_ASC"
  | "DOC_DESC"
  | "PGTO_ASC"
  | "PGTO_DESC"
  | "STATUS_ASC"
  | "STATUS_DESC";
type SortCol = "DOC" | "FAV" | "PGTO" | "VENC" | "VALOR" | "STATUS";

export function ContasAPagarView({
  tenantId,
  workspaceNome = "Brocollis Gestão",
  workspaceCnpj,
}: {
  tenantId: string;
  workspaceNome?: string;
  workspaceCnpj?: string | null;
}) {
  const queryClient = useQueryClient();
  const [tab, setTab] = useState<TabStatus>("ABERTOS");
  const [kpiFiltro, setKpiFiltro] = useState<null | "VENCIDOS" | "HOJE" | "PROX7" | "MES">(null);
  const [busca, setBusca] = useState("");
  const [meioFiltro, setMeioFiltro] = useState("TODOS");
  const [soNaoExportadosMicrovix, setSoNaoExportadosMicrovix] = useState(false);
  const [dataIni, setDataIni] = useState("");
  const [dataFim, setDataFim] = useState("");
  const [ordem, setOrdem] = useState<SortMode>("VENC_ASC");
  const [selecionados, setSelecionados] = useState<Set<string>>(new Set());
  const [novaDataLote, setNovaDataLote] = useState("");
  const [baixandoId, setBaixandoId] = useState<string | null>(null);
  const [editando, setEditando] = useState<TituloCompat | null>(null);
  const [anexosDe, setAnexosDe] = useState<TituloCompat | null>(null);
  const [autorizacaoAberta, setAutorizacaoAberta] = useState(false);
  const [microvixAberto, setMicrovixAberto] = useState(false);
  const [banner, setBanner] = useState<{ tipo: "ok" | "erro"; texto: string } | null>(null);

  const { data: titulos = [], isLoading, isFetching, error, refetch } = useQuery({
    queryKey: ["titulos", tenantId],
    queryFn: fetchTitulos,
    staleTime: 30_000,
  });

  const baixaMutation = useMutation({
    mutationFn: (id: string) => baixarTitulo(id),
    onMutate: (id) => setBaixandoId(id),
    onSettled: () => setBaixandoId(null),
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: ["titulos", tenantId] });
    },
  });

  const excluirLoteMut = useMutation({
    mutationFn: (ids: string[]) => excluirTitulosLote(ids),
    onSuccess: (res) => {
      setSelecionados(new Set());
      setBanner({ tipo: "ok", texto: `${res.excluidos ?? 0} título(s) excluído(s).` });
      queryClient.invalidateQueries({ queryKey: ["titulos", tenantId] });
    },
    onError: (e) => setBanner({ tipo: "erro", texto: e instanceof Error ? e.message : "Erro ao excluir." }),
  });

  const alterarLoteMut = useMutation({
    mutationFn: (payload: { ids: string[]; vencimento?: string }) => alterarTitulosLote(payload),
    onSuccess: (res) => {
      setSelecionados(new Set());
      setNovaDataLote("");
      setBanner({ tipo: "ok", texto: `${res.alterados ?? 0} título(s) atualizado(s).` });
      queryClient.invalidateQueries({ queryKey: ["titulos", tenantId] });
    },
    onError: (e) => setBanner({ tipo: "erro", texto: e instanceof Error ? e.message : "Erro ao alterar em lote." }),
  });

  const hoje = todayISO();
  const em7Dias = addDaysISO(hoje, 7);
  const fimMes = endOfMonthISO(hoje);

  const kpis = useMemo(() => {
    let vencidosVal = 0;
    let vencidosQtd = 0;
    let hojeVal = 0;
    let hojeQtd = 0;
    let prox7Val = 0;
    let prox7Qtd = 0;
    let mesVal = 0;
    let mesQtd = 0;
    let abertosQtd = 0;
    let pagosQtd = 0;

    for (const t of titulos) {
      if (!isTituloAberto(t.status)) {
        pagosQtd += 1;
        continue;
      }
      abertosQtd += 1;
      const v = Number(t.valor || 0);
      const venc = t.vencimento || "";
      if (venc && venc < hoje) {
        vencidosVal += v;
        vencidosQtd += 1;
      } else if (venc === hoje) {
        hojeVal += v;
        hojeQtd += 1;
      } else if (venc > hoje && venc <= em7Dias) {
        prox7Val += v;
        prox7Qtd += 1;
      }
      if (venc && venc <= fimMes) {
        mesVal += v;
        mesQtd += 1;
      }
    }
    return { vencidosVal, vencidosQtd, hojeVal, hojeQtd, prox7Val, prox7Qtd, mesVal, mesQtd, abertosQtd, pagosQtd };
  }, [titulos, hoje, em7Dias, fimMes]);

  const meiosDisponiveis = useMemo(() => {
    const s = new Set<string>();
    for (const t of titulos) {
      if (t.meio_pgto) s.add(t.meio_pgto);
    }
    return Array.from(s).sort();
  }, [titulos]);

  const filtrados = useMemo(() => {
    const q = busca.trim().toLowerCase();
    return titulos
      .filter((t) => {
        if (tab === "ABERTOS" && !isTituloAberto(t.status)) return false;
        if (tab === "PAGOS" && isTituloAberto(t.status)) return false;
        if (meioFiltro !== "TODOS" && (t.meio_pgto || "") !== meioFiltro) return false;
        if (soNaoExportadosMicrovix && t.exportado_microvix_em) return false;
        if (kpiFiltro) {
          if (!isTituloAberto(t.status)) return false;
          const venc = t.vencimento || "";
          if (kpiFiltro === "VENCIDOS" && !(venc && venc < hoje)) return false;
          if (kpiFiltro === "HOJE" && venc !== hoje) return false;
          if (kpiFiltro === "PROX7" && !(venc > hoje && venc <= em7Dias)) return false;
          if (kpiFiltro === "MES" && !(venc && venc <= fimMes)) return false;
        }
        if (dataIni && (!t.vencimento || t.vencimento < dataIni)) return false;
        if (dataFim && (!t.vencimento || t.vencimento > dataFim)) return false;
        if (!q) return true;
        return (
          t.favorecido.toLowerCase().includes(q) ||
          t.cnpj.toLowerCase().includes(q) ||
          t.doc.toLowerCase().includes(q) ||
          t.descricao.toLowerCase().includes(q)
        );
      })
      .sort((a, b) => {
        if (ordem === "VENC_DESC") return (b.vencimento || "").localeCompare(a.vencimento || "");
        if (ordem === "VALOR_DESC") return Number(b.valor || 0) - Number(a.valor || 0);
        if (ordem === "VALOR_ASC") return Number(a.valor || 0) - Number(b.valor || 0);
        if (ordem === "FAV_ASC") return (a.favorecido || "").localeCompare(b.favorecido || "", "pt-BR");
        if (ordem === "FAV_DESC") return (b.favorecido || "").localeCompare(a.favorecido || "", "pt-BR");
        if (ordem === "DOC_ASC") return (a.doc || "").localeCompare(b.doc || "", "pt-BR", { numeric: true });
        if (ordem === "DOC_DESC") return (b.doc || "").localeCompare(a.doc || "", "pt-BR", { numeric: true });
        if (ordem === "PGTO_ASC") return (a.meio_pgto || a.descricao || "").localeCompare(b.meio_pgto || b.descricao || "", "pt-BR");
        if (ordem === "PGTO_DESC") return (b.meio_pgto || b.descricao || "").localeCompare(a.meio_pgto || a.descricao || "", "pt-BR");
        if (ordem === "STATUS_ASC") return (a.status || "").localeCompare(b.status || "", "pt-BR");
        if (ordem === "STATUS_DESC") return (b.status || "").localeCompare(a.status || "", "pt-BR");
        return (a.vencimento || "").localeCompare(b.vencimento || "");
      });
  }, [titulos, tab, kpiFiltro, hoje, em7Dias, fimMes, busca, meioFiltro, soNaoExportadosMicrovix, dataIni, dataFim, ordem]);

  const subtotalFiltrado = useMemo(
    () => filtrados.reduce((acc, t) => acc + Number(t.valor || 0), 0),
    [filtrados]
  );

  const visiveis = filtrados.slice(0, 200);
  const todosVisiveisMarcados = visiveis.length > 0 && visiveis.every((t) => selecionados.has(t.id));

  function toggleOrdemColuna(col: SortCol) {
    setOrdem((atual) => {
      if (col === "VALOR") return atual === "VALOR_DESC" ? "VALOR_ASC" : "VALOR_DESC";
      const asc = `${col}_ASC` as SortMode;
      const desc = `${col}_DESC` as SortMode;
      return atual === asc ? desc : asc;
    });
  }

  function renderSortHeader(col: SortCol, label: string, alignRight = false) {
    const isAsc = ordem === `${col}_ASC`;
    const isDesc = ordem === `${col}_DESC`;
    const ativo = isAsc || isDesc;
    return (
      <button
        type="button"
        onClick={() => toggleOrdemColuna(col)}
        className={`inline-flex items-center gap-1 uppercase tracking-wider cursor-pointer select-none transition-colors hover:text-emerald-700 ${
          ativo ? "text-emerald-700 font-bold" : "text-slate-500 font-semibold"
        } ${alignRight ? "justify-end w-full" : ""}`}
        title={`Clique para ordenar por ${label}`}
      >
        <span>{label}</span>
        {isAsc ? (
          <ArrowUp className="w-3 h-3 shrink-0" />
        ) : isDesc ? (
          <ArrowDown className="w-3 h-3 shrink-0" />
        ) : (
          <ArrowUpDown className="w-3 h-3 shrink-0 opacity-40" />
        )}
      </button>
    );
  }

  function toggleUm(id: string) {
    setSelecionados((prev) => {
      const next = new Set(prev);
      if (next.has(id)) next.delete(id);
      else next.add(id);
      return next;
    });
  }

  function toggleTodosVisiveis() {
    if (todosVisiveisMarcados) {
      setSelecionados(new Set());
    } else {
      setSelecionados(new Set(visiveis.map((t) => t.id)));
    }
  }

  function handleExportarMicrovix() {
    const lista = selecionados.size > 0 ? filtrados.filter((t) => selecionados.has(t.id)) : filtrados;
    if (!lista.length) return;
    setMicrovixAberto(true);
  }

  function renderSituacao(t: TituloCompat) {
    if (!isTituloAberto(t.status)) {
      return (
        <span className="inline-flex items-center gap-1 rounded-full bg-emerald-50 border border-emerald-200 px-2.5 py-0.5 text-xs font-semibold text-emerald-700">
          <CheckCircle2 className="w-3.5 h-3.5" />
          PAGO
        </span>
      );
    }
    if (t.vencimento && t.vencimento < hoje) {
      return (
        <span className="inline-flex items-center gap-1 rounded-full bg-red-50 border border-red-200 px-2.5 py-0.5 text-xs font-semibold text-red-700">
          <AlertCircle className="w-3.5 h-3.5" />
          VENCIDO
        </span>
      );
    }
    if (t.vencimento === hoje) {
      return (
        <span className="inline-flex items-center gap-1 rounded-full bg-amber-50 border border-amber-200 px-2.5 py-0.5 text-xs font-semibold text-amber-700">
          <Clock className="w-3.5 h-3.5" />
          VENCE HOJE
        </span>
      );
    }
    return (
      <span className="inline-flex items-center gap-1 rounded-full bg-slate-100 border border-slate-200 px-2.5 py-0.5 text-xs font-semibold text-slate-700">
        ABERTO
      </span>
    );
  }

  return (
    <div className="space-y-4">
      {/* KPI Cards (clicáveis como filtro rápido) */}
      <div className="grid grid-cols-1 sm:grid-cols-2 xl:grid-cols-4 gap-4">
        <button
          type="button"
          onClick={() => {
            if (kpiFiltro === "VENCIDOS") {
              setKpiFiltro(null);
            } else {
              setTab("ABERTOS");
              setDataIni("");
              setDataFim("");
              setKpiFiltro("VENCIDOS");
            }
          }}
          className={`text-left rounded-xl border p-4 shadow-xs border-l-4 border-l-red-500 transition-all cursor-pointer hover:shadow-sm ${
            kpiFiltro === "VENCIDOS" ? "bg-red-50/60 border-red-300 ring-2 ring-red-400/50" : "bg-white border-slate-200"
          }`}
        >
          <div className="flex items-center justify-between text-xs font-semibold text-red-600 uppercase tracking-wide">
            <span>Vencidos (Atraso)</span>
            <AlertCircle className="w-4 h-4" />
          </div>
          <div className="mt-2 text-2xl font-bold text-red-700 tabular-nums">{formatBRL(kpis.vencidosVal)}</div>
          <div className="mt-1 text-xs text-slate-500">
            {kpis.vencidosQtd} conta(s){kpiFiltro === "VENCIDOS" ? " • Filtro ativo" : ""}
          </div>
        </button>

        <button
          type="button"
          onClick={() => {
            if (kpiFiltro === "HOJE") {
              setKpiFiltro(null);
            } else {
              setTab("ABERTOS");
              setDataIni("");
              setDataFim("");
              setKpiFiltro("HOJE");
            }
          }}
          className={`text-left rounded-xl border p-4 shadow-xs border-l-4 border-l-amber-500 transition-all cursor-pointer hover:shadow-sm ${
            kpiFiltro === "HOJE" ? "bg-amber-50/60 border-amber-300 ring-2 ring-amber-400/50" : "bg-white border-slate-200"
          }`}
        >
          <div className="flex items-center justify-between text-xs font-semibold text-amber-700 uppercase tracking-wide">
            <span>Vence Hoje</span>
            <Clock className="w-4 h-4" />
          </div>
          <div className="mt-2 text-2xl font-bold text-amber-700 tabular-nums">{formatBRL(kpis.hojeVal)}</div>
          <div className="mt-1 text-xs text-slate-500">
            {kpis.hojeQtd} conta(s){kpiFiltro === "HOJE" ? " • Filtro ativo" : ""}
          </div>
        </button>

        <button
          type="button"
          onClick={() => {
            if (kpiFiltro === "PROX7") {
              setKpiFiltro(null);
            } else {
              setTab("ABERTOS");
              setDataIni("");
              setDataFim("");
              setKpiFiltro("PROX7");
            }
          }}
          className={`text-left rounded-xl border p-4 shadow-xs border-l-4 border-l-blue-600 transition-all cursor-pointer hover:shadow-sm ${
            kpiFiltro === "PROX7" ? "bg-blue-50/60 border-blue-300 ring-2 ring-blue-400/50" : "bg-white border-slate-200"
          }`}
        >
          <div className="flex items-center justify-between text-xs font-semibold text-blue-700 uppercase tracking-wide">
            <span>Próximos 7 Dias</span>
            <CalendarClock className="w-4 h-4" />
          </div>
          <div className="mt-2 text-2xl font-bold text-slate-900 tabular-nums">{formatBRL(kpis.prox7Val)}</div>
          <div className="mt-1 text-xs text-slate-500">
            {kpis.prox7Qtd} conta(s){kpiFiltro === "PROX7" ? " • Filtro ativo" : ""}
          </div>
        </button>

        <button
          type="button"
          onClick={() => {
            if (kpiFiltro === "MES") {
              setKpiFiltro(null);
            } else {
              setTab("ABERTOS");
              setDataIni("");
              setDataFim("");
              setKpiFiltro("MES");
            }
          }}
          className={`text-left rounded-xl border p-4 shadow-xs border-l-4 border-l-emerald-600 transition-all cursor-pointer hover:shadow-sm ${
            kpiFiltro === "MES" ? "bg-emerald-50/60 border-emerald-300 ring-2 ring-emerald-400/50" : "bg-white border-slate-200"
          }`}
        >
          <div className="flex items-center justify-between text-xs font-semibold text-emerald-700 uppercase tracking-wide">
            <span>Restante do Mês</span>
            <Wallet className="w-4 h-4" />
          </div>
          <div className="mt-2 text-2xl font-bold text-slate-900 tabular-nums">{formatBRL(kpis.mesVal)}</div>
          <div className="mt-1 text-xs text-slate-500">
            {kpis.mesQtd} conta(s){kpiFiltro === "MES" ? " • Filtro ativo" : ""}
          </div>
        </button>
      </div>

      {/* Filter Bar */}
      <div className="bg-white rounded-xl border border-slate-200 p-4 shadow-xs space-y-3">
        <div className="flex flex-wrap items-center justify-between gap-3">
          <div className="flex items-center gap-1.5 bg-slate-100 p-1 rounded-lg">
            <button
              type="button"
              onClick={() => {
                setTab("ABERTOS");
                setKpiFiltro(null);
              }}
              className={`px-3 py-1.5 rounded-md text-xs font-semibold cursor-pointer ${
                tab === "ABERTOS" && !kpiFiltro ? "bg-emerald-600 text-white shadow-xs" : "text-slate-600 hover:text-slate-900"
              }`}
            >
              Em Aberto ({kpis.abertosQtd})
            </button>
            <button
              type="button"
              onClick={() => {
                setTab("PAGOS");
                setKpiFiltro(null);
              }}
              className={`px-3 py-1.5 rounded-md text-xs font-semibold cursor-pointer ${
                tab === "PAGOS" ? "bg-emerald-600 text-white shadow-xs" : "text-slate-600 hover:text-slate-900"
              }`}
            >
              Baixados ({kpis.pagosQtd})
            </button>
            <button
              type="button"
              onClick={() => {
                setTab("TODOS");
                setKpiFiltro(null);
              }}
              className={`px-3 py-1.5 rounded-md text-xs font-semibold cursor-pointer ${
                tab === "TODOS" ? "bg-emerald-600 text-white shadow-xs" : "text-slate-600 hover:text-slate-900"
              }`}
            >
              Todos ({titulos.length})
            </button>
          </div>

          <div className="flex flex-wrap items-center gap-2 flex-1 justify-end">
            <div className="relative min-w-56 max-w-sm flex-1">
              <Search className="w-4 h-4 text-slate-400 absolute left-3 top-1/2 -translate-y-1/2" />
              <input
                type="search"
                value={busca}
                onChange={(e) => setBusca(e.target.value)}
                placeholder="Buscar favorecido, CNPJ, doc..."
                className="w-full pl-9 pr-3 py-2 text-xs rounded-lg border border-slate-300 focus:outline-none focus:ring-2 focus:ring-emerald-500"
              />
            </div>

            <button
              type="button"
              onClick={() => setAutorizacaoAberta(true)}
              className="inline-flex items-center gap-1.5 px-3.5 py-2 rounded-lg bg-emerald-700 hover:bg-emerald-800 text-white text-xs font-semibold cursor-pointer"
            >
              <FileCheck2 className="w-3.5 h-3.5" />
              Autorização de Pagamentos
            </button>

            <button
              type="button"
              onClick={handleExportarMicrovix}
              className="inline-flex items-center gap-1.5 px-3 py-2 rounded-lg border border-slate-300 bg-white hover:bg-slate-50 text-xs font-semibold text-slate-700 cursor-pointer"
            >
              <Download className="w-3.5 h-3.5 text-emerald-600" />
              Microvix (.xlsx)
            </button>

            <button
              type="button"
              onClick={async () => {
                try {
                  await baixarFechamentoContabilZip(dataIni || undefined, dataFim || undefined);
                  setBanner({ tipo: "ok", texto: "Pacote .ZIP de Fechamento Contábil gerado e baixado!" });
                } catch (e) {
                  setBanner({ tipo: "erro", texto: e instanceof Error ? e.message : "Erro ao gerar fechamento ZIP." });
                }
              }}
              className="inline-flex items-center gap-1.5 px-3 py-2 rounded-lg border border-slate-300 bg-white hover:bg-slate-50 text-xs font-semibold text-slate-700 cursor-pointer"
            >
              <FolderArchive className="w-3.5 h-3.5 text-indigo-600" />
              Fechamento .ZIP
            </button>

            <button
              type="button"
              onClick={() => refetch()}
              disabled={isFetching}
              className="inline-flex items-center gap-1.5 px-3 py-2 rounded-lg border border-slate-300 bg-white hover:bg-slate-50 text-xs font-semibold text-slate-700 cursor-pointer"
            >
              <RefreshCw className={`w-3.5 h-3.5 ${isFetching ? "animate-spin" : ""}`} />
              Atualizar
            </button>
          </div>
        </div>

        <div className="flex flex-wrap items-center gap-2 pt-2 border-t border-slate-100 text-xs">
          <select
            value={meioFiltro}
            onChange={(e) => setMeioFiltro(e.target.value)}
            className="rounded-lg border border-slate-300 bg-white px-2.5 py-1.5 text-slate-700"
          >
            <option value="TODOS">Meio Pgto: Todos</option>
            {meiosDisponiveis.map((m) => (
              <option key={m} value={m}>{m}</option>
            ))}
          </select>

          <label className="inline-flex items-center gap-1.5 px-2.5 py-1.5 rounded-lg border border-slate-200 bg-slate-50 text-slate-700 font-medium cursor-pointer">
            <input
              type="checkbox"
              checked={soNaoExportadosMicrovix}
              onChange={(e) => setSoNaoExportadosMicrovix(e.target.checked)}
              className="rounded border-slate-300"
            />
            Só não exportados Microvix
          </label>

          <span className="text-slate-400">Venc:</span>
          <input
            type="date"
            value={dataIni}
            onChange={(e) => setDataIni(e.target.value)}
            className="rounded-lg border border-slate-300 px-2.5 py-1.5"
          />
          <span className="text-slate-400">até</span>
          <input
            type="date"
            value={dataFim}
            onChange={(e) => setDataFim(e.target.value)}
            className="rounded-lg border border-slate-300 px-2.5 py-1.5"
          />

          <select
            value={ordem}
            onChange={(e) => setOrdem(e.target.value as SortMode)}
            className="rounded-lg border border-slate-300 bg-white px-2.5 py-1.5 text-slate-700 ml-auto"
          >
            <option value="VENC_ASC">Vencimento (Mais antigos)</option>
            <option value="VENC_DESC">Vencimento (Mais recentes)</option>
            <option value="VALOR_DESC">Maior Valor</option>
          </select>

          {(dataIni || dataFim || meioFiltro !== "TODOS" || busca) && (
            <button
              type="button"
              onClick={() => {
                setDataIni("");
                setDataFim("");
                setMeioFiltro("TODOS");
                setBusca("");
              }}
              className="px-2.5 py-1.5 rounded-lg text-slate-500 hover:text-slate-800 hover:bg-slate-100 cursor-pointer"
            >
              Limpar
            </button>
          )}
        </div>
      </div>

      {/* Batch Actions Bar */}
      {selecionados.size > 0 && (
        <div className="bg-slate-900 text-white rounded-xl px-4 py-3 flex flex-wrap items-center justify-between gap-3 text-xs">
          <div className="font-semibold">
            {selecionados.size} título(s) selecionado(s)
          </div>
          <div className="flex flex-wrap items-center gap-2">
            <input
              type="date"
              value={novaDataLote}
              onChange={(e) => setNovaDataLote(e.target.value)}
              className="rounded-lg bg-slate-800 border border-slate-700 px-2.5 py-1.5 text-xs text-white"
            />
            <button
              type="button"
              disabled={!novaDataLote || alterarLoteMut.isPending}
              onClick={() =>
                alterarLoteMut.mutate({ ids: Array.from(selecionados), vencimento: novaDataLote })
              }
              className="px-3 py-1.5 rounded-lg bg-emerald-600 hover:bg-emerald-500 disabled:opacity-50 font-semibold cursor-pointer"
            >
              Alterar Vencimento
            </button>
            <button
              type="button"
              disabled={excluirLoteMut.isPending}
              onClick={() => {
                if (window.confirm(`Excluir ${selecionados.size} título(s) selecionado(s)?`)) {
                  excluirLoteMut.mutate(Array.from(selecionados));
                }
              }}
              className="inline-flex items-center gap-1 px-3 py-1.5 rounded-lg bg-red-600 hover:bg-red-500 font-semibold cursor-pointer"
            >
              <Trash2 className="w-3.5 h-3.5" />
              Excluir
            </button>
            <button
              type="button"
              onClick={() => setSelecionados(new Set())}
              className="px-2.5 py-1.5 rounded-lg text-slate-400 hover:text-white cursor-pointer"
            >
              Limpar
            </button>
          </div>
        </div>
      )}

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

      {/* Table */}
      <div className="bg-white rounded-xl border border-slate-200 shadow-xs overflow-hidden">
        {error ? (
          <div className="p-6 text-sm text-red-700 bg-red-50">
            Erro ao carregar títulos: {error instanceof Error ? error.message : "Falha na API"}
          </div>
        ) : isLoading ? (
          <div className="p-10 text-center text-sm text-slate-500">Carregando títulos do workspace...</div>
        ) : visiveis.length === 0 ? (
          <div className="p-10 text-center text-sm text-slate-500">
            Nenhum título encontrado para os filtros aplicados.
          </div>
        ) : (
          <div className="overflow-x-auto">
            <table className="w-full text-left border-collapse">
              <thead>
                <tr className="bg-slate-50 border-b border-slate-200 text-[11px] font-semibold uppercase tracking-wider text-slate-500">
                  <th className="px-3 py-3 w-8">
                    <input
                      type="checkbox"
                      checked={todosVisiveisMarcados}
                      onChange={toggleTodosVisiveis}
                      className="rounded border-slate-300"
                    />
                  </th>
                  <th className="px-3 py-3">{renderSortHeader("DOC", "Doc / Tipo")}</th>
                  <th className="px-3 py-3">{renderSortHeader("FAV", "Favorecido / CNPJ")}</th>
                  <th className="px-3 py-3">{renderSortHeader("PGTO", "Descrição & Pgto")}</th>
                  <th className="px-3 py-3">{renderSortHeader("VENC", "Vencimento")}</th>
                  <th className="px-3 py-3 text-right">{renderSortHeader("VALOR", "Valor (R$)", true)}</th>
                  <th className="px-3 py-3">{renderSortHeader("STATUS", "Situação")}</th>
                  <th className="px-3 py-3 text-right">Ações</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-slate-100 text-sm">
                {visiveis.map((t) => (
                  <tr key={t.id} className="hover:bg-slate-50/80 transition-colors">
                    <td className="px-3 py-3 align-top">
                      <input
                        type="checkbox"
                        checked={selecionados.has(t.id)}
                        onChange={() => toggleUm(t.id)}
                        className="rounded border-slate-300"
                      />
                    </td>
                    <td className="px-3 py-3 align-top">
                      <div className="font-semibold text-emerald-700 text-xs">{t.doc || "—"}</div>
                      <div className="flex items-center gap-1.5 mt-0.5">
                        <span className="text-[11px] text-slate-500">{t.tipo || "OUTROS"}</span>
                        {t.exportado_microvix_em && (
                          <span
                            title={`Exportado para Linx Microvix em ${formatDateBR(t.exportado_microvix_em.slice(0, 10))}`}
                            className="inline-flex items-center rounded bg-emerald-50 border border-emerald-200 px-1.5 py-0.2 text-[9px] font-bold text-emerald-700"
                          >
                            Microvix ✓
                          </span>
                        )}
                      </div>
                    </td>
                    <td className="px-3 py-3 align-top">
                      <div className="font-semibold text-slate-900 text-xs">{t.favorecido}</div>
                      <div className="text-[11px] text-slate-500 tabular-nums">{formatDocBr(t.cnpj)}</div>
                    </td>
                    <td className="px-3 py-3 align-top max-w-md">
                      {t.meio_pgto && (
                        <span className="inline-block rounded bg-blue-50 text-blue-700 px-1.5 py-0.5 text-[10px] font-semibold mr-1.5">
                          {t.meio_pgto}
                        </span>
                      )}
                      <span className="text-xs text-slate-700">{t.descricao || "—"}</span>
                      {(t.plano || t.ccusto) && (
                        <div className="text-[11px] text-slate-400 mt-0.5 truncate">
                          {[t.plano, t.ccusto].filter(Boolean).join(" • ")}
                        </div>
                      )}
                    </td>
                    <td className="px-3 py-3 align-top text-xs text-slate-700 tabular-nums whitespace-nowrap">
                      {formatDateBR(t.vencimento)}
                    </td>
                    <td className="px-3 py-3 align-top text-right font-bold text-slate-900 text-xs tabular-nums whitespace-nowrap">
                      {formatBRL(t.valor)}
                    </td>
                    <td className="px-3 py-3 align-top whitespace-nowrap">{renderSituacao(t)}</td>
                    <td className="px-3 py-3 align-top text-right whitespace-nowrap">
                      <div className="inline-flex items-center gap-1">
                        <button
                          type="button"
                          onClick={() => setEditando(t)}
                          title="Editar título"
                          className="p-1.5 rounded-lg border border-slate-200 bg-white hover:bg-slate-100 text-slate-600 cursor-pointer"
                        >
                          <Pencil className="w-3.5 h-3.5" />
                        </button>
                        <button
                          type="button"
                          onClick={() => setAnexosDe(t)}
                          title="Anexos / Comprovantes"
                          className="p-1.5 rounded-lg border border-slate-200 bg-white hover:bg-slate-100 text-slate-600 cursor-pointer"
                        >
                          <Paperclip className="w-3.5 h-3.5" />
                        </button>
                        <button
                          type="button"
                          disabled={excluirLoteMut.isPending}
                          onClick={() => {
                            if (
                              window.confirm(
                                `Excluir lançamento "${t.favorecido}" (Doc ${t.doc || "—"} • ${formatBRL(t.valor)})?`
                              )
                            ) {
                              excluirLoteMut.mutate([t.id]);
                            }
                          }}
                          title="Excluir lançamento"
                          className="p-1.5 rounded-lg border border-slate-200 bg-white hover:bg-red-50 hover:border-red-200 text-slate-500 hover:text-red-600 cursor-pointer disabled:opacity-50"
                        >
                          <Trash2 className="w-3.5 h-3.5" />
                        </button>
                        {isTituloAberto(t.status) && (
                          <button
                            type="button"
                            disabled={baixandoId === t.id}
                            onClick={() => baixaMutation.mutate(t.id)}
                            title="Dar baixa neste título"
                            className="inline-flex items-center gap-1 rounded-lg border border-emerald-200 bg-emerald-50 hover:bg-emerald-100 px-2 py-1 text-xs font-semibold text-emerald-700 cursor-pointer disabled:opacity-50"
                          >
                            <CheckCircle2 className="w-3.5 h-3.5" />
                            {baixandoId === t.id ? "..." : "Baixar"}
                          </button>
                        )}
                      </div>
                    </td>
                  </tr>
                ))}
              </tbody>
              <tfoot>
                <tr className="bg-slate-50 border-t border-slate-200 text-xs font-bold text-slate-800">
                  <td colSpan={5} className="px-4 py-3 text-right uppercase tracking-wide text-slate-500">
                    Subtotal do filtro ({filtrados.length} título(s)
                    {filtrados.length > 200 ? " • exibindo 200" : ""})
                  </td>
                  <td className="px-4 py-3 text-right text-emerald-700 tabular-nums">{formatBRL(subtotalFiltrado)}</td>
                  <td colSpan={2} />
                </tr>
              </tfoot>
            </table>
          </div>
        )}
      </div>

      {editando && (
        <EditarTituloModal titulo={editando} tenantId={tenantId} onClose={() => setEditando(null)} />
      )}
      {anexosDe && <AnexosTituloModal titulo={anexosDe} onClose={() => setAnexosDe(null)} />}
      <AutorizacaoPagamentoModal
        open={autorizacaoAberta}
        workspaceNome={workspaceNome}
        workspaceCnpj={workspaceCnpj}
        titulos={
          selecionados.size > 0
            ? filtrados.filter((t) => selecionados.has(t.id))
            : filtrados
        }
        onClose={() => setAutorizacaoAberta(false)}
      />
      <MicrovixExportModal
        open={microvixAberto}
        workspaceNome={workspaceNome}
        titulos={
          selecionados.size > 0
            ? filtrados.filter((t) => selecionados.has(t.id))
            : filtrados
        }
        onClose={() => setMicrovixAberto(false)}
        onSuccess={(msg) => {
          setBanner({ tipo: "ok", texto: msg });
          queryClient.invalidateQueries({ queryKey: ["titulos", tenantId] });
        }}
      />
    </div>
  );
}
