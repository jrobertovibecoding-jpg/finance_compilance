const brlFormatter = new Intl.NumberFormat("pt-BR", {
  style: "currency",
  currency: "BRL",
});

export function formatBRL(value: number): string {
  return brlFormatter.format(Number.isFinite(value) ? value : 0);
}

export function formatDateBR(iso: string | null | undefined): string {
  if (!iso) return "—";
  const clean = iso.slice(0, 10);
  const parts = clean.split("-");
  if (parts.length !== 3) return iso;
  return `${parts[2]}/${parts[1]}/${parts[0]}`;
}

export function todayISO(): string {
  const now = new Date();
  const y = now.getFullYear();
  const m = String(now.getMonth() + 1).padStart(2, "0");
  const d = String(now.getDate()).padStart(2, "0");
  return `${y}-${m}-${d}`;
}

export function addDaysISO(baseIso: string, days: number): string {
  const [y, m, d] = baseIso.split("-").map(Number);
  const dt = new Date(y, m - 1, d + days);
  return `${dt.getFullYear()}-${String(dt.getMonth() + 1).padStart(2, "0")}-${String(dt.getDate()).padStart(2, "0")}`;
}

export function endOfMonthISO(baseIso: string): string {
  const [y, m] = baseIso.split("-").map(Number);
  const dt = new Date(y, m, 0);
  return `${dt.getFullYear()}-${String(dt.getMonth() + 1).padStart(2, "0")}-${String(dt.getDate()).padStart(2, "0")}`;
}

export function isTituloAberto(status: string): boolean {
  const s = (status || "").toUpperCase();
  return s === "ABERTO" || s === "PENDENTE" || s === "PARCIAL";
}

export function formatDocBr(raw: string | null | undefined): string {
  if (!raw) return "—";
  const d = raw.replace(/\D/g, "");
  if (d.length === 14) {
    return `${d.slice(0, 2)}.${d.slice(2, 5)}.${d.slice(5, 8)}/${d.slice(8, 12)}-${d.slice(12)}`;
  }
  if (d.length === 11) {
    return `${d.slice(0, 3)}.${d.slice(3, 6)}.${d.slice(6, 9)}-${d.slice(9)}`;
  }
  return raw;
}

export function valorPorExtensoBRL(valor: number): string {
  const absVal = Math.abs(Number.isFinite(valor) ? valor : 0);
  const reais = Math.floor(absVal + 1e-6);
  const centavos = Math.round((absVal - reais) * 100);

  const unidades = ["", "um", "dois", "três", "quatro", "cinco", "seis", "sete", "oito", "nove"];
  const especiais = ["dez", "onze", "doze", "treze", "quatorze", "quinze", "dezesseis", "dezessete", "dezoito", "dezenove"];
  const dezenas = ["", "", "vinte", "trinta", "quarenta", "cinquenta", "sessenta", "setenta", "oitenta", "noventa"];
  const centenas = ["", "cento", "duzentos", "trezentos", "quatrocentos", "quinhentos", "seiscentos", "setecentos", "oitocentos", "novecentos"];

  const ate999 = (n: number): string => {
    if (n === 0) return "";
    if (n === 100) return "cem";
    const c = Math.floor(n / 100);
    const r = n % 100;
    const parts: string[] = [];
    if (c > 0) parts.push(centenas[c]);
    if (r >= 10 && r < 20) {
      parts.push(especiais[r - 10]);
    } else {
      const d = Math.floor(r / 10);
      const u = r % 10;
      if (d > 0) parts.push(dezenas[d]);
      if (u > 0) parts.push(unidades[u]);
    }
    return parts.join(" e ");
  };

  const extensoInteiro = (n: number): string => {
    if (n === 0) return "zero";
    const milhoes = Math.floor(n / 1_000_000);
    const milhares = Math.floor((n % 1_000_000) / 1000);
    const resto = n % 1000;
    const blocos: string[] = [];
    if (milhoes > 0) blocos.push(`${ate999(milhoes)} ${milhoes === 1 ? "milhão" : "milhões"}`);
    if (milhares > 0) blocos.push(milhares === 1 ? "mil" : `${ate999(milhares)} mil`);
    if (resto > 0) blocos.push(ate999(resto));
    if (blocos.length > 1 && resto > 0 && (resto < 100 || resto % 100 === 0)) {
      return `${blocos.slice(0, -1).join(", ")} e ${blocos[blocos.length - 1]}`;
    }
    return blocos.join(", ");
  };

  const parts: string[] = [];
  if (reais > 0 || centavos === 0) {
    parts.push(`${extensoInteiro(reais)} ${reais === 1 ? "real" : "reais"}`);
  }
  if (centavos > 0) {
    parts.push(`${ate999(centavos)} ${centavos === 1 ? "centavo" : "centavos"}`);
  }
  const frase = parts.join(" e ");
  return frase.charAt(0).toUpperCase() + frase.slice(1);
}
