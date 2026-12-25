import type {
  AnexoTituloItem,
  AuthSession,
  BackgroundJob,
  ContaBancariaItem,
  DocumentoEntradaPayload,
  DreGerencialData,
  ExtratoTxItem,
  FluxoCaixaResponse,
  FolhaDpLote,
  GnreGuiaItem,
  GuiaRetencaoAnalisada,
  OrcamentoPainelData,
  PrevisaoItem,
  ReceberResponse,
  RemessaPreviewResponse,
  TenantInfo,
  TituloCompat,
  TituloEdicaoPayload,
  VndaAuditoriasResponse,
} from "../types/api";

let _accessToken = "";
let _refreshInFlight: Promise<AuthSession | null> | null = null;

export function setAccessToken(token: string) {
  _accessToken = token || "";
}

export function getAccessToken(): string {
  return _accessToken;
}

export function generateIdempotencyKey(): string {
  if (typeof crypto !== "undefined" && typeof crypto.randomUUID === "function") {
    return crypto.randomUUID();
  }
  return `idem-${Date.now()}-${Math.random().toString(36).slice(2, 12)}`;
}

async function parseError(resp: Response): Promise<string> {
  try {
    const data = await resp.json();
    if (typeof data?.detail === "string") return data.detail;
    if (Array.isArray(data?.detail) && data.detail[0]?.msg) return String(data.detail[0].msg);
  } catch {
    // ignore
  }
  return `Erro HTTP ${resp.status}`;
}

export async function refreshSession(): Promise<AuthSession | null> {
  if (_refreshInFlight) return _refreshInFlight;
  _refreshInFlight = (async () => {
    try {
      const resp = await fetch("/api/v2/auth/refresh", {
        method: "POST",
        credentials: "include",
        cache: "no-store",
      });
      if (!resp.ok) return null;
      const data = await resp.json();
      if (!data?.access_token) return null;
      setAccessToken(data.access_token);
      const workspaces = await fetchWorkspaces(data.access_token);
      return {
        accessToken: data.access_token,
        usuario: data.usuario || { id: "", nome: "Usuário", email: "" },
        tenant: data.tenant || workspaces[0] || null,
        workspaces,
      };
    } catch {
      return null;
    } finally {
      _refreshInFlight = null;
    }
  })();
  return _refreshInFlight;
}

export async function loginV2(email: string, senha: string): Promise<AuthSession> {
  const resp = await fetch("/api/v2/auth/login", {
    method: "POST",
    credentials: "include",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ email, senha }),
  });
  if (!resp.ok) {
    throw new Error(await parseError(resp));
  }
  const data = await resp.json();
  if (!data?.access_token) {
    throw new Error("Resposta de autenticação inválida.");
  }
  setAccessToken(data.access_token);
  const workspaces = await fetchWorkspaces(data.access_token);
  return {
    accessToken: data.access_token,
    usuario: data.usuario || { id: "", nome: email, email },
    tenant: data.tenant || workspaces[0] || null,
    workspaces,
  };
}

export async function registerTenantV2(payload: {
  admin_nome: string;
  admin_email: string;
  admin_senha: string;
  nome_empresa: string;
  cnpj: string;
  regime_tributario: string;
  segmento_template: string;
}): Promise<AuthSession> {
  const resp = await fetch("/api/v2/auth/register-tenant", {
    method: "POST",
    credentials: "include",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ ...payload, iniciar_trial: true }),
  });
  if (!resp.ok) {
    throw new Error(await parseError(resp));
  }
  const data = await resp.json();
  if (!data?.access_token) {
    throw new Error("Resposta de cadastro inválida.");
  }
  setAccessToken(data.access_token);
  const workspaces = await fetchWorkspaces(data.access_token);
  return {
    accessToken: data.access_token,
    usuario: data.usuario,
    tenant: data.tenant || workspaces[0] || null,
    workspaces,
  };
}

export async function logoutV2(): Promise<void> {
  try {
    await fetch("/api/v2/auth/logout", {
      method: "POST",
      credentials: "include",
    });
  } finally {
    setAccessToken("");
  }
}

async function fetchWorkspaces(token: string): Promise<TenantInfo[]> {
  try {
    const resp = await fetch("/api/v2/workspaces", {
      headers: { Authorization: `Bearer ${token}` },
      credentials: "include",
    });
    if (!resp.ok) return [];
    const data = await resp.json();
    const list = Array.isArray(data) ? data : data?.workspaces || [];
    return list.map((w: Record<string, unknown>) => ({
      id: String(w.tenant_id || w.id || ""),
      nome: String(w.nome || w.nome_fantasia || w.razao_social || "Workspace"),
      cnpj: (w.documento || w.cnpj) ? String(w.documento || w.cnpj) : null,
      role: w.role ? String(w.role) : undefined,
    }));
  } catch {
    return [];
  }
}

export async function switchWorkspace(tenantId: string): Promise<AuthSession> {
  const resp = await apiFetch("/api/v2/auth/switch-tenant", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ target_tenant_id: tenantId }),
  });
  if (!resp.ok) throw new Error(await parseError(resp));
  const data = await resp.json();
  setAccessToken(data.access_token);
  const workspaces = await fetchWorkspaces(data.access_token);
  const matched = workspaces.find((w) => w.id === tenantId) || null;
  return {
    accessToken: data.access_token,
    usuario: data.usuario || { id: "", nome: "Usuário", email: "" },
    tenant: matched || (data.tenant ? {
      id: String(data.tenant.id || tenantId),
      nome: String(data.tenant.nome_fantasia || data.tenant.nome || "Workspace"),
      cnpj: data.tenant.documento ? String(data.tenant.documento) : null,
    } : null),
    workspaces,
  };
}

export async function apiFetch(input: string, init: RequestInit = {}): Promise<Response> {
  const buildHeaders = () => {
    const h = new Headers(init.headers || {});
    if (_accessToken) h.set("Authorization", `Bearer ${_accessToken}`);
    return h;
  };

  let resp = await fetch(input, {
    ...init,
    credentials: "include",
    headers: buildHeaders(),
  });

  if (resp.status === 401) {
    const refreshed = await refreshSession();
    if (refreshed?.accessToken) {
      resp = await fetch(input, {
        ...init,
        credentials: "include",
        headers: buildHeaders(),
      });
    }
  }
  return resp;
}

export async function fetchTitulos(): Promise<TituloCompat[]> {
  const resp = await apiFetch("/api/v2/erp/titulos");
  if (!resp.ok) throw new Error(await parseError(resp));
  const data = await resp.json();
  const rows = Array.isArray(data) ? data : data?.titulos || [];
  return rows.map((t: Record<string, unknown>) => ({
    id: String(t.id ?? t.id_ref ?? ""),
    doc: String(t.numero_doc ?? t.doc ?? t.numero_documento ?? ""),
    tipo: String(t.tipo ?? t.tipo_documento ?? ""),
    tipo_doc: t.tipo_doc ? String(t.tipo_doc) : t.tipo_documento ? String(t.tipo_documento) : undefined,
    favorecido: String(t.favorecido ?? t.fornecedor ?? ""),
    cnpj: String(t.cnpj ?? t.cpf_cnpj ?? ""),
    descricao: String(t.descricao ?? t.historico ?? ""),
    historico: t.historico ? String(t.historico) : undefined,
    plano: t.plano ? String(t.plano) : undefined,
    ccusto: t.ccusto ? String(t.ccusto) : undefined,
    meio_pgto: (t.forma_pgto ?? t.meio_pgto) ? String(t.forma_pgto ?? t.meio_pgto) : undefined,
    vencimento: String(t.vencimento ?? t.data_vencimento ?? "").slice(0, 10),
    emissao: (t.data_emissao ?? t.emissao) ? String(t.data_emissao ?? t.emissao).slice(0, 10) : undefined,
    valor: Number(t.valor ?? t.valor_liquido ?? 0),
    valor_bruto: t.valor_bruto !== undefined ? Number(t.valor_bruto) : undefined,
    status: String(t.status ?? "ABERTO").toUpperCase(),
    conciliado: Boolean(t.conciliada ?? t.conciliado),
    data_pagamento: (t.data_baixa ?? t.data_pagamento) ? String(t.data_baixa ?? t.data_pagamento).slice(0, 10) : null,
    exportado_microvix_em: t.exportado_microvix_em ? String(t.exportado_microvix_em) : null,
    loteId: t.loteId ? String(t.loteId) : undefined,
    cod_operacao: t.cod_operacao ? String(t.cod_operacao) : undefined,
    solicitante: t.solicitante ? String(t.solicitante) : undefined,
    anexos_count: Number(t.anexos_count ?? 0),
    primeiro_anexo_id: t.primeiro_anexo_id ? String(t.primeiro_anexo_id) : "",
    primeiro_anexo_nome: t.primeiro_anexo_nome ? String(t.primeiro_anexo_nome) : "",
    itens: Array.isArray(t.itens) ? (t.itens as TituloCompat["itens"]) : [],
  }));
}

export async function baixarTitulo(id: string): Promise<void> {
  const resp = await apiFetch(`/api/v2/erp/titulos/${encodeURIComponent(id)}/baixa`, {
    method: "POST",
    headers: {
      "Content-Type": "application/json",
      "Idempotency-Key": generateIdempotencyKey(),
    },
    body: JSON.stringify({ data_pagamento: new Date().toISOString().slice(0, 10) }),
  });
  if (!resp.ok) throw new Error(await parseError(resp));
}

export async function fetchJobs(): Promise<BackgroundJob[]> {
  const resp = await apiFetch("/api/v2/jobs?limit=30");
  if (!resp.ok) throw new Error(await parseError(resp));
  const data = await resp.json();
  return Array.isArray(data?.jobs) ? data.jobs : [];
}

export async function fetchJobById(jobId: string): Promise<BackgroundJob> {
  const resp = await apiFetch(`/api/v2/jobs/${encodeURIComponent(jobId)}`);
  if (!resp.ok) throw new Error(await parseError(resp));
  return resp.json();
}

