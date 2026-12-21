import { useEffect, useState } from "react";
import { Download, FileSpreadsheet, Plus, X } from "lucide-react";
import { exportarMicrovixXlsx } from "../lib/api";
import { formatBRL } from "../lib/format";
import type { TituloCompat } from "../types/api";

interface MicrovixExportModalProps {
  open: boolean;
  titulos: TituloCompat[];
  workspaceNome: string;
  onClose: () => void;
  onSuccess: (msg: string) => void;
}

const HISTORICOS_PADRAO = [
  "539 - Pagamento de Fornecedores / Geral",
];

function extrairCodigoMicrovix(valor: string): string {
  const v = (valor || "").trim();
  const m = v.match(/^(\d+)\s*[-–—]\s*/);
  return m ? m[1] : v;
}

function sugerirHistorico(t: TituloCompat, padrao: string, salvos: string[]): string {
  const blob = `${t.doc} ${t.tipo} ${t.favorecido} ${t.descricao} ${t.ccusto || ""}`.toUpperCase();
  const findBy = (keywords: string[]) =>
    salvos.find((h) => keywords.some((k) => h.toUpperCase().includes(k)));

  if (blob.includes("FGTS") || blob.includes("GFD")) {
    return findBy(["FGTS", "GFD", "ENCARGO"]) || padrao;
  }
  if (blob.includes("DARF") || blob.includes("GNRE") || blob.includes("DARE") || blob.includes("INSS") || blob.includes("IRRF") || blob.includes("DCTF")) {
    return findBy(["DARF", "TRIBUTO", "IMPOSTO", "INSS", "IRRF", "GNRE"]) || padrao;
  }
  if (blob.includes("FOLHA") || blob.includes("SALARIO") || blob.includes("SALÁRIO") || blob.includes("FERIAS") || blob.includes("FÉRIAS") || blob.includes("RESCIS")) {
    return findBy(["FOLHA", "SALAR", "PESSOAL", "FERIAS", "RESCIS"]) || padrao;
  }
  if (blob.includes("FRETE") || blob.includes("TRANSPORTE") || blob.includes("MTLOG") || blob.includes("CT-E") || blob.includes("ENTREGA")) {
    return findBy(["FRETE", "LOGIST", "ENTREG", "TRANSP"]) || padrao;
  }
  return padrao;
}

