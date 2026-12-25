import { Suspense, lazy, useEffect, useState } from "react";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import {
  Activity,
  BarChart3,
  Building2,
  ClipboardCheck,
  CreditCard,
  DollarSign,
  FileCheck2,
  FileSpreadsheet,
  Landmark,
  LayoutDashboard,
  LogOut,
  Menu,
  PieChart,
  Plus,
  Printer,
  Repeat,
  Scissors,
  Send,
  Settings,
  ShieldCheck,
  ShoppingCart,
  SlidersHorizontal,
  Store,
  TrendingUp,
  User,
  Users,
  X,
} from "lucide-react";
import { ContasAPagarView } from "./components/ContasAPagarView";
import { ErrorBoundary } from "./components/ErrorBoundary";
import { FechamentoCaixaModal } from "./components/FechamentoCaixaModal";
import { LancarDespesaModal } from "./components/LancarDespesaModal";
import { LoginView } from "./components/LoginView";
import { fetchAssinatura, logoutV2, refreshSession, switchWorkspace } from "./lib/api";
import type { AuthSession } from "./types/api";

const AdminCadastrosView = lazy(() => import("./components/AdminCadastrosView").then((m) => ({ default: m.AdminCadastrosView })));
const CockpitCfoView = lazy(() => import("./components/CockpitCfoView").then((m) => ({ default: m.CockpitCfoView })));
const ComprasPoView = lazy(() => import("./components/ComprasPoView").then((m) => ({ default: m.ComprasPoView })));
const BancosOfxView = lazy(() => import("./components/BancosOfxView").then((m) => ({ default: m.BancosOfxView })));
const ContasAReceberView = lazy(() => import("./components/ContasAReceberView").then((m) => ({ default: m.ContasAReceberView })));
const DreGerencialView = lazy(() => import("./components/DreGerencialView").then((m) => ({ default: m.DreGerencialView })));
const FaccaoView = lazy(() => import("./components/FaccaoView").then((m) => ({ default: m.FaccaoView })));
const FixasRecorrenciasView = lazy(() => import("./components/FixasRecorrenciasView").then((m) => ({ default: m.FixasRecorrenciasView })));
const FluxoCaixaView = lazy(() => import("./components/FluxoCaixaView").then((m) => ({ default: m.FluxoCaixaView })));
const GnreView = lazy(() => import("./components/GnreView").then((m) => ({ default: m.GnreView })));
const JobsMonitorView = lazy(() => import("./components/JobsMonitorView").then((m) => ({ default: m.JobsMonitorView })));
const OrcamentoGestorView = lazy(() => import("./components/OrcamentoGestorView").then((m) => ({ default: m.OrcamentoGestorView })));
const PessoalDpView = lazy(() => import("./components/PessoalDpView").then((m) => ({ default: m.PessoalDpView })));
const RelatoriosView = lazy(() => import("./components/RelatoriosView").then((m) => ({ default: m.RelatoriosView })));
const RemessaCnabView = lazy(() => import("./components/RemessaCnabView").then((m) => ({ default: m.RemessaCnabView })));
const RetencoesView = lazy(() => import("./components/RetencoesView").then((m) => ({ default: m.RetencoesView })));
const SefazInboxView = lazy(() => import("./components/SefazInboxView").then((m) => ({ default: m.SefazInboxView })));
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
  | "relatorios"
  | "sefaz"
  | "faccao"
  | "gnre"
  | "retencoes"
  | "pessoal"
  | "vnda"
  | "jobs"
  | "admin";

const VALID_TABS: ReadonlySet<ActiveTab> = new Set<ActiveTab>([
  "cockpit",
  "compras-po",
  "contas-a-pagar",
  "contas-a-receber",
  "fluxo-caixa",
  "remessa-cnab",
  "bancos-ofx",
  "fixas",
  "orcamento",
  "dre",
  "relatorios",
  "sefaz",
  "faccao",
  "gnre",
  "retencoes",
  "pessoal",
  "vnda",
  "jobs",
  "admin",
]);

