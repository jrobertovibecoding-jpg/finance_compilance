export interface UsuarioSessao {
  id: string;
  nome: string;
  email: string;
  role?: string;
  perfil?: string;
}

export interface TenantInfo {
  id: string;
  nome: string;
  cnpj?: string | null;
  role?: string;
}

export interface AuthSession {
  accessToken: string;
  usuario: UsuarioSessao;
  tenant: TenantInfo | null;
  workspaces: TenantInfo[];
}

export interface TituloItemCompat {
  id: string;
  numero_item?: number;
  codigo?: string;
  descricao: string;
  ncm?: string;
  cfop?: string;
  unidade?: string;
  quantidade?: number;
  valor_unitario?: number;
  valor_total?: number;
  comprovante_id?: string;
  comprovante_nome?: string;
}

export interface TituloCompat {
  id: string;
  doc: string;
  tipo: string;
  tipo_doc?: string;
  favorecido: string;
  cnpj: string;
  descricao: string;
  historico?: string;
  plano?: string;
  ccusto?: string;
  meio_pgto?: string;
  vencimento: string;
  emissao?: string;
  valor: number;
  valor_bruto?: number;
  status: string;
  conciliado?: boolean;
  data_pagamento?: string | null;
  exportado_microvix_em?: string | null;
  loteId?: string;
  cod_operacao?: string;
  solicitante?: string;
  anexos_count?: number;
  primeiro_anexo_id?: string;
  primeiro_anexo_nome?: string;
  itens?: TituloItemCompat[];
}

export interface DocumentoEntradaPayload {
  tipo_doc: string;
  numero_doc: string;
  favorecido: string;
  cnpj: string;
  data_emissao: string;
  vencimento: string;
  valor_bruto: number;
  descricao: string;
  historico?: string;
  ccusto?: string;
  categoria_dre?: string;
  cod_operacao?: string;
  forma_pgto?: string;
  linha_dig?: string;
  pix_chave?: string;
  modo_retencao_parcelas?: "PRIMEIRA" | "PROPORCIONAL";
  impostos?: Array<{ tipo: string; aliquota?: number; valor: number }>;
  itens?: Array<{
    numero_item?: number;
    codigo_produto?: string;
    descricao: string;
    ncm?: string;
    cfop?: string;
    unidade?: string;
    quantidade: number;
    valor_unitario: number;
    valor_total: number;
  }>;
  parcelas?: Array<{ numero?: string; vencimento: string; valor: number }>;
}

export interface TituloEdicaoPayload {
  numero_doc?: string;
  favorecido?: string;
  cnpj?: string;
  descricao?: string;
  historico?: string;
  ccusto?: string;
  vencimento?: string;
  valor?: number;
  forma_pgto?: string;
  linha_dig?: string;
  pix_chave?: string;
}

export interface AnexoTituloItem {
  id: string;
  nome_arquivo: string;
  content_type?: string;
  tamanho_bytes?: number;
  criado_em?: string;
}

export interface RecebivelItem {
  id: string;
  numero_documento: string;
  cliente_nome: string;
  canal_origem: string;
  forma_pgto: string;
  centro_custo: string;
  dt_emissao: string | null;
  dt_vencimento: string;
  dt_pagamento: string | null;
  valor_bruto: number;
  desconto_taxa: number;
  valor_liquido: number;
  status: "A_RECEBER" | "ATRASADO" | "RECEBIDO" | string;
  conciliado: boolean;
  descricao: string;
  observacao?: string;
}

export interface ReceberResponse {
  kpis: {
    atrasados: number;
    qtd_atrasados: number;
    hoje: number;
    qtd_hoje: number;
    prox_7d: number;
    mes: number;
    total_aberto?: number;
    total_recebido?: number;
  };
  titulos: RecebivelItem[];
}

export interface DreLinha {
  codigo: string;
  titulo: string;
  tipo: string;
  valor: number;
  ytd: number;
  av_pct: number | null;
  ah_pct: number | null;
  grupos?: Array<{
    nome: string;
    valor: number;
    av_pct?: number | null;
  }>;
}

export interface DreGerencialData {
  ano: number;
  mes: number | null;
  competencia_label: string;
  regime: string;
  kpis: {
    receita_bruta: number;
    receita_liquida: number;
    margem_contribuicao: number;
    ebitda: number;
    lucro_liquido_operacional: number;
    geracao_caixa_livre: number;
    margem_ebitda_pct?: number | null;
  };
  linhas: DreLinha[];
}

export interface OrcamentoBloco {
  orcado: number;
  previsto: number;
  realizado: number;
  pct_prev: number;
  pct_real: number;
}

export interface OrcamentoResumoAba {
  gestor: string;
  mes: {
    fixas: OrcamentoBloco;
    variaveis: OrcamentoBloco;
    total: OrcamentoBloco & {
      pct_receita_prev?: number | null;
      pct_receita_real?: number | null;
    };
  };
  acumulado: {
    fixas: OrcamentoBloco;
    variaveis: OrcamentoBloco;
    total: OrcamentoBloco;
  };
}

export interface OrcamentoResumoAbaItem {
  gestor: string;
  orcado_mes: number;
  previsto_mes: number;
  realizado_mes: number;
  orcado_ano: number;
  previsto_ano: number;
  realizado_ano: number;
}

