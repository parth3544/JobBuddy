interface ConfidenceBadgeProps {
  score: number; // 0.0 – 1.0
}

export function ConfidenceBadge({ score }: ConfidenceBadgeProps) {
  const pct = Math.round(score * 100);
  const colorClass =
    score >= 0.8
      ? "bg-green-100 text-green-800"
      : score >= 0.6
      ? "bg-yellow-100 text-yellow-800"
      : "bg-red-100 text-red-800";

  return (
    <span
      className={`inline-flex items-center px-2 py-0.5 rounded text-xs font-medium ${colorClass}`}
      title={`Confidence: ${pct}%`}
    >
      {pct}%
    </span>
  );
}
