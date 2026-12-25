import { useState, type FormEvent } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import {
  Activity,
  Ban,
  Building2,
  CalendarPlus,
  CheckCircle2,
  Database,
  DollarSign,
  Plus,
  RefreshCw,
  Shield,
  Users,
  X,
} from "lucide-react";
import {
  atualizarTenantSuperAdmin,
  criarClienteSuperAdmin,
  fetchSuperAdminResumo,
  type SuperAdminTenantItem,
} from "../lib/api";
import { formatBRL, formatDateBR } from "../lib/format";

function formatDateTimeShort(iso: string | null): string {
  if (!iso) return "Nunca acessou";
  const d = new Date(iso);
  if (Number.isNaN(d.getTime())) return iso.slice(0, 10);
  return d.toLocaleString("pt-BR", {
    day: "2-digit",
    month: "2-digit",
    year: "2-digit",
    hour: "2-digit",
    minute: "2-digit",
  });
}

function diasSemAcesso(iso: string | null): number | null {
  if (!iso) return null;
  const d = new Date(iso);
  if (Number.isNaN(d.getTime())) return null;
  return Math.floor((Date.now() - d.getTime()) / (1000 * 60 * 60 * 24));
}

export function SuperAdminView() {
  const queryClient = useQueryClient();
  const [modalNovo, setModalNovo] = useState(false);
  const [msg, setMsg] = useState("");
  const [erro, setErro] = useState("");

  // Form Novo Cliente
  const [nomeEmpresa, setNomeEmpresa] = useState("");
  const [cnpj, setCnpj] = useState("");
  const [adminNome, setAdminNome] = useState("");
  const [adminEmail, setAdminEmail] = useState("");
  const [adminSenha, setAdminSenha] = useState("");
  const [planoNovo, setPlanoNovo] = useState("ESSENCIAL");
  const [segmentoNovo, setSegmentoNovo] = useState("COMERCIO_BAIRRO");
  const [diasTrial, setDiasTrial] = useState("14");

  const { data, isLoading, isFetching, refetch } = useQuery({
    queryKey: ["superadmin-resumo"],
    queryFn: fetchSuperAdminResumo,
    staleTime: 15_000,
  });

  const updateMut = useMutation({
    mutationFn: ({ id, payload }: { id: string; payload: Parameters<typeof atualizarTenantSuperAdmin>[1] }) =>
      atualizarTenantSuperAdmin(id, payload),
    onSuccess: () => {
      setErro("");
      setMsg("Cliente atualizado com sucesso!");
      queryClient.invalidateQueries({ queryKey: ["superadmin-resumo"] });
    },
    onError: (e) => {
      setMsg("");
      setErro(e instanceof Error ? e.message : "Erro ao atualizar cliente.");
    },
  });

  const createMut = useMutation({
    mutationFn: criarClienteSuperAdmin,
    onSuccess: (res) => {
      setErro("");
      setMsg(`Cliente "${res.nome_fantasia}" criado! Login: ${res.admin_email}`);
      setModalNovo(false);
      setNomeEmpresa("");
      setCnpj("");
      setAdminNome("");
      setAdminEmail("");
      setAdminSenha("");
      queryClient.invalidateQueries({ queryKey: ["superadmin-resumo"] });
    },
    onError: (e) => {
      setMsg("");
      setErro(e instanceof Error ? e.message : "Erro ao criar cliente.");
    },
  });

  function handleCriar(e: FormEvent) {
    e.preventDefault();
    setErro("");
    createMut.mutate({
      nome_empresa: nomeEmpresa.trim(),
      cnpj: cnpj.trim(),
      admin_nome: adminNome.trim(),
      admin_email: adminEmail.trim(),
      admin_senha: adminSenha,
      plano: planoNovo,
      segmento_template: segmentoNovo,
      dias_trial: Number(diasTrial) || 0,
    });
  }

  function renderStatusBadge(st: string) {
    const up = (st || "").toUpperCase();
    if (up === "ACTIVE") {
      return (
        <span className="inline-flex items-center gap-1 rounded-full bg-emerald-50 border border-emerald-200 px-2 py-0.5 text-[10px] font-bold text-emerald-700">
          <CheckCircle2 className="w-3 h-3" /> ATIVO
        </span>
      );
    }
    if (up === "TRIAL") {
      return (
        <span className="inline-flex items-center rounded-full bg-amber-50 border border-amber-200 px-2 py-0.5 text-[10px] font-bold text-amber-800">
          TRIAL
        </span>
      );
    }
    if (up === "SUSPENDED") {
      return (
        <span className="inline-flex items-center gap-1 rounded-full bg-red-50 border border-red-200 px-2 py-0.5 text-[10px] font-bold text-red-700">
          <Ban className="w-3 h-3" /> SUSPENSO
        </span>
      );
    }
    return (
      <span className="inline-flex items-center rounded-full bg-orange-50 border border-orange-200 px-2 py-0.5 text-[10px] font-bold text-orange-800">
        {up}
      </span>
    );
  }

  if (isLoading) {
    return (
      <div className="bg-white rounded-xl border border-slate-200 p-10 text-center text-sm text-slate-500">
        Carregando Retaguarda Brocollis...
      </div>
    );
  }

  const saude = data?.saude;
  const kpis = data?.kpis;
  const tenants: SuperAdminTenantItem[] = data?.tenants || [];
  const eventos = data?.eventos_recentes || [];

  return (
    <div className="space-y-5">
      {/* Barra de Saúde & Ação Principal */}
      <div className="bg-gradient-to-r from-[#06382B] to-slate-900 rounded-2xl p-5 text-white flex flex-wrap items-center justify-between gap-4 shadow-sm">
        <div className="flex items-center gap-3.5">
          <div className="w-11 h-11 rounded-xl bg-emerald-500/20 border border-emerald-400/30 flex items-center justify-center">
            <Shield className="w-5 h-5 text-emerald-300" />
          </div>
          <div>
            <div className="flex items-center gap-2">
              <h2 className="text-base font-extrabold tracking-tight">Retaguarda Brocollis (SuperAdmin)</h2>
              <span
                className={`px-2 py-0.5 rounded-full text-[10px] font-bold ${
                  saude?.db_ok ? "bg-emerald-500/20 text-emerald-300 border border-emerald-400/30" : "bg-red-500/20 text-red-300"
                }`}
              >
                {saude?.status || "ONLINE"}
              </span>
            </div>
            <div className="text-xs text-emerald-100/75 mt-0.5 flex flex-wrap items-center gap-3">
              <span className="inline-flex items-center gap-1">
                <Database className="w-3 h-3" /> Banco: {saude?.db_latency_ms ?? 0}ms
              </span>
              <span>Versão: {saude?.versao || "2.0"}</span>
              <span>Ambiente: {saude?.ambiente || "production"}</span>
              <span>Sentry: {saude?.sentry_ativo ? "Ativo" : "Inativo"}</span>
            </div>
          </div>
        </div>

        <div className="flex items-center gap-2">
          <button
            type="button"
            onClick={() => refetch()}
            disabled={isFetching}
            className="inline-flex items-center gap-1.5 px-3 py-2 rounded-lg bg-white/10 hover:bg-white/15 border border-white/15 text-xs font-semibold cursor-pointer"
          >
            <RefreshCw className={`w-3.5 h-3.5 ${isFetching ? "animate-spin" : ""}`} />
            Atualizar
          </button>
          <button
            type="button"
            onClick={() => {
              setErro("");
              setModalNovo(true);
            }}
            className="inline-flex items-center gap-1.5 px-4 py-2 rounded-lg bg-emerald-500 hover:bg-emerald-400 text-slate-950 text-xs font-extrabold cursor-pointer shadow-xs"
          >
            <Plus className="w-4 h-4" />
            Novo Cliente (30s)
          </button>
        </div>
      </div>

      {msg && (
        <div className="rounded-xl bg-emerald-50 border border-emerald-200 px-4 py-2.5 text-xs font-semibold text-emerald-800">
          {msg}
        </div>
      )}
      {erro && (
        <div className="rounded-xl bg-red-50 border border-red-200 px-4 py-2.5 text-xs font-semibold text-red-700">
          {erro}
        </div>
      )}

      {/* KPIs da Operação Brocollis */}
      <div className="grid grid-cols-2 lg:grid-cols-5 gap-3">
        <div className="bg-white rounded-xl border border-slate-200 p-4">
          <div className="text-[11px] font-semibold uppercase text-slate-500 flex items-center gap-1.5">
            <DollarSign className="w-3.5 h-3.5 text-emerald-600" /> MRR Estimado
          </div>
          <div className="text-xl font-extrabold text-emerald-700 mt-1 tabular-nums">
            {formatBRL(kpis?.mrr_estimado || 0)}
          </div>
          <div className="text-[11px] text-slate-400">Exclui workspaces Demo</div>
        </div>
        <div className="bg-white rounded-xl border border-slate-200 p-4">
          <div className="text-[11px] font-semibold uppercase text-slate-500 flex items-center gap-1.5">
            <Building2 className="w-3.5 h-3.5 text-slate-600" /> Total Empresas
          </div>
          <div className="text-xl font-extrabold text-slate-900 mt-1">{kpis?.total_clientes || 0}</div>
          <div className="text-[11px] text-slate-400">Workspaces cadastrados</div>
        </div>
        <div className="bg-white rounded-xl border border-slate-200 p-4">
          <div className="text-[11px] font-semibold uppercase text-slate-500">Ativos</div>
          <div className="text-xl font-extrabold text-emerald-700 mt-1">{kpis?.ativos || 0}</div>
          <div className="text-[11px] text-slate-400">Em produção</div>
        </div>
        <div className="bg-white rounded-xl border border-slate-200 p-4">
          <div className="text-[11px] font-semibold uppercase text-slate-500">Em Trial / Susp.</div>
          <div className="text-xl font-extrabold text-amber-600 mt-1">
            {kpis?.trials || 0} <span className="text-slate-300">/</span>{" "}
            <span className="text-red-600">{kpis?.suspensos || 0}</span>
          </div>
          <div className="text-[11px] text-slate-400">Acompanhar conversão</div>
        </div>
        <div className="bg-white rounded-xl border border-slate-200 p-4">
          <div className="text-[11px] font-semibold uppercase text-slate-500 flex items-center gap-1.5">
            <Users className="w-3.5 h-3.5 text-indigo-600" /> Usuários
          </div>
          <div className="text-xl font-extrabold text-slate-900 mt-1">{kpis?.total_usuarios || 0}</div>
          <div className="text-[11px] text-slate-400">Contas ativas no sistema</div>
        </div>
      </div>

      {/* Lista de Clientes */}
      <div className="bg-white rounded-xl border border-slate-200 shadow-xs overflow-hidden">
        <div className="px-4 py-3 border-b border-slate-100 flex items-center justify-between">
          <div>
            <h3 className="text-sm font-bold text-slate-900">Clientes & Licenças ({tenants.length})</h3>
            <p className="text-xs text-slate-500">Altere plano, estenda acesso ou suspenda inadimplentes em 1 clique</p>
          </div>
        </div>

        <div className="overflow-x-auto">
          <table className="w-full text-left text-xs border-collapse">
            <thead>
              <tr className="bg-slate-50 text-slate-500 text-[10px] uppercase border-b border-slate-200">
                <th className="px-4 py-2.5">Empresa / Cliente</th>
                <th className="px-4 py-2.5">Responsável & Uso</th>
                <th className="px-4 py-2.5">Plano</th>
                <th className="px-4 py-2.5">Status / Validade</th>
                <th className="px-4 py-2.5 text-right">Ações Rápidas</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-slate-100">
              {tenants.map((t) => {
                const diasOff = diasSemAcesso(t.ultimo_acesso);
                const alertaChurn = !t.eh_demo && t.status_assinatura !== "SUSPENDED" && diasOff !== null && diasOff >= 7;
                return (
                  <tr key={t.id} className="hover:bg-slate-50/70">
                    <td className="px-4 py-3 align-top">
                      <div className="flex items-center gap-1.5">
                        <span className="font-bold text-slate-900">{t.nome_fantasia}</span>
                        {t.eh_demo && (
                          <span className="px-1.5 py-0.2 rounded bg-slate-100 text-slate-600 text-[9px] font-bold">
                            DEMO
                          </span>
                        )}
                      </div>
                      <div className="text-[11px] text-slate-500 mt-0.5">
                        {t.qtd_empresas} emp. • {t.qtd_usuarios} usr. • {t.qtd_titulos} lanç.
                      </div>
                    </td>
                    <td className="px-4 py-3 align-top">
                      <div className="font-semibold text-slate-800">{t.dono_nome}</div>
                      <div className="text-[11px] text-slate-500">{t.dono_email}</div>
                      <div className={`text-[10px] mt-0.5 ${alertaChurn ? "text-amber-700 font-bold" : "text-slate-400"}`}>
                        Último acesso: {formatDateTimeShort(t.ultimo_acesso)}
                        {alertaChurn ? ` (⚠ ${diasOff}d sem entrar)` : ""}
                      </div>
                    </td>
                    <td className="px-4 py-3 align-top">
                      <select
                        value={t.plano}
                        disabled={updateMut.isPending}
                        onChange={(e) =>
                          updateMut.mutate({ id: t.id, payload: { plano: e.target.value } })
                        }
                        className="rounded-lg border border-slate-300 bg-white px-2 py-1 text-xs font-semibold text-slate-800 cursor-pointer"
                      >
                        <option value="ESSENCIAL">Essencial (R$ 97)</option>
                        <option value="PRO">Gestão Pro (R$ 167)</option>
                      </select>
                    </td>
                    <td className="px-4 py-3 align-top">
                      <div className="flex flex-col gap-1 items-start">
                        {renderStatusBadge(t.status_assinatura)}
                        {t.trial_ends_at && (
                          <span className="text-[10px] text-slate-500">
                            Até {formatDateBR(t.trial_ends_at.slice(0, 10))}
                          </span>
                        )}
                      </div>
                    </td>
                    <td className="px-4 py-3 align-top text-right">
                      <div className="inline-flex flex-wrap items-center justify-end gap-1.5">
                        <button
                          type="button"
                          disabled={updateMut.isPending}
                          onClick={() =>
                            updateMut.mutate({
                              id: t.id,
                              payload: { status_assinatura: "ACTIVE", estender_dias: 30 },
                            })
                          }
                          className="inline-flex items-center gap-1 px-2.5 py-1 rounded-lg bg-emerald-50 border border-emerald-200 text-emerald-700 hover:bg-emerald-100 text-[11px] font-semibold cursor-pointer"
                          title="Ativar e somar +30 dias de licença"
                        >
                          <CalendarPlus className="w-3 h-3" />
                          +30d / Ativar
                        </button>
                        {t.status_assinatura === "SUSPENDED" ? (
                          <button
                            type="button"
                            disabled={updateMut.isPending}
                            onClick={() =>
                              updateMut.mutate({ id: t.id, payload: { status_assinatura: "ACTIVE" } })
                            }
                            className="px-2.5 py-1 rounded-lg bg-slate-900 text-white hover:bg-slate-800 text-[11px] font-semibold cursor-pointer"
                          >
                            Reativar
                          </button>
                        ) : (
                          <button
                            type="button"
                            disabled={updateMut.isPending}
                            onClick={() => {
                              if (window.confirm(`Suspender o acesso de "${t.nome_fantasia}"?`)) {
                                updateMut.mutate({ id: t.id, payload: { status_assinatura: "SUSPENDED" } });
                              }
                            }}
                            className="px-2.5 py-1 rounded-lg border border-red-200 bg-red-50 text-red-700 hover:bg-red-100 text-[11px] font-semibold cursor-pointer"
                          >
                            Suspender
                          </button>
                        )}
                      </div>
                    </td>
                  </tr>
                );
              })}
            </tbody>
          </table>
        </div>
      </div>

      {/* Atividade & Auditoria Global */}
      <div className="bg-white rounded-xl border border-slate-200 shadow-xs overflow-hidden">
        <div className="px-4 py-3 border-b border-slate-100 flex items-center gap-2">
          <Activity className="w-4 h-4 text-emerald-600" />
          <h3 className="text-sm font-bold text-slate-900">Últimas Atividades da Plataforma (25)</h3>
        </div>
        <div className="divide-y divide-slate-100 max-h-72 overflow-y-auto text-xs">
          {eventos.length === 0 ? (
            <div className="p-6 text-center text-slate-400">Nenhum evento registrado ainda.</div>
          ) : (
            eventos.map((ev) => (
              <div key={ev.id} className="px-4 py-2 flex flex-wrap items-center justify-between gap-2">
                <div className="flex items-center gap-2">
                  <span className="px-2 py-0.5 rounded bg-slate-100 font-mono text-[10px] font-bold text-slate-700">
                    {ev.acao}
                  </span>
                  <span className="font-semibold text-slate-800">{ev.tenant_nome}</span>
                  <span className="text-slate-400">({ev.entidade})</span>
                </div>
                <div className="text-[11px] text-slate-400 tabular-nums">
                  {formatDateTimeShort(ev.criado_em)}
                </div>
              </div>
            ))
          )}
        </div>
      </div>

      {/* Modal Criar Novo Cliente */}
      {modalNovo && (
        <div className="fixed inset-0 z-50 bg-slate-950/60 backdrop-blur-xs flex items-center justify-center p-4">
          <div className="w-full max-w-lg bg-white rounded-2xl shadow-2xl border border-slate-200 overflow-hidden">
            <div className="bg-[#06382B] px-5 py-4 text-white flex items-center justify-between">
              <div>
                <h3 className="text-sm font-bold">Implantar Novo Cliente em 30s</h3>
                <p className="text-[11px] text-emerald-200/80">
                  Cria a empresa, categorias do segmento e login do dono prontos para usar
                </p>
              </div>
              <button
                type="button"
                onClick={() => setModalNovo(false)}
                className="p-1.5 rounded-lg text-emerald-200 hover:text-white hover:bg-white/10 cursor-pointer"
              >
                <X className="w-4 h-4" />
              </button>
            </div>
            <form onSubmit={handleCriar} className="p-5 space-y-3 text-xs">
              <div className="grid grid-cols-1 sm:grid-cols-2 gap-3">
                <div>
                  <label className="block text-[11px] font-semibold uppercase text-slate-600 mb-1">Nome da Loja / Empresa</label>
                  <input
                    type="text"
                    required
                    value={nomeEmpresa}
                    onChange={(e) => setNomeEmpresa(e.target.value)}
                    placeholder="Ex: Mercadinho São José"
                    className="w-full rounded-lg border border-slate-300 px-3 py-2"
                  />
                </div>
                <div>
                  <label className="block text-[11px] font-semibold uppercase text-slate-600 mb-1">CNPJ (opcional)</label>
                  <input
                    type="text"
                    value={cnpj}
                    onChange={(e) => setCnpj(e.target.value)}
                    placeholder="00.000.000/0001-00"
                    className="w-full rounded-lg border border-slate-300 px-3 py-2"
                  />
                </div>
              </div>

              <div className="grid grid-cols-1 sm:grid-cols-2 gap-3">
                <div>
                  <label className="block text-[11px] font-semibold uppercase text-slate-600 mb-1">Nome do Dono</label>
                  <input
                    type="text"
                    required
                    value={adminNome}
                    onChange={(e) => setAdminNome(e.target.value)}
                    placeholder="Ex: João Silva"
                    className="w-full rounded-lg border border-slate-300 px-3 py-2"
                  />
                </div>
                <div>
                  <label className="block text-[11px] font-semibold uppercase text-slate-600 mb-1">E-mail de Login</label>
                  <input
                    type="email"
                    required
                    value={adminEmail}
                    onChange={(e) => setAdminEmail(e.target.value)}
                    placeholder="joao@mercadinho.com.br"
                    className="w-full rounded-lg border border-slate-300 px-3 py-2"
                  />
                </div>
              </div>

              <div className="grid grid-cols-1 sm:grid-cols-2 gap-3">
                <div>
                  <label className="block text-[11px] font-semibold uppercase text-slate-600 mb-1">Senha Inicial</label>
                  <input
                    type="text"
                    required
                    minLength={6}
                    value={adminSenha}
                    onChange={(e) => setAdminSenha(e.target.value)}
                    placeholder="Mínimo 6 caracteres"
                    className="w-full rounded-lg border border-slate-300 px-3 py-2 font-mono"
                  />
                </div>
                <div>
                  <label className="block text-[11px] font-semibold uppercase text-slate-600 mb-1">Segmento (Categorias)</label>
                  <select
                    value={segmentoNovo}
                    onChange={(e) => setSegmentoNovo(e.target.value)}
                    className="w-full rounded-lg border border-slate-300 bg-white px-3 py-2"
                  >
                    <option value="COMERCIO_BAIRRO">Comércio Local (Geral)</option>
                    <option value="MERCADINHO">Mercadinho / Mercearia</option>
                    <option value="DEPOSITO_BEBIDAS">Depósito de Bebidas</option>
                    <option value="MATERIAL_CONSTRUCAO">Material de Construção</option>
                    <option value="MODA_VAREJO">Moda / Roupas / Cosméticos</option>
                    <option value="SERVICOS_BPO">Serviços / Oficinas</option>
                  </select>
                </div>
              </div>

              <div className="grid grid-cols-2 gap-3">
                <div>
                  <label className="block text-[11px] font-semibold uppercase text-slate-600 mb-1">Plano</label>
                  <select
                    value={planoNovo}
                    onChange={(e) => setPlanoNovo(e.target.value)}
                    className="w-full rounded-lg border border-slate-300 bg-white px-3 py-2"
                  >
                    <option value="ESSENCIAL">Essencial — R$ 97/mês</option>
                    <option value="PRO">Gestão Pro — R$ 167/mês</option>
                  </select>
                </div>
                <div>
                  <label className="block text-[11px] font-semibold uppercase text-slate-600 mb-1">Dias de Trial (0 = Ativo)</label>
                  <input
                    type="number"
                    min={0}
                    max={90}
                    value={diasTrial}
                    onChange={(e) => setDiasTrial(e.target.value)}
                    className="w-full rounded-lg border border-slate-300 px-3 py-2"
                  />
                </div>
              </div>

              <div className="pt-3 border-t border-slate-100 flex justify-end gap-2">
                <button
                  type="button"
                  onClick={() => setModalNovo(false)}
                  className="px-4 py-2 rounded-lg border border-slate-300 font-semibold text-slate-700 hover:bg-slate-50 cursor-pointer"
                >
                  Cancelar
                </button>
                <button
                  type="submit"
                  disabled={createMut.isPending}
                  className="px-4 py-2 rounded-lg bg-emerald-600 hover:bg-emerald-700 disabled:opacity-60 text-white font-bold cursor-pointer"
                >
                  {createMut.isPending ? "Criando..." : "Criar Cliente Agora"}
                </button>
              </div>
            </form>
          </div>
        </div>
      )}
    </div>
  );
}
