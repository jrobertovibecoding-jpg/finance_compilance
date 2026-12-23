export interface XmlImpostoParsed {
  tipo: string;
  aliquota: number;
  valor: number;
}

export interface XmlParcelaParsed {
  numero: string;
  vencimento: string;
  valor: number;
}

export interface XmlFiscalParsed {
  tipo_doc: "NFE" | "NFSE" | "CTE";
  numero_doc: string;
  data_emissao: string;
  vencimento: string;
  favorecido: string;
  cnpj: string;
  valor_bruto: number;
  descricao: string;
  cfop_principal?: string;
  eh_faccao?: boolean;
  qtd_pecas?: number;
  nf_remessa_ref?: string;
  impostos: XmlImpostoParsed[];
  parcelas: XmlParcelaParsed[];
}

function textOf(parent: Element | Document | null, ...tags: string[]): string {
  if (!parent) return "";
  for (const tag of tags) {
    const els = parent.getElementsByTagName(tag);
    if (els.length > 0 && els[0].textContent) {
      return els[0].textContent.trim();
    }
    // fallback namespace-agnostic localName match
    const all = parent.getElementsByTagName("*");
    for (let i = 0; i < all.length; i++) {
      if (all[i].localName === tag && all[i].textContent) {
        return all[i].textContent.trim();
      }
    }
  }
  return "";
}

function firstEl(parent: Element | Document | null, ...tags: string[]): Element | null {
  if (!parent) return null;
  for (const tag of tags) {
    const els = parent.getElementsByTagName(tag);
    if (els.length > 0) return els[0];
    const all = parent.getElementsByTagName("*");
    for (let i = 0; i < all.length; i++) {
      if (all[i].localName === tag) return all[i];
    }
  }
  return null;
}

function numOf(raw: string): number {
  const n = Number((raw || "").replace(",", "."));
  return Number.isFinite(n) ? n : 0;
}