export async function gravarDocumento(payload: DocumentoEntradaPayload): Promise<void> {
  const resp = await apiFetch("/api/v2/erp/gravar-documento", {
    method: "POST",
    headers: {
      "Content-Type": "application/json",
      "Idempotency-Key": generateIdempotencyKey(),
    },
    body: JSON.stringify(payload),
  });
  if (!resp.ok) throw new Error(await parseError(resp));
}

export async function editarTitulo(id: string, payload: TituloEdicaoPayload): Promise<void> {
  const resp = await apiFetch(`/api/v2/erp/titulos/${encodeURIComponent(id)}/editar`, {
    method: "PUT",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(payload),
  });
  if (!resp.ok) throw new Error(await parseError(resp));
}

export async function alterarTitulosLote(payload: {
  ids: string[];
  vencimento?: string;
  forma_pgto?: string;
  ccusto?: string;
}): Promise<{ alterados?: number }> {
  const resp = await apiFetch("/api/v2/erp/titulos/alterar-lote", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(payload),
  });
  if (!resp.ok) throw new Error(await parseError(resp));
  return resp.json();
}

export async function excluirTitulosLote(ids: string[]): Promise<{ excluidos?: number }> {
  const resp = await apiFetch("/api/v2/erp/titulos/excluir-lote", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ ids }),
  });
  if (!resp.ok) throw new Error(await parseError(resp));
  return resp.json();
}

export async function exportarMicrovixXlsx(payload: {
  titulo_ids: string[];
  conta_fluxo: string;
  historico_contabil: string;
  historicos_por_titulo?: Record<string, string>;
  contas_fluxo_por_titulo?: Record<string, string>;
  expandir_rateios?: boolean;
  modo_centro_custo?: "BRANCO" | "JR" | "FIXO";
  modo_categoria?: "BRANCO" | "JR" | "FIXO";
  serie_padrao?: string;
  empresa_override?: string;
  usar_valor_bruto?: boolean;
}): Promise<void> {
  const resp = await apiFetch("/api/v2/erp/titulos/exportar-microvix", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({
      ...payload,
      expandir_rateios: payload.expandir_rateios ?? true,
      modo_centro_custo: "JR",
      modo_forma_pgto: "JR",
      modo_categoria: "JR",
    }),
  });
  if (!resp.ok) throw new Error(await parseError(resp));
  const blob = await resp.blob();
  const url = URL.createObjectURL(blob);
  const a = document.createElement("a");
  a.href = url;
  a.download = `microvix_faturas_${new Date().toISOString().slice(0, 10)}.xlsx`;
  document.body.appendChild(a);
  a.click();
  a.remove();
  URL.revokeObjectURL(url);
}

export async function fetchAnexosTitulo(tituloId: string): Promise<AnexoTituloItem[]> {
  const resp = await apiFetch(`/api/v2/erp/titulos/${encodeURIComponent(tituloId)}/anexos`);
  if (!resp.ok) throw new Error(await parseError(resp));
  const data = await resp.json();
  const rows = Array.isArray(data?.anexos) ? data.anexos : Array.isArray(data) ? data : [];
  return rows.map((a: Record<string, unknown>) => ({
    id: String(a.id ?? ""),
    nome_arquivo: String(a.nome_original ?? a.nome_arquivo ?? "comprovante.pdf"),
    content_type: a.mime_type ? String(a.mime_type) : a.content_type ? String(a.content_type) : undefined,
    tamanho_bytes: a.tamanho_bytes !== undefined ? Number(a.tamanho_bytes) : undefined,
    criado_em: a.criado_em ? String(a.criado_em) : undefined,
  }));
}

export async function baixarAnexoTitulo(anexoId: string, nomeArquivo = "comprovante.pdf"): Promise<void> {
  const resp = await apiFetch(`/api/v2/erp/anexos/${encodeURIComponent(anexoId)}/download`);
  if (!resp.ok) throw new Error(await parseError(resp));
  const blob = await resp.blob();
  const url = URL.createObjectURL(blob);
  const a = document.createElement("a");
  a.href = url;
  a.download = nomeArquivo || "comprovante.pdf";
  a.target = "_blank";
  document.body.appendChild(a);
  a.click();
  a.remove();
  setTimeout(() => URL.revokeObjectURL(url), 5000);
}

export async function uploadAnexoTitulo(tituloId: string, file: File): Promise<void> {
  const fd = new FormData();
  fd.append("arquivo", file);
  const resp = await apiFetch(`/api/v2/erp/titulos/${encodeURIComponent(tituloId)}/anexos`, {
    method: "POST",
    body: fd,
  });
  if (!resp.ok) throw new Error(await parseError(resp));
}

export async function excluirAnexoTitulo(anexoId: string): Promise<void> {
  const resp = await apiFetch(`/api/v2/erp/anexos/${encodeURIComponent(anexoId)}`, {
    method: "DELETE",
  });
  if (!resp.ok) throw new Error(await parseError(resp));
}

export async function fetchReceber(): Promise<ReceberResponse> {
  const resp = await apiFetch("/api/v2/receber/titulos");
  if (!resp.ok) throw new Error(await parseError(resp));
  const data = await resp.json();
  return {
    kpis: data.kpis || { atrasados: 0, qtd_atrasados: 0, hoje: 0, qtd_hoje: 0, prox_7d: 0, mes: 0 },
    titulos: Array.isArray(data.titulos) ? data.titulos : [],
  };
}

export async function baixarRecebivel(id: string): Promise<void> {
  const resp = await apiFetch(`/api/v2/receber/${encodeURIComponent(id)}/baixar`, {
    method: "POST",
    headers: {
      "Content-Type": "application/json",
      "Idempotency-Key": generateIdempotencyKey(),
    },
    body: JSON.stringify({ dt_pagamento: new Date().toISOString().slice(0, 10) }),
  });
  if (!resp.ok) throw new Error(await parseError(resp));
}

export async function fetchDreGerencial(
  ano: number,
  mes: number | null,
  regime: "COMPETENCIA" | "CAIXA"
): Promise<DreGerencialData> {
  const params = new URLSearchParams({ ano: String(ano), regime });
  if (mes !== null) params.set("mes", String(mes));
  const resp = await apiFetch(`/api/v2/relatorios/dre-gerencial?${params.toString()}`);
  if (!resp.ok) throw new Error(await parseError(resp));
  const data = await resp.json();
  return data.dre as DreGerencialData;
}

export async function fetchOrcamentoPainel(
  ano: number,
  mes: number,
  modo: "PREVISTO" | "REALIZADO",
  gestor?: string
): Promise<OrcamentoPainelData> {
  const params = new URLSearchParams({ ano: String(ano), mes: String(mes), modo });
  if (gestor && gestor !== "Visão Geral") params.set("gestor", gestor);
  const resp = await apiFetch(`/api/v2/orcamento/painel?${params.toString()}`);
  if (!resp.ok) throw new Error(await parseError(resp));
  const data = await resp.json();
  return data.orcamento as OrcamentoPainelData;
}

export async function fetchGnreGuias(): Promise<GnreGuiaItem[]> {
  const resp = await apiFetch("/api/v2/gnre/guias");
  if (!resp.ok) throw new Error(await parseError(resp));
  const data = await resp.json();
  return Array.isArray(data?.guias) ? data.guias : [];
}

export async function importarGnreXmls(files: File[], dtVencimento: string): Promise<{ importadas: number; erros: number }> {
  const fd = new FormData();
  for (const f of files) fd.append("arquivos", f);
  fd.append("dt_vencimento", dtVencimento);
  const resp = await apiFetch("/api/v2/gnre/importar-nfe", {
    method: "POST",
    body: fd,
  });
  if (!resp.ok) throw new Error(await parseError(resp));
  const data = await resp.json();
  return {
    importadas: Array.isArray(data.importadas) ? data.importadas.length : 0,
    erros: Array.isArray(data.erros) ? data.erros.length : 0,
  };
}

export async function emitirGnreAsync(
  guiaIds: string[],
  dtVencimento: string,
  ambiente: "PRODUCAO" | "HOMOLOGACAO" = "PRODUCAO"
): Promise<{ job_id: string }> {
  const resp = await apiFetch("/api/v2/gnre/emitir-async", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({
      guia_ids: guiaIds,
      ambiente,
      dt_vencimento: dtVencimento,
      dt_pagamento: dtVencimento,
      lancar_automatico: true,
    }),
  });
  if (!resp.ok) throw new Error(await parseError(resp));
  return resp.json();
}

export async function sincronizarGnrePdfMicrovix(file: File, dtVencimento: string): Promise<{ mensagem?: string; carregadas?: number }> {
  const fd = new FormData();
  fd.append("arquivo", file);
  fd.append("dt_vencimento", dtVencimento);
  const resp = await apiFetch("/api/v2/gnre/microvix/sincronizar-pdf-aberto", {
    method: "POST",
    body: fd,
  });
  if (!resp.ok) throw new Error(await parseError(resp));
  return resp.json();
}

export async function consultarProcessandoGnre(guiaIds: string[]): Promise<{ emitidas?: unknown[]; erros?: unknown[] }> {
  const resp = await apiFetch("/api/v2/gnre/consultar-processando", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ guia_ids: guiaIds, lancar_automatico: true }),
  });
  if (!resp.ok) throw new Error(await parseError(resp));
  return resp.json();
}

export async function baixarLoteSpXml(guiaIds: string[], dtVencimento: string): Promise<void> {
  const resp = await apiFetch("/api/v2/gnre/lote-sp-xml", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ guia_ids: guiaIds, dt_vencimento: dtVencimento, dt_pagamento: dtVencimento }),
  });
  if (!resp.ok) throw new Error(await parseError(resp));
  const blob = await resp.blob();
  const url = URL.createObjectURL(blob);
  const a = document.createElement("a");
  a.href = url;
  a.download = `lote_dare_sp_${dtVencimento}.xml`;
  document.body.appendChild(a);
  a.click();
  a.remove();
  URL.revokeObjectURL(url);
}

