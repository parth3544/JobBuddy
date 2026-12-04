interface AlertMessageProps {
  msg: { type: "ok" | "err"; text: string } | null;
  className?: string;
  onDismiss?: () => void;
}

export function AlertMessage({ msg, className = "", onDismiss }: AlertMessageProps) {
  if (!msg) return null;
  return (
    <div
      role={msg.type === "err" ? "alert" : "status"}
      className={`flex items-start justify-between gap-2 text-sm px-3.5 py-2.5 rounded-control border-l-4 ${
        msg.type === "ok"
          ? "bg-fern-soft border-fern text-fern-hover"
          : "bg-rose-50 border-rose-500 text-rose-800"
      } ${className}`}
    >
      <span>{msg.text}</span>
      {onDismiss && (
        <button
          type="button"
          onClick={onDismiss}
          aria-label="Dismiss message"
          className="text-current opacity-60 hover:opacity-100 leading-none px-1"
        >
          ×
        </button>
      )}
    </div>
  );
}
