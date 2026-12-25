import { useState, type FormEvent } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Building2, CreditCard, History, KeyRound, Landmark, Plug, Plus, RefreshCw, Search, Shield, Sparkles, Tags, Users } from "lucide-react";
import { IntegracoesTab } from "./IntegracoesTab";
import {
  aplicarTemplatePlanoContas,
  criarCentroCusto,
  criarEmpresa,
  criarUsuarioTenant,
  fetchAssinatura,
  fetchAuditLogs,
  fetchCentrosCusto,
  fetchCertificadoSefaz,
  fetchContasBancarias,
  fetchDocumentosSefaz,
  fetchEmpresas,
  fetchFornecedores,
  fetchUsuariosTenant,
  iniciarCheckoutAsaas,
  manifestarSefazNfe,
  salvarContaBancaria,
  salvarFornecedor,
  salvarPerfilModulos,
  sincronizarSefazDfe,
  uploadCertificadoSefaz,
} from "../lib/api";
import { formatBRL, formatDateBR, formatDocBr } from "../lib/format";

type AdminTab = "FORNECEDORES" | "CONTAS" | "CCUSTOS" | "EMPRESAS" | "USUARIOS" | "INTEGRACOES" | "CERTIFICADO" | "ASSINATURA" | "AUDITORIA";

