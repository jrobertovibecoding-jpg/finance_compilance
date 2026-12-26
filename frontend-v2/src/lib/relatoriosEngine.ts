import type { TituloCompat } from "../types/api";

export type RelatorioTipo =
  | "GERENCIAL"
  | "FECHAMENTO_CAIXA"
  | "PESSOAL"
  | "EXTRATO_FORNECEDOR"
  | "FACCAO"
  | "DOSSIE"
  | "RAIOX"
  | "EVOLUCAO"
  | "ITENS_NFE"
  | "CCUSTO";

export type PessoalNatureza =
  | "TODAS"
  | "SALARIOS"
  | "BONIFICACOES"
  | "DOMINGOS"
  | "VT"
  | "ALIMENTACAO"
  | "FERIAS_RESC"
  | "ENCARGOS";

export type RaioXZoom = "TODOS" | "OPERACIONAL" | "PRODUCAO" | "OCUPACAO" | "FRETES";

export function isTituloPago(t: TituloCompat): boolean {
  const st = (t.status || "").toUpperCase();
  return Boolean(t.conciliado) || st === "PAGO" || st === "CONCILIADO";
}

export function normKey(s: string): string {
  return String(s || "")
    .trim()
    .toUpperCase()
    .normalize("NFD")
    .replace(/[\u0300-\u036f]/g, "")
    .replace(/[^A-Z0-9\s]/g, " ")
    .replace(/\s+/g, " ")
    .trim();
}

export function temComprovanteTitulo(t: TituloCompat): boolean {
  return Number(t.anexos_count || 0) > 0 || Boolean(t.primeiro_anexo_id);
}

// =====================================================================
// 1. DESPESAS COM PESSOAL (FILIAIS & COLABORADORES + HISTÓRICO POR NOME)
// =====================================================================
export interface PagamentoColaborador {
  tituloId: string;
  vencimento: string;
  dataPagamento: string | null;
  doc: string;
  natureza: Exclude<PessoalNatureza, "TODAS">;
  descricao: string;
  filial: string;
  valor: number;
  pago: boolean;
  comprovanteId: string;
  comprovanteNome: string;
}

export interface ColaboradorConsolidado {
  key: string;
  nome: string;
  cpf: string;
  filial: string;
  salarios: number;
  bonificacoes: number;
  domingos: number;
  vt: number;
  alimentacao: number;
  feriasResc: number;
  encargos: number;
  total: number;
  pagamentos: PagamentoColaborador[];
}

export interface FilialPessoalResumo {
  filial: string;
  salarios: number;
  bonificacoes: number;
  domingos: number;
  vt: number;
  alimentacao: number;
  feriasResc: number;
  encargos: number;
  total: number;
}

export function ehTituloPessoal(t: TituloCompat): boolean {
  const cc = String(t.ccusto || "");
  const td = String(t.tipo_doc || t.tipo || "").toUpperCase();
  if (/^(214|122|221)\d{2}/.test(cc)) return true;
  if (["FOLHA", "FOLHA_LOTE", "DOMINGO_FERIADO", "FERIAS", "RESCISAO", "GFD", "PESSOAL_DP"].includes(td)) return true;
  if (Array.isArray(t.itens) && t.itens.some((it) => String(it.unidade || "").toUpperCase() === "FOLHA_COLAB")) return true;
  return false;
}

