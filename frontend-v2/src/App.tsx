import { useEffect, useState } from "react";
import { useQueryClient } from "@tanstack/react-query";
import {
  Activity,
  ArrowUpRight,
  Building2,
  CreditCard,
  LogOut,
  User,
} from "lucide-react";
import { ContasAPagarView } from "./components/ContasAPagarView";
import { JobsMonitorView } from "./components/JobsMonitorView";
import { LoginView } from "./components/LoginView";
import { logoutV2, refreshSession, switchWorkspace } from "./lib/api";
import type { AuthSession } from "./types/api";

type ActiveTab = "contas-a-pagar" | "jobs";

export function App() {
  const queryClient = useQueryClient();
  const [booting, setBooting] = useState(true);
  const [session, setSession] = useState<AuthSession | null>(null);
  const [activeTab, setActiveTab] = useState<ActiveTab>("contas-a-pagar");
  const [switching, setSwitching] = useState(false);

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
      setSession(updated);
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
        Conectando sessão segura JR FinCloud v2...
      </div>
    );
  }

  if (!session) {
    return <LoginView onSuccess={(sess) => setSession(sess)} />;
  }

  const tenantId = session.tenant?.id || "default";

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
            <div className="text-[11px] text-emerald-400 font-medium">v2 • React + TS</div>
          </div>
        </div>

        <nav className="flex-1 p-3 space-y-1">
          <div className="px-2.5 pt-2 pb-1 text-[10px] font-semibold uppercase tracking-wider text-slate-500">
            Financeiro v2
          </div>
          <button
            type="button"
            onClick={() => setActiveTab("contas-a-pagar")}
            className={`w-full flex items-center gap-2.5 px-3 py-2 rounded-lg text-xs font-semibold transition-colors cursor-pointer ${
              activeTab === "contas-a-pagar"
                ? "bg-emerald-600/20 text-emerald-300 border border-emerald-500/30"
                : "text-slate-300 hover:bg-slate-800 hover:text-white"
            }`}
          >
            <CreditCard className="w-4 h-4" />
            Contas a Pagar
          </button>

          <button
            type="button"
            onClick={() => setActiveTab("jobs")}
            className={`w-full flex items-center gap-2.5 px-3 py-2 rounded-lg text-xs font-semibold transition-colors cursor-pointer ${
              activeTab === "jobs"
                ? "bg-emerald-600/20 text-emerald-300 border border-emerald-500/30"
                : "text-slate-300 hover:bg-slate-800 hover:text-white"
            }`}
          >
            <Activity className="w-4 h-4" />
            Fila de Jobs (Async)
          </button>

          <div className="px-2.5 pt-5 pb-1 text-[10px] font-semibold uppercase tracking-wider text-slate-500">
            Módulos Clássicos
          </div>
          <a
            href="/"
            className="w-full flex items-center justify-between px-3 py-2 rounded-lg text-xs font-medium text-slate-300 hover:bg-slate-800 hover:text-white transition-colors"
          >
            <span>Abrir ERP Completo</span>
            <ArrowUpRight className="w-3.5 h-3.5 text-slate-400" />
          </a>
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
            <h1 className="text-base font-bold text-slate-900">
              {activeTab === "contas-a-pagar" ? "Contas a Pagar" : "Monitor de Jobs em Segundo Plano"}
            </h1>
            <p className="text-xs text-slate-500">
              {activeTab === "contas-a-pagar"
                ? "Agenda de vencimentos, filtros instantâneos e baixas idempotentes"
                : "Fila PostgreSQL com RLS estrito — zero timeout 502"}
            </p>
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
            </div>
          </div>
        </header>

        <main className="flex-1 p-6 max-w-7xl w-full mx-auto">
          {activeTab === "contas-a-pagar" ? (
            <ContasAPagarView tenantId={tenantId} />
          ) : (
            <JobsMonitorView tenantId={tenantId} />
          )}
        </main>
      </div>
    </div>
  );
}