export function MicrovixExportModal({
  open,
  titulos,
  workspaceNome,
  onClose,
  onSuccess,
}: MicrovixExportModalProps) {
  const cfgKey = `jr_fincloud_v2_microvix_${workspaceNome.toLowerCase().replace(/[^a-z0-9]/g, "_")}`;

  const [contaFluxo, setContaFluxo] = useState("");
  const [historicoPadrao, setHistoricoPadrao] = useState(HISTORICOS_PADRAO[0]);
  const [historicosSalvos, setHistoricosSalvos] = useState<string[]>(HISTORICOS_PADRAO);
  const [novoHistorico, setNovoHistorico] = useState("");
  const [expandirRateios, setExpandirRateios] = useState(true);
  const [levarCcCategoria, setLevarCcCategoria] = useState(true);
  const [usarValorBruto, setUsarValorBruto] = useState(false);
  const [seriePadrao, setSeriePadrao] = useState("");
  const [empresaOverride, setEmpresaOverride] = useState("");
  const [histPorTitulo, setHistPorTitulo] = useState<Record<string, string>>({});
  const [erro, setErro] = useState("");
  const [exportando, setExportando] = useState(false);

  useEffect(() => {
    try {
      const raw = localStorage.getItem(cfgKey);
      if (raw) {
        const cfg = JSON.parse(raw);
        if (cfg.contaFluxo) setContaFluxo(cfg.contaFluxo);
        if (cfg.historicoPadrao) setHistoricoPadrao(cfg.historicoPadrao);
        if (Array.isArray(cfg.historicosSalvos) && cfg.historicosSalvos.length > 0) {
          setHistoricosSalvos(cfg.historicosSalvos);
        }
        if (cfg.seriePadrao !== undefined) setSeriePadrao(cfg.seriePadrao);
        if (typeof cfg.levarCcCategoria === "boolean") setLevarCcCategoria(cfg.levarCcCategoria);
      }
    } catch {
      // ignore
    }
  }, [cfgKey]);

  useEffect(() => {
    if (!open) return;
    const mapa: Record<string, string> = {};
    for (const t of titulos) {
      mapa[t.id] = sugerirHistorico(t, historicoPadrao, historicosSalvos);
    }
    setHistPorTitulo(mapa);
  }, [open, titulos, historicoPadrao, historicosSalvos]);

  if (!open) return null;

  function salvarPreferencias(novosHists = historicosSalvos) {
    try {
      localStorage.setItem(
        cfgKey,
        JSON.stringify({
          contaFluxo,
          historicoPadrao,
          historicosSalvos: novosHists,
          seriePadrao,
          levarCcCategoria,
        })
      );
    } catch {
      // ignore
    }
  }

  function handleAddHistorico() {
    const h = novoHistorico.trim();
    if (!h) return;
    const lista = historicosSalvos.includes(h) ? historicosSalvos : [h, ...historicosSalvos];
    setHistoricosSalvos(lista);
    setHistoricoPadrao(h);
    setNovoHistorico("");
    salvarPreferencias(lista);
  }

  async function handleExportar() {
    setErro("");
    if (!contaFluxo.trim()) {
      setErro("Informe a Conta Fluxo exigida pelo Linx Microvix.");
      return;
    }
    if (!historicoPadrao.trim()) {
      setErro("Informe ou selecione um Histórico Contábil padrão.");
      return;
    }
    salvarPreferencias();
    setExportando(true);
    try {
      const historicosLimpos: Record<string, string> = {};
      for (const [tid, val] of Object.entries(histPorTitulo)) {
        historicosLimpos[tid] = extrairCodigoMicrovix(val);
      }
      await exportarMicrovixXlsx({
        titulo_ids: titulos.map((t) => t.id),
        conta_fluxo: extrairCodigoMicrovix(contaFluxo),
        historico_contabil: extrairCodigoMicrovix(historicoPadrao),
        historicos_por_titulo: historicosLimpos,
        expandir_rateios: expandirRateios,
        modo_centro_custo: levarCcCategoria ? "JR" : "BRANCO",
        modo_categoria: levarCcCategoria ? "JR" : "BRANCO",
        serie_padrao: seriePadrao.trim(),
        empresa_override: empresaOverride.trim(),
        usar_valor_bruto: usarValorBruto,
      });
      onSuccess(
        `Planilha Microvix exportada para ${titulos.length} título(s)${expandirRateios ? " (com rateios expandidos)" : ""}.`
      );
      onClose();
    } catch (e) {
      setErro(e instanceof Error ? e.message : "Erro ao exportar planilha Microvix.");
    } finally {
      setExportando(false);
    }
  }

  return (
    <div className="fixed inset-0 z-50 bg-slate-950/60 backdrop-blur-xs flex items-center justify-center p-4">
      <div className="w-full max-w-3xl bg-white rounded-2xl shadow-2xl border border-slate-200 overflow-hidden flex flex-col max-h-[88vh]">
        <div className="bg-slate-900 px-6 py-4 flex items-center justify-between text-white">
          <div className="flex items-center gap-2.5">
            <FileSpreadsheet className="w-5 h-5 text-emerald-400" />
            <div>
              <h2 className="text-base font-bold">Exportar Faturas para Linx Microvix (.xlsx)</h2>
              <p className="text-xs text-slate-400">
                {titulos.length} título(s) selecionado(s) • Múltiplos históricos contábeis e expansão automática de rateios
              </p>
            </div>
          </div>
          <button
            type="button"
            onClick={onClose}
            className="p-1.5 rounded-lg text-slate-400 hover:text-white hover:bg-slate-800 cursor-pointer"
          >
            <X className="w-4 h-4" />
          </button>
        </div>

        <div className="p-5 space-y-4 overflow-y-auto flex-1">
          {erro && (
            <div className="rounded-lg bg-red-50 border border-red-200 px-3.5 py-2 text-xs font-semibold text-red-700">
              {erro}
            </div>
          )}

          <div className="grid grid-cols-1 sm:grid-cols-4 gap-3">
            <div>
              <label className="block text-[11px] font-semibold uppercase text-slate-600 mb-1">
                Conta Fluxo (Obrigatório)
              </label>
              <input
                type="text"
                value={contaFluxo}
                onChange={(e) => setContaFluxo(e.target.value)}
                placeholder="Ex: 482"
                className="w-full rounded-lg border border-slate-300 px-3 py-2 text-xs"
              />
            </div>

            <div>
              <label className="block text-[11px] font-semibold uppercase text-slate-600 mb-1">
                Histórico Contábil Padrão
              </label>
              <select
                value={historicoPadrao}
                onChange={(e) => setHistoricoPadrao(e.target.value)}
                className="w-full rounded-lg border border-slate-300 bg-white px-3 py-2 text-xs"
              >
                {historicosSalvos.map((h) => (
                  <option key={h} value={h}>{h}</option>
                ))}
              </select>
            </div>

            <div>
              <label className="block text-[11px] font-semibold uppercase text-slate-600 mb-1">
                Série Padrão (Opcional)
              </label>
              <input
                type="text"
                value={seriePadrao}
                onChange={(e) => setSeriePadrao(e.target.value)}
                placeholder="Ex: 1 ou NF"
                className="w-full rounded-lg border border-slate-300 px-3 py-2 text-xs"
              />
            </div>

            <div>
              <label className="block text-[11px] font-semibold uppercase text-slate-600 mb-1">
                CNPJ Empresa (Opcional)
              </label>
              <input
                type="text"
                value={empresaOverride}
                onChange={(e) => setEmpresaOverride(e.target.value)}
                placeholder="Vazio = Matriz do título"
                className="w-full rounded-lg border border-slate-300 px-3 py-2 text-xs"
              />
            </div>
          </div>

          {/* Adicionar novo histórico contábil personalizado */}
          <div className="flex items-center gap-2 bg-slate-50 border border-slate-200 rounded-xl p-3">
            <input
              type="text"
              value={novoHistorico}
              onChange={(e) => setNovoHistorico(e.target.value)}
              onKeyDown={(e) => e.key === "Enter" && handleAddHistorico()}
              placeholder="Cadastrar código + nome (ex: 540 - Pagamento DARF, 541 - FGTS)... Na planilha vai só o código!"
              className="flex-1 rounded-lg border border-slate-300 bg-white px-3 py-1.5 text-xs"
            />
            <button
              type="button"
              onClick={handleAddHistorico}
              className="inline-flex items-center gap-1 px-3 py-1.5 rounded-lg bg-slate-900 hover:bg-slate-800 text-white text-xs font-semibold cursor-pointer"
            >
              <Plus className="w-3.5 h-3.5" />
              Salvar Histórico
            </button>
          </div>

          {/* Opções de Rateio & Valor */}
          <div className="flex flex-wrap items-center gap-5 text-xs">
            <label className="inline-flex items-center gap-2 font-semibold text-emerald-800 cursor-pointer">
              <input
                type="checkbox"
                checked={expandirRateios}
                onChange={(e) => setExpandirRateios(e.target.checked)}
                className="rounded border-emerald-400"
              />
              Expandir rateios (DARF, FGTS, Folha, Lojas) em linhas separadas
            </label>

            <label className="inline-flex items-center gap-2 font-medium text-slate-700 cursor-pointer">
              <input
                type="checkbox"
                checked={levarCcCategoria}
                onChange={(e) => setLevarCcCategoria(e.target.checked)}
                className="rounded border-slate-300"
              />
              Preencher Centro de Custo e Categoria do JR/Rateio
            </label>

            <label className="inline-flex items-center gap-2 text-slate-600 cursor-pointer">
              <input
                type="checkbox"
                checked={usarValorBruto}
                onChange={(e) => setUsarValorBruto(e.target.checked)}
                className="rounded border-slate-300"
              />
              Usar valor bruto (em vez de líquido)
            </label>
          </div>

          {/* Personalizar Histórico por Título */}
          <div className="border border-slate-200 rounded-xl overflow-hidden">
            <div className="bg-slate-50 px-3.5 py-2 border-b border-slate-200 flex items-center justify-between text-xs">
              <span className="font-bold text-slate-700">Histórico Contábil por Título (sugerido automaticamente)</span>
              <button
                type="button"
                onClick={() => {
                  const todos: Record<string, string> = {};
                  for (const t of titulos) todos[t.id] = historicoPadrao;
                  setHistPorTitulo(todos);
                }}
                className="text-emerald-700 hover:underline font-semibold cursor-pointer"
              >
                Aplicar padrão em todos
              </button>
            </div>
            <div className="max-h-56 overflow-y-auto divide-y divide-slate-100 text-xs">
              {titulos.slice(0, 100).map((t) => (
                <div key={t.id} className="px-3.5 py-2 flex flex-wrap sm:flex-nowrap items-center justify-between gap-2">
                  <div className="min-w-0 flex-1">
                    <div className="font-semibold text-slate-900 truncate">
                      {t.doc || "—"} • {t.favorecido}
                    </div>
                    <div className="text-[11px] text-slate-500 tabular-nums">
                      {formatBRL(t.valor)} • {t.descricao}
                    </div>
                  </div>
                  <select
                    value={histPorTitulo[t.id] || historicoPadrao}
                    onChange={(e) =>
                      setHistPorTitulo((prev) => ({ ...prev, [t.id]: e.target.value }))
                    }
                    className="w-60 rounded-lg border border-slate-300 bg-white px-2.5 py-1.5 text-xs shrink-0"
                  >
                    {historicosSalvos.map((h) => (
                      <option key={h} value={h}>{h}</option>
                    ))}
                  </select>
                </div>
              ))}
            </div>
          </div>
        </div>

        <div className="px-6 py-4 bg-slate-50 border-t border-slate-200 flex items-center justify-between">
          <button
            type="button"
            onClick={onClose}
            className="px-4 py-2 rounded-lg border border-slate-300 bg-white text-xs font-semibold text-slate-700 cursor-pointer"
          >
            Cancelar
          </button>
          <button
            type="button"
            disabled={exportando}
            onClick={handleExportar}
            className="inline-flex items-center gap-1.5 px-4 py-2 rounded-lg bg-emerald-600 hover:bg-emerald-700 disabled:opacity-50 text-white text-xs font-semibold cursor-pointer"
          >
            <Download className="w-3.5 h-3.5" />
            {exportando ? "Gerando .xlsx..." : `Exportar Microvix (${titulos.length})`}
          </button>
        </div>
      </div>
    </div>
  );
}
