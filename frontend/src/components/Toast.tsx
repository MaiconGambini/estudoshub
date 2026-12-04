interface ToastProps {
  message: string | null;
}

const ERROR_HINT = /\b(erro|falha|falhou|não foi possível|nao foi possivel|inválido|invalido)\b/i;

export function Toast({ message }: ToastProps) {
  const isError = message ? ERROR_HINT.test(message) : false;
  return (
    <div
      className={`toast ${message ? "show" : ""} ${isError ? "is-err" : ""}`.trim()}
      role="status"
      aria-live="polite"
    >
      {message ? <span className="eh-toast-ic" aria-hidden="true" /> : null}
      {message ?? ""}
    </div>
  );
}
