interface AlertMessageProps {
  msg: { type: "ok" | "err"; text: string } | null;
  className?: string;
}

export function AlertMessage({ msg, className = "" }: AlertMessageProps) {
  if (!msg) return null;
  return (
    <p className={`text-sm px-3 py-2 rounded border ${
      msg.type === "ok"
        ? "bg-green-50 border-green-200 text-green-700"
        : "bg-red-50 border-red-200 text-red-700"
    } ${className}`}>
      {msg.text}
    </p>
  );
}
