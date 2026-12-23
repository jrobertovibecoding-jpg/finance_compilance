import { useState } from "react";
import {
  AlertTriangle,
  ArrowLeftRight,
  CheckCircle2,
  Landmark,
  RefreshCw,
  X,
} from "lucide-react";
import type { ConciliarOfxReceberResponse } from "../lib/api";
import { formatBRL, formatDateBR } from "../lib/format";

interface Props {
  open: boolean;
  loading: boolean;
  confirmando: boolean;
  dados: ConciliarOfxReceberResponse | null;
  erro: string | null;
  onClose: () => void;
  onAtualizar: () => void;
  onConfirmar: () => void;
}

type AbaModal = "BATIMENTOS" | "OFX_PENDENTES" | "REPASSES_PAGARME";

export function ConciliacaoReceberModal({
  open,
  loading,
  confirmando,
  dados,
  erro,
  onClose,
  onAtualizar,
  onConfirmar,
}: Props) {
  const [aba, setAba] = useState<AbaModal>("BATIMENTOS");

  if (!open) return null;

  const tedsPagarme = dados?.pagarme?.detalhes || [];
  const lotes = dados?.lotes_conciliados || [];
  const matches1x1 = dados?.matches || [];
  const divergencias = dados?.divergencias_lote || [];
  const creditosPendentes = dados?.creditos_ofx_pendentes || [];
  const transfersLista = dados?.pagarme?.transfers_lista || [];

  const totalItensMatch = tedsPagarme.length + lotes.length + matches1x1.length;
  const totalValorMatch = Number(dados?.total_conciliado || 0);
  const jaAplicado = Boolean(dados?.aplicado);

  return (
    <div className="fixed inset-0 z-50 flex items-center justify-center bg-slate-900/50 backdrop-blur-[1px] p-4">
      <div className="bg-white rounded-2xl border border-slate-200 shadow-2xl w-full max-w-5xl max-h-[90vh] flex flex-col overflow-hidden">
        {/* Header */}
        <div className="px-5 py-4 border-b border-slate-200 flex items-center justify-between bg-slate-50/70">
          <div className="flex items-center gap-2.5">
            <div className="w-9 h-9 rounded-xl bg-emerald-100 text-emerald-700 flex items-center justify-center">
              <Landmark className="w-4 h-4" />
            </div>
            <div>
              <h3 className="text-sm font-bold text-slate-900">
                Espelho de Conciliação Bancária (OFX × Adquirentes)
              </h3>
              <p className="text-[11px] text-slate-500">
                Confira lado a lado os créditos do extrato Itaú (OFX) com Pagar.me, Getnet, Rede e PIX antes de confirmar.
              </p>
            </div>
          </div>
          <button
            type="button"
            onClick={onClose}
            className="p-1.5 rounded-lg text-slate-400 hover:text-slate-700 hover:bg-slate-200/60 cursor-pointer"
          >
            <X className="w-4 h-4" />
          </button>
        </div>

        {/* KPI Strip */}
        <div className="px-5 py-3 bg-white border-b border-slate-100 grid grid-cols-1 sm:grid-cols-3 gap-3">
          <div className="rounded-xl border border-emerald-200 bg-emerald-50/60 px-3.5 py-2.5">
            <div className="text-[10px] font-bold uppercase text-emerald-700">
              {jaAplicado ? "Conciliados Agora" : "Prontos para Conciliar"}
            </div>
            <div className="text-base font-extrabold text-emerald-900 tabular-nums mt-0.5">
              {totalItensMatch} batimento(s) • {formatBRL(totalValorMatch)}
            </div>
            <div className="text-[10px] text-emerald-700/80">
              {tedsPagarme.length} TED(s) Pagar.me • {lotes.length} lote(s) Getnet/Rede • {matches1x1.length} avulso(s)
            </div>
          </div>

          <div className="rounded-xl border border-slate-200 bg-slate-50/70 px-3.5 py-2.5">
            <div className="text-[10px] font-bold uppercase text-slate-500">Créditos Pendentes no OFX</div>
            <div className="text-base font-extrabold text-slate-900 tabular-nums mt-0.5">
              {creditosPendentes.length} lançamento(s)
            </div>
            <div className="text-[10px] text-slate-500">
              {formatBRL(creditosPendentes.reduce((acc, c) => acc + Number(c.valor || 0), 0))} aguardando vínculo
            </div>
          </div>

          <div className="rounded-xl border border-blue-200 bg-blue-50/50 px-3.5 py-2.5">
            <div className="text-[10px] font-bold uppercase text-blue-700">Repasses Pagar.me (45d)</div>
            <div className="text-base font-extrabold text-blue-950 tabular-nums mt-0.5">
              {dados?.pagarme?.ativo ? `${dados.pagarme.transfers_lidas} transferência(s)` : "Não conectado"}
            </div>
            <div className="text-[10px] text-blue-700/80">
              {dados?.pagarme?.ativo
                ? dados.pagarme.erro
                  ? `Erro: ${dados.pagarme.erro}`
                  : `${tedsPagarme.length} bateu(ram) com TED 197 no OFX`
                : "Conecte em Configurações → Integrações"}
            </div>
          </div>
        </div>

        {/* Abas */}
        <div className="px-5 pt-3 border-b border-slate-200 flex flex-wrap gap-1.5 bg-white">
          <button
            type="button"
            onClick={() => setAba("BATIMENTOS")}
            className={`px-3 py-2 text-xs font-semibold rounded-t-lg border-b-2 transition-colors cursor-pointer ${
              aba === "BATIMENTOS"
                ? "border-emerald-600 text-emerald-700 bg-emerald-50/50"
                : "border-transparent text-slate-500 hover:text-slate-800"
            }`}
          >
            Prontos para Conciliar ({totalItensMatch})
          </button>
          <button
            type="button"
            onClick={() => setAba("OFX_PENDENTES")}
            className={`px-3 py-2 text-xs font-semibold rounded-t-lg border-b-2 transition-colors cursor-pointer ${
              aba === "OFX_PENDENTES"
                ? "border-emerald-600 text-emerald-700 bg-emerald-50/50"
                : "border-transparent text-slate-500 hover:text-slate-800"
            }`}
          >
            Créditos no OFX Pendentes ({creditosPendentes.length})
          </button>
          <button
            type="button"
            onClick={() => setAba("REPASSES_PAGARME")}
            className={`px-3 py-2 text-xs font-semibold rounded-t-lg border-b-2 transition-colors cursor-pointer ${
              aba === "REPASSES_PAGARME"
                ? "border-emerald-600 text-emerald-700 bg-emerald-50/50"
                : "border-transparent text-slate-500 hover:text-slate-800"
            }`}
          >
            Repasses Pagar.me ({transfersLista.length})
          </button>
        </div>

        {/* Body */}
        <div className="flex-1 overflow-y-auto p-5 space-y-4 bg-slate-50/40">
          {erro && (
            <div className="rounded-xl border border-red-200 bg-red-50 px-4 py-3 text-xs text-red-700 font-medium">
              {erro}
            </div>
          )}

          {loading ? (
            <div className="py-12 text-center text-xs text-slate-500 flex flex-col items-center gap-2">
              <RefreshCw className="w-5 h-5 animate-spin text-emerald-600" />
              <span>Cruzando extrato bancário OFX com Getnet, Rede, PIX e transferências Pagar.me...</span>
            </div>
          ) : aba === "BATIMENTOS" ? (
            <>
              {jaAplicado && totalItensMatch > 0 && (
                <div className="rounded-xl border border-emerald-200 bg-emerald-50 px-4 py-3 text-xs text-emerald-800 font-semibold flex items-center gap-2">
                  <CheckCircle2 className="w-4 h-4 shrink-0 text-emerald-600" />
                  <span>
                    Conciliação gravada com sucesso! Todos os recebíveis abaixo receberam o selo de referência OFX na tabela.
                  </span>
                </div>
              )}

              {totalItensMatch === 0 ? (
                <div className="rounded-xl border border-slate-200 bg-white p-8 text-center space-y-2">
                  <ArrowLeftRight className="w-7 h-7 text-slate-300 mx-auto" />
                  <p className="text-sm font-semibold text-slate-700">
                    Nenhum batimento encontrado nesta janela (±3 dias / R$ 1,00)
                  </p>
                  <p className="text-xs text-slate-500 max-w-lg mx-auto">
                    {creditosPendentes.length === 0
                      ? "Não há créditos pendentes no extrato OFX. Vá em Bancos & Extrato e importe o arquivo .OFX do Itaú para carregar os depósitos (TED 197.BOAH, GETNET, REDE, PIX)."
                      : `Existem ${creditosPendentes.length} crédito(s) no OFX e ${transfersLista.length} repasse(s) Pagar.me — clique nas outras abas acima para comparar datas e valores lado a lado.`}
                  </p>
                </div>
              ) : (
                <div className="bg-white rounded-xl border border-slate-200 overflow-hidden">
                  <table className="w-full text-left border-collapse text-xs">
                    <thead>
                      <tr className="bg-slate-900 text-white text-[10px] uppercase">
                        <th className="px-3.5 py-2.5">Extrato Bancário (OFX)</th>
                        <th className="px-3.5 py-2.5 text-right">Valor OFX</th>
                        <th className="px-2 py-2.5 text-center">↔</th>
                        <th className="px-3.5 py-2.5">Repasse / Lote Adquirente</th>
                        <th className="px-3.5 py-2.5 text-right">Valor Esperado</th>
                        <th className="px-3.5 py-2.5 text-right">Dif.</th>
                      </tr>
                    </thead>
                    <tbody className="divide-y divide-slate-100">
                      {tedsPagarme.map((t, i) => (
                        <tr key={`pg-${t.transfer_id}-${i}`} className="hover:bg-emerald-50/40">
                          <td className="px-3.5 py-2.5">
                            <div className="font-semibold text-slate-900">{t.memo_extrato || "TED 197.BOAH"}</div>
                            <div className="text-[11px] text-slate-500 tabular-nums">{formatDateBR(t.data_extrato)}</div>
                          </td>
                          <td className="px-3.5 py-2.5 text-right font-bold text-emerald-700 tabular-nums whitespace-nowrap">
                            {formatBRL(t.valor_extrato)}
                          </td>
                          <td className="px-2 py-2.5 text-center text-emerald-600 font-bold">↔</td>
                          <td className="px-3.5 py-2.5">
                            <div className="flex items-center gap-1.5">
                              <span className="rounded bg-emerald-100 text-emerald-800 px-1.5 py-0.5 text-[10px] font-bold">
                                PAGAR.ME TED
                              </span>
                              <span className="font-mono text-[11px] text-slate-700">#{t.transfer_id.slice(-8)}</span>
                            </div>
                            <div className="text-[11px] text-slate-500">
                              Repasse {formatDateBR(t.data_transfer)}
                              {t.payables_baixados > 0 ? ` • ${t.payables_baixados} venda(s) baixada(s)` : " • carimba referência OFX"}
                            </div>
                          </td>
                          <td className="px-3.5 py-2.5 text-right font-semibold text-slate-800 tabular-nums whitespace-nowrap">
                            {formatBRL(t.valor_liquido ?? t.valor_transfer)}
                          </td>
                          <td className="px-3.5 py-2.5 text-right tabular-nums whitespace-nowrap text-slate-600">
                            {formatBRL(t.diferenca ?? 0)}
                          </td>
                        </tr>
                      ))}

                      {lotes.map((l, i) => (
                        <tr key={`lote-${l.extrato_id || i}`} className="hover:bg-emerald-50/40">
                          <td className="px-3.5 py-2.5">
                            <div className="font-semibold text-slate-900">{l.memo_extrato}</div>
                            <div className="text-[11px] text-slate-500 tabular-nums">{formatDateBR(l.data_extrato)}</div>
                          </td>
                          <td className="px-3.5 py-2.5 text-right font-bold text-emerald-700 tabular-nums whitespace-nowrap">
                            {formatBRL(l.valor_extrato)}
                          </td>
                          <td className="px-2 py-2.5 text-center text-emerald-600 font-bold">↔</td>
                          <td className="px-3.5 py-2.5">
                            <div className="flex items-center gap-1.5">
                              <span className="rounded bg-blue-100 text-blue-800 px-1.5 py-0.5 text-[10px] font-bold">
                                {l.adquirente} {l.bandeira}
                              </span>
                              <span className="text-[11px] font-semibold text-slate-700">
                                Lote N→1 ({l.qtd_vendas} vendas)
                              </span>
                            </div>
                            <div className="text-[11px] text-slate-500">
                              {l.modalidade || "CARTÃO"} {l.ec ? `• EC ${l.ec}` : ""}
                            </div>
                          </td>
                          <td className="px-3.5 py-2.5 text-right font-semibold text-slate-800 tabular-nums whitespace-nowrap">
                            {formatBRL(l.soma_vendas ?? l.valor_extrato)}
                          </td>
                          <td className="px-3.5 py-2.5 text-right tabular-nums whitespace-nowrap text-slate-600">
                            {formatBRL(l.diferenca ?? 0)}
                          </td>
                        </tr>
                      ))}

                      {matches1x1.map((m, i) => (
                        <tr key={`m1-${m.titulo_id}-${i}`} className="hover:bg-emerald-50/40">
                          <td className="px-3.5 py-2.5">
                            <div className="font-semibold text-slate-900">{m.memo_extrato || "Crédito OFX"}</div>
                            <div className="text-[11px] text-slate-500 tabular-nums">{formatDateBR(m.data_extrato || "")}</div>
                          </td>
                          <td className="px-3.5 py-2.5 text-right font-bold text-emerald-700 tabular-nums whitespace-nowrap">
                            {formatBRL(m.valor_extrato ?? m.valor_liquido ?? 0)}
                          </td>
                          <td className="px-2 py-2.5 text-center text-emerald-600 font-bold">↔</td>
                          <td className="px-3.5 py-2.5">
                            <div className="font-semibold text-slate-800">{m.cliente_nome || "Recebível 1→1"}</div>
                            <div className="text-[11px] text-slate-500 font-mono">{m.numero_documento || m.titulo_id.slice(0, 8)}</div>
                          </td>
                          <td className="px-3.5 py-2.5 text-right font-semibold text-slate-800 tabular-nums whitespace-nowrap">
                            {formatBRL(m.valor_titulo ?? m.valor_liquido ?? 0)}
                          </td>
                          <td className="px-3.5 py-2.5 text-right tabular-nums whitespace-nowrap text-slate-600">
                            {formatBRL(Number(m.valor_extrato ?? 0) - Number(m.valor_titulo ?? m.valor_liquido ?? 0))}
                          </td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </div>
              )}

              {divergencias.length > 0 && (
                <div className="rounded-xl border border-amber-200 bg-amber-50/70 p-4 space-y-2">
                  <div className="flex items-center gap-1.5 text-xs font-bold text-amber-900">
                    <AlertTriangle className="w-4 h-4 text-amber-600" />
                    <span>{divergencias.length} lote(s) Getnet/Rede com diferença de valor</span>
                  </div>
                  <div className="space-y-1 text-[11px] text-amber-900">
                    {divergencias.map((d, idx) => (
                      <div key={idx} className="flex justify-between gap-3 border-t border-amber-200/60 pt-1">
                        <span>
                          <strong>{formatDateBR(d.data_extrato)}</strong> • {d.memo_extrato} ({d.qtd_vendas} vendas)
                        </span>
                        <span className="tabular-nums font-semibold">
                          OFX {formatBRL(d.valor_extrato)} × Vendas {formatBRL(d.soma_vendas)} (dif. {formatBRL(d.diferenca)})
                        </span>
                      </div>
                    ))}
                  </div>
                </div>
              )}
            </>
          ) : aba === "OFX_PENDENTES" ? (
            creditosPendentes.length === 0 ? (
              <div className="rounded-xl border border-slate-200 bg-white p-8 text-center text-xs text-slate-500">
                Nenhum crédito pendente encontrado no extrato OFX. Importe o arquivo <strong>.OFX</strong> da conta Itaú em{" "}
                <strong>Bancos & Extrato</strong>.
              </div>
            ) : (
              <div className="bg-white rounded-xl border border-slate-200 overflow-hidden">
                <table className="w-full text-left border-collapse text-xs">
                  <thead>
                    <tr className="bg-slate-100 border-b border-slate-200 text-[10px] uppercase text-slate-600">
                      <th className="px-3.5 py-2.5">Data</th>
                      <th className="px-3.5 py-2.5">Histórico do Banco (OFX)</th>
                      <th className="px-3.5 py-2.5">Classificação</th>
                      <th className="px-3.5 py-2.5 text-right">Valor Crédito (R$)</th>
                    </tr>
                  </thead>
                  <tbody className="divide-y divide-slate-100">
                    {creditosPendentes.map((c) => (
                      <tr key={c.id} className="hover:bg-slate-50">
                        <td className="px-3.5 py-2 tabular-nums whitespace-nowrap text-slate-700">
                          {formatDateBR(c.data_movimento)}
                        </td>
                        <td className="px-3.5 py-2 font-medium text-slate-900">{c.memo || "—"}</td>
                        <td className="px-3.5 py-2">
                          {c.intercompany ? (
                            <span className="rounded-full bg-slate-100 text-slate-600 border border-slate-200 px-2 py-0.5 text-[10px] font-semibold">
                              Intercompany (ignorado)
                            </span>
                          ) : c.adquirente_detectado ? (
                            <span className="rounded-full bg-blue-50 text-blue-700 border border-blue-200 px-2 py-0.5 text-[10px] font-semibold">
                              {c.adquirente_detectado}
                            </span>
                          ) : (
                            <span className="text-[11px] text-slate-400">Crédito geral</span>
                          )}
                        </td>
                        <td className="px-3.5 py-2 text-right font-bold text-emerald-700 tabular-nums whitespace-nowrap">
                          {formatBRL(c.valor)}
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            )
          ) : transfersLista.length === 0 ? (
            <div className="rounded-xl border border-slate-200 bg-white p-8 text-center text-xs text-slate-500">
              Nenhuma transferência Pagar.me encontrada nos últimos 45 dias.
            </div>
          ) : (
            <div className="bg-white rounded-xl border border-slate-200 overflow-hidden">
              <table className="w-full text-left border-collapse text-xs">
                <thead>
                  <tr className="bg-slate-100 border-b border-slate-200 text-[10px] uppercase text-slate-600">
                    <th className="px-3.5 py-2.5">Data Repasse</th>
                    <th className="px-3.5 py-2.5">ID Transfer</th>
                    <th className="px-3.5 py-2.5 text-right">Valor Bruto</th>
                    <th className="px-3.5 py-2.5 text-right">Valor Líquido</th>
                    <th className="px-3.5 py-2.5">Depósito OFX</th>
                    <th className="px-3.5 py-2.5 text-center">Status</th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-slate-100">
                  {transfersLista.map((tr) => {
                    const ok = tr.status_ofx === "CONCILIADO";
                    return (
                      <tr key={tr.transfer_id} className={ok ? "bg-emerald-50/30" : "hover:bg-slate-50"}>
                        <td className="px-3.5 py-2 tabular-nums whitespace-nowrap font-medium text-slate-800">
                          {formatDateBR(tr.data_transfer)}
                        </td>
                        <td className="px-3.5 py-2 font-mono text-[11px] text-slate-600">#{tr.transfer_id}</td>
                        <td className="px-3.5 py-2 text-right tabular-nums text-slate-700">{formatBRL(tr.valor_bruto)}</td>
                        <td className="px-3.5 py-2 text-right font-bold tabular-nums text-slate-900">
                          {formatBRL(tr.valor_liquido)}
                        </td>
                        <td className="px-3.5 py-2 text-[11px] text-slate-600">
                          {ok
                            ? `${formatDateBR(tr.data_extrato || "")} • ${tr.memo_extrato || "TED 197"} (${formatBRL(Number(tr.valor_extrato || 0))})`
                            : "—"}
                        </td>
                        <td className="px-3.5 py-2 text-center">
                          <span
                            className={`inline-flex rounded-full px-2 py-0.5 text-[10px] font-bold border ${
                              ok
                                ? "bg-emerald-50 border-emerald-200 text-emerald-700"
                                : "bg-amber-50 border-amber-200 text-amber-800"
                            }`}
                          >
                            {ok ? "BATEU NO OFX" : "AGUARDANDO OFX"}
                          </span>
                        </td>
                      </tr>
                    );
                  })}
                </tbody>
              </table>
            </div>
          )}
        </div>

        {/* Footer */}
        <div className="px-5 py-3.5 border-t border-slate-200 bg-white flex flex-wrap items-center justify-between gap-2">
          <button
            type="button"
            disabled={loading || confirmando}
            onClick={onAtualizar}
            className="inline-flex items-center gap-1.5 px-3 py-2 rounded-lg border border-slate-200 bg-white hover:bg-slate-50 text-slate-700 text-xs font-semibold cursor-pointer disabled:opacity-50"
          >
            <RefreshCw className={`w-3.5 h-3.5 ${loading ? "animate-spin" : ""}`} />
            <span>Atualizar Prévia</span>
          </button>

          <div className="flex items-center gap-2">
            <button
              type="button"
              onClick={onClose}
              className="px-4 py-2 rounded-lg border border-slate-200 text-slate-700 hover:bg-slate-50 text-xs font-semibold cursor-pointer"
            >
              Fechar
            </button>
            {!jaAplicado && totalItensMatch > 0 && (
              <button
                type="button"
                disabled={confirmando || loading}
                onClick={onConfirmar}
                className="inline-flex items-center gap-1.5 px-4 py-2 rounded-lg bg-emerald-600 hover:bg-emerald-700 text-white text-xs font-bold shadow-xs cursor-pointer disabled:opacity-50"
              >
                <CheckCircle2 className="w-3.5 h-3.5" />
                <span>
                  {confirmando
                    ? "Conciliando..."
                    : `Confirmar Conciliação (${totalItensMatch} • ${formatBRL(totalValorMatch)})`}
                </span>
              </button>
            )}
          </div>
        </div>
      </div>
    </div>
  );
}
