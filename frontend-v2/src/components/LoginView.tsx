import { useState, type FormEvent } from "react";
import { Lock, Mail, ArrowRight, ShieldCheck, Building2, Sparkles, ArrowLeft, User } from "lucide-react";
import { loginV2, redefinirSenhaV2, registerTenantV2, solicitarResetSenhaV2 } from "../lib/api";
import logoBrocollis from "../assets/logo-brocollis.webp";
import type { AuthSession } from "../types/api";

interface LoginViewProps {
  onSuccess: (session: AuthSession) => void;
}

const SEGMENTOS_WIZARD = [
  {
    codigo: "COMERCIO_BAIRRO",
    titulo: "Comércio Local / Loja de Bairro",
    desc: "Categorias simples para qualquer loja começar em 2 minutos.",
  },
  {
    codigo: "MERCADINHO",
    titulo: "Mercadinho, Mercearia & Padaria",
    desc: "Atacadão, hortifruti, açougue, energia de freezers e quebras.",
  },
  {
    codigo: "DEPOSITO_BEBIDAS",
    titulo: "Depósito de Bebidas & Conveniência",
    desc: "Distribuidoras, gelo, câmara fria, motoboys e entregas.",
  },
  {
    codigo: "MATERIAL_CONSTRUCAO",
    titulo: "Material de Construção & Ferragens",
    desc: "Materiais, frete, caminhão, funcionários e avarias.",
  },
  {
    codigo: "MODA_VAREJO",
    titulo: "Moda, Roupas & Acessórios",
    desc: "Fornecedores de moda, embalagens, aluguel e comissões.",
  },
  {
    codigo: "SERVICOS_BPO",
    titulo: "Serviços & Oficinas",
    desc: "Prestadores, equipe, aluguel e impostos mensais.",
  },
];