export function classificarNaturezaPessoal(t: TituloCompat): Exclude<PessoalNatureza, "TODAS"> {
  const cc = String(t.ccusto || "").toUpperCase();
  const td = String(t.tipo_doc || t.tipo || "").toUpperCase();
  const desc = String(t.descricao || "").toUpperCase();
  const numDoc = String(t.doc || "").toUpperCase();
  const ctx = `${cc} ${td} ${desc} ${String(t.favorecido || "").toUpperCase()} ${numDoc}`;
  if (cc.includes("22101") || /BONIFIC|CORRIDINH|PREMIA/.test(ctx)) return "BONIFICACOES";
  if (
    cc.includes("21404") ||
    cc.includes("TRANSPORTE") ||
    /SALVADOR|SALVARDOR|TRANSCARD|METROPASSE/.test(ctx) ||
    (cc.includes("12203") && !cc.includes("PROLABORE") && !cc.includes("PRÓ-LABORE"))
  ) {
    return "VT";
  }
  if (cc.includes("21405") || cc.includes("12204") || cc.includes("ALIMENTA") || ctx.includes("TICKET")) {
    return "ALIMENTACAO";
  }
  if (
    td === "DOMINGO_FERIADO" ||
    cc.includes("21419") ||
    cc.includes("DOMINGO") ||
    desc.includes("DOMINGO") ||
    desc.includes("FERIADO")
  ) {
    return "DOMINGOS";
  }
  if (
    td === "FERIAS" ||
    td === "RESCISAO" ||
    cc.includes("21407") ||
    cc.includes("21408") ||
    cc.includes("21411") ||
    cc.includes("MULTA DE FGTS") ||
    cc.includes("FÉRIAS") ||
    cc.includes("FERIAS") ||
    cc.includes("RESCIS") ||
    desc.includes("GFD RESCIS") ||
    /GFD-RES/i.test(numDoc)
  ) {
    return "FERIAS_RESC";
  }
  if (
    cc.includes("21401") ||
    cc.includes("12201") ||
    cc.includes("21402") ||
    cc.includes("21403") ||
    cc.includes("12203") ||
    cc.includes("SALÁRIO") ||
    cc.includes("SALARIO") ||
    cc.includes("PROLABORE") ||
    cc.includes("PRÓ-LABORE") ||
    td === "FOLHA"
  ) {
    return "SALARIOS";
  }
  return "ENCARGOS";
}

function normalizarFilial(raw: string): string {
  const f = String(raw || "").trim();
  if (!f) return "Matriz / Geral";
  const up = f.toUpperCase();
  if (up.includes("SOLAR")) return "Solar - Geral";
  if (up.includes("BARRA")) return "Boah - Barra";
  if (up.includes("PASEO")) return "Boah - Paseo";
  if (up.includes("HORTO")) return "Boah - Horto";
  if (up.includes("SDB")) return "Boah - SDB";
  if (up.includes("VILAS")) return "Boah - Vilas";
  if (up.includes("MATRIZ")) return "Boah - Matriz";
  return f;
}

function inferirFilialTitulo(t: TituloCompat): string {
  const texto = `${t.descricao || ""} ${t.historico || ""} ${t.ccusto || ""}`;
  const m = texto.match(
    /(Boah\s*-\s*(?:Matriz|Barra|Paseo|Horto|SDB|Vilas)|Solar\s*-\s*Geral|LALUA\s*-\s*Matriz|SOLAR\s*-\s*Adm)/i
  );
  if (m) return normalizarFilial(m[1]);
  return "Matriz / Geral";
}

function normNomeBenef(s: string): string {
  return normKey(s)
    .replace(/\b(A\s+RIO|ARIO|FUNCIONARIO|USUARIO)\b/g, " ")
    .replace(/\s+/g, " ")
    .trim()
    .replace(/^(?:VT|T)\s+/, "");
}

function mesmaPessoa(normA: string, normB: string): boolean {
  if (!normA || !normB) return false;
  if (normA === normB) return true;
  const stop = new Set(["DE", "DA", "DO", "DOS", "DAS"]);
  const tA = normA.split(" ").filter((x) => x && !stop.has(x));
  const tB = normB.split(" ").filter((x) => x && !stop.has(x));
  if (tA.length < 2 || tB.length < 2) return false;
  if (tA[0] !== tB[0]) return false;
  const menor = tA.length <= tB.length ? tA : tB;
  const maior = tA.length <= tB.length ? tB : tA;
  if (menor.length >= 2 && menor.every((tok, i) => maior[i] === tok)) return true;
  if (tA[tA.length - 1] === tB[tB.length - 1] && (tA.length === 2 || tB.length === 2)) return true;
  return false;
}

