import { useMemo, useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { AlertCircle, CalendarClock, CheckCircle2, Clock, CreditCard, MessageSquare, RefreshCw, Search, TrendingUp, Upload } from "lucide-react";
import {
  auditarCartoesMdr,
  baixarRecebivel,
  emitirCobrancaRecebivel,
  fetchReceber,
  fetchReguaCobranca,
  importarCartoesAuditados,
  type AuditoriaCartoesResponse,
} from "../lib/api";
import { formatBRL, formatDateBR } from "../lib/format";

export function ContasAReceberView({ tenantId }: { tenantId: string }) {
  const queryClient = useQueryClient();
  const [busca, setBusca] = useState("");
  const [statusTab, setStatusTab] = useState<"TODOS" | "ABERTOS" | "RECEBIDOS">("ABERTOS");
  const [kpiFiltro, setKpiFiltro] = useState<null | "ATRASADOS" | "HOJE" | "PROX7" | "MES">(null);
  const [baixandoId, setBaixandoId] = useState<string | null>(null);
  const [banner, setBanner] = useState<{ tipo: "ok" | "erro"; texto: string } | null>(null);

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

  const { data: regua } = useQuery({
    queryKey: ["regua-cobranca", tenantId],
    queryFn: fetchReguaCobranca,
    staleTime: 30_000,
  });

  const cobrarMut = useMutation({
    mutationFn: (id: string) => emitirCobrancaRecebivel(id, "UNDEFINED"),
    onSuccess: (res) => {
      if (res.invoice_url) window.open(res.invoice_url, "_blank", "noopener,noreferrer");
      setBanner({
        tipo: "ok",
        texto: `Cobrança Boleto/PIX emitida no Asaas (${res.payment_id}). Baixa será automática após o pagamento.`,
      });
      queryClient.invalidateQueries({ queryKey: ["receber", tenantId] });
    },
    onError: (e) => setBanner({ tipo: "erro", texto: e instanceof Error ? e.message : "Erro ao emitir cobrança." }),
  });

  const baixaMut = useMutation({
    mutationFn: (id: string) => baixarRecebivel(id),
    onMutate: (id) => setBaixandoId(id),
    onSettled: () => setBaixandoId(null),
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: ["receber", tenantId] });
    },
  });

  const kpis = data?.kpis || { atrasados: 0, qtd_atrasados: 0, hoje: 0, qtd_hoje: 0, prox_7d: 0, mes: 0 };
  const titulos = data?.titulos || [];

  const hojeIso = useMemo(() => new Date().toISOString().slice(0, 10), []);
  const em7Iso = useMemo(() => {
    const d = new Date();
    d.setDate(d.getDate() + 7);
    return d.toISOString().slice(0, 10);
  }, []);
  const mesAtualPrefix = hojeIso.slice(0, 7);

  const filtrados = useMemo(() => {
    const q = busca.trim().toLowerCase();
    return titulos.filter((t) => {
      const isRec = t.status === "RECEBIDO";
      if (statusTab === "ABERTOS" && isRec) return false;
      if (statusTab === "RECEBIDOS" && !isRec) return false;
      if (kpiFiltro) {
        if (isRec) return false;
        const venc = (t.dt_vencimento || "").slice(0, 10);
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
        t.descricao.toLowerCase().includes(q)
      );
    });
  }, [titulos, busca, statusTab, kpiFiltro, hojeIso, em7Iso, mesAtualPrefix]);

  return (
    <div className="space-y-5">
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
            <span>Em Atraso</span>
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
            Previsão de caixa{kpiFiltro === "PROX7" ? " • Filtro ativo" : ""}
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

      {regua && regua.total_itens > 0 && (
        <div className="bg-amber-50 border border-amber-200 rounded-xl p-4 space-y-2">
          <div className="flex items-center justify-between text-xs font-bold text-amber-900">
            <span className="inline-flex items-center gap-1.5">
              <MessageSquare className="w-4 h-4 text-amber-600" />
              Régua de Cobrança Ativa: {regua.total_itens} título(s) em marco de cobrança ({formatBRL(regua.valor_total)})
            </span>
          </div>
          <div className="flex flex-wrap gap-2">
            {regua.itens.slice(0, 5).map((item) => (
              <a
                key={item.id}
                href={`https://wa.me/?text=${encodeURIComponent(item.mensagem_whatsapp)}`}
                target="_blank"
                rel="noopener noreferrer"
                className="inline-flex items-center gap-1.5 px-2.5 py-1 rounded-lg bg-white border border-amber-300 text-[11px] font-semibold text-amber-900 hover:bg-amber-100"
              >
                <span>{item.cliente_nome}</span>
                <span className="text-amber-700">({item.estagio} • {formatBRL(item.valor)})</span>
              </a>
            ))}
          </div>
        </div>
      )}

      <div className="bg-white rounded-xl border border-slate-200 p-4 shadow-xs flex flex-wrap items-center justify-between gap-3">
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

        <div className="flex items-center gap-2 flex-1 justify-end">
          <div className="relative min-w-60 max-w-sm flex-1">
            <Search className="w-4 h-4 text-slate-400 absolute left-3 top-1/2 -translate-y-1/2" />
            <input
              type="search"
              value={busca}
              onChange={(e) => setBusca(e.target.value)}
              placeholder="Buscar cliente, canal, doc..."
              className="w-full pl-9 pr-3 py-2 text-xs rounded-lg border border-slate-300 focus:outline-none focus:ring-2 focus:ring-emerald-500"
            />
          </div>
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
            Auditar Cartões (MDR)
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

      {mostrarAuditoria && (
        <div className="bg-white rounded-xl border border-indigo-200 p-4 shadow-xs space-y-3">
          <div className="flex flex-wrap items-center justify-between gap-2">
            <div>
              <h3 className="text-sm font-bold text-slate-900">Auditoria de Taxas MDR — Adquirentes (Stone, Cielo, Rede, PagSeguro)</h3>
              <p className="text-xs text-slate-500">
                Informe suas taxas contratadas e suba o extrato CSV da maquininha para detectar cobranças acima do combinado.
              </p>
            </div>
          </div>

          <div className="grid grid-cols-2 sm:grid-cols-6 gap-2 items-end">
            <div>
              <label className="block text-[10px] font-semibold uppercase text-slate-500 mb-1">Adquirente</label>
              <select
                value={adquirente}
                onChange={(e) => setAdquirente(e.target.value)}
                className="w-full rounded-lg border border-slate-300 bg-white px-2.5 py-1.5 text-xs"
              >
                <option value="STONE">Stone</option>
                <option value="CIELO">Cielo</option>
                <option value="REDE">Rede</option>
                <option value="PAGSEGURO">PagSeguro</option>
                <option value="GETNET">Getnet</option>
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

      <div className="bg-white rounded-xl border border-slate-200 shadow-xs overflow-hidden">
        {isLoading ? (
          <div className="p-10 text-center text-sm text-slate-500">Carregando recebíveis...</div>
        ) : filtrados.length === 0 ? (
          <div className="p-10 text-center text-sm text-slate-500">
            Nenhum título a receber encontrado. Importe vendas ou adquirentes no ERP para acompanhar aqui.
          </div>
        ) : (
          <div className="overflow-x-auto">
            <table className="w-full text-left border-collapse">
              <thead>
                <tr className="bg-slate-50 border-b border-slate-200 text-[11px] font-semibold uppercase text-slate-500">
                  <th className="px-4 py-3">Doc / Canal</th>
                  <th className="px-4 py-3">Cliente</th>
                  <th className="px-4 py-3">Forma / Centro de Custo</th>
                  <th className="px-4 py-3">Vencimento</th>
                  <th className="px-4 py-3 text-right">Líquido (R$)</th>
                  <th className="px-4 py-3">Status</th>
                  <th className="px-4 py-3 text-right">Ação</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-slate-100 text-xs">
                {filtrados.slice(0, 200).map((t) => (
                  <tr key={t.id} className="hover:bg-slate-50/80">
                    <td className="px-4 py-3">
                      <div className="font-semibold text-emerald-700">{t.numero_documento || "—"}</div>
                      <div className="text-[11px] text-slate-500">{t.canal_origem}</div>
                    </td>
                    <td className="px-4 py-3 font-semibold text-slate-900">{t.cliente_nome}</td>
                    <td className="px-4 py-3 text-slate-600">
                      <span className="inline-block rounded bg-blue-50 text-blue-700 px-1.5 py-0.5 text-[10px] font-semibold mr-1.5">
                        {t.forma_pgto}
                      </span>
                      {t.centro_custo}
                    </td>
                    <td className="px-4 py-3 tabular-nums">{formatDateBR(t.dt_vencimento)}</td>
                    <td className="px-4 py-3 text-right font-bold text-slate-900 tabular-nums">
                      {formatBRL(t.valor_liquido)}
                    </td>
                    <td className="px-4 py-3">
                      <span
                        className={`inline-flex items-center gap-1 rounded-full px-2.5 py-0.5 text-[11px] font-semibold border ${
                          t.status === "RECEBIDO"
                            ? "bg-emerald-50 border-emerald-200 text-emerald-700"
                            : t.status === "ATRASADO"
                              ? "bg-red-50 border-red-200 text-red-700"
                              : "bg-slate-100 border-slate-200 text-slate-700"
                        }`}
                      >
                        {t.status}
                      </span>
                    </td>
                    <td className="px-4 py-3 text-right whitespace-nowrap">
                      {t.status !== "RECEBIDO" && (
                        <div className="inline-flex items-center gap-1.5">
                          <button
                            type="button"
                            disabled={cobrarMut.isPending}
                            onClick={() => cobrarMut.mutate(t.id)}
                            title="Emitir Boleto / PIX automático via Asaas"
                            className="inline-flex items-center gap-1 rounded-lg border border-indigo-200 bg-indigo-50 hover:bg-indigo-100 px-2.5 py-1 text-xs font-semibold text-indigo-700 cursor-pointer"
                          >
                            <CreditCard className="w-3.5 h-3.5" />
                            Cobrar PIX/Boleto
                          </button>
                          <button
                            type="button"
                            disabled={baixandoId === t.id}
                            onClick={() => baixaMut.mutate(t.id)}
                            className="inline-flex items-center gap-1 rounded-lg border border-emerald-200 bg-emerald-50 hover:bg-emerald-100 px-2.5 py-1 text-xs font-semibold text-emerald-700 cursor-pointer"
                          >
                            <CheckCircle2 className="w-3.5 h-3.5" />
                            {baixandoId === t.id ? "..." : "Receber"}
                          </button>
                        </div>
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
