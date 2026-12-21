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

export interface TituloCompat {
  id: string;
  doc: string;
  tipo: string;
  favorecido: string;
  cnpj: string;
  descricao: string;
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