export async function importarRetornoDareSp(file: File): Promise<{ importadas?: number; mensagem?: string }> {
  const fd = new FormData();
  fd.append("arquivo", file);
  fd.append("lancar_automatico", "true");
  const resp = await apiFetch("/api/v2/gnre/importar-retorno-sp", {
    method: "POST",
    body: fd,
  });
  if (!resp.ok) throw new Error(await parseError(resp));
  return resp.json();
}

export async function baixarPacoteGnreZip(guiaIds: string[]): Promise<void> {
  const resp = await apiFetch("/api/v2/gnre/pacote-guias", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ guia_ids: guiaIds, formato: "zip", titulo_lote: "Pacote Guias + NFs" }),
  });
  if (!resp.ok) throw new Error(await parseError(resp));
  const blob = await resp.blob();
  const url = URL.createObjectURL(blob);
  const a = document.createElement("a");
  a.href = url;
  a.download = `pacote_gnre_${new Date().toISOString().slice(0, 10)}.zip`;
  document.body.appendChild(a);
  a.click();
  a.remove();
  URL.revokeObjectURL(url);
}

export async function limparFilaGnre(): Promise<void> {
  const resp = await apiFetch("/api/v2/gnre/limpar-fila", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ escopo: "PENDENTES" }),
  });
  if (!resp.ok) throw new Error(await parseError(resp));
}

export async function parseDomingosFeriados(params: {
  file?: File;
  texto_email?: string;
  tipo_dia?: string;
}): Promise<{
  tipo_dia: string;
  data_trabalho: string;
  colaboradores: Array<{
    nome: string;
    cpf?: string;
    filial: string;
    fornecedor_id?: string;
    forma_pgto?: string;
    pix_chave?: string;
    dados_banco?: string;
    valor: number;
    incluir: boolean;
    conta_ok?: boolean;
    pix_ok?: boolean;
    ja_lancado?: boolean;
  }>;
}> {
  const fd = new FormData();
  if (params.file) fd.append("file", params.file);
  if (params.texto_email) fd.append("texto_email", params.texto_email);
  if (params.tipo_dia) fd.append("tipo_dia", params.tipo_dia);
  const resp = await apiFetch("/api/v2/erp/pessoal/parse-domingos-feriados", {
    method: "POST",
    body: fd,
  });
  if (!resp.ok) throw new Error(await parseError(resp));
  return resp.json();
}

export async function gravarDomingosFeriados(payload: {
  tipo_dia: string;
  data_trabalho: string;
  vencimento: string;
  colaboradores: Array<{
    nome: string;
    cpf?: string;
    filial: string;
    fornecedor_id?: string;
    forma_pgto?: string;
    pix_chave?: string;
    dados_banco?: string;
    valor: number;
    incluir: boolean;
  }>;
}): Promise<{ gravados?: number }> {
  const resp = await apiFetch("/api/v2/erp/pessoal/gravar-domingos-feriados", {
    method: "POST",
    headers: {
      "Content-Type": "application/json",
      "Idempotency-Key": generateIdempotencyKey(),
    },
    body: JSON.stringify(payload),
  });
  if (!resp.ok) throw new Error(await parseError(resp));
  return resp.json();
}

export async function fetchContasBancarias(): Promise<ContaBancariaItem[]> {
  const resp = await apiFetch("/api/v2/erp/contas-bancarias");
  if (!resp.ok) throw new Error(await parseError(resp));
  const data = await resp.json();
  return Array.isArray(data?.contas) ? data.contas : Array.isArray(data) ? data : [];
}

export async function previewRemessaCnab(params: {
  conta_bancaria_id?: string;
  data_pagamento?: string;
  todos_pendentes: boolean;
}): Promise<RemessaPreviewResponse> {
  const resp = await apiFetch("/api/v2/erp/remessa/preview", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(params),
  });
  if (!resp.ok) throw new Error(await parseError(resp));
  return resp.json();
}

export async function baixarArquivoRemessa(
  endpoint: "/api/v2/erp/remessa/gerar" | "/api/v2/erp/remessa/itau-planilha-salarios",
  payload: Record<string, unknown>,
  fallbackFilename: string
): Promise<void> {
  const resp = await apiFetch(endpoint, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(payload),
  });
  if (!resp.ok) throw new Error(await parseError(resp));
  const blob = await resp.blob();
  const cd = resp.headers.get("Content-Disposition") || "";
  const match = cd.match(/filename="?([^"]+)"?/i);
  const filename = match ? match[1] : fallbackFilename;
  const url = URL.createObjectURL(blob);
  const a = document.createElement("a");
  a.href = url;
  a.download = filename;
  document.body.appendChild(a);
  a.click();
  a.remove();
  URL.revokeObjectURL(url);
}

export async function fetchExtratoTransacoes(): Promise<ExtratoTxItem[]> {
  const resp = await apiFetch("/api/v2/erp/extrato-transacoes");
  if (!resp.ok) throw new Error(await parseError(resp));
  const data = await resp.json();
  return Array.isArray(data?.itens) ? data.itens : [];
}

export async function importarOfxArquivo(file: File): Promise<{ total_debitos_ofx: number; total_creditos_ofx?: number; novas_transacoes: number; conciliados_automaticos?: number }> {
  const fd = new FormData();
  fd.append("arquivo", file);
  const resp = await apiFetch("/api/v2/erp/conciliar-ofx", {
    method: "POST",
    body: fd,
  });
  if (!resp.ok) throw new Error(await parseError(resp));
  return resp.json();
}

export async function deduplicarExtrato(): Promise<{ removidas: number; restantes: number }> {
  const resp = await apiFetch("/api/v2/erp/extrato-transacoes/deduplicar", { method: "POST" });
  if (!resp.ok) throw new Error(await parseError(resp));
  return resp.json();
}

export async function desvincularExtratoTx(txId: string): Promise<void> {
  const resp = await apiFetch(`/api/v2/erp/extrato-transacoes/${encodeURIComponent(txId)}/desvincular`, {
    method: "POST",
  });
  if (!resp.ok) throw new Error(await parseError(resp));
}

export async function fetchPrevisoes(): Promise<PrevisaoItem[]> {
  const resp = await apiFetch("/api/v2/erp/previsoes");
  if (!resp.ok) throw new Error(await parseError(resp));
  const data = await resp.json();
  return Array.isArray(data?.previsoes) ? data.previsoes : Array.isArray(data) ? data : [];
}

export async function criarPrevisao(payload: {
  nome: string;
  favorecido: string;
  cnpj?: string;
  mesRef: string;
  vencimento: string;
  valor: number;
  ccusto: string;
}): Promise<void> {
  const resp = await apiFetch("/api/v2/erp/previsoes", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(payload),
  });
  if (!resp.ok) throw new Error(await parseError(resp));
}

export async function efetivarPrevisao(id: string, valorReal: number): Promise<void> {
  const resp = await apiFetch(`/api/v2/erp/previsoes/${encodeURIComponent(id)}/efetivar`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ valor_real: valorReal }),
  });
  if (!resp.ok) throw new Error(await parseError(resp));
}

export async function reabrirPrevisao(id: string): Promise<void> {
  const resp = await apiFetch(`/api/v2/erp/previsoes/${encodeURIComponent(id)}/reabrir`, {
    method: "POST",
  });
  if (!resp.ok) throw new Error(await parseError(resp));
}

export async function excluirPrevisao(id: string): Promise<void> {
  const resp = await apiFetch(`/api/v2/erp/previsoes/${encodeURIComponent(id)}`, {
    method: "DELETE",
  });
  if (!resp.ok) throw new Error(await parseError(resp));
}

export async function analisarGuiasRetencao(files: File[]): Promise<{
  qtd_guias: number;
  total_retencoes_abertas: number;
  guias: GuiaRetencaoAnalisada[];
}> {
  const fd = new FormData();
  for (const f of files) fd.append("files", f);
  const resp = await apiFetch("/api/v2/retencoes/analisar-guias", {
    method: "POST",
    body: fd,
  });
  if (!resp.ok) throw new Error(await parseError(resp));
  return resp.json();
}

export async function confirmarAssociacaoRetencoes(guias: GuiaRetencaoAnalisada[]): Promise<{ lancadas?: number; detail?: string }> {
  const payload = {
    itens: guias.map((g) => ({
      tipo_tributo: g.tipo_tributo || "DARF",
      codigo_receita: g.codigo_receita || "",
      competencia: g.competencia || "",
      vencimento: g.vencimento || new Date().toISOString().slice(0, 10),
      valor_guia: g.valor_guia,
      codigo_barras: g.codigo_barras || "",
      retencao_ids: (g.retencoes_vinculadas || []).map((r) => r.retencao_id),
    })),
  };
  const resp = await apiFetch("/api/v2/retencoes/confirmar-associacao", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(payload),
  });
  if (!resp.ok) throw new Error(await parseError(resp));
  return resp.json();
}

