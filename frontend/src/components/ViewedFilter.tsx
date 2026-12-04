type ViewedOption = "all" | "new" | "seen";

interface ViewedFilterProps {
  value: ViewedOption;
  onChange: (v: ViewedOption) => void;
  newCount: number;
  activeColor?: "blue" | "purple";
}

export function ViewedFilter({ value, onChange, newCount, activeColor = "blue" }: ViewedFilterProps) {
  const activeClass = activeColor === "purple" ? "bg-purple-600 text-white" : "bg-blue-600 text-white";

  return (
    <div className="flex rounded-lg border border-gray-200 overflow-hidden text-xs">
      {(["all", "new", "seen"] as const).map((v) => (
        <button
          key={v}
          onClick={() => onChange(v)}
          className={`px-3 py-1.5 ${value === v ? activeClass : "bg-white text-gray-600 hover:bg-gray-50"}`}
        >
          {v === "new" ? `New (${newCount})` : v === "seen" ? "Seen" : "All"}
        </button>
      ))}
    </div>
  );
}
