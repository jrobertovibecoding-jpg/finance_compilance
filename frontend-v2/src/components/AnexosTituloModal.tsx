import { useRef, useState } from "react";
import { useMutation, useQuery } from "@tanstack/react-query";
import { Download, FileUp, Paperclip, Trash2, X } from "lucide-react";
import { excluirAnexoTitulo, fetchAnexosTitulo, uploadAnexoTitulo } from "../lib/api";
import type { TituloCompat } from "../types/api";

interface AnexosTituloModalProps {
  titulo: TituloCompat;
  onClose: () => void;
}

export function AnexosTituloModal({ titulo, onClose }: AnexosTituloModalProps) {
  const fileRef = useRef<HTMLInputElement | null>(null);
  const [erro, setErro] = useState("");

  const { data: anexos = [], isLoading, refetch } = useQuery({
    queryKey: ["anexos-titulo", titulo.id],
    queryFn: () => fetchAnexosTitulo(titulo.id),
  });

  const upMut = useMutation({
    mutationFn: (f: File) => uploadAnexoTitulo(titulo.id, f),
    onSuccess: () => refetch(),
    onError: (e) => setErro(e instanceof Error ? e.message : "Erro ao enviar anexo."),
  });

  const delMut = useMutation({
    mutationFn: excluirAnexoTitulo,
    onSuccess: () => refetch(),
  });

  return (
    <div className="fixed inset-0 z-50 bg-slate-950/60 backdrop-blur-xs flex items-center justify-center p-4">
      <div className="w-full max-w-lg bg-white rounded-2xl shadow-2xl border border-slate-200 overflow-hidden">
        <div className="bg-slate-900 px-5 py-4 flex items-center justify-between text-white">
          <div className="flex items-center gap-2">
            <Paperclip className="w-4 h-4 text-emerald-400" />
            <div>
              <h2 className="text-sm font-bold">Dossiê de Anexos — Doc #{titulo.doc || "—"}</h2>
              <p className="text-[11px] text-slate-400 truncate max-w-xs">{titulo.favorecido}</p>
            </div>
          </div>
          <button
            type="button"
            onClick={onClose}
            className="p-1.5 rounded-lg text-slate-400 hover:text-white hover:bg-slate-800 cursor-pointer"
          >
            <X className="w-4 h-4" />
          </button>
        </div>

        <div className="p-5 space-y-4">
          {erro && <div className="rounded-lg bg-red-50 border border-red-200 px-3 py-2 text-xs text-red-700">{erro}</div>}

          <div className="flex items-center justify-between">
            <span className="text-xs font-semibold text-slate-600">{anexos.length} arquivo(s) anexado(s)</span>
            <input
              ref={fileRef}
              type="file"
              accept=".pdf,.xml,.png,.jpg,.jpeg"
              className="hidden"
              onChange={(e) => {
                const f = e.target.files?.[0];
                if (f) upMut.mutate(f);
                if (fileRef.current) fileRef.current.value = "";
              }}
            />
            <button
              type="button"
              disabled={upMut.isPending}
              onClick={() => fileRef.current?.click()}
              className="inline-flex items-center gap-1.5 px-3 py-1.5 rounded-lg bg-emerald-600 hover:bg-emerald-700 text-white text-xs font-semibold cursor-pointer"
            >
              <FileUp className="w-3.5 h-3.5" />
              {upMut.isPending ? "Enviando..." : "Anexar PDF / Comprovante"}
            </button>
          </div>

          {isLoading ? (
            <div className="py-8 text-center text-xs text-slate-500">Carregando anexos...</div>
          ) : anexos.length === 0 ? (
            <div className="py-8 text-center text-xs text-slate-400 border border-dashed border-slate-200 rounded-xl">
              Nenhum comprovante ou NF anexado a este título.
            </div>
          ) : (
            <div className="divide-y divide-slate-100 border border-slate-200 rounded-xl overflow-hidden">
              {anexos.map((a) => (
                <div key={a.id} className="px-3.5 py-2.5 flex items-center justify-between gap-2 text-xs">
                  <span className="font-medium text-slate-800 truncate">{a.nome_arquivo}</span>
                  <div className="flex items-center gap-1.5 shrink-0">
                    <a
                      href={`/api/v2/erp/anexos/${encodeURIComponent(a.id)}/download`}
                      target="_blank"
                      rel="noreferrer"
                      className="inline-flex items-center gap-1 px-2 py-1 rounded border border-slate-200 hover:bg-slate-50 text-slate-700"
                    >
                      <Download className="w-3 h-3" />
                      Baixar
                    </a>
                    <button
                      type="button"
                      onClick={() => delMut.mutate(a.id)}
                      className="p-1 rounded border border-red-200 bg-red-50 hover:bg-red-100 text-red-700 cursor-pointer"
                    >
                      <Trash2 className="w-3 h-3" />
                    </button>
                  </div>
                </div>
              ))}
            </div>
          )}
        </div>
      </div>
    </div>
  );
}