export async function parseFolhaDpArquivo(file: File): Promise<FolhaDpLote[]> {
  const fd = new FormData();
  fd.append("file", file);
  const resp = await apiFetch("/api/v2/erp/pessoal/parse-folha-dp", {
    method: "POST",
    body: fd,
  });
  if (!resp.ok) throw new Error(await parseError(resp));
  const data = await resp.json();
  const rawLotes = Array.isArray(data?.lotes) ? data.lotes : [];
  const hoje = new Date().toISOString().slice(0, 10);

  return rawLotes.map((l: Record<string, unknown>, idx: number): FolhaDpLote => {
    const rawColabs = Array.isArray(l.colaboradores) ? (l.colaboradores as Array<Record<string, unknown>>) : [];
    const colaboradores = rawColabs.map((c) => ({
      nome: String(c.nome || ""),
      cpf: c.cpf ? String(c.cpf) : "",
      valor: Number(c.liquido ?? c.valor ?? 0),
      filial: c.filial ? String(c.filial) : "",
      conta_ok: Boolean(c.conta_ok),
      dados_banco: c.dados_banco ? String(c.dados_banco) : "",
      pix_chave: c.pix_chave ? String(c.pix_chave) : "",
    }));
    const somaColabs = colaboradores.reduce((a, c) => a + c.valor, 0);
    const total = Number(l.total_liquido ?? l.valor_total ?? l.total ?? somaColabs);
    const filial = String(l.filial || "Matriz");
    const categoria = String(l.categoria || "21401 - Salários");
    const comp = String(l.competencia || "").replace(/\D/g, "") || hoje.replace(/-/g, "").slice(0, 6);
    const slugFil = filial.replace(/[^A-Za-z0-9]/g, "").slice(-6).toUpperCase() || String(idx + 1);
    const tipoTag = String(l.tipo_pdf || "FOLHA").slice(0, 8).toUpperCase();

    return {
      filial,
      categoria,
      titulo: String(l.titulo || `${categoria} — ${filial}`),
      numero_doc: String(l.numero_doc || `${tipoTag}-${comp}-${slugFil}`),
      tipo_pdf: l.tipo_pdf ? String(l.tipo_pdf) : undefined,
      subtipo_dp: l.subtipo_dp ? String(l.subtipo_dp) : undefined,
      favorecido: String(l.favorecido || `${categoria.split(" - ")[1] || "Folha"} — ${filial}`),
      cnpj_favorecido: l.cnpj_favorecido ? String(l.cnpj_favorecido) : "",
      cnpj_empresa: l.cnpj ? String(l.cnpj) : "",
      eh_solar: Boolean(l.eh_solar),
      linha_dig: l.linha_dig ? String(l.linha_dig) : "",
      pix_chave: l.pix_chave ? String(l.pix_chave) : "",
      competencia: l.competencia ? String(l.competencia) : "",
      vencimento: l.vencimento ? String(l.vencimento).slice(0, 10) : hoje,
      valor_total: Number.isFinite(total) && total > 0 ? total : somaColabs,
      forma_pgto: String(l.forma_pgto || "FOLHA ITAÚ (C/C)"),
      ccusto: l.ccusto ? String(l.ccusto) : filial,
      qtd_com_conta: Number(l.qtd_com_conta ?? colaboradores.filter((c) => c.conta_ok).length),
      qtd_total: Number(l.qtd_total ?? colaboradores.length),
      colaboradores,
    };
  });
}

export async function gravarLotesFolhaDp(lotes: FolhaDpLote[]): Promise<{ gravados?: number }> {
  const resp = await apiFetch("/api/v2/erp/pessoal/gravar-lotes", {
    method: "POST",
    headers: {
      "Content-Type": "application/json",
      "Idempotency-Key": generateIdempotencyKey(),
    },
    body: JSON.stringify({ lotes }),
  });
  if (!resp.ok) throw new Error(await parseError(resp));
  return resp.json();
}

export async function fetchVndaAuditorias(): Promise<VndaAuditoriasResponse> {
  const resp = await apiFetch("/api/v2/vnda/auditorias");
  if (!resp.ok) throw new Error(await parseError(resp));
  const data = await resp.json();
  return {
    auditorias: Array.isArray(data?.auditorias) ? data.auditorias : [],
    resumo: data?.resumo || { total: 0, aprovadas: 0, atencao: 0, divergentes: 0, lancadas_cp: 0 },
  };
}

export async function lancarVndaNoCp(auditoriaId: string): Promise<void> {
  const resp = await apiFetch(`/api/v2/vnda/auditorias/${encodeURIComponent(auditoriaId)}/lancar-cp`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({}),
  });
  if (!resp.ok) throw new Error(await parseError(resp));
}

export async function excluirVndaAuditoria(auditoriaId: string): Promise<void> {
  const resp = await apiFetch(`/api/v2/vnda/auditorias/${encodeURIComponent(auditoriaId)}`, {
    method: "DELETE",
  });
  if (!resp.ok) throw new Error(await parseError(resp));
}

export async function fetchFluxoCaixaDiario(
  dias: number,
  saldoInicial?: number
): Promise<FluxoCaixaResponse> {
  const params = new URLSearchParams({ dias: String(dias) });
  if (saldoInicial !== undefined && Number.isFinite(saldoInicial)) {
    params.set("saldo_inicial", String(saldoInicial));
  }
  const resp = await apiFetch(`/api/v2/receber/fluxo-caixa-diario?${params.toString()}`);
  if (!resp.ok) throw new Error(await parseError(resp));
  return resp.json();
}

export async function conciliarGrupoOfx(payload: {
  titulo_ids: string[];
  extrato_tx_id: string;
  extrato_fitid: string;
  extrato_valor: number;
  extrato_data: string;
  extrato_memo: string;
  tipo_diferenca?: string;
}): Promise<{ qtd_titulos: number }> {
  const resp = await apiFetch("/api/v2/erp/conciliar-grupo", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(payload),
  });
  if (!resp.ok) throw new Error(await parseError(resp));
  return resp.json();
}

export async function importarDreReceitas(file: File, competencia: string): Promise<{ receitas?: unknown[] }> {
  const fd = new FormData();
  fd.append("arquivo", file);
  fd.append("competencia", competencia);
  fd.append("salvar_automatico", "true");
  const resp = await apiFetch("/api/v2/relatorios/dre-receitas/importar", {
    method: "POST",
    body: fd,
  });
  if (!resp.ok) throw new Error(await parseError(resp));
  return resp.json();
}

export async function salvarDreReceitaManual(item: {
  competencia: string;
  canal_loja: string;
  receita_bruta: number;
  deducoes_devolucoes?: number;
  taxas_adquirente?: number;
}): Promise<void> {
  const resp = await apiFetch("/api/v2/relatorios/dre-receitas", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ itens: [{ ...item, origem: "MANUAL" }] }),
  });
  if (!resp.ok) throw new Error(await parseError(resp));
}

export async function fetchFornecedores(): Promise<Array<{ id: string; razao_social: string; cnpj_cpf: string; forma_pgto_padrao?: string; pix_chave?: string; dados_banco?: string }>> {
  const resp = await apiFetch("/api/v2/erp/fornecedores");
  if (!resp.ok) throw new Error(await parseError(resp));
  const data = await resp.json();
  const rows = Array.isArray(data) ? data : data?.fornecedores || [];
  return rows.map((f: Record<string, unknown>) => ({
    id: String(f.id ?? ""),
    razao_social: String(f.razao_social ?? f.nome ?? ""),
    cnpj_cpf: String(f.cnpj_cpf ?? f.cnpj ?? ""),
    forma_pgto_padrao: f.forma_pgto ? String(f.forma_pgto) : undefined,
    pix_chave: f.pix_chave ? String(f.pix_chave) : undefined,
    dados_banco: f.dados_banco ? String(f.dados_banco) : undefined,
  }));
}

export async function salvarFornecedor(payload: {
  nome: string;
  cnpj: string;
  forma_pgto?: string;
  pix_chave?: string;
  dados_banco?: string;
}): Promise<void> {
  const resp = await apiFetch("/api/v2/erp/fornecedores", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(payload),
  });
  if (!resp.ok) throw new Error(await parseError(resp));
}

export async function salvarContaBancaria(payload: {
  banco_codigo: string;
  banco_nome?: string;
  agencia: string;
  conta: string;
  dac?: string;
}): Promise<void> {
  const resp = await apiFetch("/api/v2/erp/contas-bancarias", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(payload),
  });
  if (!resp.ok) throw new Error(await parseError(resp));
}

export async function fetchCentrosCusto(): Promise<Array<{ id: string; codigo: string; nome: string; bloco?: string; responsavel?: string; orcamento_mensal?: number }>> {
  const resp = await apiFetch("/api/v2/centros-custo");
  if (!resp.ok) throw new Error(await parseError(resp));
  const data = await resp.json();
  return Array.isArray(data) ? data : data?.centros_custo || [];
}

export async function criarCentroCusto(payload: { codigo: string; nome: string }): Promise<void> {
  const resp = await apiFetch("/api/v2/centros-custo", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(payload),
  });
  if (!resp.ok) throw new Error(await parseError(resp));
}

export async function fetchAuditLogs(): Promise<Array<{ id: string; usuario_email: string; acao: string; entidade: string; entidade_id: string; ip_origem?: string; criado_em: string }>> {
  const resp = await apiFetch("/api/v2/audit-logs?limit=80");
  if (!resp.ok) throw new Error(await parseError(resp));
  const data = await resp.json();
  return Array.isArray(data?.logs) ? data.logs : [];
}

export async function conferirPdfItau(
  file: File,
  dataPagamento?: string
): Promise<{
  resumo: {
    qtd_itau: number;
    total_itau: number;
    qtd_batidos: number;
    total_batidos: number;
    qtd_so_itau: number;
    total_so_itau: number;
    qtd_so_sistema: number;
    total_so_sistema: number;
  };
  so_itau: Array<{ favorecido?: string; valor: number; data?: string }>;
  so_sistema: Array<{ numero_doc?: string; fornecedor?: string; valor: number; dt_vencimento?: string }>;
}> {
  const fd = new FormData();
  fd.append("arquivo", file);
  const qs = dataPagamento ? `?data_pagamento=${encodeURIComponent(dataPagamento)}` : "";
  const resp = await apiFetch(`/api/v2/erp/remessa/conferir-pdf-itau${qs}`, {
    method: "POST",
    body: fd,
  });
  if (!resp.ok) throw new Error(await parseError(resp));
  return resp.json();
}

export async function baixarFechamentoContabilZip(dataIni?: string, dataFim?: string): Promise<void> {
  const resp = await apiFetch("/api/v2/erp/relatorios/exportar-fechamento-zip", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ data_ini: dataIni || null, data_fim: dataFim || null }),
  });
  if (!resp.ok) throw new Error(await parseError(resp));
  const blob = await resp.blob();
  const url = URL.createObjectURL(blob);
  const a = document.createElement("a");
  a.href = url;
  a.download = `fechamento_contabil_${dataIni || new Date().toISOString().slice(0, 7)}.zip`;
  document.body.appendChild(a);
  a.click();
  a.remove();
  URL.revokeObjectURL(url);
}

// ---------- Admin SaaS: Empresas, Usuários & Certificado Digital A1 ----------
export interface EmpresaItem {
  id: string;
  razao_social: string;
  nome_fantasia?: string;
  cnpj: string;
  regime_tributario?: string;
}

export interface UsuarioTenantItem {
  id: string;
  nome: string;
  email: string;
  role: string;
  ativo: boolean;
}