export interface OrcamentoPainelData {
  ano: number;
  mes: number;
  mes_label: string;
  modo: "PREVISTO" | "REALIZADO";
  gestores: string[];
  tem_metas: boolean;
  receita_bruta_mes: number;
  receita_bruta_ano: number;
  painel: OrcamentoResumoAba;
  resumo_abas: OrcamentoResumoAbaItem[];
}

export interface GnreGuiaItem {
  id: string;
  numero_nf: string;
  uf_favorecida: string;
  tipo_guia: string;
  dest_nome: string;
  dest_municipio?: string;
  valor_difal: number;
  valor_fcp: number;
  valor_total: number;
  dt_vencimento: string;
  status: string;
  codigo_barras?: string | null;
  mensagem_sefaz?: string | null;
  recibo_lote?: string | null;
}

export interface BackgroundJob {
  id: string;
  tipo_job: string;
  status: "PENDING" | "RUNNING" | "DONE" | "FAILED";
  progresso_pct: number;
  etapa_atual: string;
  resultado: Record<string, unknown> | null;
  erro_msg: string;
  criado_em: string | null;
  iniciado_em: string | null;
  finalizado_em: string | null;
}

export interface ContaBancariaItem {
  id: string;
  banco_codigo: string;
  banco_nome: string;
  agencia: string;
  conta: string;
  dac: string;
  convenio_sispag?: string;
}

export interface RemessaValidoItem {
  id: string;
  numero_doc: string;
  fornecedor: string;
  dt_vencimento: string;
  valor: number;
  tipo_lote: string;
  rotulo_lote: string;
  identificador_pgto: string;
  filial: string;
  categoria: string;
  finalidade_itau_rotulo: string;
}

export interface RemessaRejeitadoItem {
  id?: string;
  numero_doc?: string;
  fornecedor?: string;
  valor?: number;
  motivo?: string;
}

export interface RemessaPreviewResponse {
  conta_configurada: boolean;
  lotes: Array<{ tipo: string; rotulo: string; qtd: number; valor: number }>;
  validos: RemessaValidoItem[];
  rejeitados: RemessaRejeitadoItem[];
  totais: {
    qtd_validos: number;
    qtd_rejeitados: number;
    valor_total: number;
  };
}

export interface ExtratoTxItem {
  id: string;
  fitid: string;
  data: string;
  memo: string;
  valor: number;
  conciliado: boolean;
  titulo_id: string | null;
  titulo_numero_id: string | null;
  tipo: "TARIFA" | "DEBITO" | string;
}

export interface PrevisaoItem {
  id: string;
  nome: string;
  favorecido: string;
  cnpj: string;
  mesRef: string;
  vencimento: string;
  valor: number;
  tipoValor: string;
  ccusto: string;
  status: "PREVISAO" | "EFETIVADA" | string;
  obs: string;
}

export interface GuiaRetencaoAnalisada {
  nome_arquivo?: string;
  tipo_tributo?: string;
  codigo_receita?: string;
  competencia?: string;
  vencimento?: string;
  valor_guia: number;
  codigo_barras?: string;
  status_match: "EXATO" | "PARCIAL" | "NAO_ENCONTRADO" | string;
  soma_retencoes?: number;
  diferenca?: number;
  retencoes_vinculadas?: Array<{
    retencao_id: string;
    fornecedor?: string;
    numero_nf?: string;
    tipo?: string;
    valor: number;
  }>;
}

export interface FolhaDpLote {
  id_lote?: string;
  titulo?: string;
  filial: string;
  categoria: string;
  numero_doc: string;
  tipo_pdf?: string;
  subtipo_dp?: string;
  favorecido: string;
  cnpj_favorecido?: string;
  cnpj_empresa?: string;
  eh_solar?: boolean;
  linha_dig?: string;
  pix_chave?: string;
  competencia?: string;
  vencimento: string;
  valor_total: number;
  forma_pgto?: string;
  ccusto?: string;
  plano?: string;
  qtd_com_conta?: number;
  qtd_total?: number;
  colaboradores: Array<{
    nome: string;
    cpf?: string;
    valor: number;
    filial?: string;
    conta_ok?: boolean;
    dados_banco?: string;
    pix_chave?: string;
  }>;
}

export interface VndaAuditoriaItem {
  id: string;
  competencia?: string;
  numero_fatura?: string;
  dt_vencimento?: string;
  valor_fatura: number;
  valor_calculado?: number;
  diferenca?: number;
  status_auditoria: string;
  titulo_id?: string | null;
  criado_em?: string | null;
}

export interface VndaAuditoriasResponse {
  auditorias: VndaAuditoriaItem[];
  resumo: {
    total: number;
    aprovadas: number;
    atencao: number;
    divergentes: number;
    lancadas_cp: number;
  };
}

export interface FluxoCaixaLinha {
  data: string;
  entradas: number;
  entradas_realizadas: number;
  saidas: number;
  saidas_pagas: number;
  resultado_dia: number;
  saldo_acumulado: number;
}

export interface FluxoCaixaResponse {
  periodo: { data_ini: string; data_fim: string; dias: number };
  resumo: {
    saldo_inicial: number;
    total_entradas: number;
    total_saidas: number;
    saldo_final_projetado: number;
    menor_saldo: number;
    dias_negativos: number;
  };
  linhas: FluxoCaixaLinha[];
}
