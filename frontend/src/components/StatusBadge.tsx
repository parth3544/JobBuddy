export const STATUS_COLORS: Record<string, string> = {
  queued:    "bg-blue-100 text-blue-800",
  applying:  "bg-yellow-100 text-yellow-800",
  done:      "bg-green-100 text-green-800",
  failed:    "bg-red-100 text-red-800",
  skipped:   "bg-gray-100 text-gray-600",
  paused:    "bg-orange-100 text-orange-800",
  submitted: "bg-blue-100 text-blue-800",
  review:    "bg-yellow-100 text-yellow-800",
};

interface StatusBadgeProps {
  status: string;
}

export function StatusBadge({ status }: StatusBadgeProps) {
  const colorClass = STATUS_COLORS[status] ?? "bg-gray-100 text-gray-600";
  return (
    <span className={`inline-flex px-2 py-0.5 rounded text-xs font-medium capitalize ${colorClass}`}>
      {status}
    </span>
  );
}
