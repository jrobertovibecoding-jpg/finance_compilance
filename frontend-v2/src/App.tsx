import { Suspense, lazy, useEffect, useState } from "react";
import { useQueryClient } from "@tanstack/react-query";
import {
  Activity,
  BarChart3,
  Building2,
  ClipboardCheck,
  CreditCard,
  DollarSign,
  FileSpreadsheet,
  Landmark,
  LayoutDashboard,
  LogOut,
  PieChart,
  Plus,
  Repeat,
  Send,
  Settings,
  ShieldCheck,
  ShoppingCart,
  TrendingUp,
  User,
  Users,
} from "lucide-react";
import { ContasAPagarView } from "./components/ContasAPagarView";
import { ErrorBoundary } from "./components/ErrorBoundary";
import { LancarDespesaModal } from "./components/LancarDespesaModal";
import { LoginView } from "./components/LoginView";
import { logoutV2, refreshSession, switchWorkspace } from "./lib/api";
import type { AuthSession } from "./types/api";

const AdminCadastrosView = lazy(() => import("./components/AdminCadastrosView").then((m) => ({ default: m.AdminCadastrosView })));
const CockpitCfoView = lazy(() => import("./components/CockpitCfoView").then((m) => ({ default: m.CockpitCfoView })));
const ComprasPoView = lazy(() => import("./components/ComprasPoView").then((m) => ({ default: m.ComprasPoView })));
const BancosOfxView = lazy(() => import("./components/BancosOfxView").then((m) => ({ default: m.BancosOfxView })));
const ContasAReceberView = lazy(() => import("./components/ContasAReceberView").then((m) => ({ default: m.ContasAReceberView })));
const DreGerencialView = lazy(() => import("./components/DreGerencialView").then((m) => ({ default: m.DreGerencialView })));
const FixasRecorrenciasView = lazy(() => import("./components/FixasRecorrenciasView").then((m) => ({ default: m.FixasRecorrenciasView })));
const FluxoCaixaView = lazy(() => import("./components/FluxoCaixaView").then((m) => ({ default: m.FluxoCaixaView })));
const GnreView = lazy(() => import("./components/GnreView").then((m) => ({ default: m.GnreView })));
const JobsMonitorView = lazy(() => import("./components/JobsMonitorView").then((m) => ({ default: m.JobsMonitorView })));
const OrcamentoGestorView = lazy(() => import("./components/OrcamentoGestorView").then((m) => ({ default: m.OrcamentoGestorView })));
const PessoalDpView = lazy(() => import("./components/PessoalDpView").then((m) => ({ default: m.PessoalDpView })));
const RemessaCnabView = lazy(() => import("./components/RemessaCnabView").then((m) => ({ default: m.RemessaCnabView })));
const RetencoesView = lazy(() => import("./components/RetencoesView").then((m) => ({ default: m.RetencoesView })));
const VndaAuditoriaView = lazy(() => import("./components/VndaAuditoriaView").then((m) => ({ default: m.VndaAuditoriaView })));

type ActiveTab =
  | "cockpit"
  | "compras-po"
  | "contas-a-pagar"
  | "contas-a-receber"
  | "fluxo-caixa"
  | "remessa-cnab"
  | "bancos-ofx"
  | "fixas"
  | "orcamento"
  | "dre"
  | "gnre"
  | "retencoes"
  | "pessoal"
  | "vnda"
  | "jobs"
  | "admin";