export function agregarRelatorioPessoal(
  titulos: TituloCompat[],
  opts: { filialFiltro: string; natFiltro: PessoalNatureza; busca: string }
): {
  colaboradores: ColaboradorConsolidado[];
  filiais: FilialPessoalResumo[];
  filiaisDisponiveis: string[];
  totalGeral: number;
  totalPago: number;
  totalAberto: number;
  qtdTitulos: number;
} {
  const porFilial: Record<string, FilialPessoalResumo> = {};
  const porColab: Record<string, ColaboradorConsolidado> = {};
  const idxCpf: Record<string, string> = {};
  const filiaisSet = new Set<string>();

  const addFilial = (filial: string, nat: Exclude<PessoalNatureza, "TODAS">, val: number) => {
    filiaisSet.add(filial);
    if (!porFilial[filial]) {
      porFilial[filial] = {
        filial,
        salarios: 0,
        bonificacoes: 0,
        domingos: 0,
        vt: 0,
        alimentacao: 0,
        feriasResc: 0,
        encargos: 0,
        total: 0,
      };
    }
    const f = porFilial[filial];
    if (nat === "SALARIOS") f.salarios += val;
    else if (nat === "BONIFICACOES") f.bonificacoes += val;
    else if (nat === "DOMINGOS") f.domingos += val;
    else if (nat === "VT") f.vt += val;
    else if (nat === "ALIMENTACAO") f.alimentacao += val;
    else if (nat === "FERIAS_RESC") f.feriasResc += val;
    else f.encargos += val;
    f.total += val;
  };

  const addColab = (
    nome: string,
    cpf: string,
    filial: string,
    nat: Exclude<PessoalNatureza, "TODAS">,
    val: number,
    pgto: PagamentoColaborador
  ) => {
    const nomeLimpo = String(nome || "Não informado").trim();
    const norm = normNomeBenef(nomeLimpo);
    const cpfDig = String(cpf || "").replace(/\D/g, "");
    const temCpf = cpfDig.length === 11;

    let key = temCpf ? idxCpf[cpfDig] : undefined;
    if (!key && porColab[norm]) key = norm;
    if (!key) {
      for (const k of Object.keys(porColab)) {
        const cand = porColab[k];
        const candCpf = cand.cpf.replace(/\D/g, "");
        if (temCpf && candCpf.length === 11 && candCpf !== cpfDig) continue;
        if (mesmaPessoa(norm, normNomeBenef(cand.nome))) {
          key = k;
          break;
        }
      }
    }
    if (!key) {
      key = norm || cpfDig || `colab_${Object.keys(porColab).length + 1}`;
      porColab[key] = {
        key,
        nome: nomeLimpo,
        cpf: cpf || "—",
        filial,
        salarios: 0,
        bonificacoes: 0,
        domingos: 0,
        vt: 0,
        alimentacao: 0,
        feriasResc: 0,
        encargos: 0,
        total: 0,
        pagamentos: [],
      };
    }
    const c = porColab[key];
    if (temCpf) idxCpf[cpfDig] = key;
    if ((!c.cpf || c.cpf === "—") && cpf && cpf !== "—") c.cpf = cpf;
    if (c.filial === "Matriz / Geral" && filial !== "Matriz / Geral") c.filial = filial;
    if (nat === "SALARIOS") c.salarios += val;
    else if (nat === "BONIFICACOES") c.bonificacoes += val;
    else if (nat === "DOMINGOS") c.domingos += val;
    else if (nat === "VT") c.vt += val;
    else if (nat === "ALIMENTACAO") c.alimentacao += val;
    else if (nat === "FERIAS_RESC") c.feriasResc += val;
    else c.encargos += val;
    c.total += val;
    c.pagamentos.push(pgto);
  };

  let totalGeral = 0;
  let totalPago = 0;
  let totalAberto = 0;
  let qtdTitulos = 0;

  for (const t of titulos) {
    if (!ehTituloPessoal(t)) continue;
    const nat = classificarNaturezaPessoal(t);
    if (opts.natFiltro !== "TODAS" && nat !== opts.natFiltro) continue;

    const pago = isTituloPago(t);
    const itensColab = (t.itens || []).filter((it) => String(it.unidade || "").toUpperCase() === "FOLHA_COLAB");
    let contribuiu = false;

    if (itensColab.length > 0) {
      for (const it of itensColab) {
        const fil = normalizarFilial(it.ncm || inferirFilialTitulo(t));
        filiaisSet.add(fil);
        if (opts.filialFiltro !== "TODAS" && fil !== opts.filialFiltro) continue;
        const val = Number(it.valor_total || 0);
        const nome = it.descricao || t.favorecido || "Colaborador";
        if (opts.busca && !normKey(`${nome} ${it.codigo || ""} ${t.favorecido} ${t.doc}`).includes(normKey(opts.busca))) {
          continue;
        }
        addFilial(fil, nat, val);
        addColab(nome, it.codigo || "—", fil, nat, val, {
          tituloId: t.id,
          vencimento: t.vencimento,
          dataPagamento: t.data_pagamento || null,
          doc: t.doc,
          natureza: nat,
          descricao: t.descricao || t.ccusto || nat,
          filial: fil,
          valor: val,
          pago,
          comprovanteId: it.comprovante_id || t.primeiro_anexo_id || "",
          comprovanteNome: it.comprovante_nome || t.primeiro_anexo_nome || "comprovante.pdf",
        });
        totalGeral += val;
        if (pago) totalPago += val;
        else totalAberto += val;
        contribuiu = true;
      }
    } else {
      const fil = inferirFilialTitulo(t);
      filiaisSet.add(fil);
      if (opts.filialFiltro !== "TODAS" && fil !== opts.filialFiltro) continue;
      if (opts.busca && !normKey(`${t.favorecido} ${t.cnpj} ${t.descricao} ${t.doc}`).includes(normKey(opts.busca))) {
        continue;
      }
      const val = Number(t.valor || 0);
      addFilial(fil, nat, val);
      addColab(t.favorecido || "Fornecedor / Guia DP", t.cnpj || "—", fil, nat, val, {
        tituloId: t.id,
        vencimento: t.vencimento,
        dataPagamento: t.data_pagamento || null,
        doc: t.doc,
        natureza: nat,
        descricao: t.descricao || t.ccusto || nat,
        filial: fil,
        valor: val,
        pago,
        comprovanteId: t.primeiro_anexo_id || "",
        comprovanteNome: t.primeiro_anexo_nome || "comprovante.pdf",
      });
      totalGeral += val;
      if (pago) totalPago += val;
      else totalAberto += val;
      contribuiu = true;
    }

    if (contribuiu) qtdTitulos += 1;
  }

  const colaboradores = Object.values(porColab)
    .map((c) => ({
      ...c,
      pagamentos: c.pagamentos.sort((a, b) => (b.vencimento || "").localeCompare(a.vencimento || "")),
    }))
    .sort((a, b) => b.total - a.total);

  const filiais = Object.values(porFilial).sort((a, b) => b.total - a.total);

  return {
    colaboradores,
    filiais,
    filiaisDisponiveis: Array.from(filiaisSet).sort(),
    totalGeral,
    totalPago,
    totalAberto,
    qtdTitulos,
  };
}

