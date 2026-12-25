import { useRef, useState } from "react";
import { useQuery } from "@tanstack/react-query";
import { ChevronDown, ChevronRight, Download, FileUp, Lock, LockOpen, Plus, RefreshCw } from "lucide-react";
import {
  exportarLoteContabil,
  fecharPeriodoContabil,
  fetchDreGerencial,
  fetchPeriodosContabeis,
  importarDreReceitas,
  reabrirPeriodoContabil,
  salvarDreReceitaManual,
} from "../lib/api";
import { formatBRL } from "../lib/format";

const MESES = [
  { v: 0, label: "Anual (Jan–Dez)" },
  { v: 1, label: "Janeiro" },
  { v: 2, label: "Fevereiro" },
  { v: 3, label: "Março" },
  { v: 4, label: "Abril" },
  { v: 5, label: "Maio" },
  { v: 6, label: "Junho" },
  { v: 7, label: "Julho" },
  { v: 8, label: "Agosto" },
  { v: 9, label: "Setembro" },
  { v: 10, label: "Outubro" },
  { v: 11, label: "Novembro" },
  { v: 12, label: "Dezembro" },
];

export function DreGerencialView({ tenantId }: { tenantId: string }) {
  const now = new Date();
  const fileRef = useRef<HTMLInputElement | null>(null);
  const [ano, setAno] = useState(now.getFullYear());
  const [mes, setMes] = useState(now.getMonth() + 1);
  const [regime, setRegime] = useState<"COMPETENCIA" | "CAIXA">("COMPETENCIA");
  const [abertos, setAbertos] = useState<Record<string, boolean>>({});
  const [banner, setBanner] = useState<{ tipo: "ok" | "erro"; texto: string } | null>(null);
  const [showManual, setShowManual] = useState(false);
  const [canalManual, setCanalManual] = useState("Lojas Físicas");
  const [valorManual, setValorManual] = useState("");
  const [ocupado, setOcupado] = useState(false);

  const { data: dre, isLoading, isFetching, refetch } = useQuery({
    queryKey: ["dre", tenantId, ano, mes, regime],
    queryFn: () => fetchDreGerencial(ano, mes === 0 ? null : mes, regime),
    staleTime: 30_000,
  });

  const { data: periodos = [], refetch: refetchPeriodos } = useQuery({
    queryKey: ["periodos-contabeis", tenantId, ano],
    queryFn: () => fetchPeriodosContabeis(ano),
    staleTime: 30_000,
  });

  const periodoMesAtual = mes > 0 ? periodos.find((p) => p.ano === ano && p.mes === mes) : undefined;
  const mesFechado = periodoMesAtual?.status === "FECHADO";

  async function handleToggleFechamento() {
    if (mes <= 0) return;
    setOcupado(true);
    setBanner(null);
    try {
      if (mesFechado) {
        await reabrirPeriodoContabil(ano, mes);
        setBanner({ tipo: "ok", texto: `Competência ${String(mes).padStart(2, "0")}/${ano} reaberta.` });
      } else {
        await fecharPeriodoContabil(ano, mes);
        setBanner({ tipo: "ok", texto: `Competência ${String(mes).padStart(2, "0")}/${ano} FECHADA contabilmente (edições/baixas bloqueadas).` });
      }
      await refetchPeriodos();
    } catch (e) {
      setBanner({ tipo: "erro", texto: e instanceof Error ? e.message : "Erro ao alterar trava do período." });
    } finally {
      setOcupado(false);
    }
  }

  const kpis = dre?.kpis;
  const competenciaAtiva = `${ano}-${String(mes === 0 ? now.getMonth() + 1 : mes).padStart(2, "0")}`;

  function toggleRow(cod: string) {
    setAbertos((prev) => ({ ...prev, [cod]: !prev[cod] }));
  }

  async function handleImportarReceitas(f: File | undefined) {
    if (!f) return;
    setOcupado(true);
    setBanner(null);
    try {
      const res = await importarDreReceitas(f, competenciaAtiva);
      setBanner({
        tipo: "ok",
        texto: `Receitas importadas para ${competenciaAtiva} (${res.receitas?.length || 0} canal(is) atualizado(s)).`,
      });
      await refetch();
    } catch (e) {
      setBanner({ tipo: "erro", texto: e instanceof Error ? e.message : "Erro ao importar receitas." });
    } finally {
      setOcupado(false);
      if (fileRef.current) fileRef.current.value = "";
    }
  }

  async function handleSalvarManual() {
    const val = Number(valorManual.replace(",", "."));
    if (!canalManual.trim() || !Number.isFinite(val) || val <= 0) return;
    setOcupado(true);
    try {
      await salvarDreReceitaManual({
        competencia: competenciaAtiva,
        canal_loja: canalManual.trim(),
        receita_bruta: val,
      });
      setValorManual("");
      setShowManual(false);
      setBanner({ tipo: "ok", texto: `Receita de ${canalManual} gravada em ${competenciaAtiva}.` });
      await refetch();
    } catch (e) {
      setBanner({ tipo: "erro", texto: e instanceof Error ? e.message : "Erro ao salvar receita." });
    } finally {
      setOcupado(false);
    }
  }

  return (
    <div className="space-y-4">
      <div className="bg-white rounded-xl border border-slate-200 p-4 shadow-xs flex flex-wrap items-center justify-between gap-3">
        <div className="flex flex-wrap items-center gap-2">
          <select
            value={ano}
            onChange={(e) => setAno(Number(e.target.value))}
            className="text-xs font-semibold rounded-lg border border-slate-300 px-3 py-2 bg-white"
          >
            {[2024, 2025, 2026, 2027].map((y) => (
              <option key={y} value={y}>{y}</option>
            ))}
          </select>

          <select
            value={mes}
            onChange={(e) => setMes(Number(e.target.value))}
            className="text-xs font-semibold rounded-lg border border-slate-300 px-3 py-2 bg-white"
          >
            {MESES.map((m) => (
              <option key={m.v} value={m.v}>{m.label}</option>
            ))}
          </select>

          <div className="flex items-center bg-slate-100 p-1 rounded-lg">
            {(["COMPETENCIA", "CAIXA"] as const).map((r) => (
              <button
                key={r}
                type="button"
                onClick={() => setRegime(r)}
                className={`px-3 py-1 rounded-md text-xs font-semibold cursor-pointer ${
                  regime === r ? "bg-emerald-600 text-white" : "text-slate-600"
                }`}
              >
                {r === "COMPETENCIA" ? "Competência" : "Caixa"}
              </button>
            ))}
          </div>
        </div>

        <div className="flex flex-wrap items-center gap-2">
          <input
            ref={fileRef}
            type="file"
            accept=".xls,.xlsx,.csv,.pdf"
            className="hidden"
            onChange={(e) => handleImportarReceitas(e.target.files?.[0])}
          />
          <button
            type="button"
            disabled={ocupado}
            onClick={() => fileRef.current?.click()}
            className="inline-flex items-center gap-1.5 px-3 py-2 rounded-lg bg-emerald-600 hover:bg-emerald-700 text-white text-xs font-semibold cursor-pointer"
          >
            <FileUp className="w-3.5 h-3.5" />
            Importar Vendas (Planilha / Maquininha)
          </button>

          <button
            type="button"
            onClick={() => setShowManual((v) => !v)}
            className="inline-flex items-center gap-1 px-3 py-2 rounded-lg border border-slate-300 bg-white hover:bg-slate-50 text-xs font-semibold text-slate-700 cursor-pointer"
          >
            <Plus className="w-3.5 h-3.5" />
            Receita Manual
          </button>

          {mes > 0 && (
            <>
              <button
                type="button"
                disabled={ocupado}
                onClick={async () => {
                  setOcupado(true);
                  setBanner(null);
                  try {
                    await exportarLoteContabil(ano, mes, "DOMINIO");
                    setBanner({
                      tipo: "ok",
                      texto: `Lote Contábil Partidas Dobradas (Domínio Sistemas) exportado para ${String(mes).padStart(2, "0")}/${ano}.`,
                    });
                  } catch (e) {
                    setBanner({ tipo: "erro", texto: e instanceof Error ? e.message : "Erro ao exportar lote contábil." });
                  } finally {
                    setOcupado(false);
                  }
                }}
                className="inline-flex items-center gap-1.5 px-3 py-2 rounded-lg border border-indigo-300 bg-indigo-50 hover:bg-indigo-100 text-xs font-semibold text-indigo-800 cursor-pointer"
              >
                <Download className="w-3.5 h-3.5" />
                Lote Contábil (Domínio)
              </button>

              <button
                type="button"
                disabled={ocupado}
                onClick={handleToggleFechamento}
                className={`inline-flex items-center gap-1.5 px-3 py-2 rounded-lg text-xs font-semibold border cursor-pointer ${
                  mesFechado
                    ? "bg-amber-50 border-amber-300 text-amber-800 hover:bg-amber-100"
                    : "bg-slate-900 border-slate-900 text-white hover:bg-slate-800"
                }`}
                title={mesFechado ? "Período fechado contabilmente — clique para reabrir (OWNER)" : "Travar competência contra alterações retroativas"}
              >
                {mesFechado ? <Lock className="w-3.5 h-3.5" /> : <LockOpen className="w-3.5 h-3.5" />}
                {mesFechado ? "Período Fechado (Reabrir)" : "Fechar Competência"}
              </button>
            </>
          )}

          <button
            type="button"
            disabled={ocupado}
            onClick={async () => {
              setOcupado(true);
              setBanner(null);
              try {
                const { apiFetch } = await import("../lib/api");
                const resp = await apiFetch(
                  `/api/v2/relatorios/dre-gerencial/exportar?ano=${ano}${mes ? `&mes=${mes}` : ""}&regime=${regime}`
                );
                if (!resp.ok) throw new Error("Falha ao exportar Excel do Lucro Real.");
                const blob = await resp.blob();
                const url = URL.createObjectURL(blob);
                const a = document.createElement("a");
                a.href = url;
                a.download = `lucro_real_${ano}${mes ? `_${String(mes).padStart(2, "0")}` : ""}.xlsx`;
                document.body.appendChild(a);
                a.click();
                a.remove();
                URL.revokeObjectURL(url);
              } catch (e) {
                setBanner({ tipo: "erro", texto: e instanceof Error ? e.message : "Erro ao baixar Excel." });
              } finally {
                setOcupado(false);
              }
            }}
            className="inline-flex items-center gap-1 px-3 py-2 rounded-lg border border-slate-300 bg-white hover:bg-slate-50 text-xs font-semibold text-slate-700 cursor-pointer"
          >
            <Download className="w-3.5 h-3.5" />
            Excel
          </button>

          <button
            type="button"
            onClick={() => refetch()}
            disabled={isFetching}
            className="p-2 rounded-lg border border-slate-300 bg-white hover:bg-slate-50 text-slate-700 cursor-pointer"
          >
            <RefreshCw className={`w-3.5 h-3.5 ${isFetching ? "animate-spin" : ""}`} />
          </button>
        </div>
      </div>

      {showManual && (
        <div className="bg-white rounded-xl border border-emerald-200 p-4 shadow-xs flex flex-wrap items-end gap-2.5">
          <div>
            <label className="block text-[11px] font-semibold uppercase text-slate-500 mb-1">Competência</label>
            <input type="text" readOnly value={competenciaAtiva} className="w-28 rounded-lg border border-slate-200 bg-slate-50 px-3 py-2 text-xs" />
          </div>
          <div className="flex-1 min-w-44">
            <label className="block text-[11px] font-semibold uppercase text-slate-500 mb-1">Canal / Loja</label>
            <input
              type="text"
              value={canalManual}
              onChange={(e) => setCanalManual(e.target.value)}
              placeholder="Ex: Barra, Vilas, E-commerce..."
              className="w-full rounded-lg border border-slate-300 px-3 py-2 text-xs"
            />
          </div>
          <div>
            <label className="block text-[11px] font-semibold uppercase text-slate-500 mb-1">Receita Bruta (R$)</label>
            <input
              type="text"
              value={valorManual}
              onChange={(e) => setValorManual(e.target.value)}
              placeholder="0,00"
              className="w-36 rounded-lg border border-slate-300 px-3 py-2 text-xs tabular-nums"
            />
          </div>
          <button
            type="button"
            disabled={ocupado}
            onClick={handleSalvarManual}
            className="px-4 py-2 rounded-lg bg-slate-900 hover:bg-slate-800 text-white text-xs font-semibold cursor-pointer"
          >
            Salvar Receita
          </button>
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

      {kpis && (
        <div className="grid grid-cols-1 sm:grid-cols-2 xl:grid-cols-4 gap-4">
          <div className="bg-white rounded-xl border border-slate-200 p-4 shadow-xs border-l-4 border-l-emerald-600">
            <div className="text-xs font-semibold text-slate-500 uppercase">Receita Bruta</div>
            <div className="mt-1.5 text-xl font-bold text-slate-900 tabular-nums">{formatBRL(kpis.receita_bruta)}</div>
          </div>
          <div className="bg-white rounded-xl border border-slate-200 p-4 shadow-xs border-l-4 border-l-blue-600">
            <div className="text-xs font-semibold text-slate-500 uppercase">Receita Líquida</div>
            <div className="mt-1.5 text-xl font-bold text-slate-900 tabular-nums">{formatBRL(kpis.receita_liquida)}</div>
          </div>
          <div className="bg-white rounded-xl border border-slate-200 p-4 shadow-xs border-l-4 border-l-indigo-600">
            <div className="text-xs font-semibold text-slate-500 uppercase">EBITDA</div>
            <div className={`mt-1.5 text-xl font-bold tabular-nums ${kpis.ebitda >= 0 ? "text-emerald-700" : "text-red-700"}`}>
              {formatBRL(kpis.ebitda)}
            </div>
          </div>
          <div className="bg-white rounded-xl border border-slate-200 p-4 shadow-xs border-l-4 border-l-slate-900">
            <div className="text-xs font-semibold text-slate-500 uppercase">Geração de Caixa Livre</div>
            <div className={`mt-1.5 text-xl font-bold tabular-nums ${kpis.geracao_caixa_livre >= 0 ? "text-emerald-700" : "text-red-700"}`}>
              {formatBRL(kpis.geracao_caixa_livre)}
            </div>
          </div>
        </div>
      )}

      <div className="bg-white rounded-xl border border-slate-200 shadow-xs overflow-hidden">
        {isLoading ? (
          <div className="p-10 text-center text-sm text-slate-500">Montando DRE Gerencial...</div>
        ) : !dre ? (
          <div className="p-10 text-center text-sm text-slate-500">Sem dados para o período selecionado.</div>
        ) : (
          <div className="overflow-x-auto">
            <table className="w-full text-left border-collapse">
              <thead>
                <tr className="bg-slate-900 text-white text-[11px] font-semibold uppercase">
                  <th className="px-4 py-3">Linha Gerencial ({dre.competencia_label})</th>
                  <th className="px-4 py-3 text-right">Período (R$)</th>
                  <th className="px-4 py-3 text-right">AV %</th>
                  <th className="px-4 py-3 text-right">Acumulado Ano (YTD)</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-slate-100 text-xs">
                {dre.linhas.map((l) => {
                  const isDestaque = l.tipo === "SUBTOTAL" || l.tipo === "RESULTADO";
                  const temGrupos = Array.isArray(l.grupos) && l.grupos.length > 0;
                  const aberto = Boolean(abertos[l.codigo]);
                  return (
                    <>
                      <tr
                        key={l.codigo}
                        onClick={() => temGrupos && toggleRow(l.codigo)}
                        className={`${
                          isDestaque ? "bg-slate-50 font-bold text-slate-900" : "text-slate-700"
                        } ${temGrupos ? "cursor-pointer hover:bg-emerald-50/40" : ""}`}
                      >
                        <td className="px-4 py-2.5 flex items-center gap-2">
                          {temGrupos ? (
                            aberto ? <ChevronDown className="w-3.5 h-3.5 text-slate-400" /> : <ChevronRight className="w-3.5 h-3.5 text-slate-400" />
                          ) : (
                            <span className="w-3.5" />
                          )}
                          <span>{l.titulo}</span>
                        </td>
                        <td className={`px-4 py-2.5 text-right tabular-nums ${l.valor < 0 ? "text-red-700" : ""}`}>
                          {formatBRL(l.valor)}
                        </td>
                        <td className="px-4 py-2.5 text-right tabular-nums text-slate-500">
                          {l.av_pct !== null && l.av_pct !== undefined ? `${l.av_pct.toFixed(1)}%` : "—"}
                        </td>
                        <td className="px-4 py-2.5 text-right tabular-nums text-slate-600">{formatBRL(l.ytd)}</td>
                      </tr>
                      {aberto &&
                        l.grupos?.map((g, idx) => (
                          <tr key={`${l.codigo}-g-${idx}`} className="bg-slate-50/40 text-[11px] text-slate-600">
                            <td className="pl-11 pr-4 py-2">{g.nome}</td>
                            <td className="px-4 py-2 text-right tabular-nums">{formatBRL(g.valor)}</td>
                            <td className="px-4 py-2 text-right tabular-nums text-slate-400">
                              {g.av_pct !== null && g.av_pct !== undefined ? `${g.av_pct.toFixed(1)}%` : "—"}
                            </td>
                            <td className="px-4 py-2 text-right text-slate-400">—</td>
                          </tr>
                        ))}
                    </>
                  );
                })}
              </tbody>
            </table>
          </div>
        )}
      </div>
    </div>
  );
}