function readTabFromHash(): ActiveTab {
  const raw = (window.location.hash || "").replace(/^#\/?/, "").trim() as ActiveTab;
  return VALID_TABS.has(raw) ? raw : "cockpit";
}

const PAGE_META: Record<ActiveTab, { title: string; subtitle: string }> = {
  cockpit: {
    title: "Visão Geral (CFO)",
    subtitle: "Vencimentos do dia, projeção de caixa 7 dias e alertas importantes da sua empresa",
  },
  "compras-po": {
    title: "Compras & Alçadas (PO)",
    subtitle: "Pedidos de compra com aprovação por alçada e conferência automática pedido × nota",
  },
  "contas-a-pagar": {
    title: "Contas a Pagar",
    subtitle: "Agenda de vencimentos, aprovações e pagamentos do dia a dia",
  },
  "contas-a-receber": {
    title: "Contas a Receber",
    subtitle: "Cobranças, régua WhatsApp, auditoria de cartões (MDR) e baixas",
  },
  "fluxo-caixa": {
    title: "Fluxo de Caixa Diário",
    subtitle: "Projeção 30/60/90 dias cruzando o que entra, o que sai e o saldo em banco",
  },
  "remessa-cnab": {
    title: "Remessa Bancária (CNAB 240)",
    subtitle: "Pagamentos em lote para 10 bancos (Boletos, Tributos, PIX e Folha)",
  },
  "bancos-ofx": {
    title: "Bancos & Extrato (OFX)",
    subtitle: "Importação de extratos bancários e conciliação automática em 1 clique",
  },
  fixas: {
    title: "Despesas Fixas & Recorrentes",
    subtitle: "Previsões mensais com lançamento automático no Contas a Pagar",
  },
  orcamento: {
    title: "Orçamento por Área",
    subtitle: "Orçado × Comprometido (PO) × Realizado com saldo livre do mês",
  },
  dre: {
    title: "DRE & Lucro do Mês",
    subtitle: "Resultado gerencial por competência ou caixa e lote contábil pronto",
  },
  relatorios: {
    title: "Relatórios & Fechamento Contábil",
    subtitle: "Relatório gerencial imprimível, DRE por Centro de Custo e Pacote Contábil .ZIP",
  },
  sefaz: {
    title: "Caixa de Entrada SEFAZ (A1)",
    subtitle: "NF-e, CT-e e NFS-e emitidas contra seu CNPJ com Manifestação e lançamento em 1 clique",
  },
  faccao: {
    title: "Produção & Facção (Faccionistas)",
    subtitle: "Lançamento de faccionistas, remessas 5901, BI de oficinas e CMV por peça",
  },
  gnre: {
    title: "Guias Interestaduais (GNRE / DIFAL)",
    subtitle: "Importação de XMLs e emissão em lote de guias estaduais",
  },
  retencoes: {
    title: "Retenções Tributárias",
    subtitle: "Leitura automática de DARF, ISS e INSS com cruzamento de notas de serviço",
  },
  pessoal: {
    title: "Pessoal & Folha DP",
    subtitle: "Extração automática de pacotes PDF/.ZIP da contabilidade para pagamento",
  },
  vnda: {
    title: "Auditoria E-commerce (Vnda)",
    subtitle: "Conferência de vendas online e lançamento direto no financeiro",
  },
  jobs: {
    title: "Processamentos em Segundo Plano",
    subtitle: "Acompanhe importações e emissões em lote em tempo real",
  },
  admin: {
    title: "Configurações & Cadastros",
    subtitle: "Empresas, Usuários, Plano, Backup LGPD, Fornecedores e Auditoria",
  },
};

export function App() {
  const queryClient = useQueryClient();
  const [booting, setBooting] = useState(true);
  const [session, setSession] = useState<AuthSession | null>(null);
  const [activeTab, setActiveTabState] = useState<ActiveTab>(readTabFromHash);
  const [modoAvancado, setModoAvancado] = useState<boolean>(() => localStorage.getItem("jr_menu_avancado") === "1");
  const [mobileMenuOpen, setMobileMenuOpen] = useState(false);
  const [switching, setSwitching] = useState(false);
  const [modalDespesaAberto, setModalDespesaAberto] = useState(false);
  const [modalCaixaAberto, setModalCaixaAberto] = useState(false);

  const { data: assinaturaTenant } = useQuery({
    queryKey: ["assinatura", session?.tenant?.id],
    queryFn: fetchAssinatura,
    enabled: Boolean(session?.tenant?.id),
    staleTime: 300_000,
  });
  const ehPerfilBairro = assinaturaTenant?.perfil_modulos === "COMERCIO_BAIRRO";

  function setActiveTab(tab: ActiveTab) {
    setActiveTabState(tab);
    setMobileMenuOpen(false);
    if (window.location.hash !== `#${tab}`) {
      window.location.hash = tab;
    }
  }

  useEffect(() => {
    const onHash = () => setActiveTabState(readTabFromHash());
    window.addEventListener("hashchange", onHash);
    return () => window.removeEventListener("hashchange", onHash);
  }, []);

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
    <div className="min-h-screen flex bg-slate-50 text-slate-900 relative">
      {/* Backdrop Mobile */}
      {mobileMenuOpen && (
        <div
          className="fixed inset-0 z-30 bg-slate-950/60 lg:hidden"
          onClick={() => setMobileMenuOpen(false)}
          aria-hidden="true"
        />
      )}

      {/* Sidebar Responsiva (Drawer no mobile, fixa no desktop) */}
      <aside
        className={`fixed inset-y-0 left-0 z-40 w-64 lg:w-60 shrink-0 bg-slate-900 text-slate-200 flex flex-col border-r border-slate-800 transform transition-transform duration-200 lg:static lg:translate-x-0 print:hidden ${
          mobileMenuOpen ? "translate-x-0" : "-translate-x-full"
        }`}
      >
        <div className="p-4 border-b border-slate-800 flex items-center justify-between gap-3">
          <div className="flex items-center gap-3">
            <div className="w-9 h-9 rounded-lg bg-emerald-600 text-white font-bold flex items-center justify-center text-sm">
              JR
            </div>
            <div>
              <div className="text-sm font-bold text-white leading-tight">JR FinCloud</div>
              <div className="text-[11px] text-emerald-400 font-medium">Controladoria & Finanças</div>
            </div>
          </div>
          <button
            type="button"
            aria-label="Fechar menu"
            onClick={() => setMobileMenuOpen(false)}
            className="lg:hidden p-1.5 rounded-lg text-slate-400 hover:text-white hover:bg-slate-800 cursor-pointer"
          >
            <X className="w-4 h-4" />
          </button>
        </div>

        {!isContador && (
          <div className="p-3 pb-1 space-y-1.5">
            <button
              type="button"
              onClick={() => {
                setMobileMenuOpen(false);
                setModalDespesaAberto(true);
              }}
              className="w-full inline-flex items-center justify-center gap-2 bg-emerald-600 hover:bg-emerald-500 text-white font-semibold text-xs py-2.5 px-3 rounded-lg shadow-xs transition-colors cursor-pointer"
            >
              <Plus className="w-4 h-4" />
              Lançar Despesa / NF
            </button>
            {!isSolicitante && (
              <button
                type="button"
                onClick={() => {
                  setMobileMenuOpen(false);
                  setModalCaixaAberto(true);
                }}
                className="w-full inline-flex items-center justify-center gap-2 bg-slate-800 hover:bg-slate-700 border border-emerald-500/40 text-emerald-300 font-semibold text-xs py-2 px-3 rounded-lg transition-colors cursor-pointer"
              >
                <Store className="w-3.5 h-3.5" />
                Fechar Caixa do Dia
              </button>
            )}
          </div>
        )}

        <nav className="flex-1 p-3 space-y-1 overflow-y-auto" aria-label="Menu principal">
          <div className="px-2.5 pt-2 pb-1 text-[10px] font-semibold uppercase tracking-wider text-slate-500">
            {ehPerfilBairro ? "Gestão do Dia a Dia" : "Essencial"}
          </div>
          {!isSolicitante && navBtn("cockpit", ehPerfilBairro ? "Visão Geral" : "Visão Geral (CFO)", LayoutDashboard)}
          {navBtn("contas-a-pagar", "Contas a Pagar", CreditCard)}
          {!isSolicitante && navBtn("contas-a-receber", "Contas a Receber", DollarSign)}
          {!isSolicitante && navBtn("fluxo-caixa", "Fluxo de Caixa", TrendingUp)}
          {!isSolicitante && navBtn("bancos-ofx", "Bancos & Extrato", Landmark)}
          {!isSolicitante && navBtn("dre", "DRE & Lucro", BarChart3)}
          {!ehPerfilBairro && navBtn("orcamento", "Orçamento", PieChart)}
          {!isSolicitante && navBtn("relatorios", ehPerfilBairro ? "Relatórios" : "Relatórios & .ZIP", Printer)}
          {!ehPerfilBairro && !isSolicitante && !isContador && navBtn("remessa-cnab", "Remessa CNAB 240", Send)}
          {!ehPerfilBairro && !isSolicitante && navBtn("pessoal", "Pessoal & Folha DP", Users)}

          {!ehPerfilBairro && modoAvancado && (
            <>
              <div className="px-2.5 pt-4 pb-1 text-[10px] font-semibold uppercase tracking-wider text-slate-500">
                Operação & Tesouraria
              </div>
              {navBtn("compras-po", "Compras & Alçadas (PO)", ClipboardCheck)}
              {!isSolicitante && navBtn("fixas", "Fixas & Recorrentes", Repeat)}

              {!isSolicitante && (
                <>
                  <div className="px-2.5 pt-4 pb-1 text-[10px] font-semibold uppercase tracking-wider text-slate-500">
                    Fiscal, Produção & Integrações
                  </div>
                  {navBtn("sefaz", "Notas SEFAZ (A1)", FileCheck2)}
                  {navBtn("faccao", "Produção & Facção", Scissors)}
                  {navBtn("gnre", "Guias GNRE / DIFAL", FileSpreadsheet)}
                  {navBtn("retencoes", "Retenções Tributárias", ShieldCheck)}
                  {navBtn("vnda", "Auditoria Vnda", ShoppingCart)}
                  {!isContador && navBtn("jobs", "Processamentos", Activity)}
                </>
              )}
            </>
          )}

          {!isSolicitante && (
            <>
              <div className="px-2.5 pt-4 pb-1 text-[10px] font-semibold uppercase tracking-wider text-slate-500">
                Empresa
              </div>
              {navBtn("admin", "Configurações & Plano", Settings)}
            </>
          )}
        </nav>

        <div className="p-3 border-t border-slate-800 space-y-1.5">
          {!ehPerfilBairro && (
            <button
              type="button"
              onClick={() => {
                const next = !modoAvancado;
                setModoAvancado(next);
                localStorage.setItem("jr_menu_avancado", next ? "1" : "0");
              }}
              className="w-full flex items-center justify-between px-3 py-1.5 rounded-lg text-[11px] font-semibold text-slate-300 bg-slate-800/70 hover:bg-slate-800 transition-colors cursor-pointer"
            >
              <span className="inline-flex items-center gap-1.5">
                <SlidersHorizontal className="w-3.5 h-3.5 text-emerald-400" />
                {modoAvancado ? "Menu: Completo" : "Menu: Essencial PME"}
              </span>
              <span className="text-[10px] text-emerald-400">{modoAvancado ? "Enxugar" : "+ Módulos"}</span>
            </button>
          )}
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
        <header className="bg-white border-b border-slate-200 px-4 sm:px-6 py-3.5 flex flex-wrap items-center justify-between gap-3 print:hidden">
          <div className="flex items-center gap-3 min-w-0">
            <button
              type="button"
              aria-label="Abrir menu"
              onClick={() => setMobileMenuOpen(true)}
              className="lg:hidden p-2 rounded-lg border border-slate-200 text-slate-700 hover:bg-slate-50 cursor-pointer shrink-0"
            >
              <Menu className="w-4 h-4" />
            </button>
            <div className="min-w-0">
              <h1 className="text-base font-bold text-slate-900 truncate">{meta.title}</h1>
              <p className="text-xs text-slate-500 truncate">{meta.subtitle}</p>
            </div>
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
              {activeTab === "remessa-cnab" && <RemessaCnabView tenantId={tenantId} onNavigate={(t) => setActiveTab(t as ActiveTab)} />}
              {activeTab === "bancos-ofx" && <BancosOfxView tenantId={tenantId} />}
              {activeTab === "fixas" && <FixasRecorrenciasView tenantId={tenantId} />}
              {activeTab === "orcamento" && <OrcamentoGestorView tenantId={tenantId} />}
              {activeTab === "dre" && <DreGerencialView tenantId={tenantId} />}
              {activeTab === "relatorios" && (
                <RelatoriosView
                  tenantId={tenantId}
                  workspaceNome={session.tenant?.nome}
                  workspaceCnpj={session.tenant?.cnpj}
                />
              )}
              {activeTab === "sefaz" && <SefazInboxView tenantId={tenantId} />}
              {activeTab === "faccao" && <FaccaoView tenantId={tenantId} />}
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

      <FechamentoCaixaModal
        open={modalCaixaAberto}
        tenantId={tenantId}
        onClose={() => setModalCaixaAberto(false)}
        onSaved={() => {
          queryClient.invalidateQueries({ queryKey: ["receber", tenantId] });
          queryClient.invalidateQueries({ queryKey: ["titulos", tenantId] });
          queryClient.invalidateQueries({ queryKey: ["cockpit-cfo", tenantId] });
          queryClient.invalidateQueries({ queryKey: ["consolidado-holding", tenantId] });
          queryClient.invalidateQueries({ queryKey: ["fluxo-caixa", tenantId] });
          queryClient.invalidateQueries({ queryKey: ["dre-gerencial", tenantId] });
        }}
      />
    </div>
  );
}