export function AdminCadastrosView({
  tenantId,
  userRole = "FINANCEIRO",
  isSuperAdmin = false,
}: {
  tenantId: string;
  userRole?: string;
  isSuperAdmin?: boolean;
}) {
  const podeGerirUsuarios = userRole === "OWNER" || userRole === "DIRETOR_APROVADOR";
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

  // Empresas, Usuários e Certificado A1
  const [eRazao, setERazao] = useState("");
  const [eFantasia, setEFantasia] = useState("");
  const [eCnpj, setECnpj] = useState("");
  const [eRegime, setERegime] = useState("LUCRO_PRESUMIDO");

  const [uNome, setUNome] = useState("");
  const [uEmail, setUEmail] = useState("");
  const [uSenha, setUSenha] = useState("");
  const [uRole, setURole] = useState("FINANCEIRO");

  const [certFile, setCertFile] = useState<File | null>(null);
  const [certSenha, setCertSenha] = useState("");
  const [certUf, setCertUf] = useState("BA");
  const [msgAdmin, setMsgAdmin] = useState<{ tipo: "ok" | "erro"; texto: string } | null>(null);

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

  const { data: empresas = [] } = useQuery({
    queryKey: ["empresas", tenantId],
    queryFn: fetchEmpresas,
    enabled: tab === "EMPRESAS",
  });

  const { data: usuarios = [] } = useQuery({
    queryKey: ["usuarios-tenant", tenantId],
    queryFn: fetchUsuariosTenant,
    enabled: tab === "USUARIOS",
  });

  const { data: certInfo } = useQuery({
    queryKey: ["certificado-sefaz", tenantId],
    queryFn: fetchCertificadoSefaz,
    enabled: tab === "CERTIFICADO",
  });

  const { data: docsSefaz = [] } = useQuery({
    queryKey: ["sefaz-docs", tenantId],
    queryFn: fetchDocumentosSefaz,
    enabled: tab === "CERTIFICADO",
  });

  const manifestarMut = useMutation({
    mutationFn: (p: { chave: string; tp: "210210" | "210200" | "210220" }) => manifestarSefazNfe(p.chave, p.tp),
    onSuccess: (res) => {
      setMsgAdmin({
        tipo: res.sucesso ? "ok" : "erro",
        texto: `SEFAZ (${res.cStat}): ${res.xMotivo || "Evento processado."}`,
      });
      queryClient.invalidateQueries({ queryKey: ["sefaz-docs", tenantId] });
    },
    onError: (e) => setMsgAdmin({ tipo: "erro", texto: e instanceof Error ? e.message : "Erro ao manifestar NF-e." }),
  });

  const { data: assinatura } = useQuery({
    queryKey: ["assinatura", tenantId],
    queryFn: fetchAssinatura,
    enabled: tab === "ASSINATURA",
  });

  const aplicarTplMut = useMutation({
    mutationFn: aplicarTemplatePlanoContas,
    onSuccess: (res) => {
      setMsgAdmin({
        tipo: "ok",
        texto: `Template "${res.nome}" aplicado: ${res.criadas} nova(s) conta(s) adicionada(s) ao Plano de Contas.`,
      });
    },
    onError: (e) => setMsgAdmin({ tipo: "erro", texto: e instanceof Error ? e.message : "Erro ao aplicar template." }),
  });

  const checkoutAsaasMut = useMutation({
    mutationFn: iniciarCheckoutAsaas,
    onSuccess: (res) => {
      if (res.invoice_url) {
        window.open(res.invoice_url, "_blank", "noopener,noreferrer");
      }
      setMsgAdmin({
        tipo: "ok",
        texto: `Assinatura criada no Asaas (${res.subscription_id}). ${res.invoice_url ? "Link de pagamento aberto em nova aba." : ""}`,
      });
    },
    onError: (e) => setMsgAdmin({ tipo: "erro", texto: e instanceof Error ? e.message : "Erro ao iniciar checkout Asaas." }),
  });

  const criarEmpMut = useMutation({
    mutationFn: criarEmpresa,
    onSuccess: () => {
      setERazao("");
      setEFantasia("");
      setECnpj("");
      setMsgAdmin({ tipo: "ok", texto: "Empresa/Filial cadastrada com sucesso." });
      queryClient.invalidateQueries({ queryKey: ["empresas", tenantId] });
    },
    onError: (e) => setMsgAdmin({ tipo: "erro", texto: e instanceof Error ? e.message : "Erro ao cadastrar empresa." }),
  });

  const criarUsrMut = useMutation({
    mutationFn: criarUsuarioTenant,
    onSuccess: () => {
      setUNome("");
      setUEmail("");
      setUSenha("");
      setMsgAdmin({ tipo: "ok", texto: "Usuário criado e vinculado ao workspace." });
      queryClient.invalidateQueries({ queryKey: ["usuarios-tenant", tenantId] });
    },
    onError: (e) => setMsgAdmin({ tipo: "erro", texto: e instanceof Error ? e.message : "Erro ao criar usuário." }),
  });

  const uploadCertMut = useMutation({
    mutationFn: () => {
      if (!certFile) throw new Error("Selecione o arquivo .pfx ou .p12.");
      return uploadCertificadoSefaz(certFile, certSenha, certUf);
    },
    onSuccess: () => {
      setCertFile(null);
      setCertSenha("");
      setMsgAdmin({ tipo: "ok", texto: "Certificado Digital A1 salvo e criptografado com sucesso." });
      queryClient.invalidateQueries({ queryKey: ["certificado-sefaz", tenantId] });
    },
    onError: (e) => setMsgAdmin({ tipo: "erro", texto: e instanceof Error ? e.message : "Erro ao salvar certificado." }),
  });

  const syncSefazMut = useMutation({
    mutationFn: sincronizarSefazDfe,
    onSuccess: (res) => {
      setMsgAdmin({ tipo: "ok", texto: res.mensagem || `Sincronização SEFAZ concluída (${res.novos ?? 0} novo(s)).` });
      queryClient.invalidateQueries({ queryKey: ["certificado-sefaz", tenantId] });
    },
    onError: (e) => setMsgAdmin({ tipo: "erro", texto: e instanceof Error ? e.message : "Erro ao sincronizar SEFAZ." }),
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
            ["EMPRESAS", "Empresas / Filiais", Shield],
            ...(podeGerirUsuarios ? ([["USUARIOS", "Usuários & Perfis", Users]] as const) : []),
            ["INTEGRACOES", "Integrações (APIs)", Plug],
            ["CERTIFICADO", "Certificado A1 (SEFAZ)", KeyRound],
            ["ASSINATURA", "Plano & Templates", CreditCard],
            ["AUDITORIA", "Trilha de Auditoria", History],
          ] as const
        ).map(([id, label, Icon]) => (
          <button
            key={id}
            type="button"
            onClick={() => {
              setTab(id);
              setMsgAdmin(null);
            }}
            className={`inline-flex items-center gap-1.5 px-3.5 py-2 rounded-lg text-xs font-semibold cursor-pointer ${
              tab === id ? "bg-emerald-600 text-white" : "text-slate-600 hover:text-slate-900"
            }`}
          >
            <Icon className="w-3.5 h-3.5" />
            {label}
          </button>
        ))}
      </div>

      {msgAdmin && (
        <div
          className={`rounded-xl px-4 py-2.5 text-xs font-semibold border ${
            msgAdmin.tipo === "ok"
              ? "bg-emerald-50 border-emerald-200 text-emerald-800"
              : "bg-red-50 border-red-200 text-red-700"
          }`}
        >
          {msgAdmin.texto}
        </div>
      )}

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

      {tab === "EMPRESAS" && (
        <div className="space-y-4">
          <form
            onSubmit={(e) => {
              e.preventDefault();
              if (!eRazao.trim() || !eCnpj.trim()) return;
              criarEmpMut.mutate({
                razao_social: eRazao.trim(),
                nome_fantasia: eFantasia.trim() || eRazao.trim(),
                cnpj: eCnpj.replace(/\D/g, ""),
                regime_tributario: eRegime,
              });
            }}
            className="bg-white rounded-xl border border-slate-200 p-4 shadow-xs grid grid-cols-1 sm:grid-cols-5 gap-2.5 items-end"
          >
            <input type="text" required value={eRazao} onChange={(e) => setERazao(e.target.value)} placeholder="Razão Social" className="rounded-lg border border-slate-300 px-3 py-2 text-xs" />
            <input type="text" value={eFantasia} onChange={(e) => setEFantasia(e.target.value)} placeholder="Nome Fantasia / Filial" className="rounded-lg border border-slate-300 px-3 py-2 text-xs" />
            <input type="text" required value={eCnpj} onChange={(e) => setECnpj(e.target.value)} placeholder="CNPJ (14 dígitos)" className="rounded-lg border border-slate-300 px-3 py-2 text-xs" />
            <select value={eRegime} onChange={(e) => setERegime(e.target.value)} className="rounded-lg border border-slate-300 bg-white px-3 py-2 text-xs">
              <option value="SIMPLES_NACIONAL">Simples Nacional</option>
              <option value="LUCRO_PRESUMIDO">Lucro Presumido</option>
              <option value="LUCRO_REAL">Lucro Real</option>
            </select>
            <button type="submit" disabled={criarEmpMut.isPending} className="inline-flex items-center justify-center gap-1 bg-emerald-600 hover:bg-emerald-700 text-white font-semibold text-xs py-2 px-3 rounded-lg cursor-pointer">
              <Plus className="w-3.5 h-3.5" />
              Cadastrar Empresa
            </button>
          </form>

          <div className="bg-white rounded-xl border border-slate-200 shadow-xs overflow-hidden">
            <table className="w-full text-left border-collapse text-xs">
              <thead>
                <tr className="bg-slate-50 border-b border-slate-200 text-[11px] uppercase text-slate-500">
                  <th className="px-4 py-2.5">Razão Social / Fantasia</th>
                  <th className="px-4 py-2.5">CNPJ</th>
                  <th className="px-4 py-2.5">Regime Tributário</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-slate-100">
                {empresas.map((emp) => (
                  <tr key={emp.id}>
                    <td className="px-4 py-2.5">
                      <div className="font-semibold text-slate-900">{emp.nome_fantasia || emp.razao_social}</div>
                      <div className="text-[11px] text-slate-500">{emp.razao_social}</div>
                    </td>
                    <td className="px-4 py-2.5 font-mono text-slate-700">{formatDocBr(emp.cnpj)}</td>
                    <td className="px-4 py-2.5 text-slate-600">{emp.regime_tributario || "—"}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </div>
      )}

      {tab === "USUARIOS" && (
        <div className="space-y-4">
          <form
            onSubmit={(e) => {
              e.preventDefault();
              if (!uNome.trim() || !uEmail.trim() || !uSenha.trim()) return;
              criarUsrMut.mutate({ nome: uNome.trim(), email: uEmail.trim(), senha: uSenha, role: uRole });
            }}
            className="bg-white rounded-xl border border-slate-200 p-4 shadow-xs grid grid-cols-1 sm:grid-cols-5 gap-2.5 items-end"
          >
            <input type="text" required value={uNome} onChange={(e) => setUNome(e.target.value)} placeholder="Nome completo" className="rounded-lg border border-slate-300 px-3 py-2 text-xs" />
            <input type="email" required value={uEmail} onChange={(e) => setUEmail(e.target.value)} placeholder="E-mail corporativo" className="rounded-lg border border-slate-300 px-3 py-2 text-xs" />
            <input type="password" required minLength={8} value={uSenha} onChange={(e) => setUSenha(e.target.value)} placeholder="Senha (mín. 8 chars)" className="rounded-lg border border-slate-300 px-3 py-2 text-xs" />
            <select value={uRole} onChange={(e) => setURole(e.target.value)} className="rounded-lg border border-slate-300 bg-white px-3 py-2 text-xs">
              <option value="FINANCEIRO">Financeiro</option>
              <option value="DIRETOR_APROVADOR">Diretor Aprovador</option>
              <option value="CONTADOR_LEITURA">Contador (Leitura)</option>
              <option value="SOLICITANTE">Solicitante</option>
              <option value="OWNER">Owner (Administrador)</option>
            </select>
            <button type="submit" disabled={criarUsrMut.isPending} className="inline-flex items-center justify-center gap-1 bg-emerald-600 hover:bg-emerald-700 text-white font-semibold text-xs py-2 px-3 rounded-lg cursor-pointer">
              <Plus className="w-3.5 h-3.5" />
              Adicionar Usuário
            </button>
          </form>

          <div className="bg-white rounded-xl border border-slate-200 shadow-xs overflow-hidden">
            <table className="w-full text-left border-collapse text-xs">
              <thead>
                <tr className="bg-slate-50 border-b border-slate-200 text-[11px] uppercase text-slate-500">
                  <th className="px-4 py-2.5">Nome</th>
                  <th className="px-4 py-2.5">E-mail</th>
                  <th className="px-4 py-2.5">Perfil (RBAC)</th>
                  <th className="px-4 py-2.5">Status</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-slate-100">
                {usuarios.map((u) => (
                  <tr key={u.id}>
                    <td className="px-4 py-2.5 font-semibold text-slate-900">{u.nome}</td>
                    <td className="px-4 py-2.5 text-slate-600">{u.email}</td>
                    <td className="px-4 py-2.5">
                      {podeGerirUsuarios ? (
                        <select
                          value={u.role}
                          onChange={async (e) => {
                            try {
                              const { atualizarUsuarioTenant } = await import("../lib/api");
                              await atualizarUsuarioTenant(u.id, { role: e.target.value });
                              queryClient.invalidateQueries({ queryKey: ["usuarios-tenant", tenantId] });
                              setMsgAdmin({ tipo: "ok", texto: `Perfil de ${u.nome} atualizado para ${e.target.value}.` });
                            } catch (err) {
                              setMsgAdmin({ tipo: "erro", texto: err instanceof Error ? err.message : "Erro ao alterar perfil." });
                            }
                          }}
                          className="rounded border border-slate-300 bg-white px-2 py-1 text-[11px] font-semibold text-indigo-700"
                        >
                          <option value="OWNER">OWNER</option>
                          <option value="DIRETOR_APROVADOR">DIRETOR_APROVADOR</option>
                          <option value="FINANCEIRO">FINANCEIRO</option>
                          <option value="CONTADOR_LEITURA">CONTADOR_LEITURA</option>
                          <option value="SOLICITANTE">SOLICITANTE</option>
                        </select>
                      ) : (
                        <span className="rounded bg-indigo-50 text-indigo-700 px-2 py-0.5 font-semibold">{u.role}</span>
                      )}
                    </td>
                    <td className="px-4 py-2.5">
                      <div className="flex items-center gap-2">
                        <span className={`rounded px-2 py-0.5 font-semibold ${u.ativo ? "bg-emerald-50 text-emerald-700" : "bg-slate-100 text-slate-500"}`}>
                          {u.ativo ? "Ativo" : "Inativo"}
                        </span>
                        {podeGerirUsuarios && (
                          <button
                            type="button"
                            onClick={async () => {
                              try {
                                const { atualizarUsuarioTenant } = await import("../lib/api");
                                await atualizarUsuarioTenant(u.id, { ativo: !u.ativo });
                                queryClient.invalidateQueries({ queryKey: ["usuarios-tenant", tenantId] });
                                setMsgAdmin({ tipo: "ok", texto: `Usuário ${u.nome} ${!u.ativo ? "ativado" : "desativado"}.` });
                              } catch (err) {
                                setMsgAdmin({ tipo: "erro", texto: err instanceof Error ? err.message : "Erro ao alterar status." });
                              }
                            }}
                            className="text-[11px] font-semibold text-slate-500 hover:text-slate-900 underline cursor-pointer"
                          >
                            {u.ativo ? "Desativar" : "Ativar"}
                          </button>
                        )}
                      </div>
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </div>
      )}

      {tab === "CERTIFICADO" && (
        <div className="space-y-4">
          <div className="bg-white rounded-xl border border-slate-200 p-5 shadow-xs space-y-4">
            <div className="flex flex-wrap items-center justify-between gap-3">
              <div>
                <h3 className="text-sm font-bold text-slate-900">Certificado Digital A1 (ICP-Brasil • SEFAZ DF-e)</h3>
                <p className="text-xs text-slate-500 mt-0.5">
                  Usado para captura automática de NF-e, CT-e e NFS-e Nacional e emissão de guias GNRE/DIFAL.
                </p>
              </div>
              {certInfo?.configurado && (
                <button
                  type="button"
                  onClick={() => syncSefazMut.mutate()}
                  disabled={syncSefazMut.isPending}
                  className="inline-flex items-center gap-1.5 px-3.5 py-2 rounded-lg bg-slate-900 hover:bg-slate-800 text-white text-xs font-semibold cursor-pointer"
                >
                  <RefreshCw className={`w-3.5 h-3.5 ${syncSefazMut.isPending ? "animate-spin" : ""}`} />
                  {syncSefazMut.isPending ? "Sincronizando..." : "Sincronizar DF-e SEFAZ"}
                </button>
              )}
            </div>

            {certInfo?.configurado ? (
              <div className="rounded-xl bg-emerald-50 border border-emerald-200 p-4 text-xs text-emerald-900 grid grid-cols-1 sm:grid-cols-4 gap-3">
                <div>
                  <div className="text-[10px] uppercase font-bold text-emerald-700">CNPJ Titular</div>
                  <div className="font-mono font-semibold mt-0.5">{formatDocBr(certInfo.cnpj || "")}</div>
                </div>
                <div>
                  <div className="text-[10px] uppercase font-bold text-emerald-700">Razão Social</div>
                  <div className="font-semibold mt-0.5 truncate">{certInfo.razao_social || "—"}</div>
                </div>
                <div>
                  <div className="text-[10px] uppercase font-bold text-emerald-700">Validade</div>
                  <div className="font-semibold mt-0.5">{certInfo.valido_ate ? formatDateBR(certInfo.valido_ate.slice(0, 10)) : "—"}</div>
                </div>
                <div>
                  <div className="text-[10px] uppercase font-bold text-emerald-700">UF / Ambiente</div>
                  <div className="font-semibold mt-0.5">{certInfo.uf_autor || "BA"} • {certInfo.ambiente || "PRODUCAO"}</div>
                </div>
              </div>
            ) : (
              <div className="rounded-xl bg-amber-50 border border-amber-200 px-4 py-3 text-xs text-amber-800 font-medium">
                Nenhum Certificado A1 configurado neste workspace. Envie o arquivo .pfx/.p12 abaixo.
              </div>
            )}

            <form
              onSubmit={(e) => {
                e.preventDefault();
                uploadCertMut.mutate();
              }}
              className="grid grid-cols-1 sm:grid-cols-4 gap-2.5 items-end pt-2 border-t border-slate-100"
            >
              <div>
                <label className="block text-[11px] font-semibold text-slate-600 mb-1">Arquivo .PFX / .P12</label>
                <input
                  type="file"
                  accept=".pfx,.p12"
                  onChange={(e) => setCertFile(e.target.files?.[0] || null)}
                  className="w-full text-xs text-slate-600"
                />
              </div>
              <div>
                <label className="block text-[11px] font-semibold text-slate-600 mb-1">Senha do Certificado</label>
                <input
                  type="password"
                  required
                  value={certSenha}
                  onChange={(e) => setCertSenha(e.target.value)}
                  placeholder="••••••••"
                  className="w-full rounded-lg border border-slate-300 px-3 py-2 text-xs"
                />
              </div>
              <div>
                <label className="block text-[11px] font-semibold text-slate-600 mb-1">UF Autor</label>
                <input
                  type="text"
                  maxLength={2}
                  value={certUf}
                  onChange={(e) => setCertUf(e.target.value.toUpperCase())}
                  className="w-full rounded-lg border border-slate-300 px-3 py-2 text-xs uppercase"
                />
              </div>
              <button
                type="submit"
                disabled={uploadCertMut.isPending || !certFile}
                className="inline-flex items-center justify-center gap-1.5 bg-emerald-600 hover:bg-emerald-700 disabled:opacity-50 text-white font-semibold text-xs py-2 px-3 rounded-lg cursor-pointer"
              >
                <KeyRound className="w-3.5 h-3.5" />
                {uploadCertMut.isPending ? "Validando..." : "Salvar Certificado A1"}
              </button>
            </form>
          </div>

          {docsSefaz.length > 0 && (
            <div className="bg-white rounded-xl border border-slate-200 shadow-xs overflow-hidden">
              <div className="px-4 py-3 border-b border-slate-100 flex items-center justify-between">
                <span className="text-xs font-bold text-slate-800">
                  Documentos Capturados na SEFAZ DF-e ({docsSefaz.length})
                </span>
                <span className="text-[11px] text-slate-500">
                  Manifestação do Destinatário (Ciência 210210 / Confirmação 210200 / Desconhecimento 210220)
                </span>
              </div>
              <div className="overflow-x-auto">
                <table className="w-full text-left border-collapse text-xs">
                  <thead>
                    <tr className="bg-slate-50 border-b border-slate-200 text-[11px] uppercase text-slate-500">
                      <th className="px-4 py-2.5">Doc / Emissão</th>
                      <th className="px-4 py-2.5">Emitente</th>
                      <th className="px-4 py-2.5 text-right">Valor</th>
                      <th className="px-4 py-2.5">Status</th>
                      <th className="px-4 py-2.5 text-right">Manifestação SEFAZ</th>
                    </tr>
                  </thead>
                  <tbody className="divide-y divide-slate-100">
                    {docsSefaz.slice(0, 50).map((d) => (
                      <tr key={d.id} className="hover:bg-slate-50/70">
                        <td className="px-4 py-2">
                          <div className="font-semibold text-emerald-700">{d.tipo_doc} {d.numero_doc}</div>
                          <div className="text-[10px] text-slate-500">{d.data_emissao ? formatDateBR(d.data_emissao.slice(0, 10)) : "—"}</div>
                        </td>
                        <td className="px-4 py-2">
                          <div className="font-medium text-slate-900 truncate max-w-xs">{d.nome_emitente || "—"}</div>
                          <div className="text-[10px] font-mono text-slate-500">{formatDocBr(d.cnpj_emitente)}</div>
                        </td>
                        <td className="px-4 py-2 text-right font-semibold tabular-nums">{formatBRL(d.valor_total)}</td>
                        <td className="px-4 py-2">
                          <span className={`rounded px-2 py-0.5 text-[10px] font-bold ${
                            d.status === "CANCELADA_SEFAZ" || d.status === "DESCONHECIDA"
                              ? "bg-red-50 text-red-700"
                              : d.manifestado
                              ? "bg-emerald-50 text-emerald-700"
                              : "bg-slate-100 text-slate-600"
                          }`}>
                            {d.status || (d.manifestado ? "MANIFESTADA" : "PENDENTE")}
                          </span>
                        </td>
                        <td className="px-4 py-2 text-right whitespace-nowrap">
                          {d.tipo_doc === "NFE" && d.status !== "CANCELADA_SEFAZ" && (
                            <div className="inline-flex items-center gap-1">
                              <button
                                type="button"
                                disabled={manifestarMut.isPending}
                                onClick={() => manifestarMut.mutate({ chave: d.chave_acesso, tp: "210210" })}
                                className="px-2 py-1 rounded border border-slate-300 bg-white hover:bg-slate-50 text-[10px] font-semibold text-slate-700 cursor-pointer"
                              >
                                Ciência
                              </button>
                              <button
                                type="button"
                                disabled={manifestarMut.isPending}
                                onClick={() => manifestarMut.mutate({ chave: d.chave_acesso, tp: "210200" })}
                                className="px-2 py-1 rounded border border-emerald-300 bg-emerald-50 hover:bg-emerald-100 text-[10px] font-semibold text-emerald-800 cursor-pointer"
                              >
                                Confirmar
                              </button>
                              <button
                                type="button"
                                disabled={manifestarMut.isPending}
                                onClick={() => manifestarMut.mutate({ chave: d.chave_acesso, tp: "210220" })}
                                className="px-2 py-1 rounded border border-red-200 bg-red-50 hover:bg-red-100 text-[10px] font-semibold text-red-700 cursor-pointer"
                              >
                                Desconhecer
                              </button>
                            </div>
                          )}
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            </div>
          )}
        </div>
      )}

      {tab === "ASSINATURA" && (
        <div className="space-y-4">
          {assinatura && (
            <div className="bg-white rounded-xl border border-slate-200 p-5 shadow-xs space-y-4">
              <div className="flex flex-wrap items-center justify-between gap-3">
                <div>
                  <div className="text-[11px] uppercase font-bold text-slate-500">Plano Ativo do Workspace</div>
                  <h3 className="text-base font-bold text-slate-900 mt-0.5">
                    {assinatura.plano_nome}{" "}
                    <span className="ml-2 rounded bg-emerald-50 border border-emerald-200 text-emerald-700 px-2 py-0.5 text-xs font-bold">
                      {assinatura.status_assinatura}
                    </span>
                  </h3>
                </div>
                <div className="text-right">
                  <div className="text-[11px] uppercase font-bold text-slate-500">Referência Mensal</div>
                  <div className="text-lg font-extrabold text-emerald-700">{formatBRL(assinatura.preco_mensal_brl)}/mês</div>
                </div>
              </div>

              <div className="grid grid-cols-1 sm:grid-cols-2 gap-4 pt-3 border-t border-slate-100 text-xs">
                <div className="rounded-lg bg-slate-50 border border-slate-200 p-3.5">
                  <div className="flex justify-between font-semibold text-slate-700 mb-1.5">
                    <span>Empresas / CNPJs</span>
                    <span>
                      {assinatura.uso.empresas_ativas} / {assinatura.uso.max_empresas}
                    </span>
                  </div>
                  <div className="h-2 rounded-full bg-slate-200 overflow-hidden">
                    <div
                      className="h-full bg-emerald-600"
                      style={{
                        width: `${Math.min(100, Math.round((assinatura.uso.empresas_ativas / Math.max(1, assinatura.uso.max_empresas)) * 100))}%`,
                      }}
                    />
                  </div>
                </div>

                <div className="rounded-lg bg-slate-50 border border-slate-200 p-3.5">
                  <div className="flex justify-between font-semibold text-slate-700 mb-1.5">
                    <span>Usuários Ativos</span>
                    <span>
                      {assinatura.uso.usuarios_ativos} / {assinatura.uso.max_usuarios}
                    </span>
                  </div>
                  <div className="h-2 rounded-full bg-slate-200 overflow-hidden">
                    <div
                      className="h-full bg-indigo-600"
                      style={{
                        width: `${Math.min(100, Math.round((assinatura.uso.usuarios_ativos / Math.max(1, assinatura.uso.max_usuarios)) * 100))}%`,
                      }}
                    />
                  </div>
                </div>
              </div>

              {podeGerirUsuarios && (
                <div className="pt-3 border-t border-slate-100 flex flex-wrap items-center justify-between gap-2">
                  <span className="text-xs text-slate-600 font-medium">
                    Licenças oficiais Brocollis Gestão (PIX, Boleto ou Cartão):
                  </span>
                  <div className="flex flex-wrap items-center gap-2">
                    {[
                      { cod: "ESSENCIAL", label: "Essencial — R$ 97/mês" },
                      { cod: "GESTAO_PRO", label: "Gestão Pro — R$ 167/mês" },
                    ].map(({ cod, label }) => (
                      <button
                        key={cod}
                        type="button"
                        disabled={checkoutAsaasMut.isPending}
                        onClick={() => checkoutAsaasMut.mutate(cod)}
                        className={`px-3.5 py-1.5 rounded-lg text-xs font-semibold cursor-pointer ${
                          assinatura.plano_codigo === cod
                            ? "border border-emerald-300 bg-emerald-50 text-emerald-800"
                            : "bg-emerald-600 hover:bg-emerald-700 text-white"
                        }`}
                      >
                        {label}
                      </button>
                    ))}
                  </div>
                </div>
              )}
            </div>
          )}

          <div className="bg-white rounded-xl border border-slate-200 p-5 shadow-xs space-y-3">
            <div className="flex items-center gap-2">
              <Sparkles className="w-4 h-4 text-emerald-600" />
              <h3 className="text-sm font-bold text-slate-900">Perfil do Negócio & Módulos do Menu</h3>
            </div>
            <p className="text-xs text-slate-500">
              Escolha o nível de simplicidade ideal para este workspace. Comércios de bairro ficam com menu enxuto (só 7 telas essenciais); operações maiores ativam todos os módulos.
            </p>
            <div className="grid grid-cols-1 md:grid-cols-3 gap-3 pt-1">
              {(assinatura?.perfis_disponiveis || []).map((pf) => {
                const ativo = (assinatura?.perfil_modulos || "EMPRESARIAL_COMPLETO") === pf.codigo;
                return (
                  <div
                    key={pf.codigo}
                    className={`rounded-xl border p-4 flex flex-col justify-between gap-3 ${
                      ativo ? "border-emerald-400 bg-emerald-50/50" : "border-slate-200 bg-white"
                    }`}
                  >
                    <div>
                      <div className="flex items-center justify-between gap-2">
                        <span className="text-xs font-bold text-slate-900">{pf.nome}</span>
                        {ativo && (
                          <span className="rounded-full bg-emerald-600 text-white px-2 py-0.5 text-[10px] font-bold">
                            ATIVO
                          </span>
                        )}
                      </div>
                      <p className="text-[11px] text-slate-500 mt-1">{pf.descricao}</p>
                    </div>
                    <button
                      type="button"
                      disabled={ativo}
                      onClick={async () => {
                        try {
                          const r = await salvarPerfilModulos(pf.codigo);
                          setMsgAdmin({ tipo: "ok", texto: `Perfil alterado para "${r.nome}". O menu lateral já foi atualizado!` });
                          queryClient.invalidateQueries({ queryKey: ["assinatura", tenantId] });
                        } catch (e) {
                          setMsgAdmin({ tipo: "erro", texto: e instanceof Error ? e.message : "Erro ao salvar perfil." });
                        }
                      }}
                      className={`w-full py-2 px-3 rounded-lg text-xs font-semibold cursor-pointer ${
                        ativo
                          ? "bg-emerald-100 text-emerald-800 cursor-default"
                          : "bg-slate-900 hover:bg-slate-800 text-white"
                      }`}
                    >
                      {ativo ? "Perfil Selecionado" : "Ativar este Perfil"}
                    </button>
                  </div>
                );
              })}
            </div>
          </div>

          <div className="bg-white rounded-xl border border-slate-200 p-5 shadow-xs space-y-3">
            <div className="flex items-center gap-2">
              <Sparkles className="w-4 h-4 text-emerald-600" />
              <h3 className="text-sm font-bold text-slate-900">Templates de Plano de Contas por Segmento (Onboarding Rápido)</h3>
            </div>
            <p className="text-xs text-slate-500">
              Aplique contas padronizadas para o segmento deste workspace sem duplicar códigos já existentes.
            </p>
            <div className="grid grid-cols-1 md:grid-cols-3 gap-3 pt-1">
              {(assinatura?.templates_disponiveis || []).map((tpl) => (
                <div key={tpl.codigo} className="rounded-xl border border-slate-200 p-4 flex flex-col justify-between gap-3">
                  <div>
                    <div className="text-xs font-bold text-slate-900">{tpl.nome}</div>
                    <p className="text-[11px] text-slate-500 mt-1">{tpl.descricao}</p>
                  </div>
                  <button
                    type="button"
                    disabled={aplicarTplMut.isPending}
                    onClick={() => aplicarTplMut.mutate(tpl.codigo)}
                    className="w-full py-2 px-3 rounded-lg bg-slate-900 hover:bg-slate-800 text-white text-xs font-semibold cursor-pointer"
                  >
                    Aplicar ({tpl.qtd_contas} contas)
                  </button>
                </div>
              ))}
            </div>
          </div>

          {isSuperAdmin && (
            <div className="bg-white rounded-xl border border-rose-200 p-5 shadow-xs flex flex-wrap items-center justify-between gap-3">
              <div>
                <h3 className="text-sm font-bold text-rose-900">Zerar Base & Criar Ambiente de Demonstração (Comércio Local)</h3>
                <p className="text-xs text-slate-600 mt-0.5">
                  Apaga os workspaces anteriores e cria o workspace <strong>Mercado & Adega Modelo (Demo)</strong> pronto para reuniões de venda (com lucro real, caixa positivo e contas do dia).
                </p>
              </div>
              <button
                type="button"
                onClick={async () => {
                  if (
                    !window.confirm(
                      "ATENÇÃO: Isso vai apagar definitivamente todos os dados dos workspaces anteriores e criar o workspace limpo 'Mercado & Adega Modelo (Demo)'. Deseja continuar?"
                    )
                  ) {
                    return;
                  }
                  try {
                    const { resetarBaseCriarDemo } = await import("../lib/api");
                    const res = await resetarBaseCriarDemo();
                    setMsgAdmin({ tipo: "ok", texto: res.mensagem });
                    setTimeout(() => window.location.reload(), 1200);
                  } catch (e) {
                    setMsgAdmin({ tipo: "erro", texto: e instanceof Error ? e.message : "Erro ao criar ambiente Demo." });
                  }
                }}
                className="px-4 py-2 rounded-lg bg-rose-600 hover:bg-rose-700 text-white text-xs font-bold cursor-pointer"
              >
                Zerar & Criar Demo Comercial
              </button>
            </div>
          )}

          {podeGerirUsuarios && (
            <div className="bg-white rounded-xl border border-slate-200 p-5 shadow-xs flex flex-wrap items-center justify-between gap-3">
              <div>
                <h3 className="text-sm font-bold text-slate-900">Portabilidade & Compliance LGPD (Backup Completo)</h3>
                <p className="text-xs text-slate-500 mt-0.5">
                  Baixe um arquivo .ZIP com todos os dados deste workspace (empresas, plano de contas, títulos, rateios, POs e trilha de auditoria).
                </p>
              </div>
              <button
                type="button"
                onClick={async () => {
                  try {
                    const { baixarBackupLgpdZip } = await import("../lib/api");
                    await baixarBackupLgpdZip();
                    setMsgAdmin({ tipo: "ok", texto: "Backup LGPD (.ZIP) gerado e baixado com sucesso!" });
                  } catch (e) {
                    setMsgAdmin({ tipo: "erro", texto: e instanceof Error ? e.message : "Erro ao exportar backup LGPD." });
                  }
                }}
                className="px-4 py-2 rounded-lg bg-slate-900 hover:bg-slate-800 text-white text-xs font-semibold cursor-pointer"
              >
                Baixar Backup Completo (LGPD .ZIP)
              </button>
            </div>
          )}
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
      {tab === "INTEGRACOES" && <IntegracoesTab tenantId={tenantId} />}
    </div>
  );
}