export interface CertificadoSefazInfo {
  configurado: boolean;
  cnpj?: string;
  razao_social?: string;
  valido_ate?: string;
  uf_autor?: string;
  ambiente?: string;
  ultimo_nsu?: string;
}

export async function fetchEmpresas(): Promise<EmpresaItem[]> {
  const resp = await apiFetch("/api/v2/empresas");
  if (!resp.ok) throw new Error(await parseError(resp));
  const data = await resp.json();
  return Array.isArray(data?.empresas) ? data.empresas : [];
}

export async function criarEmpresa(payload: {
  razao_social: string;
  nome_fantasia?: string;
  cnpj: string;
  regime_tributario?: string;
}): Promise<void> {
  const resp = await apiFetch("/api/v2/empresas", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(payload),
  });
  if (!resp.ok) throw new Error(await parseError(resp));
}

export async function fetchUsuariosTenant(): Promise<UsuarioTenantItem[]> {
  const resp = await apiFetch("/api/v2/usuarios");
  if (!resp.ok) throw new Error(await parseError(resp));
  const data = await resp.json();
  return Array.isArray(data?.usuarios) ? data.usuarios : [];
}

export async function criarUsuarioTenant(payload: {
  nome: string;
  email: string;
  senha: string;
  role: string;
}): Promise<void> {
  const resp = await apiFetch("/api/v2/usuarios", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(payload),
  });
  if (!resp.ok) throw new Error(await parseError(resp));
}

export async function fetchCertificadoSefaz(): Promise<CertificadoSefazInfo> {
  const resp = await apiFetch("/api/v2/sefaz/certificado");
  if (!resp.ok) throw new Error(await parseError(resp));
  const data = await resp.json();
  return {
    configurado: Boolean(data?.configurado ?? data?.cnpj),
    cnpj: data?.cnpj,
    razao_social: data?.razao_social || data?.titular,
    valido_ate: data?.valido_ate,
    uf_autor: data?.uf_autor,
    ambiente: data?.ambiente,
    ultimo_nsu: data?.ultimo_nsu,
  };
}

export async function uploadCertificadoSefaz(file: File, senha: string, ufAutor = "BA"): Promise<void> {
  const fd = new FormData();
  fd.append("arquivo", file);
  fd.append("senha", senha);
  fd.append("uf_autor", ufAutor);
  fd.append("ambiente", "PRODUCAO");
  const resp = await apiFetch("/api/v2/sefaz/certificado", { method: "POST", body: fd });
  if (!resp.ok) throw new Error(await parseError(resp));
}

export async function sincronizarSefazDfe(): Promise<{ novos?: number; mensagem?: string }> {
  const resp = await apiFetch("/api/v2/sefaz/sincronizar", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({}),
  });
  if (!resp.ok) throw new Error(await parseError(resp));
  return resp.json();
}

// ---------- Períodos Contábeis (Trava Mensal) ----------
export interface PeriodoContabilItem {
  id: string;
  ano: number;
  mes: number;
  competencia: string;
  status: "ABERTO" | "FECHADO";
  fechado_por_email?: string | null;
  fechado_em?: string | null;
}

export async function fetchPeriodosContabeis(ano?: number): Promise<PeriodoContabilItem[]> {
  const qs = ano ? `?ano=${ano}` : "";
  const resp = await apiFetch(`/api/v2/periodos-contabeis${qs}`);
  if (!resp.ok) throw new Error(await parseError(resp));
  const data = await resp.json();
  return Array.isArray(data?.periodos) ? data.periodos : [];
}

export async function fecharPeriodoContabil(ano: number, mes: number): Promise<void> {
  const resp = await apiFetch("/api/v2/periodos-contabeis/fechar", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ ano, mes }),
  });
  if (!resp.ok) throw new Error(await parseError(resp));
}

export async function reabrirPeriodoContabil(ano: number, mes: number): Promise<void> {
  const resp = await apiFetch("/api/v2/periodos-contabeis/reabrir", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ ano, mes }),
  });
  if (!resp.ok) throw new Error(await parseError(resp));
}

export async function importarRetornoCnab240(
  file: File,
  aplicarBaixas = true
): Promise<{
  banco_codigo: string;
  resumo: {
    total_registros: number;
    qtd_baixados: number;
    total_baixado: number;
    qtd_agendados: number;
    qtd_rejeitados: number;
    qtd_nao_encontrados: number;
  };
  rejeitados: Array<{ numero_doc: string; favorecido: string; valor: number; motivo: string }>;
}> {
  const fd = new FormData();
  fd.append("arquivo", file);
  const resp = await apiFetch(`/api/v2/erp/remessa/importar-retorno-cnab?aplicar_baixas=${aplicarBaixas ? "true" : "false"}`, {
    method: "POST",
    body: fd,
  });
  if (!resp.ok) throw new Error(await parseError(resp));
  return resp.json();
}

// ---------- Plano & Assinatura SaaS + Templates por Vertical ----------
export interface AssinaturaResumo {
  plano_codigo: string;
  plano_nome: string;
  status_assinatura: string;
  is_bpo_partner: boolean;
  preco_mensal_brl: number;
  perfil_modulos?: "COMERCIO_BAIRRO" | "MODA_CONFECCAO" | "EMPRESARIAL_COMPLETO" | string;
  perfis_disponiveis?: Array<{
    codigo: string;
    nome: string;
    descricao: string;
  }>;
  uso: {
    empresas_ativas: number;
    max_empresas: number;
    usuarios_ativos: number;
    max_usuarios: number;
  };
  templates_disponiveis: Array<{
    codigo: string;
    nome: string;
    descricao: string;
    qtd_contas: number;
  }>;
}

export async function fetchAssinatura(): Promise<AssinaturaResumo> {
  const resp = await apiFetch("/api/v2/assinatura");
  if (!resp.ok) throw new Error(await parseError(resp));
  return resp.json();
}

export async function salvarPerfilModulos(perfilModulos: string): Promise<{ perfil_modulos: string; nome: string }> {
  const resp = await apiFetch("/api/v2/billing/perfil-modulos", {
    method: "PUT",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ perfil_modulos: perfilModulos }),
  });
  if (!resp.ok) throw new Error(await parseError(resp));
  return resp.json();
}

export async function resetarBaseCriarDemo(): Promise<{ success: boolean; tenant_id: string; nome_fantasia: string; mensagem: string }> {
  const resp = await apiFetch("/api/v2/billing/reset-demo-comercio", {
    method: "POST",
  });
  if (!resp.ok) throw new Error(await parseError(resp));
  return resp.json();
}

export interface SuperAdminTenantItem {
  id: string;
  nome_fantasia: string;
  slug: string;
  documento: string;
  plano: string;
  status_assinatura: string;
  trial_ends_at: string | null;
  asaas_subscription_id: string;
  perfil_modulos: string;
  observacao_interna: string;
  qtd_empresas: number;
  qtd_usuarios: number;
  qtd_titulos: number;
  dono_nome: string;
  dono_email: string;
  ultimo_acesso: string | null;
  criado_em: string | null;
  eh_demo: boolean;
}

export interface SuperAdminResumo {
  saude: {
    status: string;
    db_ok: boolean;
    db_latency_ms: number;
    versao: string;
    ambiente: string;
    sentry_ativo: boolean;
  };
  kpis: {
    total_clientes: number;
    ativos: number;
    trials: number;
    suspensos: number;
    total_usuarios: number;
    mrr_estimado: number;
  };
  tenants: SuperAdminTenantItem[];
  eventos_recentes: Array<{
    id: string;
    tenant_nome: string;
    acao: string;
    entidade: string;
    ip: string;
    criado_em: string | null;
  }>;
}

export async function fetchSuperAdminResumo(): Promise<SuperAdminResumo> {
  const resp = await apiFetch("/api/v2/superadmin/resumo");
  if (!resp.ok) throw new Error(await parseError(resp));
  return resp.json();
}

export async function atualizarTenantSuperAdmin(
  tenantId: string,
  payload: {
    plano?: string;
    status_assinatura?: string;
    perfil_modulos?: string;
    estender_dias?: number;
    asaas_subscription_id?: string;
    observacao_interna?: string;
  }
): Promise<{ success: boolean; tenant_id: string; plano: string; status_assinatura: string }> {
  const resp = await apiFetch(`/api/v2/superadmin/tenants/${encodeURIComponent(tenantId)}`, {
    method: "PATCH",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(payload),
  });
  if (!resp.ok) throw new Error(await parseError(resp));
  return resp.json();
}

export async function criarClienteSuperAdmin(payload: {
  nome_empresa: string;
  cnpj?: string;
  admin_nome: string;
  admin_email: string;
  admin_senha: string;
  plano: string;
  segmento_template: string;
  dias_trial: number;
}): Promise<{ success: boolean; tenant_id: string; nome_fantasia: string; admin_email: string }> {
  const resp = await apiFetch("/api/v2/superadmin/tenants/criar-cliente", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(payload),
  });
  if (!resp.ok) throw new Error(await parseError(resp));
  return resp.json();
}

export async function fecharCaixaDoDia(payload: {
  data_caixa: string;
  dinheiro: number;
  pix: number;
  cartao_debito: number;
  cartao_credito: number;
  taxa_debito_pct?: number;
  taxa_credito_pct?: number;
  sangria?: number;
  sangria_descricao?: string;
  centro_custo_id?: string;
  observacao?: string;
}): Promise<{
  success: boolean;
  qtd_lancamentos: number;
  total_bruto: number;
  total_taxas: number;
  total_liquido: number;
  sangria: number;
  mensagem: string;
}> {
  const resp = await apiFetch("/api/v2/receber/fechamento-caixa-dia", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(payload),
  });
  if (!resp.ok) throw new Error(await parseError(resp));
  return resp.json();
}

export async function aplicarTemplatePlanoContas(templateCodigo: string): Promise<{ criadas: number; nome: string }> {
  const resp = await apiFetch("/api/v2/plano-contas/aplicar-template", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ template_codigo: templateCodigo }),
  });
  if (!resp.ok) throw new Error(await parseError(resp));
  return resp.json();
}

