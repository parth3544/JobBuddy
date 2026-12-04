interface AlertMessageProps {
  msg: { type: "ok" | "err"; text: string } | null;
  className?: string;
}

export function AlertMessage({ msg, className = "" }: AlertMessageProps) {
  if (!msg) return null;
  return (
    <p
      role={msg.type === "err" ? "alert" : "status"}
      className={`text-sm px-3.5 py-2.5 rounded-control border-l-4 ${
        msg.type === "ok"
          ? "bg-fern-soft border-fern text-fern-hover"
          : "bg-rose-50 border-rose-500 text-rose-800"
      } ${className}`}
    >
      {msg.text}
    </p>
  );
}
