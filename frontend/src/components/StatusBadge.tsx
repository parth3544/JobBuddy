// Fern = done for you. Marigold = needs you. Rose = failed. Neutral = waiting.
const FERN = "bg-fern-soft text-fern-hover";
const MARIGOLD = "bg-marigold-soft text-marigold-ink";
const NEUTRAL = "bg-surface-2 text-ink-2";
const ROSE = "bg-rose-50 text-rose-700";

export const STATUS_COLORS: Record<string, string> = {
  queued: NEUTRAL,
  applying: NEUTRAL,
  done: FERN,
  submitted: FERN,
  failed: ROSE,
  skipped: NEUTRAL,
  paused: MARIGOLD,
  review: MARIGOLD,
};

const STATUS_LABELS: Record<string, string> = {
  queued: "Found",
  applying: "Applying",
  done: "Applied",
  submitted: "Applied",
  failed: "Failed",
  skipped: "Skipped",
  paused: "Needs you",
  review: "Check portal",
};

interface StatusBadgeProps {
  status: string;
}

export function StatusBadge({ status }: StatusBadgeProps) {
  const colorClass = STATUS_COLORS[status] ?? NEUTRAL;
  const label = STATUS_LABELS[status] ?? status.charAt(0).toUpperCase() + status.slice(1);
  return (
    <span className={`inline-flex items-center px-2 py-0.5 rounded-control text-xs font-semibold whitespace-nowrap ${colorClass}`}>
      {label}
    </span>
  );
}