// ---------- SEFAZ DF-e Documentos & Manifestação + Auto-Match OFX ----------
export interface SefazDfeDoc {
  id: string;
  tipo_doc: string;
  chave_acesso: string;
  numero_doc: string;
  cnpj_emitente: string;
  nome_emitente: string;
  data_emissao: string;
  valor_total: number;
  manifestado: boolean;
  status: string;
  xml_completo_disponivel: boolean;
}

export async function fetchDocumentosSefaz(): Promise<SefazDfeDoc[]> {
  const resp = await apiFetch("/api/v2/sefaz/documentos");
  if (!resp.ok) throw new Error(await parseError(resp));
  const data = await resp.json();
  return Array.isArray(data?.documentos) ? data.documentos : [];
}

export async function manifestarSefazNfe(
  chaveAcesso: string,
  tpEvento: "210210" | "210200" | "210220" | "210240",
  justificativa = ""
): Promise<{ sucesso: boolean; cStat: string; xMotivo: string }> {
  const resp = await apiFetch("/api/v2/sefaz/manifestar", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ chave_acesso: chaveAcesso, tp_evento: tpEvento, justificativa }),
  });
  if (!resp.ok) throw new Error(await parseError(resp));
  return resp.json();
}

export async function autoMatchOfx(aplicar = true): Promise<{
  qtd_matches: number;
  qtd_conciliados: number;
  total_valor: number;
}> {
  const resp = await apiFetch(`/api/v2/erp/ofx/auto-match?aplicar=${aplicar ? "true" : "false"}`, {
    method: "POST",
  });
  if (!resp.ok) throw new Error(await parseError(resp));
  return resp.json();
}

// ---------- Cockpit CFO & Memória Inteligente por Fornecedor ----------
export interface CockpitCfoData {
  referencia: string;
  kpis: {
    saldo_bancos: number;
    vence_hoje_valor: number;
    vence_hoje_qtd: number;
    vencidos_valor: number;
    vencidos_qtd: number;
    pagar_7d_valor: number;
    receber_7d_valor: number;
    caixa_projetado_7d: number;
    alerta_caixa_negativo: boolean;
  };
  resultado_mes?: {
    competencia: string;
    receita_bruta: number;
    receita_liquida: number;
    margem_contribuicao: number;
    margem_contribuicao_pct: number;
    despesas_fixas: number;
    ebitda: number;
    lucro_liquido: number;
    margem_liquida_pct: number;
    ponto_equilibrio: number;
    status_resultado: "LUCRO" | "PREJUIZO" | "EQUILIBRIO" | "SEM_RECEITA" | string;
  };
  alertas: {
    nfe_canceladas_abertas: number;
    aguardando_aprovacao: number;
    ofx_pendentes: number;
    nao_exportados_microvix: number;
    gnre_pendentes: number;
  };
  proximos_vencimentos: Array<{
    id: string;
    numero_doc: string;
    favorecido: string;
    vencimento: string;
    valor: number;
    forma_pgto: string;
    cancelada_sefaz: boolean;
  }>;
}

export async function fetchCockpitCfo(): Promise<CockpitCfoData> {
  const resp = await apiFetch("/api/v2/relatorios/cockpit-cfo");
  if (!resp.ok) throw new Error(await parseError(resp));
  return resp.json();
}

export async function fetchMemoriaFornecedor(cnpj?: string, nome?: string): Promise<{
  encontrado: boolean;
  favorecido?: string;
  ccusto?: string;
  plano_conta?: string;
  categoria_dre?: string;
  forma_pgto?: string;
  pix_chave?: string;
  qtd_historico?: number;
}> {
  const qs = new URLSearchParams();
  if (cnpj) qs.set("cnpj", cnpj);
  if (nome) qs.set("nome", nome);
  const resp = await apiFetch(`/api/v2/erp/fornecedores/memoria?${qs.toString()}`);
  if (!resp.ok) return { encontrado: false };
  return resp.json();
}

// ---------- Compras (PO) & Matriz de Alçadas Dinâmicas ----------
export interface AlcadaRegraItem {
  id: string;
  centro_custo_id?: string | null;
  centro_custo_nome: string;
  valor_min: number;
  valor_max?: number | null;
  role_aprovador: string;
  descricao: string;
}

export interface PedidoCompraItem {
  id: string;
  numero_po: string;
  fornecedor_nome: string;
  fornecedor_doc: string;
  centro_custo_nome: string;
  descricao: string;
  valor_previsto: number;
  dt_prevista_entrega?: string | null;
  status: string;
  role_aprovador_exigido: string;
  solicitante_email: string;
  aprovado_por_email: string;
  titulo_id?: string | null;
}

export async function fetchAlcadas(): Promise<AlcadaRegraItem[]> {
  const resp = await apiFetch("/api/v2/compras/alcadas");
  if (!resp.ok) throw new Error(await parseError(resp));
  const data = await resp.json();
  return Array.isArray(data?.regras) ? data.regras : [];
}

export async function criarAlcada(payload: {
  centro_custo_id?: string | null;
  valor_min: number;
  valor_max?: number | null;
  role_aprovador: string;
  descricao?: string;
}): Promise<void> {
  const resp = await apiFetch("/api/v2/compras/alcadas", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(payload),
  });
  if (!resp.ok) throw new Error(await parseError(resp));
}

export async function excluirAlcada(id: string): Promise<void> {
  const resp = await apiFetch(`/api/v2/compras/alcadas/${encodeURIComponent(id)}`, { method: "DELETE" });
  if (!resp.ok) throw new Error(await parseError(resp));
}

export async function fetchPedidosCompra(): Promise<{
  resumo: { total_comprometido: number; total_aguardando: number; qtd_pedidos: number };
  pedidos: PedidoCompraItem[];
}> {
  const resp = await apiFetch("/api/v2/compras/pedidos");
  if (!resp.ok) throw new Error(await parseError(resp));
  return resp.json();
}

export async function criarPedidoCompra(payload: {
  fornecedor_nome: string;
  fornecedor_doc?: string;
  centro_custo_id?: string | null;
  descricao: string;
  valor_previsto: number;
  dt_prevista_entrega?: string;
}): Promise<{ numero_po: string; role_aprovador_exigido: string }> {
  const resp = await apiFetch("/api/v2/compras/pedidos", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(payload),
  });
  if (!resp.ok) throw new Error(await parseError(resp));
  return resp.json();
}

export async function aprovarPedidoCompra(id: string): Promise<void> {
  const resp = await apiFetch(`/api/v2/compras/pedidos/${encodeURIComponent(id)}/aprovar`, { method: "POST" });
  if (!resp.ok) throw new Error(await parseError(resp));
}

export async function reprovarPedidoCompra(id: string): Promise<void> {
  const resp = await apiFetch(`/api/v2/compras/pedidos/${encodeURIComponent(id)}/reprovar`, { method: "POST" });
  if (!resp.ok) throw new Error(await parseError(resp));
}

export async function faturarPedidoCompra(
  id: string,
  payload: {
    numero_doc: string;
    valor_faturado: number;
    vencimento: string;
    forma_pgto: string;
    forcar_divergencia?: boolean;
    justificativa_divergencia?: string;
  }
): Promise<void> {
  const resp = await apiFetch(`/api/v2/compras/pedidos/${encodeURIComponent(id)}/faturar`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(payload),
  });
  if (!resp.ok) throw new Error(await parseError(resp));
}

// ---------- Billing Asaas & Conector API Bancária Itaú ----------
export async function iniciarCheckoutAsaas(planoCodigo: string): Promise<{
  subscription_id: string;
  invoice_url: string;
}> {
  const resp = await apiFetch("/api/v2/billing/checkout", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ plano_codigo: planoCodigo, billing_type: "UNDEFINED" }),
  });
  if (!resp.ok) throw new Error(await parseError(resp));
  return resp.json();
}

export async function sincronizarExtratoItauApi(dias = 7): Promise<{
  total_lidos: number;
  novas_transacoes: number;
}> {
  const resp = await apiFetch(`/api/v2/erp/ofx/sincronizar-itau-api?dias=${dias}`, {
    method: "POST",
  });
  if (!resp.ok) throw new Error(await parseError(resp));
  return resp.json();
}

// ---------- B2: Cobrança Ativa CR (Asaas) + Régua & B3: Lote Contábil Partidas Dobradas ----------
export async function emitirCobrancaRecebivel(
  tituloId: string,
  billingType: "UNDEFINED" | "PIX" | "BOLETO" = "UNDEFINED"
): Promise<{ payment_id: string; invoice_url: string; pix_copia_cola: string }> {
  const resp = await apiFetch(`/api/v2/receber/${encodeURIComponent(tituloId)}/emitir-cobranca`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ billing_type: billingType }),
  });
  if (!resp.ok) throw new Error(await parseError(resp));
  return resp.json();
}

export async function fetchReguaCobranca(): Promise<{
  total_itens: number;
  valor_total: number;
  itens: Array<{
    id: string;
    cliente_nome: string;
    numero_documento: string;
    vencimento: string;
    valor: number;
    dias_atraso: number;
    estagio: string;
    mensagem_whatsapp: string;
  }>;
}> {
  const resp = await apiFetch("/api/v2/receber/regua-cobranca");
  if (!resp.ok) throw new Error(await parseError(resp));
  return resp.json();
}

export async function exportarLoteContabil(
  ano: number,
  mes: number,
  layout: "DOMINIO" | "ALTERDATA" | "FORTES" = "DOMINIO"
): Promise<void> {
  const resp = await apiFetch("/api/v2/relatorios/exportar-lote-contabil", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ ano, mes, layout, somente_pagos: false }),
  });
  if (!resp.ok) throw new Error(await parseError(resp));
  const blob = await resp.blob();
  const url = URL.createObjectURL(blob);
  const a = document.createElement("a");
  a.href = url;
  a.download = `Lote_Contabil_${layout}_${ano}_${String(mes).padStart(2, "0")}.${layout === "DOMINIO" ? "txt" : "csv"}`;
  document.body.appendChild(a);
  a.click();
  a.remove();
  URL.revokeObjectURL(url);
}