export function parseXmlFiscal(xmlText: string, fallbackDateIso: string): XmlFiscalParsed {
  const parser = new DOMParser();
  const doc = parser.parseFromString(xmlText, "application/xml");
  if (doc.getElementsByTagName("parsererror").length > 0) {
    throw new Error("Arquivo XML inválido ou corrompido.");
  }

  // CT-e (Conhecimento de Transporte Eletrônico — Modelo 57, v3.00 / v4.00)
  // IMPORTANTE: verificar CT-e ANTES de NF-e, pois o CT-e contém <infDoc><infNFe><chave>...</chave></infNFe> internamente!
  const infCte = firstEl(doc, "infCte", "infCTe");
  if (infCte) {
    const emit = firstEl(infCte, "emit");
    const ide = firstEl(infCte, "ide");
    const vPrest = firstEl(infCte, "vPrest");
    const rem = firstEl(infCte, "rem");

    const numeroDoc = textOf(ide, "nCT") || "0";
    const emissaoRaw = textOf(ide, "dhEmi", "dEmi");
    const dataEmissao = emissaoRaw ? emissaoRaw.slice(0, 10) : fallbackDateIso;
    const favorecido = textOf(emit, "xNome", "xFant");
    const cnpj = textOf(emit, "CNPJ", "CPF");
    const valorBruto = numOf(textOf(vPrest, "vTPrest", "vRec")) || numOf(textOf(infCte, "vTotDFe"));

    const orig = [textOf(ide, "xMunIni"), textOf(ide, "UFIni")].filter(Boolean).join("/");
    const dest = [textOf(ide, "xMunFim"), textOf(ide, "UFFim")].filter(Boolean).join("/");
    const rota = orig && dest ? ` (${orig} → ${dest})` : "";

    // Extrai números de NF-e vinculadas pela chave de 44 dígitos (posições 25..34)
    const nfRefs: string[] = [];
    const chaves = infCte.getElementsByTagName("chave");
    for (let i = 0; i < Math.min(chaves.length, 3); i++) {
      const ch = (chaves[i].textContent || "").replace(/\D/g, "");
      if (ch.length === 44) {
        const nNf = ch.slice(25, 34).replace(/^0+/, "") || ch.slice(25, 34);
        nfRefs.push(nNf);
      }
    }
    const refNfTxt = nfRefs.length ? ` • Ref. NF-e ${nfRefs.join(", ")}` : "";
    const remNome = textOf(rem, "xNome");
    const remTxt = remNome ? ` • Rem.: ${remNome.slice(0, 40)}` : "";
    const descricao = `Frete CT-e nº ${numeroDoc}${rota}${refNfTxt}${remTxt}`.slice(0, 260);

    const parcelas: XmlParcelaParsed[] = [];
    const dups = infCte.getElementsByTagName("dup");
    for (let i = 0; i < dups.length; i++) {
      const vDup = numOf(textOf(dups[i], "vDup"));
      const dVenc = textOf(dups[i], "dVenc").slice(0, 10) || dataEmissao;
      const nDup = textOf(dups[i], "nDup") || String(i + 1).padStart(3, "0");
      if (vDup > 0) parcelas.push({ numero: nDup, vencimento: dVenc, valor: vDup });
    }
    const dProg = textOf(infCte, "dProg").slice(0, 10);

    return {
      tipo_doc: "CTE",
      numero_doc: numeroDoc,
      data_emissao: dataEmissao,
      vencimento: parcelas[0]?.vencimento || dProg || dataEmissao,
      favorecido,
      cnpj,
      valor_bruto: valorBruto,
      descricao,
      impostos: [],
      parcelas,
    };
  }

  const infNFe = firstEl(doc, "infNFe");
  if (infNFe) {
    const emit = firstEl(infNFe, "emit");
    const ide = firstEl(infNFe, "ide");
    const total = firstEl(infNFe, "ICMSTot");

    const numeroDoc = textOf(ide, "nNF") || "0";
    const emissaoRaw = textOf(ide, "dhEmi", "dEmi");
    const dataEmissao = emissaoRaw ? emissaoRaw.slice(0, 10) : fallbackDateIso;
    const favorecido = textOf(emit, "xNome", "xFant");
    const cnpj = textOf(emit, "CNPJ", "CPF");
    const valorBruto = numOf(textOf(total, "vNF", "vProd"));

    const prods: string[] = [];
    const dets = infNFe.getElementsByTagName("det");
    let cfopPrincipal = "";
    let qtdPecas = 0;
    for (let i = 0; i < dets.length; i++) {
      const xp = textOf(dets[i], "xProd");
      const cf = textOf(dets[i], "CFOP");
      if (!cfopPrincipal && cf) cfopPrincipal = cf;
      if (i < 3 && xp) prods.push(xp);
      if (/^(1124|2124|5124|6124)$/.test(cf)) {
        qtdPecas += numOf(textOf(dets[i], "qCom"));
      }
    }
    const extra = dets.length > 3 ? ` (+${dets.length - 3} itens)` : "";
    const descricao = prods.length ? `Ref. NF-e ${numeroDoc}: ${prods.join("; ")}${extra}` : `NF-e ${numeroDoc}`;
    const ehFaccao = /^(1124|2124|5124|6124)$/.test(cfopPrincipal);
    const infCpl = textOf(infNFe, "infCpl");
    const mRef = infCpl.match(/(?:REMESSA|5901|NF[\s\-]*E?)\s*(?:N[º°.]?\s*)?(\d{4,9})/i);
    const nfRemessaRef = mRef ? mRef[1] : "";

    const parcelas: XmlParcelaParsed[] = [];
    const dups = infNFe.getElementsByTagName("dup");
    for (let i = 0; i < dups.length; i++) {
      const vDup = numOf(textOf(dups[i], "vDup"));
      const dVenc = textOf(dups[i], "dVenc").slice(0, 10) || dataEmissao;
      const nDup = textOf(dups[i], "nDup") || String(i + 1).padStart(3, "0");
      if (vDup > 0) parcelas.push({ numero: nDup, vencimento: dVenc, valor: vDup });
    }

    return {
      tipo_doc: "NFE",
      numero_doc: numeroDoc,
      data_emissao: dataEmissao,
      vencimento: parcelas[0]?.vencimento || dataEmissao,
      favorecido,
      cnpj,
      valor_bruto: valorBruto,
      descricao,
      cfop_principal: cfopPrincipal,
      eh_faccao: ehFaccao,
      qtd_pecas: qtdPecas > 0 ? qtdPecas : undefined,
      nf_remessa_ref: nfRemessaRef || undefined,
      impostos: [],
      parcelas,
    };
  }

  // NFS-e (ABRASF ou Padrão Nacional DPS/InfNFSe)
  const isPadraoNacional = Boolean(firstEl(doc, "infNFSe", "infDPS"));
  const prest = firstEl(doc, "PrestadorServico", "Prestador", "emit", "prest");
  const numeroDoc = textOf(doc, "nNFSe", "Numero", "nDPS") || "0";
  const emissaoRaw = textOf(doc, "dhEmi", "DataEmissao", "dhProc");
  const dataEmissao = emissaoRaw ? emissaoRaw.slice(0, 10) : fallbackDateIso;
  const favorecido =
    textOf(prest, "RazaoSocial", "xNome", "NomeFantasia") ||
    textOf(doc, "RazaoSocial", "xNome", "NomeFantasia");
  const cnpj =
    textOf(prest, "Cnpj", "CNPJ", "Cpf", "CPF") ||
    textOf(firstEl(doc, "prest"), "CNPJ", "CPF") ||
    textOf(doc, "Cnpj", "CNPJ", "Cpf", "CPF");

  const valores = firstEl(doc, "Valores", "ValoresNfse", "vServPrest", "valores") || doc;
  const valorBruto = numOf(textOf(valores, "ValorServicos", "vServ", "vBC", "vLiq", "ValorLiquidoNfse"));
  const valorLiqXml = numOf(textOf(doc, "ValorLiquidoNfse", "vLiq"));
  const discriminacao = textOf(doc, "Discriminacao", "xDescServ", "xServ");

  const impostos: XmlImpostoParsed[] = [];
  const tpRetIssqn = textOf(doc, "tpRetISSQN"); // Padrão Nacional: 1=Não Retido, 2=Retido Tomador, 3=Retido Interm.
  const issRetidoAbrasf = textOf(doc, "IssRetido"); // ABRASF: 1=Retido, 2=Não Retido
  const tpRetPisCofins = textOf(doc, "tpRetPisCofins"); // Padrão Nacional: 0/2=Não Retido, 1=Retido

  const semRetencaoPeloLiquido = valorBruto > 0 && valorLiqXml > 0 && Math.abs(valorBruto - valorLiqXml) <= 0.02;

  if (!semRetencaoPeloLiquido) {
    const issRetidoEfetivo = isPadraoNacional
      ? tpRetIssqn === "2" || tpRetIssqn === "3"
      : issRetidoAbrasf !== "2";

    const pisCofinsRetido = isPadraoNacional ? tpRetPisCofins === "1" : true;

    const candidatos: Array<[string, string[], boolean]> = [
      ["IRRF", ["vRetIRRF", "ValorIr", "vIRRF"], true],
      ["ISS", ["vISSQNRet", "ValorIssRetido", "ValorIss", "vISSQN"], issRetidoEfetivo],
      ["PIS", ["vRetPIS", "ValorPis", "vPis"], pisCofinsRetido],
      ["COFINS", ["vRetCOFINS", "ValorCofins", "vCofins"], pisCofinsRetido],
      ["CSLL", ["vRetCSLL", "ValorCsll", "vCsll"], isPadraoNacional ? Boolean(textOf(doc, "vRetCSLL")) : true],
      ["INSS", ["vRetINSS", "ValorInss", "vInss"], isPadraoNacional ? Boolean(textOf(doc, "vRetINSS")) : true],
    ];

    for (const [tipo, tags, permitido] of candidatos) {
      if (!permitido) continue;
      const v = numOf(textOf(doc, ...tags));
      if (v > 0) impostos.push({ tipo, aliquota: 0, valor: v });
    }
  }

  return {
    tipo_doc: "NFSE",
    numero_doc: numeroDoc,
    data_emissao: dataEmissao,
    vencimento: dataEmissao,
    favorecido,
    cnpj,
    valor_bruto: valorBruto,
    descricao: discriminacao ? discriminacao.slice(0, 240) : `NFS-e ${numeroDoc}`,
    impostos,
    parcelas: [],
  };
}
