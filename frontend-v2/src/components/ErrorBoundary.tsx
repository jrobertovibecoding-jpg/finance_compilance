import { Component, type ErrorInfo, type ReactNode } from "react";

interface Props {
  children: ReactNode;
}

interface State {
  hasError: boolean;
  message: string;
}

export class ErrorBoundary extends Component<Props, State> {
  state: State = { hasError: false, message: "" };

  static getDerivedStateFromError(error: Error): State {
    return { hasError: true, message: error?.message || "Erro inesperado ao renderizar este módulo." };
  }

  componentDidCatch(error: Error, info: ErrorInfo) {
    console.error("JR FinCloud v2 ErrorBoundary:", error, info);
    const msg = String(error?.message || "");
    if (/Failed to fetch dynamically imported module|Importing a module script failed|ChunkLoadError/i.test(msg)) {
      const key = "jr_chunk_reload_at";
      const last = Number(sessionStorage.getItem(key) || "0");
      if (Date.now() - last > 15_000) {
        sessionStorage.setItem(key, String(Date.now()));
        window.location.reload();
      }
    }
  }

  render() {
    if (this.state.hasError) {
      const isChunk = /Failed to fetch dynamically imported module|Importing a module script failed|ChunkLoadError/i.test(
        this.state.message
      );
      return (
        <div className="bg-white rounded-xl border border-red-200 p-6 shadow-xs space-y-3">
          <div className="text-sm font-bold text-red-700">
            {isChunk ? "Nova versão do sistema disponível" : "Não foi possível exibir este módulo"}
          </div>
          <div className="text-xs text-slate-600 font-mono bg-red-50 rounded-lg p-3">
            {isChunk
              ? "O sistema foi atualizado enquanto esta aba estava aberta. Clique abaixo para recarregar a versão mais recente."
              : this.state.message}
          </div>
          <button
            type="button"
            onClick={() => (isChunk ? window.location.reload() : this.setState({ hasError: false, message: "" }))}
            className="px-3.5 py-2 rounded-lg bg-slate-900 text-white text-xs font-semibold cursor-pointer"
          >
            {isChunk ? "Atualizar página agora" : "Tentar novamente"}
          </button>
        </div>
      );
    }
    return this.props.children;
  }
}