// ---------- Bloco 3: Auditoria MDR Cartões & Backup LGPD (.ZIP) ----------
export interface AuditoriaCartoesItem {
  nsu: string;
  dt_venda: string;
  dt_vencimento: string;
  bandeira: string;
  modalidade: string;
  parcelas: number;
  valor_bruto: number;
  valor_liquido: number;
  taxa_cobrada_pct: number;
  taxa_esperada_pct: number;
  taxa_cobrada_brl: number;
  taxa_esperada_brl: number;
  diferenca_brl: number;
  divergente: boolean;
}

export interface AuditoriaCartoesResponse {
  adquirente: string;
  total_transacoes: number;
  qtd_divergentes: number;
  total_bruto: number;
  total_liquido: number;
  total_taxa_cobrada: number;
  total_taxa_esperada: number;
  prejuizo_divergencia_brl: number;
  itens: AuditoriaCartoesItem[];
}

export async function auditarCartoesMdr(
  arquivo: File,
  params: {
    adquirente: string;
    taxa_debito: number;
    taxa_credito_avista: number;
    taxa_credito_2_6: number;
    taxa_credito_7_12: number;
  }
): Promise<AuditoriaCartoesResponse> {
  const fd = new FormData();
  fd.append("arquivo", arquivo);
  fd.append("adquirente", params.adquirente);
  fd.append("taxa_debito", String(params.taxa_debito));
  fd.append("taxa_credito_avista", String(params.taxa_credito_avista));
  fd.append("taxa_credito_2_6", String(params.taxa_credito_2_6));
  fd.append("taxa_credito_7_12", String(params.taxa_credito_7_12));
  const resp = await apiFetch("/api/v2/receber/auditar-cartoes", {
    method: "POST",
    body: fd,
  });
  if (!resp.ok) throw new Error(await parseError(resp));
  return resp.json();
}

export async function importarCartoesAuditados(
  adquirente: string,
  itens: AuditoriaCartoesItem[]
): Promise<{ qtd_importados: number; total_liquido: number }> {
  const resp = await apiFetch("/api/v2/receber/importar-cartoes-auditados", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ adquirente, itens }),
  });
  if (!resp.ok) throw new Error(await parseError(resp));
  return resp.json();
}

export async function baixarBackupLgpdZip(): Promise<void> {
  const resp = await apiFetch("/api/v2/workspaces/backup-lgpd");
  if (!resp.ok) throw new Error(await parseError(resp));
  const blob = await resp.blob();
  const url = URL.createObjectURL(blob);
  const a = document.createElement("a");
  a.href = url;
  a.download = `backup_lgpd_jrfincloud_${new Date().toISOString().slice(0, 10)}.zip`;
  document.body.appendChild(a);
  a.click();
  a.remove();
  URL.revokeObjectURL(url);
}

// ---------- Onda 2: Gestão de Usuários & Reset de Senha ----------
export async function atualizarUsuarioTenant(
  usuarioId: string,
  payload: { role?: string; ativo?: boolean }
): Promise<void> {
  const resp = await apiFetch(`/api/v2/usuarios/${encodeURIComponent(usuarioId)}`, {
    method: "PATCH",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(payload),
  });
  if (!resp.ok) throw new Error(await parseError(resp));
}

export async function solicitarResetSenhaV2(email: string): Promise<{ mensagem: string; reset_token_dev?: string }> {
  const resp = await fetch("/api/v2/auth/solicitar-reset-senha", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ email }),
  });
  if (!resp.ok) throw new Error(await parseError(resp));
  return resp.json();
}

export async function redefinirSenhaV2(token: string, nova_senha: string): Promise<{ mensagem: string }> {
  const resp = await fetch("/api/v2/auth/redefinir-senha", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ token, nova_senha }),
  });
  if (!resp.ok) throw new Error(await parseError(resp));
  return resp.json();
}

// ---------- Onda 3: DFC Método Direto & Consolidação Holding + KPIs CFO ----------
export interface DfcResponse {
  periodo: { ano: number; mes: number | null; dt_ini: string; dt_fim: string };
  operacional: { entradas: number; saidas: number; geracao: number };
  investimento: { entradas: number; saidas: number; geracao: number };
  financiamento: { entradas: number; saidas: number; geracao: number };
  variacao_liquida: number;
  saldo_caixa_atual: number;
}

export async function fetchDfcDireto(ano: number, mes?: number): Promise<DfcResponse> {
  const qs = mes ? `?ano=${ano}&mes=${mes}` : `?ano=${ano}`;
  const resp = await apiFetch(`/api/v2/relatorios/dfc${qs}`);
  if (!resp.ok) throw new Error(await parseError(resp));
  return resp.json();
}

export interface ConsolidadoHoldingResponse {
  periodo: { ano: number; mes: number };
  consolidado: {
    qtd_empresas: number;
    saldo_caixa_total: number;
    receita_mes: number;
    despesa_mes: number;
    resultado_mes: number;
    margem_pct: number;
  };
  kpis_cfo: {
    pmr_dias: number;
    pmp_dias: number;
    ciclo_financeiro_dias: number;
    diagnostico_ciclo: string;
  };
  empresas: Array<{
    tenant_id: string;
    nome: string;
    saldo_caixa: number;
    receita_mes: number;
    despesa_mes: number;
    resultado_mes: number;
  }>;
}

export async function fetchConsolidadoHolding(ano?: number, mes?: number): Promise<ConsolidadoHoldingResponse> {
  const params = new URLSearchParams();
  if (ano) params.set("ano", String(ano));
  if (mes) params.set("mes", String(mes));
  const qs = params.toString() ? `?${params.toString()}` : "";
  const resp = await apiFetch(`/api/v2/relatorios/consolidado-holding${qs}`);
  if (!resp.ok) throw new Error(await parseError(resp));
  return resp.json();
}

// ---------- Módulos Legados Portados p/ V2: Facção, Relatórios CC & SEFAZ Inbox ----------
export interface DreCentroCustoResponse {
  competencia: string;
  total_geral: string;
  centros_custo: Array<{
    centro_custo_id: string | null;
    centro_custo_nome: string;
    total: string;
    rubricas: Record<string, string>;
  }>;
}

export async function fetchDrePorCentroCusto(ano: number, mes: number): Promise<DreCentroCustoResponse> {
  const resp = await apiFetch(`/api/v2/relatorios/dre-por-centro-custo?ano=${ano}&mes=${mes}`);
  if (!resp.ok) throw new Error(await parseError(resp));
  return resp.json();
}

export interface FaccaoBiResponse {
  periodo: { data_ini: string; data_fim: string };
  macro: {
    compras_tecidos: number;
    compras_aviamentos: number;
    total_compras_insumos: number;
    total_mp_remessas_5901: number;
    saldo_capital_insumos: number;
    total_mao_obra_faccao: number;
    pct_mp_cmv: number;
    pct_mo_cmv: number;
    qtd_remessas_auditadas: number;
    qtd_conformes: number;
    qtd_atencao: number;
    qtd_divergentes: number;
    taxa_divergencia_pct: number;
  };
  oficinas: Array<{
    oficina: string;
    remessas: number;
    divergentes: number;
    pecas: number;
    total_mp: number;
    total_mo: number;
    mp_peca: number;
    mo_peca: number;
    cmv_peca: number;
    taxa_divergencia_pct: number;
  }>;
  modelos: Array<{
    modelo: string;
    pecas: number;
    cmv_real_peca?: number;
    preco_venda?: number;
    margem_bruta_pct?: number;
  }>;
}

export async function fetchFaccaoBiProducao(dataIni?: string, dataFim?: string): Promise<FaccaoBiResponse> {
  const params = new URLSearchParams();
  if (dataIni) params.set("data_ini", dataIni);
  if (dataFim) params.set("data_fim", dataFim);
  const qs = params.toString() ? `?${params.toString()}` : "";
  const resp = await apiFetch(`/api/v2/faccao/bi-producao${qs}`);
  if (!resp.ok) throw new Error(await parseError(resp));
  return resp.json();
}

export async function importarArquivoFaccao(file: File): Promise<{
  ok: boolean;
  origem: string;
  nfe: {
    numero_nf?: string;
    data_emissao?: string;
    destinatario_nome?: string;
    destinatario_cnpj?: string;
    valor_total?: number;
    itens?: Array<{ codigo?: string; descricao?: string; qtd?: number; valor_total?: number }>;
  };
}> {
  const fd = new FormData();
  fd.append("file", file);
  const resp = await apiFetch("/api/v2/faccao/importar-arquivo", { method: "POST", body: fd });
  if (!resp.ok) throw new Error(await parseError(resp));
  return resp.json();
}

export async function fetchFaccaoModelos(): Promise<
  Array<{ id: string; nome_modelo: string; custo_esperado_peca?: number; preco_venda?: number; oficina_padrao?: string }>
> {
  const resp = await apiFetch("/api/v2/faccao/modelos");
  if (!resp.ok) throw new Error(await parseError(resp));
  const data = await resp.json();
  return Array.isArray(data?.modelos) ? data.modelos : [];
}

export interface SefazDocumentoItem {
  id: string;
  tipo_doc: string;
  nsu: string;
  chave_acesso: string;
  numero_doc: string;
  cnpj_emitente: string;
  nome_emitente: string;
  data_emissao: string;
  valor_total: number;
  importado_erp: boolean;
  manifestado: boolean;
  status: string;
  xml_completo_disponivel: boolean;
}

export async function fetchSefazDocumentos(params: {
  tipo_doc?: string;
  apenas_nao_importados?: boolean;
  busca?: string;
}): Promise<SefazDocumentoItem[]> {
  const sp = new URLSearchParams();
  if (params.tipo_doc && params.tipo_doc !== "TODOS") sp.set("tipo_doc", params.tipo_doc);
  sp.set("apenas_nao_importados", String(params.apenas_nao_importados ?? true));
  if (params.busca) sp.set("busca", params.busca);
  const resp = await apiFetch(`/api/v2/sefaz/documentos?${sp.toString()}`);
  if (!resp.ok) throw new Error(await parseError(resp));
  const data = await resp.json();
  return Array.isArray(data?.documentos) ? data.documentos : [];
}

