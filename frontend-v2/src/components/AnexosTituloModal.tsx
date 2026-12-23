import { useRef, useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Download, FileText, Paperclip, Trash2, Upload, X } from "lucide-react";
import {
  baixarAnexoTitulo,
  excluirAnexoTitulo,
  fetchAnexosTitulo,
  uploadAnexoTitulo,
} from "../lib/api";
import type { TituloCompat } from "../types/api";

interface AnexosTituloModalProps {
  titulo?: TituloCompat | null;
  tituloId?: string | null;
  rotulo?: string;
  tenantId?: string;
  onClose: () => void;
}

export function AnexosTituloModal({ titulo, tituloId, rotulo, tenantId, onClose }: AnexosTituloModalProps) {
  const queryClient = useQueryClient();
  const fileRef = useRef<HTMLInputElement | null>(null);
  const [erro, setErro] = useState("");
  const [baixandoId, setBaixandoId] = useState<string | null>(null);

  const effectiveId = titulo?.id || tituloId || null;
  const effectiveRotulo =
    rotulo || (titulo ? `${titulo.favorecido} • Doc ${titulo.doc || titulo.id}` : "");

  const { data: anexos = [], isLoading, refetch } = useQuery({
    queryKey: ["anexos-titulo", effectiveId],
    queryFn: () => fetchAnexosTitulo(effectiveId!),
    enabled: Boolean(effectiveId),
  });

  const uploadMut = useMutation({
    mutationFn: (file: File) => uploadAnexoTitulo(effectiveId!, file),
    onSuccess: () => {
      setErro("");
      refetch();
      queryClient.invalidateQueries({ queryKey: tenantId ? ["titulos", tenantId] : ["titulos"] });
    },
    onError: (e) => setErro(e instanceof Error ? e.message : "Erro ao enviar comprovante."),
  });

  const deleteMut = useMutation({
    mutationFn: (anexoId: string) => excluirAnexoTitulo(anexoId),
    onSuccess: () => {
      setErro("");
      refetch();
      queryClient.invalidateQueries({ queryKey: tenantId ? ["titulos", tenantId] : ["titulos"] });
    },
    onError: (e) => setErro(e instanceof Error ? e.message : "Erro ao excluir comprovante."),
  });

  if (!effectiveId) return null;

  return (
    <div className="fixed inset-0 z-50 bg-slate-950/60 backdrop-blur-xs flex items-center justify-center p-4 print:hidden">
      <div className="w-full max-w-lg bg-white rounded-2xl shadow-2xl border border-slate-200 overflow-hidden">
        <div className="bg-slate-900 px-5 py-3.5 flex items-center justify-between text-white">
          <div className="flex items-center gap-2 min-w-0">
            <Paperclip className="w-4 h-4 text-emerald-400 shrink-0" />
            <div className="truncate">
              <h3 className="text-sm font-bold truncate">Comprovantes & Anexos</h3>
              <p className="text-[11px] text-slate-400 truncate">{effectiveRotulo}</p>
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
          {erro && (
            <div className="rounded-lg bg-red-50 border border-red-200 px-3 py-2 text-xs text-red-700">
              {erro}
            </div>
          )}

          <div className="flex items-center justify-between gap-2 bg-slate-50 border border-slate-200 rounded-xl p-3">
            <div className="text-xs text-slate-600">
              Envie PDF, imagem ou recibo de pagamento (PIX, boleto, NF).
            </div>
            <input
              ref={fileRef}
              type="file"
              accept=".pdf,.png,.jpg,.jpeg,.webp,.xml"
              className="hidden"
              onChange={(e) => {
                const f = e.target.files?.[0];
                if (f) uploadMut.mutate(f);
                if (fileRef.current) fileRef.current.value = "";
              }}
            />
            <button
              type="button"
              disabled={uploadMut.isPending}
              onClick={() => fileRef.current?.click()}
              className="inline-flex items-center gap-1.5 px-3 py-1.5 rounded-lg bg-emerald-600 hover:bg-emerald-700 text-white text-xs font-semibold shrink-0 cursor-pointer disabled:opacity-60"
            >
              <Upload className="w-3.5 h-3.5" />
              {uploadMut.isPending ? "Enviando..." : "Anexar Arquivo"}
            </button>
          </div>

          <div className="divide-y divide-slate-100 border border-slate-200 rounded-xl overflow-hidden max-h-72 overflow-y-auto">
            {isLoading ? (
              <div className="p-6 text-center text-xs text-slate-500">Carregando comprovantes...</div>
            ) : anexos.length === 0 ? (
              <div className="p-6 text-center text-xs text-slate-500">
                Nenhum comprovante anexado a este título ainda.
              </div>
            ) : (
              anexos.map((ax) => (
                <div key={ax.id} className="px-3.5 py-2.5 flex items-center justify-between gap-3 bg-white hover:bg-slate-50">
                  <div className="flex items-center gap-2.5 min-w-0">
                    <FileText className="w-4 h-4 text-emerald-600 shrink-0" />
                    <div className="min-w-0">
                      <div className="text-xs font-semibold text-slate-900 truncate">{ax.nome_arquivo}</div>
                      {ax.tamanho_bytes ? (
                        <div className="text-[10px] text-slate-400">
                          {(ax.tamanho_bytes / 1024).toFixed(1)} KB
                        </div>
                      ) : null}
                    </div>
                  </div>
                  <div className="flex items-center gap-1.5 shrink-0">
                    <button
                      type="button"
                      disabled={baixandoId === ax.id}
                      onClick={async () => {
                        setBaixandoId(ax.id);
                        try {
                          await baixarAnexoTitulo(ax.id, ax.nome_arquivo);
                        } catch (e) {
                          setErro(e instanceof Error ? e.message : "Erro ao abrir arquivo.");
                        } finally {
                          setBaixandoId(null);
                        }
                      }}
                      className="inline-flex items-center gap-1 px-2.5 py-1 rounded-md bg-emerald-50 border border-emerald-200 text-emerald-700 hover:bg-emerald-100 text-[11px] font-semibold cursor-pointer"
                    >
                      <Download className="w-3 h-3" />
                      {baixandoId === ax.id ? "..." : "Abrir"}
                    </button>
                    <button
                      type="button"
                      disabled={deleteMut.isPending}
                      onClick={() => {
                        if (window.confirm(`Excluir comprovante "${ax.nome_arquivo}"?`)) {
                          deleteMut.mutate(ax.id);
                        }
                      }}
                      className="p-1.5 rounded-md text-slate-400 hover:text-red-600 hover:bg-red-50 cursor-pointer"
                      title="Excluir comprovante"
                    >
                      <Trash2 className="w-3.5 h-3.5" />
                    </button>
                  </div>
                </div>
              ))
            )}
          </div>
        </div>
      </div>
    </div>
  );
}