// =====================================================================
// 2. EXTRATO POR FORNECEDOR & FACCIONISTA (COM COMPROVANTES)
// =====================================================================
export interface FornecedorExtratoGrupo {
  key: string;
  nome: string;
  cnpj: string;
  pago: number;
  aberto: number;
  total: number;
  comComp: number;
  itens: TituloCompat[];
}

export function agregarExtratoFornecedor(titulos: TituloCompat[]): FornecedorExtratoGrupo[] {
  const mapa: Record<string, FornecedorExtratoGrupo> = {};
  for (const t of titulos) {
    const fav = String(t.favorecido || "NÃO INFORMADO").trim();
    const key = normKey(fav) || "NAO_INFORMADO";
    if (!mapa[key]) {
      mapa[key] = { key, nome: fav, cnpj: t.cnpj || "—", pago: 0, aberto: 0, total: 0, comComp: 0, itens: [] };
    }
    const g = mapa[key];
    if ((!g.cnpj || g.cnpj === "—") && t.cnpj) g.cnpj = t.cnpj;
    const v = Number(t.valor || 0);
    g.total += v;
    if (isTituloPago(t)) g.pago += v;
    else g.aberto += v;
    if (temComprovanteTitulo(t)) g.comComp += 1;
    g.itens.push(t);
  }
  return Object.values(mapa)
    .map((g) => ({
      ...g,
      itens: g.itens.sort((a, b) => (a.vencimento || "").localeCompare(b.vencimento || "")),
    }))
    .sort((a, b) => b.total - a.total);
}

