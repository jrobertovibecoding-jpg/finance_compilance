import { useEffect, useMemo, useRef, useState } from "react";
import { useQuery } from "@tanstack/react-query";
import { ChevronDown, Search, X } from "lucide-react";
import { fetchCentrosCusto, fetchPlanoContas } from "../lib/api";

interface CentroCustoSelectProps {
  tenantId: string;
  value: string;
  onChange: (val: string) => void;
  placeholder?: string;
}

interface OpcaoCc {
  value: string;
  label: string;
  grupo: string;
}

function normSearch(s: string): string {
  return String(s || "")
    .toLowerCase()
    .normalize("NFD")
    .replace(/[\u0300-\u036f]/g, "")
    .trim();
}

export function CentroCustoSelect({
  tenantId,
  value,
  onChange,
  placeholder = "Pesquisar categoria ou centro de custo...",
}: CentroCustoSelectProps) {
  const [aberto, setAberto] = useState(false);
  const [busca, setBusca] = useState("");
  const containerRef = useRef<HTMLDivElement | null>(null);
  const inputBuscaRef = useRef<HTMLInputElement | null>(null);

  const { data: planos = [] } = useQuery({
    queryKey: ["plano-contas", tenantId],
    queryFn: fetchPlanoContas,
    staleTime: 120_000,
  });

  const { data: centros = [] } = useQuery({
    queryKey: ["centros-custo", tenantId],
    queryFn: fetchCentrosCusto,
    staleTime: 120_000,
  });

  const opcoes = useMemo<OpcaoCc[]>(() => {
    const out: OpcaoCc[] = [];
    const vistos = new Set<string>();

    const add = (val: string, label: string, grupo: string) => {
      const k = normSearch(val);
      if (!k || vistos.has(k)) return;
      vistos.add(k);
      out.push({ value: val, label, grupo });
    };

    for (const p of planos) {
      const cod = String(p.codigo || "").trim();
      const nome = String(p.nome || "").trim();
      const rotulo = cod && !nome.startsWith(cod) ? `${cod} - ${nome}` : nome || cod;
      add(rotulo, rotulo, p.macro_grupo || "Plano de Contas");
    }

    for (const c of centros) {
      const cod = String(c.codigo || "").trim();
      const nome = String(c.nome || "").trim();
      const rotulo = cod && !nome.startsWith(cod) ? `${cod} - ${nome}` : nome || cod;
      add(nome, rotulo, "Centros de Custo / Unidades");
    }

    add("Geral", "Geral", "Padrão");
    return out;
  }, [planos, centros]);

  const filtradas = useMemo(() => {
    const q = normSearch(busca);
    if (!q) return opcoes;
    return opcoes.filter((o) => normSearch(`${o.label} ${o.grupo}`).includes(q));
  }, [opcoes, busca]);

  useEffect(() => {
    function handleOutside(ev: MouseEvent) {
      if (containerRef.current && !containerRef.current.contains(ev.target as Node)) {
        setAberto(false);
      }
    }
    document.addEventListener("mousedown", handleOutside);
    return () => document.removeEventListener("mousedown", handleOutside);
  }, []);

  useEffect(() => {
    if (aberto) {
      setTimeout(() => inputBuscaRef.current?.focus(), 20);
    } else {
      setBusca("");
    }
  }, [aberto]);

  return (
    <div ref={containerRef} className="relative">
      <button
        type="button"
        onClick={() => setAberto((v) => !v)}
        className="w-full rounded-lg border border-slate-300 bg-white px-3 py-2 text-xs text-left flex items-center justify-between gap-2 hover:border-emerald-500 focus:border-emerald-600 focus:outline-none cursor-pointer"
      >
        <span className={`truncate ${value ? "text-slate-900 font-medium" : "text-slate-400"}`}>
          {value || placeholder}
        </span>
        <ChevronDown className={`w-3.5 h-3.5 text-slate-400 shrink-0 transition-transform ${aberto ? "rotate-180" : ""}`} />
      </button>

      {aberto && (
        <div className="absolute left-0 mt-1 z-50 min-w-80 w-full max-w-[90vw] bg-white rounded-xl border border-slate-200 shadow-2xl overflow-hidden">
          <div className="p-2 border-b border-slate-100 bg-slate-50 flex items-center gap-1.5">
            <Search className="w-3.5 h-3.5 text-slate-400 shrink-0" />
            <input
              ref={inputBuscaRef}
              type="text"
              value={busca}
              onChange={(e) => setBusca(e.target.value)}
              onKeyDown={(e) => {
                if (e.key === "Enter") {
                  e.preventDefault();
                  if (filtradas.length > 0) {
                    onChange(filtradas[0].value);
                    setAberto(false);
                  } else if (busca.trim()) {
                    onChange(busca.trim());
                    setAberto(false);
                  }
                } else if (e.key === "Escape") {
                  setAberto(false);
                }
              }}
              placeholder="Digite código ou nome (ex: Mercadorias, Aluguel, Energia)..."
              className="w-full bg-transparent text-xs text-slate-900 focus:outline-none"
            />
            {busca && (
              <button
                type="button"
                onClick={() => setBusca("")}
                className="text-slate-400 hover:text-slate-700 cursor-pointer"
              >
                <X className="w-3 h-3" />
              </button>
            )}
          </div>

          <div className="max-h-56 overflow-y-auto divide-y divide-slate-50">
            {filtradas.length === 0 ? (
              <div className="p-3 text-center space-y-1.5">
                <div className="text-[11px] text-slate-500">Nenhuma categoria encontrada para "{busca}".</div>
                {busca.trim() && (
                  <button
                    type="button"
                    onClick={() => {
                      onChange(busca.trim());
                      setAberto(false);
                    }}
                    className="px-2.5 py-1 rounded-md bg-emerald-50 border border-emerald-200 text-emerald-800 text-[11px] font-semibold cursor-pointer"
                  >
                    Usar "{busca.trim()}"
                  </button>
                )}
              </div>
            ) : (
              filtradas.slice(0, 120).map((op) => {
                const selecionado = normSearch(op.value) === normSearch(value);
                return (
                  <button
                    key={`${op.grupo}-${op.value}`}
                    type="button"
                    onClick={() => {
                      onChange(op.value);
                      setAberto(false);
                    }}
                    className={`w-full px-3 py-2 text-left text-xs flex flex-col gap-0.5 cursor-pointer transition-colors ${
                      selecionado
                        ? "bg-emerald-50 text-emerald-900 font-bold"
                        : "hover:bg-slate-50 text-slate-800"
                    }`}
                  >
                    <span className="font-semibold leading-snug">{op.label}</span>
                    <span className="text-[10px] text-slate-400 leading-tight">{op.grupo}</span>
                  </button>
                );
              })
            )}
          </div>
        </div>
      )}
    </div>
  );
}
