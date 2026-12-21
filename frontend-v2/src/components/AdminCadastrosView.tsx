import { useState, type FormEvent } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Building2, History, Landmark, Plus, Search, Tags } from "lucide-react";
import {
  criarCentroCusto,
  fetchAuditLogs,
  fetchCentrosCusto,
  fetchContasBancarias,
  fetchFornecedores,
  salvarContaBancaria,
  salvarFornecedor,
} from "../lib/api";
import { formatDocBr } from "../lib/format";

type AdminTab = "FORNECEDORES" | "CONTAS" | "CCUSTOS" | "AUDITORIA";

export function AdminCadastrosView({ tenantId }: { tenantId: string }) {
  const queryClient = useQueryClient();
  const [tab, setTab] = useState<AdminTab>("FORNECEDORES");
  const [buscaForn, setBuscaForn] = useState("");

  // Form states
  const [fNome, setFNome] = useState("");
  const [fCnpj, setFCnpj] = useState("");
  const [fPix, setFPix] = useState("");
  const [fBanco, setFBanco] = useState("");

  const [cBancoCod, setCBancoCod] = useState("341");
  const [cBancoNome, setCBancoNome] = useState("BANCO ITAU SA");
  const [cAgencia, setCAgencia] = useState("");
  const [cConta, setCConta] = useState("");
  const [cDac, setCDac] = useState("0");

  const [ccCod, setCcCod] = useState("");
  const [ccNome, setCcNome] = useState("");

  const { data: fornecedores = [] } = useQuery({
    queryKey: ["fornecedores", tenantId],
    queryFn: fetchFornecedores,
    enabled: tab === "FORNECEDORES",
  });

  const { data: contas = [] } = useQuery({
    queryKey: ["contas-bancarias", tenantId],
    queryFn: fetchContasBancarias,
    enabled: tab === "CONTAS",
  });

  const { data: ccustos = [] } = useQuery({
    queryKey: ["centros-custo", tenantId],
    queryFn: fetchCentrosCusto,
    enabled: tab === "CCUSTOS",
  });

  const { data: logs = [] } = useQuery({
    queryKey: ["audit-logs", tenantId],
    queryFn: fetchAuditLogs,
    enabled: tab === "AUDITORIA",
  });

  const salvarFornMut = useMutation({
    mutationFn: salvarFornecedor,
    onSuccess: () => {
      setFNome("");
      setFCnpj("");
      setFPix("");
      setFBanco("");
      queryClient.invalidateQueries({ queryKey: ["fornecedores", tenantId] });
    },
  });

  const salvarContaMut = useMutation({
    mutationFn: salvarContaBancaria,
    onSuccess: () => {
      setCAgencia("");
      setCConta("");
      queryClient.invalidateQueries({ queryKey: ["contas-bancarias", tenantId] });
    },
  });

  const salvarCcMut = useMutation({
    mutationFn: criarCentroCusto,
    onSuccess: () => {
      setCcCod("");
      setCcNome("");
      queryClient.invalidateQueries({ queryKey: ["centros-custo", tenantId] });
    },
  });

  const fornsFiltrados = fornecedores.filter((f) => {
    const q = buscaForn.trim().toLowerCase();
    if (!q) return true;
    return f.razao_social.toLowerCase().includes(q) || f.cnpj_cpf.toLowerCase().includes(q);
  });

  function onAddFornecedor(e: FormEvent) {
    e.preventDefault();
    if (!fNome.trim() || !fCnpj.trim()) return;
    salvarFornMut.mutate({
      nome: fNome.trim(),
      cnpj: fCnpj.replace(/\D/g, ""),
      pix_chave: fPix.trim(),
      dados_banco: fBanco.trim(),
    });
  }

  function onAddConta(e: FormEvent) {
    e.preventDefault();
    if (!cAgencia.trim() || !cConta.trim()) return;
    salvarContaMut.mutate({
      banco_codigo: cBancoCod.trim(),
      banco_nome: cBancoNome.trim(),
      agencia: cAgencia.trim(),
      conta: cConta.trim(),
      dac: cDac.trim() || "0",
    });
  }

  function onAddCc(e: FormEvent) {
    e.preventDefault();
    if (!ccCod.trim() || !ccNome.trim()) return;
    salvarCcMut.mutate({ codigo: ccCod.trim(), nome: ccNome.trim() });
  }

  return (
    <div className="space-y-4">
      <div className="flex flex-wrap items-center gap-1.5 bg-white border border-slate-200 p-1.5 rounded-xl w-fit shadow-xs">
        {(
          [
            ["FORNECEDORES", "Fornecedores & Colaboradores", Building2],
            ["CONTAS", "Contas Bancárias", Landmark],
            ["CCUSTOS", "Centros de Custo", Tags],
            ["AUDITORIA", "Trilha de Auditoria", History],
          ] as const
        ).map(([id, label, Icon]) => (
          <button
            key={id}
            type="button"
            onClick={() => setTab(id)}
            className={`inline-flex items-center gap-1.5 px-3.5 py-2 rounded-lg text-xs font-semibold cursor-pointer ${
              tab === id ? "bg-emerald-600 text-white" : "text-slate-600 hover:text-slate-900"
            }`}
          >
            <Icon className="w-3.5 h-3.5" />
            {label}
          </button>
        ))}
      </div>

      {tab === "FORNECEDORES" && (
        <div className="space-y-4">
          <form onSubmit={onAddFornecedor} className="bg-white rounded-xl border border-slate-200 p-4 shadow-xs grid grid-cols-1 sm:grid-cols-5 gap-2.5 items-end">
            <input type="text" required value={fNome} onChange={(e) => setFNome(e.target.value)} placeholder="Razão Social / Nome" className="rounded-lg border border-slate-300 px-3 py-2 text-xs" />
            <input type="text" required value={fCnpj} onChange={(e) => setFCnpj(e.target.value)} placeholder="CPF / CNPJ" className="rounded-lg border border-slate-300 px-3 py-2 text-xs" />
            <input type="text" value={fPix} onChange={(e) => setFPix(e.target.value)} placeholder="Chave PIX (opcional)" className="rounded-lg border border-slate-300 px-3 py-2 text-xs" />
            <input type="text" value={fBanco} onChange={(e) => setFBanco(e.target.value)} placeholder="Banco Ag/Cc (opcional)" className="rounded-lg border border-slate-300 px-3 py-2 text-xs" />
            <button type="submit" disabled={salvarFornMut.isPending} className="inline-flex items-center justify-center gap-1 bg-emerald-600 hover:bg-emerald-700 text-white font-semibold text-xs py-2 px-3 rounded-lg cursor-pointer">
              <Plus className="w-3.5 h-3.5" />
              Salvar Fornecedor
            </button>
          </form>

          <div className="bg-white rounded-xl border border-slate-200 shadow-xs overflow-hidden">
            <div className="p-3 border-b border-slate-100 flex items-center justify-between gap-2">
              <span className="text-xs font-bold text-slate-700">{fornsFiltrados.length} cadastro(s)</span>
              <div className="relative w-64">
                <Search className="w-3.5 h-3.5 text-slate-400 absolute left-3 top-1/2 -translate-y-1/2" />
                <input type="search" value={buscaForn} onChange={(e) => setBuscaForn(e.target.value)} placeholder="Buscar nome ou CNPJ..." className="w-full pl-8 pr-3 py-1.5 text-xs rounded-lg border border-slate-300" />
              </div>
            </div>
            <div className="overflow-x-auto">
              <table className="w-full text-left border-collapse text-xs">
                <thead>
                  <tr className="bg-slate-50 border-b border-slate-200 text-[11px] uppercase text-slate-500">
                    <th className="px-4 py-2.5">Razão Social / Nome</th>
                    <th className="px-4 py-2.5">CPF / CNPJ</th>
                    <th className="px-4 py-2.5">PIX / Dados Bancários</th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-slate-100">
                  {fornsFiltrados.slice(0, 150).map((f) => (
                    <tr key={f.id} className="hover:bg-slate-50/80">
                      <td className="px-4 py-2.5 font-semibold text-slate-900">{f.razao_social}</td>
                      <td className="px-4 py-2.5 tabular-nums text-slate-600">{formatDocBr(f.cnpj_cpf)}</td>
                      <td className="px-4 py-2.5 font-mono text-[11px] text-slate-600">
                        {[f.pix_chave && `PIX: ${f.pix_chave}`, f.dados_banco].filter(Boolean).join(" • ") || "—"}
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          </div>
        </div>
      )}

      {tab === "CONTAS" && (
        <div className="space-y-4">
          <form onSubmit={onAddConta} className="bg-white rounded-xl border border-slate-200 p-4 shadow-xs grid grid-cols-2 sm:grid-cols-6 gap-2.5 items-end">
            <input type="text" required value={cBancoCod} onChange={(e) => setCBancoCod(e.target.value)} placeholder="Cód Banco (341)" className="rounded-lg border border-slate-300 px-3 py-2 text-xs" />
            <input type="text" required value={cBancoNome} onChange={(e) => setCBancoNome(e.target.value)} placeholder="Nome Banco" className="rounded-lg border border-slate-300 px-3 py-2 text-xs" />
            <input type="text" required value={cAgencia} onChange={(e) => setCAgencia(e.target.value)} placeholder="Agência" className="rounded-lg border border-slate-300 px-3 py-2 text-xs" />
            <input type="text" required value={cConta} onChange={(e) => setCConta(e.target.value)} placeholder="Conta" className="rounded-lg border border-slate-300 px-3 py-2 text-xs" />
            <input type="text" value={cDac} onChange={(e) => setCDac(e.target.value)} placeholder="DAC" className="rounded-lg border border-slate-300 px-3 py-2 text-xs" />
            <button type="submit" disabled={salvarContaMut.isPending} className="inline-flex items-center justify-center gap-1 bg-emerald-600 hover:bg-emerald-700 text-white font-semibold text-xs py-2 px-3 rounded-lg cursor-pointer">
              <Plus className="w-3.5 h-3.5" />
              Adicionar
            </button>
          </form>

          <div className="bg-white rounded-xl border border-slate-200 shadow-xs overflow-hidden">
            <table className="w-full text-left border-collapse text-xs">
              <thead>
                <tr className="bg-slate-50 border-b border-slate-200 text-[11px] uppercase text-slate-500">
                  <th className="px-4 py-2.5">Banco</th>
                  <th className="px-4 py-2.5">Agência / Conta</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-slate-100">
                {contas.map((c) => (
                  <tr key={c.id}>
                    <td className="px-4 py-2.5 font-semibold text-slate-900">{c.banco_codigo} — {c.banco_nome}</td>
                    <td className="px-4 py-2.5 font-mono text-slate-700">Ag {c.agencia} • Cc {c.conta}-{c.dac}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </div>
      )}

      {tab === "CCUSTOS" && (
        <div className="space-y-4">
          <form onSubmit={onAddCc} className="bg-white rounded-xl border border-slate-200 p-4 shadow-xs flex flex-wrap gap-2.5">
            <input type="text" required value={ccCod} onChange={(e) => setCcCod(e.target.value)} placeholder="Código (ex: MKT)" className="w-36 rounded-lg border border-slate-300 px-3 py-2 text-xs" />
            <input type="text" required value={ccNome} onChange={(e) => setCcNome(e.target.value)} placeholder="Nome do Centro de Custo" className="flex-1 min-w-52 rounded-lg border border-slate-300 px-3 py-2 text-xs" />
            <button type="submit" disabled={salvarCcMut.isPending} className="inline-flex items-center gap-1 bg-emerald-600 hover:bg-emerald-700 text-white font-semibold text-xs py-2 px-4 rounded-lg cursor-pointer">
              <Plus className="w-3.5 h-3.5" />
              Criar Centro de Custo
            </button>
          </form>

          <div className="bg-white rounded-xl border border-slate-200 shadow-xs overflow-hidden">
            <table className="w-full text-left border-collapse text-xs">
              <thead>
                <tr className="bg-slate-50 border-b border-slate-200 text-[11px] uppercase text-slate-500">
                  <th className="px-4 py-2.5">Código</th>
                  <th className="px-4 py-2.5">Nome</th>
                  <th className="px-4 py-2.5">Bloco / Gestor</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-slate-100">
                {ccustos.map((c) => (
                  <tr key={c.id}>
                    <td className="px-4 py-2.5 font-mono font-semibold text-emerald-700">{c.codigo}</td>
                    <td className="px-4 py-2.5 font-semibold text-slate-900">{c.nome}</td>
                    <td className="px-4 py-2.5 text-slate-600">{[c.bloco, c.responsavel].filter(Boolean).join(" • ") || "—"}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </div>
      )}

      {tab === "AUDITORIA" && (
        <div className="bg-white rounded-xl border border-slate-200 shadow-xs overflow-hidden">
          <table className="w-full text-left border-collapse text-xs">
            <thead>
              <tr className="bg-slate-50 border-b border-slate-200 text-[11px] uppercase text-slate-500">
                <th className="px-4 py-2.5">Data / Hora</th>
                <th className="px-4 py-2.5">Usuário</th>
                <th className="px-4 py-2.5">Ação</th>
                <th className="px-4 py-2.5">Entidade</th>
                <th className="px-4 py-2.5">IP</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-slate-100">
              {logs.map((l) => (
                <tr key={l.id} className="hover:bg-slate-50/80">
                  <td className="px-4 py-2 tabular-nums whitespace-nowrap">{new Date(l.criado_em).toLocaleString("pt-BR")}</td>
                  <td className="px-4 py-2 font-medium text-slate-800">{l.usuario_email}</td>
                  <td className="px-4 py-2">
                    <span className="rounded bg-slate-100 px-2 py-0.5 font-semibold text-slate-700">{l.acao}</span>
                  </td>
                  <td className="px-4 py-2 text-slate-600">{l.entidade}</td>
                  <td className="px-4 py-2 font-mono text-[11px] text-slate-500">{l.ip_origem || "—"}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
    </div>
  );
}