const PAGE_META: Record<ActiveTab, { title: string; subtitle: string }> = {
  cockpit: {
    title: "Cockpit Executivo (CFO)",
    subtitle: "Radar de vencimentos do dia, projeção de caixa 7 dias e alertas fiscais/bancários",
  },
  "compras-po": {
    title: "Compras (PO) & Matriz de Alçadas",
    subtitle: "Pedidos de compra com aprovação dinâmica por alçada e 3-Way Match para Contas a Pagar",
  },
  "contas-a-pagar": {
    title: "Contas a Pagar",
    subtitle: "Agenda de vencimentos, filtros instantâneos e baixas idempotentes",
  },
  "contas-a-receber": {
    title: "Contas a Receber",
    subtitle: "Previsão de recebíveis, adquirentes e baixas de caixa",
  },
  "fluxo-caixa": {
    title: "Fluxo de Caixa Diário",
    subtitle: "Projeção 30/60/90 dias cruzando Contas a Receber, Contas a Pagar e Saldo Bancário",
  },
  "remessa-cnab": {
    title: "Remessa Bancária CNAB 240",
    subtitle: "Multi-Banco FEBRABAN (Boletos, Tributos, PIX e Folha C/C + Planilha Itaú RH)",
  },
  "bancos-ofx": {
    title: "Bancos & Conciliação OFX",
    subtitle: "Importação de extratos bancários, deduplicação e desvínculo",
  },
  fixas: {
    title: "Fixas & Recorrências",
    subtitle: "Previsões mensais com efetivação em um clique para Contas a Pagar",
  },
  orcamento: {
    title: "Orçamento por Gestor",
    subtitle: "Orçado vs Comprometido/Realizado por área e centro de custo",
  },
  dre: {
    title: "DRE Gerencial (CFO)",
    subtitle: "Demonstrativo executivo por competência ou caixa com AV% e YTD",
  },
  gnre: {
    title: "Guias DIFAL — GNRE • DUA-ES • DARE-SP",
    subtitle: "Importação de XMLs e emissão assíncrona em segundo plano (sem timeout 502)",
  },
  retencoes: {
    title: "Guias de Retenção Tributária",
    subtitle: "Leitura automática de DARF, DAM ISS, INSS e IBS/CBS com cruzamento de NFS-e",
  },
  pessoal: {
    title: "Pessoal & Folha DP",
    subtitle: "Extração automática de pacotes PDF/.ZIP da contabilidade com validação Itaú",
  },
  vnda: {
    title: "Auditoria Olist / Vnda",
    subtitle: "Conferência de faturas e-commerce e lançamento direto no Contas a Pagar",
  },
  jobs: {
    title: "Fila de Jobs (Assíncrono)",
    subtitle: "Monitor em tempo real da fila PostgreSQL com RLS estrito",
  },
  admin: {
    title: "Cadastros & Auditoria",
    subtitle: "Fornecedores, Contas Bancárias, Centros de Custo e Trilha de Auditoria",
  },
};