// =====================================================================
// 3. FACÇÃO & PRODUÇÃO (OFICINAS, ROMANEIOS, PEÇAS)
// =====================================================================
export function ehTituloFaccao(t: TituloCompat): boolean {
  const cc = String(t.ccusto || "").toUpperCase();
  const td = String(t.tipo_doc || t.tipo || "").toUpperCase();
  const cfop = String(t.cod_operacao || "").toUpperCase();
  const desc = String(t.descricao || "").toUpperCase();
  return (
    td === "FACCAO_ROMANEIO" ||
    cc.includes("12111") ||
    cc.includes("FACCION") ||
    cc.includes("FACCAO") ||
    cc.includes("FACÇÃO") ||
    cfop.includes("1.124") ||
    cfop.includes("2.124") ||
    desc.includes("FACCAO") ||
    desc.includes("FACÇÃO") ||
    desc.includes("ROMANEIO")
  );
}

export interface OficinaFaccaoResumo {
  nome: string;
  cnpj: string;
  qtdDocs: number;
  qtdComNf: number;
  qtdSemNf: number;
  totalPecas: number;
  totalValor: number;
  custoMedioPeca: number;
  comComp: number;
  titulos: TituloCompat[];
}

export function agregarRelatorioFaccao(
  titulos: TituloCompat[],
  opts: { oficinaFiltro: string; regime: "TODOS" | "COM_NF" | "SEM_NF"; busca: string }
): {
  oficinas: OficinaFaccaoResumo[];
  oficinasDisponiveis: string[];
  totalValor: number;
  totalPecas: number;
  totalComNf: number;
  totalSemNf: number;
  qtdTitulos: number;
} {
  const base = titulos.filter(ehTituloFaccao);
  const oficinasSet = new Set<string>();
  const mapa: Record<string, OficinaFaccaoResumo> = {};

  let totalValor = 0;
  let totalPecas = 0;
  let totalComNf = 0;
  let totalSemNf = 0;
  let qtdTitulos = 0;

  for (const t of base) {
    const nome = String(t.favorecido || "Oficina não informada").trim();
    oficinasSet.add(nome);
    const td = String(t.tipo_doc || t.tipo || "").toUpperCase();
    const semNf = td === "FACCAO_ROMANEIO" || String(t.descricao || "").toUpperCase().includes("ROMANEIO");
    if (opts.oficinaFiltro !== "TODAS" && nome !== opts.oficinaFiltro) continue;
    if (opts.regime === "COM_NF" && semNf) continue;
    if (opts.regime === "SEM_NF" && !semNf) continue;
    const itensStr = (t.itens || []).map((i) => `${i.descricao} ${i.codigo || ""}`).join(" ");
    if (opts.busca && !normKey(`${nome} ${t.doc} ${t.descricao} ${itensStr}`).includes(normKey(opts.busca))) {
      continue;
    }

    const key = normKey(nome);
    if (!mapa[key]) {
      mapa[key] = {
        nome,
        cnpj: t.cnpj || "—",
        qtdDocs: 0,
        qtdComNf: 0,
        qtdSemNf: 0,
        totalPecas: 0,
        totalValor: 0,
        custoMedioPeca: 0,
        comComp: 0,
        titulos: [],
      };
    }
    const g = mapa[key];
    const val = Number(t.valor || 0);
    const pecas = (t.itens || [])
      .filter((i) => String(i.unidade || "").toUpperCase() !== "FOLHA_COLAB")
      .reduce((acc, i) => acc + Number(i.quantidade || 0), 0);

    g.qtdDocs += 1;
    if (semNf) {
      g.qtdSemNf += 1;
      totalSemNf += val;
    } else {
      g.qtdComNf += 1;
      totalComNf += val;
    }
    g.totalPecas += pecas;
    g.totalValor += val;
    if (temComprovanteTitulo(t)) g.comComp += 1;
    g.titulos.push(t);

    totalValor += val;
    totalPecas += pecas;
    qtdTitulos += 1;
  }

  const oficinas = Object.values(mapa)
    .map((o) => ({
      ...o,
      custoMedioPeca: o.totalPecas > 0 ? o.totalValor / o.totalPecas : 0,
    }))
    .sort((a, b) => b.totalValor - a.totalValor);

  return {
    oficinas,
    oficinasDisponiveis: Array.from(oficinasSet).sort(),
    totalValor,
    totalPecas,
    totalComNf,
    totalSemNf,
    qtdTitulos,
  };
}

