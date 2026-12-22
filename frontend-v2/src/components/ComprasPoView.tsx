import { useState, type FormEvent } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { CheckCircle2, ClipboardCheck, Plus, Receipt, Shield, Trash2, XCircle } from "lucide-react";
import {
  aprovarPedidoCompra,
  criarAlcada,
  criarPedidoCompra,
  excluirAlcada,
  faturarPedidoCompra,
  fetchAlcadas,
  fetchCentrosCusto,
  fetchPedidosCompra,
  reprovarPedidoCompra,
  type PedidoCompraItem,
} from "../lib/api";
import { formatBRL, formatDateBR, todayISO } from "../lib/format";

export function ComprasPoView({ tenantId }: { tenantId: string }) {
  const queryClient = useQueryClient();
  const [tab, setTab] = useState<"PEDIDOS" | "ALCADAS">("PEDIDOS");
  const [banner, setBanner] = useState<{ tipo: "ok" | "erro"; texto: string } | null>(null);

  // Novo PO
  const [fornNome, setFornNome] = useState("");
  const [fornDoc, setFornDoc] = useState("");
  const [ccId, setCcId] = useState("");
  const [descPo, setDescPo] = useState("");
  const [valPrev, setValPrev] = useState("");
  const dtPrev = todayISO();

  // Faturar (3-Way Match)
  const [faturando, setFaturando] = useState<PedidoCompraItem | null>(null);
  const [nfDoc, setNfDoc] = useState("");
  const [nfVal, setNfVal] = useState("");
  const [nfVenc, setNfVenc] = useState(todayISO());
  const [nfForma, setNfForma] = useState("BOLETO");

  // Nova Alçada
  const [alcCcId, setAlcCcId] = useState("");
  const [alcMin, setAlcMin] = useState("0");
  const [alcMax, setAlcMax] = useState("");
  const [alcRole, setAlcRole] = useState("DIRETOR_APROVADOR");
  const [alcDesc, setAlcDesc] = useState("");

  const { data: poData } = useQuery({
    queryKey: ["compras-pedidos", tenantId],
    queryFn: fetchPedidosCompra,
    staleTime: 20_000,
  });

  const { data: alcadas = [] } = useQuery({
    queryKey: ["compras-alcadas", tenantId],
    queryFn: fetchAlcadas,
    enabled: tab === "ALCADAS",
  });

  const { data: ccustos = [] } = useQuery({
    queryKey: ["centros-custo", tenantId],
    queryFn: fetchCentrosCusto,
    staleTime: 60_000,
  });

  const criarPoMut = useMutation({
    mutationFn: criarPedidoCompra,
    onSuccess: (res) => {
      setFornNome("");
      setFornDoc("");
      setDescPo("");
      setValPrev("");
      const alerta = (res as { alerta_orcamento?: { estourou?: boolean; excesso?: number } }).alerta_orcamento;
      setBanner({
        tipo: alerta?.estourou ? "erro" : "ok",
        texto: alerta?.estourou
          ? `Pedido ${res.numero_po} criado (Alçada: ${res.role_aprovador_exigido}), mas ATENÇÃO: estourou o orçamento mensal em ${formatBRL(alerta.excesso || 0)}!`
          : `Pedido ${res.numero_po} criado! Alçada exigida: ${res.role_aprovador_exigido}.`,
      });
      queryClient.invalidateQueries({ queryKey: ["compras-pedidos", tenantId] });
    },
    onError: (e) => setBanner({ tipo: "erro", texto: e instanceof Error ? e.message : "Erro ao criar PO." }),
  });

  const aprovarMut = useMutation({
    mutationFn: aprovarPedidoCompra,
    onSuccess: () => {
      setBanner({ tipo: "ok", texto: "Pedido de Compra aprovado e comprometido no orçamento." });
      queryClient.invalidateQueries({ queryKey: ["compras-pedidos", tenantId] });
    },
    onError: (e) => setBanner({ tipo: "erro", texto: e instanceof Error ? e.message : "Erro ao aprovar PO." }),
  });

  const reprovarMut = useMutation({
    mutationFn: reprovarPedidoCompra,
    onSuccess: () => {
      setBanner({ tipo: "ok", texto: "Pedido de Compra reprovado." });
      queryClient.invalidateQueries({ queryKey: ["compras-pedidos", tenantId] });
    },
  });

  const faturarMut = useMutation({
    mutationFn: () => {
      if (!faturando) throw new Error("Nenhum PO selecionado.");
      return faturarPedidoCompra(faturando.id, {
        numero_doc: nfDoc.trim(),
        valor_faturado: Number(nfVal.replace(",", ".")),
        vencimento: nfVenc,
        forma_pgto: nfForma,
      });
    },
    onSuccess: () => {
      setFaturando(null);
      setNfDoc("");
      setBanner({ tipo: "ok", texto: "3-Way Match aprovado! Título gerado no Contas a Pagar." });
      queryClient.invalidateQueries({ queryKey: ["compras-pedidos", tenantId] });
      queryClient.invalidateQueries({ queryKey: ["titulos", tenantId] });
    },
    onError: (e) => setBanner({ tipo: "erro", texto: e instanceof Error ? e.message : "Divergência no 3-Way Match." }),
  });

  const criarAlcMut = useMutation({
    mutationFn: criarAlcada,
    onSuccess: () => {
      setAlcMin("0");
      setAlcMax("");
      setAlcDesc("");
      setBanner({ tipo: "ok", texto: "Regra de alçada adicionada à matriz." });
      queryClient.invalidateQueries({ queryKey: ["compras-alcadas", tenantId] });
    },
    onError: (e) => setBanner({ tipo: "erro", texto: e instanceof Error ? e.message : "Erro ao salvar alçada." }),
  });

  const delAlcMut = useMutation({
    mutationFn: excluirAlcada,
    onSuccess: () => queryClient.invalidateQueries({ queryKey: ["compras-alcadas", tenantId] }),
  });

  function onCriarPo(e: FormEvent) {
    e.preventDefault();
    const v = Number(valPrev.replace(",", "."));
    if (!fornNome.trim() || !descPo.trim() || !Number.isFinite(v) || v <= 0) return;
    criarPoMut.mutate({
      fornecedor_nome: fornNome.trim(),
      fornecedor_doc: fornDoc.replace(/\D/g, ""),
      centro_custo_id: ccId || null,
      descricao: descPo.trim(),
      valor_previsto: v,
      dt_prevista_entrega: dtPrev,
    });
  }

  const pedidos = poData?.pedidos || [];
  const resumo = poData?.resumo || { total_comprometido: 0, total_aguardando: 0, qtd_pedidos: 0 };

  return (
    <div className="space-y-4">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div className="flex items-center gap-1.5 bg-white border border-slate-200 p-1.5 rounded-xl shadow-xs">
          <button
            type="button"
            onClick={() => setTab("PEDIDOS")}
            className={`inline-flex items-center gap-1.5 px-3.5 py-2 rounded-lg text-xs font-semibold cursor-pointer ${
              tab === "PEDIDOS" ? "bg-emerald-600 text-white" : "text-slate-600 hover:text-slate-900"
            }`}
          >
            <ClipboardCheck className="w-3.5 h-3.5" />
            Pedidos de Compra (PO)
          </button>
          <button
            type="button"
            onClick={() => setTab("ALCADAS")}
            className={`inline-flex items-center gap-1.5 px-3.5 py-2 rounded-lg text-xs font-semibold cursor-pointer ${
              tab === "ALCADAS" ? "bg-emerald-600 text-white" : "text-slate-600 hover:text-slate-900"
            }`}
          >
            <Shield className="w-3.5 h-3.5" />
            Matriz de Alçadas Dinâmicas
          </button>
        </div>

        <div className="flex items-center gap-3 text-xs">
          <div className="bg-white border border-slate-200 rounded-xl px-3.5 py-2 shadow-xs">
            <span className="text-slate-500">Comprometido (Aprovados): </span>
            <strong className="text-emerald-700">{formatBRL(resumo.total_comprometido)}</strong>
          </div>
          <div className="bg-white border border-slate-200 rounded-xl px-3.5 py-2 shadow-xs">
            <span className="text-slate-500">Aguardando Aprovação: </span>
            <strong className="text-amber-700">{formatBRL(resumo.total_aguardando)}</strong>
          </div>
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

      {tab === "PEDIDOS" && (
        <div className="space-y-4">
          <form onSubmit={onCriarPo} className="bg-white rounded-xl border border-slate-200 p-4 shadow-xs grid grid-cols-1 sm:grid-cols-6 gap-2.5 items-end">
            <input type="text" required value={fornNome} onChange={(e) => setFornNome(e.target.value)} placeholder="Fornecedor" className="rounded-lg border border-slate-300 px-3 py-2 text-xs" />
            <input type="text" value={fornDoc} onChange={(e) => setFornDoc(e.target.value)} placeholder="CNPJ (opcional)" className="rounded-lg border border-slate-300 px-3 py-2 text-xs" />
            <select value={ccId} onChange={(e) => setCcId(e.target.value)} className="rounded-lg border border-slate-300 bg-white px-3 py-2 text-xs">
              <option value="">Centro de Custo (Geral)</option>
              {ccustos.map((c) => (
                <option key={c.id} value={c.id}>{c.nome}</option>
              ))}
            </select>
            <input type="text" required value={descPo} onChange={(e) => setDescPo(e.target.value)} placeholder="Objeto / Descrição da compra" className="rounded-lg border border-slate-300 px-3 py-2 text-xs" />
            <input type="text" required value={valPrev} onChange={(e) => setValPrev(e.target.value)} placeholder="Valor previsto (R$)" className="rounded-lg border border-slate-300 px-3 py-2 text-xs" />
            <button type="submit" disabled={criarPoMut.isPending} className="inline-flex items-center justify-center gap-1 bg-emerald-600 hover:bg-emerald-700 text-white font-semibold text-xs py-2 px-3 rounded-lg cursor-pointer">
              <Plus className="w-3.5 h-3.5" />
              Emitir PO
            </button>
          </form>

          {faturando && (
            <div className="bg-indigo-50 border border-indigo-200 rounded-xl p-4 space-y-3">
              <div className="flex items-center justify-between text-xs font-bold text-indigo-900">
                <span>
                  3-Way Match — Faturar {faturando.numero_po} ({faturando.fornecedor_nome} • Previsto: {formatBRL(faturando.valor_previsto)})
                </span>
                <button type="button" onClick={() => setFaturando(null)} className="text-indigo-700 underline cursor-pointer">Cancelar</button>
              </div>
              <div className="grid grid-cols-1 sm:grid-cols-5 gap-2.5">
                <input type="text" value={nfDoc} onChange={(e) => setNfDoc(e.target.value)} placeholder="Nº da NF / Boleto" className="rounded-lg border border-indigo-300 bg-white px-3 py-2 text-xs" />
                <input type="text" value={nfVal} onChange={(e) => setNfVal(e.target.value)} placeholder="Valor da NF (R$)" className="rounded-lg border border-indigo-300 bg-white px-3 py-2 text-xs" />
                <input type="date" value={nfVenc} onChange={(e) => setNfVenc(e.target.value)} className="rounded-lg border border-indigo-300 bg-white px-3 py-2 text-xs" />
                <select value={nfForma} onChange={(e) => setNfForma(e.target.value)} className="rounded-lg border border-indigo-300 bg-white px-3 py-2 text-xs">
                  <option value="BOLETO">BOLETO</option>
                  <option value="PIX">PIX</option>
                </select>
                <button
                  type="button"
                  disabled={faturarMut.isPending || !nfDoc.trim()}
                  onClick={() => faturarMut.mutate()}
                  className="bg-indigo-700 hover:bg-indigo-800 text-white font-semibold text-xs py-2 px-3 rounded-lg cursor-pointer"
                >
                  Confirmar 3-Way Match
                </button>
              </div>
            </div>
          )}

          <div className="bg-white rounded-xl border border-slate-200 shadow-xs overflow-hidden">
            <table className="w-full text-left border-collapse text-xs">
              <thead>
                <tr className="bg-slate-50 border-b border-slate-200 text-[11px] uppercase text-slate-500">
                  <th className="px-4 py-2.5">PO</th>
                  <th className="px-4 py-2.5">Fornecedor / Objeto</th>
                  <th className="px-4 py-2.5">Centro de Custo</th>
                  <th className="px-4 py-2.5 text-right">Valor Previsto</th>
                  <th className="px-4 py-2.5">Alçada / Status</th>
                  <th className="px-4 py-2.5 text-right">Ações</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-slate-100">
                {pedidos.map((p) => (
                  <tr key={p.id} className="hover:bg-slate-50/70">
                    <td className="px-4 py-2.5 font-mono font-bold text-emerald-700">{p.numero_po}</td>
                    <td className="px-4 py-2.5">
                      <div className="font-semibold text-slate-900">{p.fornecedor_nome}</div>
                      <div className="text-[11px] text-slate-500 truncate max-w-xs">{p.descricao}</div>
                    </td>
                    <td className="px-4 py-2.5 text-slate-600">{p.centro_custo_nome}</td>
                    <td className="px-4 py-2.5 text-right font-bold tabular-nums">{formatBRL(p.valor_previsto)}</td>
                    <td className="px-4 py-2.5">
                      <span className={`rounded px-2 py-0.5 text-[10px] font-bold ${
                        p.status === "APROVADO" ? "bg-emerald-50 text-emerald-700"
                        : p.status === "FATURADO" ? "bg-indigo-50 text-indigo-700"
                        : p.status === "REPROVADO" ? "bg-red-50 text-red-700"
                        : "bg-amber-50 text-amber-800"
                      }`}>
                        {p.status}
                      </span>
                      <div className="text-[10px] text-slate-400 mt-0.5">Alçada: {p.role_aprovador_exigido}</div>
                    </td>
                    <td className="px-4 py-2.5 text-right whitespace-nowrap">
                      {p.status === "AGUARDANDO_APROVACAO" && (
                        <div className="inline-flex items-center gap-1">
                          <button type="button" onClick={() => aprovarMut.mutate(p.id)} className="inline-flex items-center gap-1 px-2 py-1 rounded bg-emerald-600 hover:bg-emerald-700 text-white text-[10px] font-semibold cursor-pointer">
                            <CheckCircle2 className="w-3 h-3" /> Aprovar
                          </button>
                          <button type="button" onClick={() => reprovarMut.mutate(p.id)} className="inline-flex items-center gap-1 px-2 py-1 rounded bg-red-50 hover:bg-red-100 text-red-700 text-[10px] font-semibold cursor-pointer">
                            <XCircle className="w-3 h-3" /> Reprovar
                          </button>
                        </div>
                      )}
                      {p.status === "APROVADO" && (
                        <button
                          type="button"
                          onClick={() => {
                            setFaturando(p);
                            setNfVal(p.valor_previsto.toFixed(2));
                            setNfVenc(p.dt_prevista_entrega ? p.dt_prevista_entrega.slice(0, 10) : todayISO());
                          }}
                          className="inline-flex items-center gap-1 px-2.5 py-1 rounded bg-indigo-600 hover:bg-indigo-700 text-white text-[10px] font-semibold cursor-pointer"
                        >
                          <Receipt className="w-3 h-3" /> Faturar (3-Way Match)
                        </button>
                      )}
                      {p.status === "FATURADO" && (
                        <span className="text-[10px] text-indigo-700 font-semibold">
                          Lançado no CP {p.dt_prevista_entrega ? `• ${formatDateBR(p.dt_prevista_entrega)}` : ""}
                        </span>
                      )}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </div>
      )}

      {tab === "ALCADAS" && (
        <div className="space-y-4">
          <form
            onSubmit={(e) => {
              e.preventDefault();
              criarAlcMut.mutate({
                centro_custo_id: alcCcId || null,
                valor_min: Number(alcMin.replace(",", ".")) || 0,
                valor_max: alcMax.trim() ? Number(alcMax.replace(",", ".")) : null,
                role_aprovador: alcRole,
                descricao: alcDesc.trim(),
              });
            }}
            className="bg-white rounded-xl border border-slate-200 p-4 shadow-xs grid grid-cols-1 sm:grid-cols-6 gap-2.5 items-end"
          >
            <select value={alcCcId} onChange={(e) => setAlcCcId(e.target.value)} className="rounded-lg border border-slate-300 bg-white px-3 py-2 text-xs">
              <option value="">Global (Todos os CCs)</option>
              {ccustos.map((c) => (
                <option key={c.id} value={c.id}>{c.nome}</option>
              ))}
            </select>
            <input type="text" value={alcMin} onChange={(e) => setAlcMin(e.target.value)} placeholder="Valor Mín (R$)" className="rounded-lg border border-slate-300 px-3 py-2 text-xs" />
            <input type="text" value={alcMax} onChange={(e) => setAlcMax(e.target.value)} placeholder="Valor Máx (vazio=sem teto)" className="rounded-lg border border-slate-300 px-3 py-2 text-xs" />
            <select value={alcRole} onChange={(e) => setAlcRole(e.target.value)} className="rounded-lg border border-slate-300 bg-white px-3 py-2 text-xs">
              <option value="FINANCEIRO">Financeiro</option>
              <option value="DIRETOR_APROVADOR">Diretor Aprovador</option>
              <option value="OWNER">Owner (Sócio)</option>
            </select>
            <input type="text" value={alcDesc} onChange={(e) => setAlcDesc(e.target.value)} placeholder="Descrição da regra" className="rounded-lg border border-slate-300 px-3 py-2 text-xs" />
            <button type="submit" disabled={criarAlcMut.isPending} className="inline-flex items-center justify-center gap-1 bg-emerald-600 hover:bg-emerald-700 text-white font-semibold text-xs py-2 px-3 rounded-lg cursor-pointer">
              <Plus className="w-3.5 h-3.5" />
              Salvar Regra
            </button>
          </form>

          <div className="bg-white rounded-xl border border-slate-200 shadow-xs overflow-hidden">
            <table className="w-full text-left border-collapse text-xs">
              <thead>
                <tr className="bg-slate-50 border-b border-slate-200 text-[11px] uppercase text-slate-500">
                  <th className="px-4 py-2.5">Centro de Custo</th>
                  <th className="px-4 py-2.5">Faixa de Valor</th>
                  <th className="px-4 py-2.5">Aprovador Exigido</th>
                  <th className="px-4 py-2.5">Descrição</th>
                  <th className="px-4 py-2.5 text-right">Ações</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-slate-100">
                {alcadas.map((r) => (
                  <tr key={r.id}>
                    <td className="px-4 py-2.5 font-semibold text-slate-900">{r.centro_custo_nome}</td>
                    <td className="px-4 py-2.5 tabular-nums">
                      {formatBRL(r.valor_min)} até {r.valor_max != null ? formatBRL(r.valor_max) : "Sem teto"}
                    </td>
                    <td className="px-4 py-2.5">
                      <span className="rounded bg-indigo-50 text-indigo-700 px-2 py-0.5 font-semibold">{r.role_aprovador}</span>
                    </td>
                    <td className="px-4 py-2.5 text-slate-600">{r.descricao || "—"}</td>
                    <td className="px-4 py-2.5 text-right">
                      <button type="button" onClick={() => delAlcMut.mutate(r.id)} className="p-1.5 rounded text-red-600 hover:bg-red-50 cursor-pointer">
                        <Trash2 className="w-3.5 h-3.5" />
                      </button>
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </div>
      )}
    </div>
  );
}
