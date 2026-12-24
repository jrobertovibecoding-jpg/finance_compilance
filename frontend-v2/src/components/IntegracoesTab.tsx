import { useState, type FormEvent } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import {
  CheckCircle2,
  Landmark,
  Plug,
  RefreshCw,
  Settings2,
  ShieldCheck,
  Trash2,
  X,
  XCircle,
} from "lucide-react";
import {
  conciliarRepassesPagarme,
  desconectarIntegracao,
  fetchCentrosCusto,
  fetchIntegracoes,
  salvarIntegracao,
  sincronizarIntegracaoMicrovix,
  sincronizarIntegracaoPagarme,
  testarIntegracaoMicrovix,
  testarIntegracaoPagarme,
  type IntegracaoItem,
} from "../lib/api";
import { formatBRL } from "../lib/format";

export function IntegracoesTab({ tenantId }: { tenantId: string }) {
  const queryClient = useQueryClient();
  const [editando, setEditando] = useState<IntegracaoItem | null>(null);
  const [apiKey, setApiKey] = useState("");
  const [clientId, setClientId] = useState("");
  const [clientSecret, setClientSecret] = useState("");
  const [sellerId, setSellerId] = useState("");
  const [ccId, setCcId] = useState("");
  const [ambiente, setAmbiente] = useState("PRODUCAO");
  const [diasAtras, setDiasAtras] = useState(30);
  const [banner, setBanner] = useState<{ tipo: "ok" | "erro"; texto: string } | null>(null);

  const { data: integracoes = [], isLoading, error, refetch } = useQuery({
    queryKey: ["integracoes", tenantId],
    queryFn: fetchIntegracoes,
    staleTime: 20_000,
  });

  const { data: centrosCusto = [] } = useQuery({
    queryKey: ["centros-custo", tenantId],
    queryFn: fetchCentrosCusto,
    staleTime: 120_000,
  });

  const salvarMut = useMutation({
    mutationFn: () =>
      salvarIntegracao(editando!.provedor, {
        ativo: true,
        ambiente,
        api_key: apiKey.trim() || undefined,
        client_id: clientId.trim() || undefined,
        client_secret: clientSecret.trim() || undefined,
        seller_id: sellerId.trim() || undefined,
        centro_custo_id: ccId || undefined,
      }),
    onSuccess: () => {
      setBanner({ tipo: "ok", texto: `Credenciais de ${editando?.nome} salvas com criptografia.` });
      setEditando(null);
      setApiKey("");
      setClientSecret("");
      queryClient.invalidateQueries({ queryKey: ["integracoes", tenantId] });
    },
    onError: (e) => setBanner({ tipo: "erro", texto: e instanceof Error ? e.message : "Erro ao salvar integração." }),
  });

  const testarMut = useMutation({
    mutationFn: testarIntegracaoPagarme,
    onSuccess: (res) => {
      setBanner({ tipo: "ok", texto: res.mensagem });
      queryClient.invalidateQueries({ queryKey: ["integracoes", tenantId] });
    },
    onError: (e) => {
      setBanner({ tipo: "erro", texto: e instanceof Error ? e.message : "Falha no teste de conexão." });
      queryClient.invalidateQueries({ queryKey: ["integracoes", tenantId] });
    },
  });

  const syncMut = useMutation({
    mutationFn: () => sincronizarIntegracaoPagarme({ dias_atras: diasAtras, dias_frente: 180, status_filtro: "TODOS" }),
    onSuccess: (res) => {
      setBanner({ tipo: "ok", texto: res.mensagem });
      queryClient.invalidateQueries({ queryKey: ["integracoes", tenantId] });
      queryClient.invalidateQueries({ queryKey: ["receber", tenantId] });
      queryClient.invalidateQueries({ queryKey: ["cockpit-cfo", tenantId] });
    },
    onError: (e) => {
      setBanner({ tipo: "erro", texto: e instanceof Error ? e.message : "Erro ao sincronizar Pagar.me." });
      queryClient.invalidateQueries({ queryKey: ["integracoes", tenantId] });
    },
  });

  const conciliarRepMut = useMutation({
    mutationFn: () => conciliarRepassesPagarme(diasAtras),
    onSuccess: (res) => {
      setBanner({ tipo: "ok", texto: res.mensagem });
      queryClient.invalidateQueries({ queryKey: ["receber", tenantId] });
      queryClient.invalidateQueries({ queryKey: ["cockpit-cfo", tenantId] });
    },
    onError: (e) => {
      setBanner({ tipo: "erro", texto: e instanceof Error ? e.message : "Erro ao conciliar TEDs da Pagar.me." });
    },
  });

  const testarMicrovixMut = useMutation({
    mutationFn: testarIntegracaoMicrovix,
    onSuccess: (res) => {
      setBanner({ tipo: "ok", texto: res.mensagem });
      queryClient.invalidateQueries({ queryKey: ["integracoes", tenantId] });
    },
    onError: (e) => {
      setBanner({ tipo: "erro", texto: e instanceof Error ? e.message : "Falha no teste Linx Microvix." });
      queryClient.invalidateQueries({ queryKey: ["integracoes", tenantId] });
    },
  });

  const syncMicrovixMut = useMutation({
    mutationFn: () => sincronizarIntegracaoMicrovix(diasAtras),
    onSuccess: (res) => {
      setBanner({ tipo: "ok", texto: res.mensagem });
      queryClient.invalidateQueries({ queryKey: ["integracoes", tenantId] });
      queryClient.invalidateQueries({ queryKey: ["cockpit-cfo", tenantId] });
      queryClient.invalidateQueries({ queryKey: ["consolidado-holding", tenantId] });
      queryClient.invalidateQueries({ queryKey: ["dre-gerencial", tenantId] });
    },
    onError: (e) => {
      setBanner({ tipo: "erro", texto: e instanceof Error ? e.message : "Erro ao sincronizar Linx Microvix." });
      queryClient.invalidateQueries({ queryKey: ["integracoes", tenantId] });
    },
  });

  const delMut = useMutation({
    mutationFn: (prov: string) => desconectarIntegracao(prov),
    onSuccess: () => {
      setBanner({ tipo: "ok", texto: "Integração desconectada e credenciais removidas." });
      queryClient.invalidateQueries({ queryKey: ["integracoes", tenantId] });
    },
    onError: (e) => setBanner({ tipo: "erro", texto: e instanceof Error ? e.message : "Erro ao desconectar." }),
  });

  function abrirConfig(item: IntegracaoItem) {
    setEditando(item);
    setApiKey("");
    setClientId(item.client_id || "");
    setClientSecret("");
    setSellerId(item.seller_id || "");
    setCcId(item.centro_custo_id || "");
    setAmbiente(item.ambiente || "PRODUCAO");
  }

  function handleSalvar(e: FormEvent) {
    e.preventDefault();
    salvarMut.mutate();
  }

  function renderStatusBadge(status: string) {
    const up = (status || "").toUpperCase();
    if (up === "CONECTADO") {
      return (
        <span className="inline-flex items-center gap-1 px-2.5 py-0.5 rounded-full text-[10px] font-bold bg-emerald-100 text-emerald-800 border border-emerald-200">
          <CheckCircle2 className="w-3 h-3" />
          CONECTADO
        </span>
      );
    }
    if (up === "CONFIGURADO") {
      return (
        <span className="inline-flex items-center gap-1 px-2.5 py-0.5 rounded-full text-[10px] font-bold bg-blue-100 text-blue-800 border border-blue-200">
          <ShieldCheck className="w-3 h-3" />
          CONFIGURADO
        </span>
      );
    }
    if (up === "ERRO") {
      return (
        <span className="inline-flex items-center gap-1 px-2.5 py-0.5 rounded-full text-[10px] font-bold bg-red-100 text-red-800 border border-red-200">
          <XCircle className="w-3 h-3" />
          ERRO
        </span>
      );
    }
    return (
      <span className="inline-flex items-center gap-1 px-2.5 py-0.5 rounded-full text-[10px] font-bold bg-slate-100 text-slate-600 border border-slate-200">
        DESCONECTADO
      </span>
    );
  }

  return (
    <div className="space-y-4">
      <div className="bg-white rounded-xl border border-slate-200 p-4 shadow-xs flex flex-wrap items-center justify-between gap-3">
        <div>
          <h3 className="text-sm font-bold text-slate-900 flex items-center gap-2">
            <Plug className="w-4 h-4 text-emerald-600" />
            Central de Integrações & Conectores
          </h3>
          <p className="text-xs text-slate-500 mt-0.5">
            Configure adquirentes, e-commerce e SEFAZ com credenciais criptografadas (AES/Fernet) e acompanhe o status de sincronização.
          </p>
        </div>
        <button
          type="button"
          onClick={() => refetch()}
          className="inline-flex items-center gap-1.5 px-3 py-1.5 rounded-lg border border-slate-300 bg-white hover:bg-slate-50 text-xs font-semibold text-slate-700 cursor-pointer"
        >
          <RefreshCw className="w-3.5 h-3.5" />
          Atualizar Status
        </button>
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

      {error && (
        <div className="rounded-xl bg-red-50 border border-red-200 px-4 py-3 text-xs font-semibold text-red-700">
          Erro ao carregar integrações: {error instanceof Error ? error.message : "Falha na API"}
        </div>
      )}

      {isLoading ? (
        <div className="bg-white rounded-xl border border-slate-200 p-8 text-center text-xs text-slate-500">
          Carregando conectores...
        </div>
      ) : (
        <div className="grid grid-cols-1 lg:grid-cols-2 gap-4">
          {integracoes.map((item) => {
            const editavelDireto = item.provedor === "PAGARME" || item.provedor === "GETNET" || item.provedor === "MICROVIX";
            return (
              <div
                key={item.provedor}
                className="bg-white rounded-xl border border-slate-200 p-5 shadow-xs flex flex-col justify-between gap-4"
              >
                <div className="space-y-2.5">
                  <div className="flex items-start justify-between gap-2">
                    <div>
                      <div className="text-[10px] font-bold uppercase tracking-wider text-emerald-700">
                        {item.categoria}
                      </div>
                      <h4 className="text-sm font-bold text-slate-900">{item.nome}</h4>
                    </div>
                    {renderStatusBadge(item.ultimo_status)}
                  </div>

                  <p className="text-xs text-slate-600 leading-relaxed">{item.descricao}</p>

                  {item.configurado && (
                    <div className="rounded-lg bg-slate-50 border border-slate-200 px-3 py-2 text-[11px] space-y-1">
                      {item.chave_mascarada && (
                        <div className="flex justify-between">
                          <span className="text-slate-500">Chave / Identificador:</span>
                          <span className="font-mono font-semibold text-slate-800">{item.chave_mascarada}</span>
                        </div>
                      )}
                      {item.ultimo_sync_em && (
                        <div className="flex justify-between">
                          <span className="text-slate-500">Última sincronização:</span>
                          <span className="font-semibold text-slate-800">
                            {new Date(item.ultimo_sync_em).toLocaleString("pt-BR")}
                          </span>
                        </div>
                      )}
                      {Number(item.total_ultimo_sync || 0) > 0 && (
                        <div className="flex justify-between">
                          <span className="text-slate-500">Último lote:</span>
                          <span className="font-bold text-emerald-700 tabular-nums">
                            {item.qtd_ultimo_sync} mov. • {formatBRL(Number(item.total_ultimo_sync || 0))}
                          </span>
                        </div>
                      )}
                    </div>
                  )}

                  {item.ultimo_erro && (
                    <div className="rounded-lg bg-red-50 border border-red-200 px-3 py-2 text-[11px] text-red-700">
                      {item.ultimo_erro}
                    </div>
                  )}
                </div>

                <div className="pt-3 border-t border-slate-100 flex flex-wrap items-center justify-between gap-2">
                  {editavelDireto ? (
                    <>
                      <div className="flex flex-wrap items-center gap-1.5">
                        <button
                          type="button"
                          onClick={() => abrirConfig(item)}
                          className="inline-flex items-center gap-1.5 px-3 py-1.5 rounded-lg bg-slate-900 hover:bg-slate-800 text-white text-xs font-semibold cursor-pointer"
                        >
                          <Settings2 className="w-3.5 h-3.5" />
                          {item.configurado ? "Configurar" : "Conectar"}
                        </button>

                        {item.provedor === "PAGARME" && item.configurado && (
                          <>
                            <button
                              type="button"
                              disabled={testarMut.isPending}
                              onClick={() => testarMut.mutate()}
                              className="inline-flex items-center gap-1 px-2.5 py-1.5 rounded-lg border border-slate-300 bg-white hover:bg-slate-50 text-xs font-semibold text-slate-700 cursor-pointer disabled:opacity-50"
                            >
                              <ShieldCheck className="w-3.5 h-3.5 text-emerald-600" />
                              {testarMut.isPending ? "Testando..." : "Testar"}
                            </button>
                            <select
                              value={diasAtras}
                              onChange={(e) => setDiasAtras(Number(e.target.value))}
                              className="rounded-lg border border-slate-300 bg-white px-2 py-1.5 text-[11px] font-semibold"
                              title="Janela retroativa de sincronização"
                            >
                              <option value={7}>Últ. 7d</option>
                              <option value={30}>Últ. 30d</option>
                              <option value={90}>Últ. 90d</option>
                            </select>
                            <button
                              type="button"
                              disabled={syncMut.isPending}
                              onClick={() => syncMut.mutate()}
                              className="inline-flex items-center gap-1.5 px-3 py-1.5 rounded-lg bg-emerald-600 hover:bg-emerald-700 text-white text-xs font-semibold cursor-pointer disabled:opacity-50"
                            >
                              <RefreshCw className={`w-3.5 h-3.5 ${syncMut.isPending ? "animate-spin" : ""}`} />
                              {syncMut.isPending ? "Sincronizando..." : "Sincronizar"}
                            </button>
                            <button
                              type="button"
                              disabled={conciliarRepMut.isPending}
                              onClick={() => conciliarRepMut.mutate()}
                              title="Cruza as transferências efetivas da Pagar.me com os créditos TED 197 no extrato OFX"
                              className="inline-flex items-center gap-1.5 px-2.5 py-1.5 rounded-lg border border-emerald-200 bg-emerald-50 hover:bg-emerald-100 text-emerald-800 text-xs font-semibold cursor-pointer disabled:opacity-50"
                            >
                              <Landmark className="w-3.5 h-3.5" />
                              {conciliarRepMut.isPending ? "Conciliando..." : "Conciliar TEDs (OFX)"}
                            </button>
                          </>
                        )}

                        {item.provedor === "MICROVIX" && item.configurado && (
                          <>
                            <button
                              type="button"
                              disabled={testarMicrovixMut.isPending}
                              onClick={() => testarMicrovixMut.mutate()}
                              className="inline-flex items-center gap-1 px-2.5 py-1.5 rounded-lg border border-slate-300 bg-white hover:bg-slate-50 text-xs font-semibold text-slate-700 cursor-pointer disabled:opacity-50"
                            >
                              <ShieldCheck className="w-3.5 h-3.5 text-emerald-600" />
                              {testarMicrovixMut.isPending ? "Testando..." : "Testar"}
                            </button>
                            <select
                              value={diasAtras}
                              onChange={(e) => setDiasAtras(Number(e.target.value))}
                              className="rounded-lg border border-slate-300 bg-white px-2 py-1.5 text-[11px] font-semibold"
                            >
                              <option value={7}>Últ. 7d</option>
                              <option value={30}>Últ. 30d</option>
                              <option value={90}>Últ. 90d</option>
                            </select>
                            <button
                              type="button"
                              disabled={syncMicrovixMut.isPending}
                              onClick={() => syncMicrovixMut.mutate()}
                              className="inline-flex items-center gap-1.5 px-3 py-1.5 rounded-lg bg-emerald-600 hover:bg-emerald-700 text-white text-xs font-semibold cursor-pointer disabled:opacity-50"
                            >
                              <RefreshCw className={`w-3.5 h-3.5 ${syncMicrovixMut.isPending ? "animate-spin" : ""}`} />
                              {syncMicrovixMut.isPending ? "Sincronizando..." : "Sincronizar NF-es"}
                            </button>
                          </>
                        )}
                      </div>

                      {item.configurado && (
                        <button
                          type="button"
                          disabled={delMut.isPending}
                          onClick={() => {
                            if (window.confirm(`Desconectar ${item.nome} e remover a chave salva?`)) {
                              delMut.mutate(item.provedor);
                            }
                          }}
                          className="p-1.5 rounded-lg text-slate-400 hover:text-red-600 hover:bg-red-50 cursor-pointer"
                          title="Desconectar"
                        >
                          <Trash2 className="w-3.5 h-3.5" />
                        </button>
                      )}
                    </>
                  ) : (
                    <span className="text-[11px] text-slate-500">
                      Gerenciado na aba dedicada ({item.provedor === "SEFAZ_A1" ? "Certificado A1 (SEFAZ)" : "Auditoria Vnda"}).
                    </span>
                  )}
                </div>
              </div>
            );
          })}
        </div>
      )}

      {/* Modal Configurar Integração */}
      {editando && (
        <div className="fixed inset-0 z-50 bg-slate-950/60 backdrop-blur-xs flex items-center justify-center p-4">
          <div className="w-full max-w-lg bg-white rounded-2xl shadow-2xl border border-slate-200 overflow-hidden">
            <div className="bg-slate-900 px-5 py-3.5 flex items-center justify-between text-white">
              <div>
                <h3 className="text-sm font-bold">Configurar {editando.nome}</h3>
                <p className="text-[11px] text-slate-400">Credenciais armazenadas com criptografia no banco</p>
              </div>
              <button
                type="button"
                onClick={() => setEditando(null)}
                className="p-1.5 rounded-lg text-slate-400 hover:text-white hover:bg-slate-800 cursor-pointer"
              >
                <X className="w-4 h-4" />
              </button>
            </div>

            <form onSubmit={handleSalvar} className="p-5 space-y-3.5">
              {editando.provedor === "PAGARME" ? (
                <div>
                  <label className="block text-[11px] font-semibold uppercase text-slate-600 mb-1">
                    Chave Secreta Pagar.me (ak_live_... ou sk_...)
                  </label>
                  <input
                    type="password"
                    value={apiKey}
                    onChange={(e) => setApiKey(e.target.value)}
                    placeholder={editando.configurado ? "Deixe vazio para manter a chave atual" : "ak_live_... (v4) ou sk_... (v5)"}
                    className="w-full rounded-lg border border-slate-300 px-3 py-2 text-xs font-mono"
                  />
                  <p className="text-[10px] text-slate-500 mt-1">
                    Detecção automática: aceita tanto API v4 (<code>ak_live_...</code>) quanto API v5 (<code>sk_...</code>) — não precisa mudar a versão na Pagar.me.
                  </p>
                </div>
              ) : editando.provedor === "MICROVIX" ? (
                <>
                  <div className="grid grid-cols-1 sm:grid-cols-2 gap-3">
                    <div>
                      <label className="block text-[11px] font-semibold uppercase text-slate-600 mb-1">Usuário WebAPI (ex: linx_b2c)</label>
                      <input
                        type="text"
                        value={clientId}
                        onChange={(e) => setClientId(e.target.value)}
                        placeholder="linx_b2c"
                        className="w-full rounded-lg border border-slate-300 px-3 py-2 text-xs font-mono"
                      />
                    </div>
                    <div>
                      <label className="block text-[11px] font-semibold uppercase text-slate-600 mb-1">Senha WebAPI</label>
                      <input
                        type="password"
                        value={clientSecret}
                        onChange={(e) => setClientSecret(e.target.value)}
                        placeholder={editando.configurado ? "Deixe vazio para manter atual" : "Senha do WebAPI"}
                        className="w-full rounded-lg border border-slate-300 px-3 py-2 text-xs font-mono"
                      />
                    </div>
                  </div>
                  <div>
                    <label className="block text-[11px] font-semibold uppercase text-slate-600 mb-1">Chave de Integração Linx (`chave`)</label>
                    <input
                      type="password"
                      value={apiKey}
                      onChange={(e) => setApiKey(e.target.value)}
                      placeholder={editando.configurado ? "Deixe vazio para manter a chave atual" : "Chave UUID fornecida pela Linx"}
                      className="w-full rounded-lg border border-slate-300 px-3 py-2 text-xs font-mono"
                    />
                  </div>
                  <div>
                    <label className="block text-[11px] font-semibold uppercase text-slate-600 mb-1">CNPJ(s) das Lojas (separados por vírgula)</label>
                    <input
                      type="text"
                      value={sellerId}
                      onChange={(e) => setSellerId(e.target.value)}
                      placeholder="10436619000105, 10436619000288, ..."
                      className="w-full rounded-lg border border-slate-300 px-3 py-2 text-xs font-mono"
                    />
                    <p className="text-[10px] text-slate-500 mt-1">
                      Informe 1 ou vários CNPJs (Matriz e Filiais) para puxar o faturamento fiscal de todas as lojas direto para a DRE e o Painel CFO.
                    </p>
                  </div>
                </>
              ) : (
                <>
                  <div>
                    <label className="block text-[11px] font-semibold uppercase text-slate-600 mb-1">Client ID (Getnet)</label>
                    <input
                      type="text"
                      value={clientId}
                      onChange={(e) => setClientId(e.target.value)}
                      placeholder="client_id da Plataforma Digital"
                      className="w-full rounded-lg border border-slate-300 px-3 py-2 text-xs font-mono"
                    />
                  </div>
                  <div>
                    <label className="block text-[11px] font-semibold uppercase text-slate-600 mb-1">Client Secret (Getnet)</label>
                    <input
                      type="password"
                      value={clientSecret}
                      onChange={(e) => setClientSecret(e.target.value)}
                      placeholder={editando.configurado ? "Deixe vazio para manter o segredo atual" : "client_secret"}
                      className="w-full rounded-lg border border-slate-300 px-3 py-2 text-xs font-mono"
                    />
                  </div>
                  <div>
                    <label className="block text-[11px] font-semibold uppercase text-slate-600 mb-1">Seller ID (Getnet)</label>
                    <input
                      type="text"
                      value={sellerId}
                      onChange={(e) => setSellerId(e.target.value)}
                      placeholder="seller_id do estabelecimento"
                      className="w-full rounded-lg border border-slate-300 px-3 py-2 text-xs font-mono"
                    />
                  </div>
                </>
              )}

              <div className="grid grid-cols-1 sm:grid-cols-2 gap-3">
                <div>
                  <label className="block text-[11px] font-semibold uppercase text-slate-600 mb-1">Ambiente</label>
                  <select
                    value={ambiente}
                    onChange={(e) => setAmbiente(e.target.value)}
                    className="w-full rounded-lg border border-slate-300 bg-white px-3 py-2 text-xs"
                  >
                    <option value="PRODUCAO">Produção</option>
                    <option value="SANDBOX">Sandbox / Homologação</option>
                  </select>
                </div>
                <div>
                  <label className="block text-[11px] font-semibold uppercase text-slate-600 mb-1">Loja / Centro de Custo Padrão</label>
                  <select
                    value={ccId}
                    onChange={(e) => setCcId(e.target.value)}
                    className="w-full rounded-lg border border-slate-300 bg-white px-3 py-2 text-xs"
                  >
                    <option value="">Geral</option>
                    {centrosCusto.map((c) => (
                      <option key={c.id} value={c.id}>
                        {c.codigo ? `${c.codigo} — ${c.nome}` : c.nome}
                      </option>
                    ))}
                  </select>
                </div>
              </div>

              <div className="pt-2 border-t border-slate-100 flex justify-end gap-2">
                <button
                  type="button"
                  onClick={() => setEditando(null)}
                  className="px-4 py-2 rounded-lg border border-slate-300 text-xs font-semibold text-slate-700 cursor-pointer"
                >
                  Cancelar
                </button>
                <button
                  type="submit"
                  disabled={salvarMut.isPending}
                  className="px-4 py-2 rounded-lg bg-emerald-600 hover:bg-emerald-700 disabled:opacity-50 text-white text-xs font-semibold cursor-pointer"
                >
                  {salvarMut.isPending ? "Salvando..." : "Salvar Credenciais"}
                </button>
              </div>
            </form>
          </div>
        </div>
      )}
    </div>
  );
}