// =====================================================================
// 4. AUDITORIA DE DOSSIÊ (PAGOS SEM COMPROVANTE)
// =====================================================================
export interface ColabSemComp {
  tituloId: string;
  doc: string;
  vencimento: string;
  nome: string;
  cpf: string;
  filial: string;
  valor: number;
}

export function agregarAuditoriaDossie(titulos: TituloCompat[]): {
  totalPago: number;
  qtdPagos: number;
  qtdComComp: number;
  semCompTitulos: TituloCompat[];
  totSemComp: number;
  colabsSemComp: ColabSemComp[];
} {
  const pagos = titulos.filter(isTituloPago);
  let totalPago = 0;
  let qtdComComp = 0;
  const semCompTitulos: TituloCompat[] = [];
  const colabsSemComp: ColabSemComp[] = [];

  for (const t of pagos) {
    const val = Number(t.valor || 0);
    totalPago += val;
    const itensColab = (t.itens || []).filter((it) => String(it.unidade || "").toUpperCase() === "FOLHA_COLAB");
    const ehOperadora = /TICKET|SALVADOR|TRANSCARD|METROPASSE/i.test(String(t.favorecido || ""));
    const temAnx = temComprovanteTitulo(t);

    if (itensColab.length > 0 && !ehOperadora) {
      const faltantes = itensColab.filter((it) => !it.comprovante_id);
      if (!temAnx) semCompTitulos.push(t);
      else if (faltantes.length === 0) qtdComComp += 1;
      for (const it of faltantes) {
        colabsSemComp.push({
          tituloId: t.id,
          doc: t.doc || "—",
          vencimento: t.vencimento,
          nome: it.descricao || "—",
          cpf: it.codigo || "—",
          filial: it.ncm || "—",
          valor: Number(it.valor_total || 0),
        });
      }
    } else if (temAnx) {
      qtdComComp += 1;
    } else {
      semCompTitulos.push(t);
    }
  }

  return {
    totalPago,
    qtdPagos: pagos.length,
    qtdComComp,
    semCompTitulos: semCompTitulos.sort((a, b) => b.valor - a.valor),
    totSemComp: semCompTitulos.reduce((s, t) => s + Number(t.valor || 0), 0),
    colabsSemComp,
  };
}

// =====================================================================
// 5. RAIO-X DE GASTOS & MAIORES OFENSORES (BI)
// =====================================================================
export function filtrarZoomRaioX(t: TituloCompat, zoom: RaioXZoom): boolean {
  if (zoom === "TODOS") return true;
  const ctx = normKey(`${t.ccusto || ""} ${t.descricao || ""} ${t.favorecido || ""}`);
  if (zoom === "PRODUCAO") {
    return /121|TECIDO|AVIAMENTO|FACCAO|FACCION|ESTILO|ATELIER|ETIQUETA|MALHA|COSTURA/.test(ctx);
  }
  if (zoom === "OCUPACAO") {
    return /ALUGUEL|CONDOMINIO|ENERGIA|COELBA|AGUA|EMBASA|INTERNET|TELEFON|2110/.test(ctx);
  }
  if (zoom === "FRETES") {
    return /FRETE|TRANSPORT|CORREIO|LOGIST|ENTREGA|22201|CT-E|CTE/.test(ctx);
  }
  // OPERACIONAL
  return /LIMPEZA|MANUTENC|ESCRITORIO|PAPELARIA|SYSTEM|SOFTWARE|TI|CONTABIL|212|211/.test(ctx);
}