export function App() {
  const queryClient = useQueryClient();
  const [booting, setBooting] = useState(true);
  const [session, setSession] = useState<AuthSession | null>(null);
  const [activeTab, setActiveTab] = useState<ActiveTab>("contas-a-pagar");
  const [switching, setSwitching] = useState(false);
  const [modalDespesaAberto, setModalDespesaAberto] = useState(false);

  useEffect(() => {
    refreshSession()
      .then((sess) => {
        if (sess) setSession(sess);
      })
      .finally(() => setBooting(false));
  }, []);

  async function handleWorkspaceChange(tenantId: string) {
    if (!session || !tenantId || tenantId === session.tenant?.id) return;
    setSwitching(true);
    try {
      const updated = await switchWorkspace(tenantId);
      setSession((prev) => ({
        ...updated,
        usuario: updated.usuario?.email ? updated.usuario : prev?.usuario || updated.usuario,
      }));
      queryClient.clear();
    } finally {
      setSwitching(false);
    }
  }

  async function handleLogout() {
    await logoutV2();
    queryClient.clear();
    setSession(null);
  }

  if (booting) {
    return (
      <div className="min-h-screen bg-slate-950 text-slate-300 flex items-center justify-center text-sm">
        Conectando sessão segura JR FinCloud...
      </div>
    );
  }

  if (!session) {
    return <LoginView onSuccess={(sess) => setSession(sess)} />;
  }

  const tenantId = session.tenant?.id || "default";
  const activeWs = session.workspaces.find((w) => w.id === tenantId) || session.tenant;
  const workspaceNomeAtivo = activeWs?.nome || "JR FinCloud";
  const workspaceCnpjAtivo = activeWs?.cnpj || null;
  const userRole = String(activeWs?.role || session.usuario.role || "FINANCEIRO").toUpperCase();
  const isContador = userRole === "CONTADOR_LEITURA";
  const isSolicitante = userRole === "SOLICITANTE";
  const roleLabel: Record<string, string> = {
    OWNER: "Owner",
    DIRETOR_APROVADOR: "Diretor",
    FINANCEIRO: "Financeiro",
    CONTADOR_LEITURA: "Contador",
    SOLICITANTE: "Solicitante",
  };
  const meta = PAGE_META[activeTab];

  const navBtn = (tab: ActiveTab, label: string, Icon: typeof CreditCard) => (
    <button
      type="button"
      onClick={() => setActiveTab(tab)}
      className={`w-full flex items-center gap-2.5 px-3 py-2 rounded-lg text-xs font-semibold transition-colors cursor-pointer ${
        activeTab === tab
          ? "bg-emerald-600/20 text-emerald-300 border border-emerald-500/30"
          : "text-slate-300 hover:bg-slate-800 hover:text-white"
      }`}
    >
      <Icon className="w-4 h-4 shrink-0" />
      <span className="truncate">{label}</span>
    </button>
  );

  return (
    <div className="min-h-screen flex bg-slate-50 text-slate-900">
      {/* Sidebar */}
      <aside className="w-60 shrink-0 bg-slate-900 text-slate-200 flex flex-col border-r border-slate-800">
        <div className="p-4 border-b border-slate-800 flex items-center gap-3">
          <div className="w-9 h-9 rounded-lg bg-emerald-600 text-white font-bold flex items-center justify-center text-sm">
            JR
          </div>
          <div>
            <div className="text-sm font-bold text-white leading-tight">JR FinCloud</div>
            <div className="text-[11px] text-emerald-400 font-medium">Controladoria & Finanças</div>
          </div>
        </div>

        {!isContador && (
          <div className="p-3 pb-1">
            <button
              type="button"
              onClick={() => setModalDespesaAberto(true)}
              className="w-full inline-flex items-center justify-center gap-2 bg-emerald-600 hover:bg-emerald-500 text-white font-semibold text-xs py-2.5 px-3 rounded-lg shadow-xs transition-colors cursor-pointer"
            >
              <Plus className="w-4 h-4" />
              Lançar Despesa / NF
            </button>
          </div>
        )}

        <nav className="flex-1 p-3 space-y-1 overflow-y-auto">
          <div className="px-2.5 pt-2 pb-1 text-[10px] font-semibold uppercase tracking-wider text-slate-500">
            Financeiro
          </div>
          {!isSolicitante && navBtn("cockpit", "Cockpit CFO", LayoutDashboard)}
          {navBtn("compras-po", "Compras & Alçadas (PO)", ClipboardCheck)}
          {navBtn("contas-a-pagar", "Contas a Pagar", CreditCard)}
          {!isSolicitante && navBtn("contas-a-receber", "Contas a Receber", DollarSign)}
          {!isSolicitante && navBtn("fluxo-caixa", "Fluxo de Caixa Diário", TrendingUp)}
          {!isSolicitante && !isContador && navBtn("remessa-cnab", "Remessa CNAB 240", Send)}
          {!isSolicitante && navBtn("bancos-ofx", "Bancos & OFX", Landmark)}
          {!isSolicitante && navBtn("fixas", "Fixas & Recorrências", Repeat)}

          <div className="px-2.5 pt-4 pb-1 text-[10px] font-semibold uppercase tracking-wider text-slate-500">
            Controladoria & BI
          </div>
          {navBtn("orcamento", "Orçamento por Gestor", PieChart)}
          {!isSolicitante && navBtn("dre", "DRE Gerencial (CFO)", BarChart3)}

          {!isSolicitante && (
            <>
              <div className="px-2.5 pt-4 pb-1 text-[10px] font-semibold uppercase tracking-wider text-slate-500">
                Especializados
              </div>
              {navBtn("gnre", "GNRE / DUA-ES / SP", FileSpreadsheet)}
              {navBtn("retencoes", "Guias Retenções", ShieldCheck)}
              {navBtn("pessoal", "Pessoal & Folha DP", Users)}
              {navBtn("vnda", "Auditoria Olist/Vnda", ShoppingCart)}
              {!isContador && navBtn("jobs", "Fila de Jobs (Async)", Activity)}

              <div className="px-2.5 pt-4 pb-1 text-[10px] font-semibold uppercase tracking-wider text-slate-500">
                Administração
              </div>
              {navBtn("admin", "Cadastros & Auditoria", Settings)}
            </>
          )}
        </nav>

        <div className="p-3 border-t border-slate-800">
          <button
            type="button"
            onClick={handleLogout}
            className="w-full flex items-center gap-2 px-3 py-2 rounded-lg text-xs font-medium text-slate-400 hover:text-red-300 hover:bg-slate-800 transition-colors cursor-pointer"
          >
            <LogOut className="w-4 h-4" />
            Sair
          </button>
        </div>
      </aside>

      {/* Main Content */}
      <div className="flex-1 flex flex-col min-w-0">
        <header className="bg-white border-b border-slate-200 px-6 py-3.5 flex flex-wrap items-center justify-between gap-4">
          <div>
            <h1 className="text-base font-bold text-slate-900">{meta.title}</h1>
            <p className="text-xs text-slate-500">{meta.subtitle}</p>
          </div>

          <div className="flex items-center gap-3">
            {session.workspaces.length > 0 && (
              <div className="flex items-center gap-2 bg-slate-50 border border-slate-200 rounded-lg px-2.5 py-1.5">
                <Building2 className="w-3.5 h-3.5 text-emerald-600" />
                <select
                  disabled={switching}
                  value={session.tenant?.id || ""}
                  onChange={(e) => handleWorkspaceChange(e.target.value)}
                  className="text-xs font-semibold text-slate-800 bg-transparent focus:outline-none cursor-pointer"
                >
                  {session.workspaces.map((w) => (
                    <option key={w.id} value={w.id}>
                      {w.nome}
                    </option>
                  ))}
                </select>
              </div>
            )}

            <div className="flex items-center gap-2 bg-slate-50 border border-slate-200 rounded-lg px-3 py-1.5 text-xs font-semibold text-slate-700">
              <User className="w-3.5 h-3.5 text-slate-500" />
              <span>{session.usuario.nome}</span>
              <span className="rounded bg-emerald-50 border border-emerald-200 text-emerald-700 px-1.5 py-0.5 text-[10px] font-bold">
                {roleLabel[userRole] || userRole}
              </span>
            </div>
          </div>
        </header>

        <main className="flex-1 p-6 max-w-7xl w-full mx-auto">
          <ErrorBoundary key={`${tenantId}-${activeTab}`}>
            <Suspense
              fallback={
                <div className="bg-white rounded-xl border border-slate-200 p-10 text-center text-sm text-slate-500">
                  Carregando módulo...
                </div>
              }
            >
              {activeTab === "cockpit" && (
                <CockpitCfoView tenantId={tenantId} onNavigate={(t) => setActiveTab(t as ActiveTab)} />
              )}
              {activeTab === "compras-po" && <ComprasPoView tenantId={tenantId} />}
              {activeTab === "contas-a-pagar" && (
                <ContasAPagarView
                  tenantId={tenantId}
                  workspaceNome={workspaceNomeAtivo}
                  workspaceCnpj={workspaceCnpjAtivo}
                />
              )}
              {activeTab === "contas-a-receber" && <ContasAReceberView tenantId={tenantId} />}
              {activeTab === "fluxo-caixa" && <FluxoCaixaView tenantId={tenantId} />}
              {activeTab === "remessa-cnab" && <RemessaCnabView tenantId={tenantId} />}
              {activeTab === "bancos-ofx" && <BancosOfxView tenantId={tenantId} />}
              {activeTab === "fixas" && <FixasRecorrenciasView tenantId={tenantId} />}
              {activeTab === "orcamento" && <OrcamentoGestorView tenantId={tenantId} />}
              {activeTab === "dre" && <DreGerencialView tenantId={tenantId} />}
              {activeTab === "gnre" && <GnreView tenantId={tenantId} />}
              {activeTab === "retencoes" && <RetencoesView tenantId={tenantId} />}
              {activeTab === "pessoal" && <PessoalDpView tenantId={tenantId} />}
              {activeTab === "vnda" && <VndaAuditoriaView tenantId={tenantId} />}
              {activeTab === "jobs" && <JobsMonitorView tenantId={tenantId} />}
              {activeTab === "admin" && <AdminCadastrosView tenantId={tenantId} userRole={userRole} />}
            </Suspense>
          </ErrorBoundary>
        </main>
      </div>

      <LancarDespesaModal
        open={modalDespesaAberto}
        tenantId={tenantId}
        onClose={() => setModalDespesaAberto(false)}
      />
    </div>
  );
}