export function LoginView({ onSuccess }: LoginViewProps) {
  const [modo, setModo] = useState<"LOGIN" | "TRIAL" | "RESET">("LOGIN");
  const [passo, setPasso] = useState<1 | 2 | 3>(1);

  // Login
  const [email, setEmail] = useState("");
  const [senha, setSenha] = useState("");

  // Reset de senha
  const [resetToken, setResetToken] = useState("");
  const [novaSenha, setNovaSenha] = useState("");
  const [resetEnviado, setResetEnviado] = useState(false);
  const [sucessoMsg, setSucessoMsg] = useState("");

  // Trial Wizard
  const [adminNome, setAdminNome] = useState("");
  const [nomeEmpresa, setNomeEmpresa] = useState("");
  const [cnpj, setCnpj] = useState("");
  const [regime, setRegime] = useState("SIMPLES_NACIONAL");
  const [segmento, setSegmento] = useState("COMERCIO_BAIRRO");

  const [loading, setLoading] = useState(false);
  const [erro, setErro] = useState("");

  async function handleLogin(e: FormEvent) {
    e.preventDefault();
    setErro("");
    setLoading(true);
    try {
      const sess = await loginV2(email.trim(), senha);
      onSuccess(sess);
    } catch (err) {
      setErro(err instanceof Error ? err.message : "Falha ao autenticar.");
    } finally {
      setLoading(false);
    }
  }

  async function handleFinalizarTrial(e: FormEvent) {
    e.preventDefault();
    setErro("");
    setLoading(true);
    try {
      const sess = await registerTenantV2({
        admin_nome: adminNome.trim(),
        admin_email: email.trim(),
        admin_senha: senha,
        nome_empresa: nomeEmpresa.trim(),
        cnpj: cnpj.replace(/\D/g, ""),
        regime_tributario: regime,
        segmento_template: segmento,
      });
      onSuccess(sess);
    } catch (err) {
      setErro(err instanceof Error ? err.message : "Falha ao criar conta trial.");
    } finally {
      setLoading(false);
    }
  }

  return (
    <div className="min-h-screen bg-slate-950 flex items-center justify-center p-4">
      <div className="w-full max-w-4xl grid grid-cols-1 lg:grid-cols-12 rounded-2xl overflow-hidden shadow-2xl border border-slate-800 bg-white">
        {/* Painel Esquerdo: Posicionamento Comercial Brocollis Gestão */}
        <div className="hidden lg:flex lg:col-span-5 bg-gradient-to-br from-[#06382B] via-[#06382B] to-slate-950 p-8 text-white flex-col justify-between">
          <div className="space-y-6">
            <div className="flex items-center gap-3">
              <img
                src={logoBrocollis}
                alt="Brocollis Gestão"
                className="w-12 h-12 rounded-xl object-cover border border-emerald-400/30 shadow-lg shadow-emerald-950/50"
              />
              <div>
                <div className="text-lg font-extrabold leading-tight tracking-tight">Brocollis Gestão</div>
                <div className="text-[11px] text-emerald-300 font-semibold">por Brocollis Tecnologia</div>
              </div>
            </div>

            <div className="space-y-2.5 pt-2">
              <h2 className="text-2xl font-extrabold leading-snug tracking-tight">
                Saiba em 10 segundos se a sua empresa está dando lucro de verdade.
              </h2>
              <p className="text-xs text-slate-300 leading-relaxed">
                Feito para donos de comércio, mercadinhos, depósitos, lojas e serviços que querem sair das planilhas e dominar o caixa sem complicação.
              </p>
            </div>

            <div className="space-y-3 pt-2 text-xs text-slate-200">
              <div className="flex items-start gap-2.5">
                <Sparkles className="w-4 h-4 text-emerald-400 shrink-0 mt-0.5" />
                <span><strong>Fechamento de Caixa em 30s:</strong> Dinheiro, PIX e Cartões direto no Lucro do Mês.</span>
              </div>
              <div className="flex items-start gap-2.5">
                <Building2 className="w-4 h-4 text-emerald-400 shrink-0 mt-0.5" />
                <span><strong>Contas a Pagar & Fluxo 30d:</strong> saiba antes se vai faltar ou sobrar dinheiro.</span>
              </div>
              <div className="flex items-start gap-2.5">
                <ShieldCheck className="w-4 h-4 text-emerald-400 shrink-0 mt-0.5" />
                <span><strong>Preço fixo justo:</strong> sem cobrar mais caro quando a sua loja cresce.</span>
              </div>
            </div>
          </div>

          <div className="pt-6 border-t border-emerald-800/60 text-[11px] text-emerald-100/70 flex items-center justify-between">
            <span>Brocollis Tecnologia • Dados criptografados</span>
            <span className="text-emerald-300 font-semibold">100% na nuvem</span>
          </div>
        </div>

        {/* Painel Direito: Login / Trial */}
        <div className="lg:col-span-7 bg-white flex flex-col justify-center">
          <div className="bg-[#06382B] lg:bg-white px-6 py-5 lg:pt-7 lg:pb-2 text-white lg:text-slate-900 border-b border-emerald-900 lg:border-b-0">
            <div className="flex items-center justify-between gap-3">
              <div className="flex items-center gap-3">
                <img
                  src={logoBrocollis}
                  alt="Brocollis Gestão"
                  className="w-10 h-10 rounded-xl object-cover border border-emerald-400/30 lg:hidden"
                />
                <div>
                  <h1 className="text-lg font-bold leading-tight">
                    {modo === "LOGIN" ? "Acessar sua conta" : modo === "TRIAL" ? "Criar conta grátis (14 dias)" : "Redefinir senha"}
                  </h1>
                  <p className="text-xs text-slate-400 lg:text-slate-500">
                    {modo === "LOGIN"
                      ? "Entre com seu e-mail e senha para abrir o Painel do Dono"
                      : modo === "TRIAL"
                        ? `Passo ${passo} de 3 — pronto para usar em 2 minutos`
                        : "Recupere o acesso ao seu workspace"}
                  </p>
                </div>
              </div>
              {modo === "TRIAL" && (
                <span className="px-2.5 py-0.5 rounded-full bg-emerald-500/20 lg:bg-emerald-100 text-emerald-300 lg:text-emerald-800 text-[10px] font-bold uppercase">
                  Trial 14d
                </span>
              )}
            </div>
          </div>

        {modo === "LOGIN" ? (
          <form onSubmit={handleLogin} className="p-6 space-y-4">
            {erro && (
              <div className="rounded-lg bg-red-50 border border-red-200 px-3.5 py-2.5 text-sm text-red-700">
                {erro}
              </div>
            )}

            <div>
              <label className="block text-xs font-semibold uppercase tracking-wide text-slate-600 mb-1.5">
                E-mail corporativo
              </label>
              <div className="relative">
                <Mail className="w-4 h-4 text-slate-400 absolute left-3 top-1/2 -translate-y-1/2" />
                <input
                  type="email"
                  required
                  value={email}
                  onChange={(e) => setEmail(e.target.value)}
                  placeholder="seu@email.com.br"
                  className="w-full pl-9 pr-3 py-2.5 text-sm rounded-lg border border-slate-300 focus:outline-none focus:ring-2 focus:ring-emerald-500 focus:border-emerald-500"
                />
              </div>
            </div>

            <div>
              <label className="block text-xs font-semibold uppercase tracking-wide text-slate-600 mb-1.5">
                Senha
              </label>
              <div className="relative">
                <Lock className="w-4 h-4 text-slate-400 absolute left-3 top-1/2 -translate-y-1/2" />
                <input
                  type="password"
                  required
                  value={senha}
                  onChange={(e) => setSenha(e.target.value)}
                  placeholder="••••••••"
                  className="w-full pl-9 pr-3 py-2.5 text-sm rounded-lg border border-slate-300 focus:outline-none focus:ring-2 focus:ring-emerald-500 focus:border-emerald-500"
                />
              </div>
            </div>

            <button
              type="submit"
              disabled={loading}
              className="w-full py-2.5 px-4 rounded-lg bg-emerald-600 hover:bg-emerald-700 disabled:opacity-60 text-white font-semibold text-sm flex items-center justify-center gap-2 transition-colors cursor-pointer"
            >
              <span>{loading ? "Entrando..." : "Entrar no sistema"}</span>
              <ArrowRight className="w-4 h-4" />
            </button>

            <div className="text-right">
              <button
                type="button"
                onClick={() => {
                  setErro("");
                  setSucessoMsg("");
                  setResetEnviado(false);
                  setModo("RESET");
                }}
                className="text-xs font-semibold text-slate-500 hover:text-emerald-700 cursor-pointer"
              >
                Esqueci minha senha
              </button>
            </div>

            <div className="pt-2 border-t border-slate-100 text-center space-y-2">
              <button
                type="button"
                onClick={() => {
                  setErro("");
                  setModo("TRIAL");
                  setPasso(1);
                }}
                className="w-full py-2 px-4 rounded-lg border border-emerald-200 bg-emerald-50 hover:bg-emerald-100 text-emerald-800 font-semibold text-xs inline-flex items-center justify-center gap-1.5 cursor-pointer"
              >
                <Sparkles className="w-3.5 h-3.5" />
                Novo por aqui? Criar conta grátis (14 dias)
              </button>
              <div className="flex items-center justify-center gap-1.5 text-[11px] text-slate-400">
                <ShieldCheck className="w-3.5 h-3.5 text-emerald-600" />
                <span>Seus dados protegidos com criptografia bancária</span>
              </div>
            </div>
          </form>
        ) : modo === "RESET" ? (
          <form
            onSubmit={async (e) => {
              e.preventDefault();
              setErro("");
              setSucessoMsg("");
              setLoading(true);
              try {
                if (!resetEnviado) {
                  const res = await solicitarResetSenhaV2(email.trim());
                  setResetEnviado(true);
                  if (res.reset_token_dev) setResetToken(res.reset_token_dev);
                  setSucessoMsg(res.mensagem);
                } else {
                  const res = await redefinirSenhaV2(resetToken.trim(), novaSenha);
                  setSucessoMsg(res.mensagem);
                  setModo("LOGIN");
                  setSenha("");
                }
              } catch (err) {
                setErro(err instanceof Error ? err.message : "Erro ao recuperar senha.");
              } finally {
                setLoading(false);
              }
            }}
            className="p-6 space-y-4"
          >
            {erro && (
              <div className="rounded-lg bg-red-50 border border-red-200 px-3.5 py-2.5 text-sm text-red-700">
                {erro}
              </div>
            )}
            {sucessoMsg && (
              <div className="rounded-lg bg-emerald-50 border border-emerald-200 px-3.5 py-2.5 text-sm text-emerald-800">
                {sucessoMsg}
              </div>
            )}

            {!resetEnviado ? (
              <div>
                <label className="block text-xs font-semibold uppercase tracking-wide text-slate-600 mb-1.5">
                  E-mail cadastrado
                </label>
                <input
                  type="email"
                  required
                  value={email}
                  onChange={(e) => setEmail(e.target.value)}
                  placeholder="seu@email.com.br"
                  className="w-full px-3 py-2.5 text-sm rounded-lg border border-slate-300"
                />
              </div>
            ) : (
              <>
                <div>
                  <label className="block text-xs font-semibold uppercase tracking-wide text-slate-600 mb-1.5">
                    Código de recuperação
                  </label>
                  <input
                    type="text"
                    required
                    value={resetToken}
                    onChange={(e) => setResetToken(e.target.value)}
                    placeholder="Cole o código recebido no e-mail"
                    className="w-full px-3 py-2 text-xs font-mono rounded-lg border border-slate-300"
                  />
                </div>
                <div>
                  <label className="block text-xs font-semibold uppercase tracking-wide text-slate-600 mb-1.5">
                    Nova Senha (mín. 8 caracteres)
                  </label>
                  <input
                    type="password"
                    required
                    minLength={8}
                    value={novaSenha}
                    onChange={(e) => setNovaSenha(e.target.value)}
                    placeholder="••••••••"
                    className="w-full px-3 py-2.5 text-sm rounded-lg border border-slate-300"
                  />
                </div>
              </>
            )}

            <button
              type="submit"
              disabled={loading}
              className="w-full py-2.5 px-4 rounded-lg bg-emerald-600 hover:bg-emerald-700 disabled:opacity-60 text-white font-semibold text-sm cursor-pointer"
            >
              {loading ? "Processando..." : resetEnviado ? "Salvar Nova Senha" : "Enviar Código de Recuperação"}
            </button>

            <div className="pt-2 border-t border-slate-100 text-center">
              <button
                type="button"
                onClick={() => {
                  setErro("");
                  setModo("LOGIN");
                }}
                className="text-xs font-semibold text-slate-500 hover:text-slate-800 cursor-pointer"
              >
                Voltar para o Login
              </button>
            </div>
          </form>
        ) : (
          <form onSubmit={handleFinalizarTrial} className="p-6 space-y-4">
            {erro && (
              <div className="rounded-lg bg-red-50 border border-red-200 px-3.5 py-2.5 text-sm text-red-700">
                {erro}
              </div>
            )}

            {passo === 1 && (
              <div className="space-y-3">
                <div>
                  <label className="block text-xs font-semibold uppercase tracking-wide text-slate-600 mb-1">
                    Seu Nome
                  </label>
                  <div className="relative">
                    <User className="w-4 h-4 text-slate-400 absolute left-3 top-1/2 -translate-y-1/2" />
                    <input
                      type="text"
                      required
                      value={adminNome}
                      onChange={(e) => setAdminNome(e.target.value)}
                      placeholder="Ex: Maria Silva"
                      className="w-full pl-9 pr-3 py-2 text-sm rounded-lg border border-slate-300"
                    />
                  </div>
                </div>
                <div>
                  <label className="block text-xs font-semibold uppercase tracking-wide text-slate-600 mb-1">
                    E-mail corporativo
                  </label>
                  <div className="relative">
                    <Mail className="w-4 h-4 text-slate-400 absolute left-3 top-1/2 -translate-y-1/2" />
                    <input
                      type="email"
                      required
                      value={email}
                      onChange={(e) => setEmail(e.target.value)}
                      placeholder="financeiro@suaempresa.com.br"
                      className="w-full pl-9 pr-3 py-2 text-sm rounded-lg border border-slate-300"
                    />
                  </div>
                </div>
                <div>
                  <label className="block text-xs font-semibold uppercase tracking-wide text-slate-600 mb-1">
                    Crie uma Senha (mín. 8 caracteres)
                  </label>
                  <div className="relative">
                    <Lock className="w-4 h-4 text-slate-400 absolute left-3 top-1/2 -translate-y-1/2" />
                    <input
                      type="password"
                      required
                      minLength={8}
                      value={senha}
                      onChange={(e) => setSenha(e.target.value)}
                      placeholder="••••••••"
                      className="w-full pl-9 pr-3 py-2 text-sm rounded-lg border border-slate-300"
                    />
                  </div>
                </div>
                <button
                  type="button"
                  onClick={() => {
                    if (!adminNome.trim() || !email.trim() || senha.length < 8) {
                      setErro("Preencha nome, e-mail e uma senha com pelo menos 8 caracteres.");
                      return;
                    }
                    setErro("");
                    setPasso(2);
                  }}
                  className="w-full py-2.5 px-4 rounded-lg bg-emerald-600 hover:bg-emerald-700 text-white font-semibold text-sm flex items-center justify-center gap-2 cursor-pointer"
                >
                  <span>Próximo: Dados da Empresa</span>
                  <ArrowRight className="w-4 h-4" />
                </button>
              </div>
            )}

            {passo === 2 && (
              <div className="space-y-3">
                <div>
                  <label className="block text-xs font-semibold uppercase tracking-wide text-slate-600 mb-1">
                    Nome Fantasia da Empresa
                  </label>
                  <div className="relative">
                    <Building2 className="w-4 h-4 text-slate-400 absolute left-3 top-1/2 -translate-y-1/2" />
                    <input
                      type="text"
                      required
                      value={nomeEmpresa}
                      onChange={(e) => setNomeEmpresa(e.target.value)}
                      placeholder="Ex: Studio Moda Brasil"
                      className="w-full pl-9 pr-3 py-2 text-sm rounded-lg border border-slate-300"
                    />
                  </div>
                </div>
                <div>
                  <label className="block text-xs font-semibold uppercase tracking-wide text-slate-600 mb-1">
                    CNPJ
                  </label>
                  <input
                    type="text"
                    required
                    value={cnpj}
                    onChange={(e) => setCnpj(e.target.value)}
                    placeholder="00.000.000/0001-00"
                    className="w-full px-3 py-2 text-sm rounded-lg border border-slate-300"
                  />
                </div>
                <div>
                  <label className="block text-xs font-semibold uppercase tracking-wide text-slate-600 mb-1">
                    Regime Tributário
                  </label>
                  <select
                    value={regime}
                    onChange={(e) => setRegime(e.target.value)}
                    className="w-full px-3 py-2 text-sm rounded-lg border border-slate-300 bg-white"
                  >
                    <option value="SIMPLES_NACIONAL">Simples Nacional</option>
                    <option value="LUCRO_PRESUMIDO">Lucro Presumido</option>
                    <option value="LUCRO_REAL">Lucro Real</option>
                  </select>
                </div>
                <div className="flex gap-2">
                  <button
                    type="button"
                    onClick={() => setPasso(1)}
                    className="px-3 py-2.5 rounded-lg border border-slate-300 text-slate-700 text-xs font-semibold inline-flex items-center gap-1 cursor-pointer"
                  >
                    <ArrowLeft className="w-3.5 h-3.5" />
                    Voltar
                  </button>
                  <button
                    type="button"
                    onClick={() => {
                      if (!nomeEmpresa.trim() || cnpj.replace(/\D/g, "").length !== 14) {
                        setErro("Informe o nome da empresa e um CNPJ válido com 14 dígitos.");
                        return;
                      }
                      setErro("");
                      setPasso(3);
                    }}
                    className="flex-1 py-2.5 px-4 rounded-lg bg-emerald-600 hover:bg-emerald-700 text-white font-semibold text-sm flex items-center justify-center gap-2 cursor-pointer"
                  >
                    <span>Próximo: Escolher Segmento</span>
                    <ArrowRight className="w-4 h-4" />
                  </button>
                </div>
              </div>
            )}

            {passo === 3 && (
              <div className="space-y-3">
                <p className="text-xs text-slate-600">
                  Escolha o modelo de <strong>Plano de Contas e Centros de Custo</strong> para iniciar seu workspace pronto:
                </p>
                <div className="space-y-2">
                  {SEGMENTOS_WIZARD.map((seg) => (
                    <button
                      key={seg.codigo}
                      type="button"
                      onClick={() => setSegmento(seg.codigo)}
                      className={`w-full text-left p-3 rounded-xl border transition-colors cursor-pointer ${
                        segmento === seg.codigo
                          ? "border-emerald-600 bg-emerald-50/70"
                          : "border-slate-200 hover:bg-slate-50"
                      }`}
                    >
                      <div className="text-xs font-bold text-slate-900">{seg.titulo}</div>
                      <div className="text-[11px] text-slate-500 mt-0.5">{seg.desc}</div>
                    </button>
                  ))}
                </div>
                <div className="flex gap-2 pt-1">
                  <button
                    type="button"
                    onClick={() => setPasso(2)}
                    className="px-3 py-2.5 rounded-lg border border-slate-300 text-slate-700 text-xs font-semibold inline-flex items-center gap-1 cursor-pointer"
                  >
                    <ArrowLeft className="w-3.5 h-3.5" />
                    Voltar
                  </button>
                  <button
                    type="submit"
                    disabled={loading}
                    className="flex-1 py-2.5 px-4 rounded-lg bg-emerald-600 hover:bg-emerald-700 disabled:opacity-60 text-white font-semibold text-sm flex items-center justify-center gap-2 cursor-pointer"
                  >
                    <Sparkles className="w-4 h-4" />
                    <span>{loading ? "Criando ambiente..." : "Iniciar Trial de 14 Dias"}</span>
                  </button>
                </div>
              </div>
            )}

            <div className="pt-2 border-t border-slate-100 text-center">
              <button
                type="button"
                onClick={() => {
                  setErro("");
                  setModo("LOGIN");
                }}
                className="text-xs font-semibold text-slate-500 hover:text-slate-800 cursor-pointer"
              >
                Já tenho conta — voltar para o Login
              </button>
            </div>
          </form>
        )}
        </div>
      </div>
    </div>
  );
}