export function agregarRaioX(titulos: TituloCompat[], zoom: RaioXZoom) {
  const base = titulos.filter((t) => filtrarZoomRaioX(t, zoom));
  const total = base.reduce((s, t) => s + Number(t.valor || 0), 0);

  const porCat: Record<string, { nome: string; valor: number; qtd: number }> = {};
  const porForn: Record<string, { nome: string; valor: number; qtd: number }> = {};

  for (const t of base) {
    const cat = t.ccusto || "Sem Categoria";
    const forn = t.favorecido || "Não informado";
    const v = Number(t.valor || 0);
    if (!porCat[cat]) porCat[cat] = { nome: cat, valor: 0, qtd: 0 };
    porCat[cat].valor += v;
    porCat[cat].qtd += 1;
    if (!porForn[forn]) porForn[forn] = { nome: forn, valor: 0, qtd: 0 };
    porForn[forn].valor += v;
    porForn[forn].qtd += 1;
  }

  return {
    total,
    qtd: base.length,
    topCategorias: Object.values(porCat)
      .sort((a, b) => b.valor - a.valor)
      .slice(0, 15)
      .map((x) => ({ ...x, pct: total > 0 ? (x.valor / total) * 100 : 0 })),
    topFornecedores: Object.values(porForn)
      .sort((a, b) => b.valor - a.valor)
      .slice(0, 15)
      .map((x) => ({ ...x, pct: total > 0 ? (x.valor / total) * 100 : 0 })),
  };
}

// =====================================================================
// 6. COMPARATIVO MENSAL & VARIAÇÃO DE PREÇOS
// =====================================================================
export function agregarComparativoMensal(titulos: TituloCompat[]) {
  const mesesSet = new Set<string>();
  const porCatMes: Record<string, Record<string, number>> = {};

  for (const t of titulos) {
    const ym = (t.vencimento || "").slice(0, 7);
    if (!/^\d{4}-\d{2}$/.test(ym)) continue;
    mesesSet.add(ym);
    const cat = t.ccusto || "Sem Categoria";
    if (!porCatMes[cat]) porCatMes[cat] = {};
    porCatMes[cat][ym] = (porCatMes[cat][ym] || 0) + Number(t.valor || 0);
  }

  const meses = Array.from(mesesSet).sort().slice(-6);
  const linhas = Object.entries(porCatMes)
    .map(([categoria, mapa]) => {
      const valores = meses.map((m) => mapa[m] || 0);
      const total = valores.reduce((s, v) => s + v, 0);
      const ultimo = valores.length > 0 ? valores[valores.length - 1] : 0;
      const penultimo = valores.length > 1 ? valores[valores.length - 2] : 0;
      const variacaoPct = penultimo > 0 ? ((ultimo - penultimo) / penultimo) * 100 : null;
      return { categoria, valores, total, variacaoPct };
    })
    .filter((l) => l.total > 0)
    .sort((a, b) => b.total - a.total);

  return { meses, linhas };
}

// =====================================================================
// 7. COMPRAS & ITENS DE NF-e
// =====================================================================
export interface ItemNfConsolidado {
  tituloId: string;
  vencimento: string;
  doc: string;
  fornecedor: string;
  codigo: string;
  descricao: string;
  ncm: string;
  cfop: string;
  unidade: string;
  quantidade: number;
  valorUnitario: number;
  valorTotal: number;
}

export function agregarItensNfe(titulos: TituloCompat[], busca: string): ItemNfConsolidado[] {
  const q = normKey(busca);
  const out: ItemNfConsolidado[] = [];
  for (const t of titulos) {
    for (const it of t.itens || []) {
      if (String(it.unidade || "").toUpperCase() === "FOLHA_COLAB") continue;
      if (q && !normKey(`${it.descricao} ${it.ncm || ""} ${it.codigo || ""} ${t.favorecido} ${t.doc}`).includes(q)) {
        continue;
      }
      out.push({
        tituloId: t.id,
        vencimento: t.vencimento,
        doc: t.doc,
        fornecedor: t.favorecido,
        codigo: it.codigo || "—",
        descricao: it.descricao || "—",
        ncm: it.ncm || "—",
        cfop: it.cfop || "—",
        unidade: it.unidade || "UN",
        quantidade: Number(it.quantidade || 0),
        valorUnitario: Number(it.valor_unitario || 0),
        valorTotal: Number(it.valor_total || 0),
      });
    }
  }
  return out.sort((a, b) => b.valorTotal - a.valorTotal);
}
