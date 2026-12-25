import { useState, type FormEvent } from "react";
import { useQuery } from "@tanstack/react-query";
import { Banknote, CheckCircle2, CreditCard, QrCode, Store, X } from "lucide-react";
import { fecharCaixaDoDia, fetchCentrosCusto } from "../lib/api";
import { formatBRL, todayISO } from "../lib/format";

interface Props {
  open: boolean;
  tenantId: string;
  onClose: () => void;
  onSaved: (msg: string) => void;
}

function parseMoney(raw: string): number {
  const s = (raw || "").trim().replace(/\s+/g, "").replace(/\./g, "").replace(",", ".");
  const n = Number(s);
  return Number.isFinite(n) && n > 0 ? n : 0;
}

export function FechamentoCaixaModal({ open, tenantId, onClose, onSaved }: Props) {
  const [dataCaixa, setDataCaixa] = useState(todayISO());
  const [dinheiro, setDinheiro] = useState("");
  const [pix, setPix] = useState("");
  const [debito, setDebito] = useState("");
  const [credito, setCredito] = useState("");
  const [taxaDeb, setTaxaDeb] = useState("1,49");
  const [taxaCred, setTaxaCred] = useState("3,49");
  const [mostrarSangria, setMostrarSangria] = useState(false);
  const [sangria, setSangria] = useState("");
  const [sangriaDesc, setSangriaDesc] = useState("");
  const [ccId, setCcId] = useState("");
  const [obs, setObs] = useState("");
  const [salvando, setSalvando] = useState(false);
  const [erro, setErro] = useState<string | null>(null);

  const { data: centrosCusto = [] } = useQuery({
    queryKey: ["centros-custo", tenantId],
    queryFn: fetchCentrosCusto,
    enabled: open,
    staleTime: 120_000,
  });

  if (!open) return null;

  const vDin = parseMoney(dinheiro);
  const vPix = parseMoney(pix);
  const vDeb = parseMoney(debito);
  const vCred = parseMoney(credito);
  const vSang = parseMoney(sangria);
  const tDebPct = Number(taxaDeb.replace(",", ".")) || 0;
  const tCredPct = Number(taxaCred.replace(",", ".")) || 0;

  const totalBruto = vDin + vPix + vDeb + vCred;
  const taxasEst = (vDeb * tDebPct) / 100 + (vCred * tCredPct) / 100;
  const totalLiquido = Math.max(0, totalBruto - taxasEst);
  const saldoDia = totalLiquido - vSang;

  async function handleSubmit(e: FormEvent) {
    e.preventDefault();
    if (totalBruto <= 0 && vSang <= 0) {
      setErro("Informe pelo menos um valor vendido hoje (Dinheiro, PIX ou Cartão).");
      return;
    }
    setSalvando(true);
    setErro(null);
    try {
      const res = await fecharCaixaDoDia({
        data_caixa: dataCaixa || todayISO(),
        dinheiro: vDin,
        pix: vPix,
        cartao_debito: vDeb,
        cartao_credito: vCred,
        taxa_debito_pct: tDebPct,
        taxa_credito_pct: tCredPct,
        sangria: vSang,
        sangria_descricao: sangriaDesc.trim(),
        centro_custo_id: ccId || undefined,
        observacao: obs.trim(),
      });
      setDinheiro("");
      setPix("");
      setDebito("");
      setCredito("");
      setSangria("");
      setSangriaDesc("");
      setObs("");
      setMostrarSangria(false);
      onSaved(res.mensagem || "Caixa do dia fechado com sucesso!");
      onClose();
    } catch (err) {
      setErro(err instanceof Error ? err.message : "Erro ao fechar caixa do dia.");
    } finally {
      setSalvando(false);
    }
  }

  return (
    <div className="fixed inset-0 z-50 bg-slate-950/60 backdrop-blur-[1px] flex items-center justify-center p-3 sm:p-4">
      <div className="w-full max-w-lg bg-white rounded-2xl shadow-2xl border border-slate-200 overflow-hidden max-h-[92vh] flex flex-col">
        <div className="bg-slate-900 px-5 py-3.5 flex items-center justify-between text-white">
          <div className="flex items-center gap-2.5">
            <div className="w-8 h-8 rounded-lg bg-emerald-600/20 border border-emerald-500/40 text-emerald-300 flex items-center justify-center">
              <Store className="w-4 h-4" />
            </div>
            <div>
              <h3 className="text-sm font-bold">Fechamento de Caixa do Dia</h3>
              <p className="text-[11px] text-slate-400">Lance as vendas do balcão em 30 segundos — atualiza Caixa e Lucro</p>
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

        <form onSubmit={handleSubmit} className="p-5 space-y-4 overflow-y-auto">
          {erro && (
            <div className="rounded-xl bg-red-50 border border-red-200 px-3.5 py-2.5 text-xs font-semibold text-red-700">
              {erro}
            </div>
          )}

          <div className="grid grid-cols-1 sm:grid-cols-2 gap-3">
            <div>
              <label className="block text-[11px] font-semibold uppercase text-slate-600 mb-1">Data do Caixa</label>
              <input
                type="date"
                value={dataCaixa}
                onChange={(e) => setDataCaixa(e.target.value)}
                required
                className="w-full rounded-lg border border-slate-300 px-3 py-2 text-xs font-semibold"
              />
            </div>
            <div>
              <label className="block text-[11px] font-semibold uppercase text-slate-600 mb-1">Loja / Unidade</label>
              <select
                value={ccId}
                onChange={(e) => setCcId(e.target.value)}
                className="w-full rounded-lg border border-slate-300 bg-white px-3 py-2 text-xs"
              >
                <option value="">Loja Principal / Geral</option>
                {centrosCusto.map((c) => (
                  <option key={c.id} value={c.id}>
                    {c.codigo ? `${c.codigo} — ${c.nome}` : c.nome}
                  </option>
                ))}
              </select>
            </div>
          </div>

          <div className="grid grid-cols-1 sm:grid-cols-2 gap-3">
            <div className="rounded-xl border border-emerald-200 bg-emerald-50/40 p-3">
              <label className="flex items-center gap-1.5 text-[11px] font-bold uppercase text-emerald-800 mb-1">
                <Banknote className="w-3.5 h-3.5" />
                Dinheiro (Espécie)
              </label>
              <input
                type="text"
                inputMode="decimal"
                value={dinheiro}
                onChange={(e) => setDinheiro(e.target.value)}
                placeholder="0,00"
                className="w-full rounded-lg border border-emerald-300 bg-white px-3 py-2 text-sm font-bold text-slate-900 tabular-nums"
              />
              <div className="text-[10px] text-emerald-700 mt-1">Entra no caixa hoje (D+0)</div>
            </div>

            <div className="rounded-xl border border-teal-200 bg-teal-50/40 p-3">
              <label className="flex items-center gap-1.5 text-[11px] font-bold uppercase text-teal-800 mb-1">
                <QrCode className="w-3.5 h-3.5" />
                PIX Recebido
              </label>
              <input
                type="text"
                inputMode="decimal"
                value={pix}
                onChange={(e) => setPix(e.target.value)}
                placeholder="0,00"
                className="w-full rounded-lg border border-teal-300 bg-white px-3 py-2 text-sm font-bold text-slate-900 tabular-nums"
              />
              <div className="text-[10px] text-teal-700 mt-1">Entra no banco hoje (D+0)</div>
            </div>

            <div className="rounded-xl border border-blue-200 bg-blue-50/40 p-3">
              <label className="flex items-center gap-1.5 text-[11px] font-bold uppercase text-blue-800 mb-1">
                <CreditCard className="w-3.5 h-3.5" />
                Cartão Débito
              </label>
              <input
                type="text"
                inputMode="decimal"
                value={debito}
                onChange={(e) => setDebito(e.target.value)}
                placeholder="0,00"
                className="w-full rounded-lg border border-blue-300 bg-white px-3 py-2 text-sm font-bold text-slate-900 tabular-nums"
              />
              <div className="flex items-center justify-between text-[10px] text-blue-700 mt-1">
                <span>Cai em D+1 • Taxa %:</span>
                <input
                  type="text"
                  value={taxaDeb}
                  onChange={(e) => setTaxaDeb(e.target.value)}
                  className="w-12 rounded border border-blue-200 bg-white px-1 py-0.5 text-right text-[10px] font-bold"
                />
              </div>
            </div>

            <div className="rounded-xl border border-indigo-200 bg-indigo-50/40 p-3">
              <label className="flex items-center gap-1.5 text-[11px] font-bold uppercase text-indigo-800 mb-1">
                <CreditCard className="w-3.5 h-3.5" />
                Cartão Crédito
              </label>
              <input
                type="text"
                inputMode="decimal"
                value={credito}
                onChange={(e) => setCredito(e.target.value)}
                placeholder="0,00"
                className="w-full rounded-lg border border-indigo-300 bg-white px-3 py-2 text-sm font-bold text-slate-900 tabular-nums"
              />
              <div className="flex items-center justify-between text-[10px] text-indigo-700 mt-1">
                <span>Prev. D+30 • Taxa %:</span>
                <input
                  type="text"
                  value={taxaCred}
                  onChange={(e) => setTaxaCred(e.target.value)}
                  className="w-12 rounded border border-indigo-200 bg-white px-1 py-0.5 text-right text-[10px] font-bold"
                />
              </div>
            </div>
          </div>

          <div className="pt-1">
            <button
              type="button"
              onClick={() => setMostrarSangria((v) => !v)}
              className="text-xs font-semibold text-slate-600 hover:text-emerald-700 underline cursor-pointer"
            >
              {mostrarSangria ? "Ocultar sangria / retirada de caixa" : "+ Registrar sangria / gasto pago direto do caixa (motoboy, troco...)"}
            </button>

            {mostrarSangria && (
              <div className="mt-2 grid grid-cols-1 sm:grid-cols-2 gap-2.5 p-3 rounded-xl bg-rose-50/60 border border-rose-200">
                <div>
                  <label className="block text-[10px] font-bold uppercase text-rose-700 mb-1">Valor Retirado (R$)</label>
                  <input
                    type="text"
                    inputMode="decimal"
                    value={sangria}
                    onChange={(e) => setSangria(e.target.value)}
                    placeholder="0,00"
                    className="w-full rounded-lg border border-rose-300 bg-white px-2.5 py-1.5 text-xs font-bold"
                  />
                </div>
                <div>
                  <label className="block text-[10px] font-bold uppercase text-rose-700 mb-1">Motivo da Retirada</label>
                  <input
                    type="text"
                    value={sangriaDesc}
                    onChange={(e) => setSangriaDesc(e.target.value)}
                    placeholder="Ex: Pagamento motoboy / gelo"
                    className="w-full rounded-lg border border-rose-300 bg-white px-2.5 py-1.5 text-xs"
                  />
                </div>
              </div>
            )}
          </div>

          <div>
            <label className="block text-[11px] font-semibold uppercase text-slate-600 mb-1">Observação (opcional)</label>
            <input
              type="text"
              value={obs}
              onChange={(e) => setObs(e.target.value)}
              placeholder="Ex: Movimento de sábado, fechamento turno noite"
              className="w-full rounded-lg border border-slate-300 px-3 py-1.5 text-xs"
            />
          </div>

          {/* Resumo ao vivo */}
          <div className="rounded-xl bg-slate-900 text-white p-3.5 flex flex-wrap items-center justify-between gap-2">
            <div>
              <div className="text-[10px] uppercase text-slate-400 font-semibold">Total Vendido Hoje</div>
              <div className="text-lg font-extrabold tabular-nums">{formatBRL(totalBruto)}</div>
              {taxasEst > 0 && (
                <div className="text-[10px] text-rose-300">Taxas est.: -{formatBRL(taxasEst)}</div>
              )}
            </div>
            <div className="text-right">
              <div className="text-[10px] uppercase text-emerald-400 font-semibold">Líquido do Dia</div>
              <div className="text-lg font-extrabold text-emerald-400 tabular-nums">{formatBRL(saldoDia)}</div>
              {vSang > 0 && (
                <div className="text-[10px] text-amber-300">Já descontando sangria (-{formatBRL(vSang)})</div>
              )}
            </div>
          </div>

          <div className="flex justify-end gap-2 pt-1">
            <button
              type="button"
              onClick={onClose}
              className="px-4 py-2 rounded-lg border border-slate-300 text-xs font-semibold text-slate-700 cursor-pointer"
            >
              Cancelar
            </button>
            <button
              type="submit"
              disabled={salvando}
              className="inline-flex items-center gap-1.5 px-5 py-2 rounded-lg bg-emerald-600 hover:bg-emerald-700 disabled:opacity-50 text-white text-xs font-bold shadow-xs cursor-pointer"
            >
              <CheckCircle2 className="w-4 h-4" />
              {salvando ? "Fechando Caixa..." : "Confirmar Fechamento"}
            </button>
          </div>
        </form>
      </div>
    </div>
  );
}