export async function exportarSefazLote(
  ids: string[]
): Promise<Array<{ id: string; tipo_doc: string; chave_acesso: string; filename: string; xml: string }>> {
  const resp = await apiFetch("/api/v2/sefaz/documentos/exportar-lote", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ ids }),
  });
  if (!resp.ok) throw new Error(await parseError(resp));
  const data = await resp.json();
  return Array.isArray(data?.arquivos) ? data.arquivos : [];
}

export async function marcarSefazImportados(ids: string[]): Promise<void> {
  const resp = await apiFetch("/api/v2/sefaz/documentos/marcar-importados", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ ids }),
  });
  if (!resp.ok) throw new Error(await parseError(resp));
}

export async function importarFavorecidosItau(file: File): Promise<{
  success?: boolean;
  importados?: number;
  atualizados?: number;
  total_lidos?: number;
  mensagem?: string;
}> {
  const fd = new FormData();
  fd.append("file", file);
  const resp = await apiFetch("/api/v2/erp/fornecedores/importar-favorecidos-itau", {
    method: "POST",
    body: fd,
  });
  if (!resp.ok) throw new Error(await parseError(resp));
  return resp.json();
}

export async function fetchPlanoContas(): Promise<Array<{ id: string; codigo: string; nome: string; macro_grupo?: string; dre_grupo?: string }>> {
  const resp = await apiFetch("/api/v2/plano-contas");
  if (!resp.ok) return [];
  const data = await resp.json();
  return Array.isArray(data) ? data : data?.plano_contas || data?.contas || [];
}

export interface LancarRecebivelPayload {
  cliente_nome: string;
  numero_documento?: string;
  canal_origem: string;
  forma_pgto: string;
  valor_bruto: number;
  taxa_mdr_pct?: number;
  parcelas?: number;
  intervalo_dias?: number;
  dt_emissao?: string;
  dt_primeiro_vencimento: string;
  centro_custo_id?: string;
  descricao?: string;
}

export async function lancarRecebivel(payload: LancarRecebivelPayload): Promise<{
  success?: boolean;
  criados?: number;
  mensagem?: string;
}> {
  const resp = await apiFetch("/api/v2/receber/lancar", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(payload),
  });
  if (!resp.ok) throw new Error(await parseError(resp));
  return resp.json();
}

export async function excluirRecebivel(id: string): Promise<void> {
  const resp = await apiFetch(`/api/v2/receber/${encodeURIComponent(id)}`, {
    method: "DELETE",
  });
  if (!resp.ok) throw new Error(await parseError(resp));
}

export async function importarAdquirenteReceber(
  arquivo: File,
  canalPadrao: string,
  centroCustoId?: string
): Promise<{
  success?: boolean;
  importados?: number;
  duplicados?: number;
  total_liquido?: number;
  mensagem?: string;
}> {
  const fd = new FormData();
  fd.append("arquivo", arquivo);
  fd.append("canal_padrao", canalPadrao);
  if (centroCustoId) fd.append("centro_custo_id", centroCustoId);
  const resp = await apiFetch("/api/v2/receber/importar-adquirente", {
    method: "POST",
    body: fd,
  });
  if (!resp.ok) throw new Error(await parseError(resp));
  return resp.json();
}

export interface ConciliarOfxReceberResponse {
  success?: boolean;
  aplicado?: boolean;
  qtd_matches?: number;
  qtd_lotes?: number;
  qtd_teds_pagarme?: number;
  qtd_baixados?: number;
  total_conciliado?: number;
  pagarme?: {
    ativo: boolean;
    transfers_lidas: number;
    teds_conciliadas: number;
    payables_baixados: number;
    total_conciliado: number;
    detalhes?: Array<{
      transfer_id: string;
      data_transfer: string;
      valor_transfer: number;
      valor_liquido?: number;
      extrato_id: string;
      data_extrato: string;
      memo_extrato: string;
      valor_extrato: number;
      diferenca?: number;
      payables_baixados: number;
    }>;
    transfers_lista?: Array<{
      transfer_id: string;
      data_transfer: string;
      valor_bruto: number;
      valor_liquido: number;
      status_pagarme: string;
      status_ofx: "CONCILIADO" | "PENDENTE_OFX" | string;
      extrato_id?: string | null;
      data_extrato?: string | null;
      memo_extrato?: string | null;
      valor_extrato?: number | null;
    }>;
    erro?: string | null;
  };
  matches?: Array<{
    titulo_id: string;
    numero_documento?: string;
    cliente_nome?: string;
    valor_titulo?: number;
    valor_liquido?: number;
    extrato_id?: string;
    data_extrato?: string;
    valor_extrato?: number;
    memo_extrato?: string;
    modo?: string;
  }>;
  lotes_conciliados?: Array<{
    extrato_id?: string;
    data_extrato: string;
    memo_extrato: string;
    adquirente: string;
    bandeira: string;
    modalidade?: string;
    ec?: string;
    qtd_vendas: number;
    valor_extrato: number;
    soma_vendas?: number;
    diferenca?: number;
  }>;
  divergencias_lote?: Array<{
    data_extrato: string;
    memo_extrato: string;
    qtd_vendas: number;
    valor_extrato: number;
    soma_vendas: number;
    diferenca: number;
  }>;
  creditos_ofx_pendentes?: Array<{
    id: string;
    data_movimento: string;
    memo: string;
    valor: number;
    intercompany: boolean;
    adquirente_detectado?: string | null;
  }>;
}

export async function conciliarOfxReceber(payload: {
  aplicar: boolean;
  tolerancia_valor?: number;
  tolerancia_dias?: number;
}): Promise<ConciliarOfxReceberResponse> {
  const resp = await apiFetch("/api/v2/receber/conciliar-ofx", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(payload),
  });
  if (!resp.ok) throw new Error(await parseError(resp));
  return resp.json();
}

export async function lancarCreditoOfxReceber(
  extratoTxId: string,
  payload: {
    forma_pgto: string;
    canal_origem: string;
    centro_custo_id?: string;
    descricao?: string;
  }
): Promise<{ success: boolean; titulo_id: string; valor: number }> {
  const resp = await apiFetch(`/api/v2/receber/ofx-credito/${encodeURIComponent(extratoTxId)}/lancar`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(payload),
  });
  if (!resp.ok) throw new Error(await parseError(resp));
  return resp.json();
}

export async function calibrarSaldoCaixa(saldoRealHoje: number): Promise<{ success: boolean; saldo_real_hoje: number }> {
  const resp = await apiFetch("/api/v2/relatorios/calibrar-saldo-caixa", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ saldo_real_hoje: saldoRealHoje }),
  });
  if (!resp.ok) throw new Error(await parseError(resp));
  return resp.json();
}

export async function ignorarCreditoOfxReceber(extratoTxId: string): Promise<void> {
  const resp = await apiFetch(`/api/v2/receber/ofx-credito/${encodeURIComponent(extratoTxId)}/ignorar`, {
    method: "POST",
  });
  if (!resp.ok) throw new Error(await parseError(resp));
}

export interface IntegracaoItem {
  provedor: "PAGARME" | "GETNET" | "SEFAZ_A1" | "VNDA" | string;
  nome: string;
  categoria: string;
  descricao: string;
  disponivel: boolean;
  configurado: boolean;
  ativo: boolean;
  ambiente: string;
  chave_mascarada?: string;
  client_id?: string;
  seller_id?: string;
  centro_custo_id?: string;
  ultimo_status: string;
  ultimo_sync_em?: string | null;
  ultimo_erro?: string | null;
  qtd_ultimo_sync?: number;
  total_ultimo_sync?: number;
}

export async function fetchIntegracoes(): Promise<IntegracaoItem[]> {
  const resp = await apiFetch("/api/v2/integracoes");
  if (!resp.ok) throw new Error(await parseError(resp));
  const data = await resp.json();
  return Array.isArray(data?.integracoes) ? data.integracoes : [];
}

export async function salvarIntegracao(
  provedor: string,
  payload: {
    ativo?: boolean;
    ambiente?: string;
    api_key?: string;
    client_id?: string;
    client_secret?: string;
    seller_id?: string;
    centro_custo_id?: string;
  }
): Promise<void> {
  const resp = await apiFetch(`/api/v2/integracoes/${encodeURIComponent(provedor)}`, {
    method: "PUT",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(payload),
  });
  if (!resp.ok) throw new Error(await parseError(resp));
}

export async function desconectarIntegracao(provedor: string): Promise<void> {
  const resp = await apiFetch(`/api/v2/integracoes/${encodeURIComponent(provedor)}`, {
    method: "DELETE",
  });
  if (!resp.ok) throw new Error(await parseError(resp));
}

export async function testarIntegracaoPagarme(): Promise<{ status: string; mensagem: string }> {
  const resp = await apiFetch("/api/v2/integracoes/pagarme/testar", { method: "POST" });
  if (!resp.ok) throw new Error(await parseError(resp));
  return resp.json();
}

export async function sincronizarIntegracaoPagarme(payload?: {
  dias_atras?: number;
  dias_frente?: number;
  status_filtro?: string;
}): Promise<{ lidos: number; criados: number; atualizados: number; total_liquido: number; mensagem: string }> {
  const resp = await apiFetch("/api/v2/integracoes/pagarme/sincronizar", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(payload || { dias_atras: 30, dias_frente: 180, status_filtro: "TODOS" }),
  });
  if (!resp.ok) throw new Error(await parseError(resp));
  return resp.json();
}

export async function conciliarRepassesPagarme(diasAtras = 30): Promise<{
  success: boolean;
  transfers_lidas: number;
  teds_conciliadas: number;
  payables_baixados: number;
  total_conciliado: number;
  mensagem: string;
}> {
  const resp = await apiFetch("/api/v2/integracoes/pagarme/conciliar-repasses", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ dias_atras: diasAtras, tolerancia_valor: 1.0, tolerancia_dias: 3 }),
  });
  if (!resp.ok) throw new Error(await parseError(resp));
  return resp.json();
}
