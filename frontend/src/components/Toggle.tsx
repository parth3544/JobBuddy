interface ToggleProps {
  checked: boolean;
  onChange: (value: boolean) => void;
  color?: "blue" | "green";
}

export function Toggle({ checked, onChange, color = "blue" }: ToggleProps) {
  const activeClass = color === "green" ? "peer-checked:bg-green-600" : "peer-checked:bg-blue-600";
  return (
    <label className="relative inline-flex items-center cursor-pointer flex-shrink-0">
      <input
        type="checkbox"
        checked={checked}
        onChange={(e) => onChange(e.target.checked)}
        className="sr-only peer"
      />
      <div className={`w-11 h-6 bg-gray-200 peer-focus:ring-2 peer-focus:ring-blue-300 rounded-full peer ${activeClass} after:content-[''] after:absolute after:top-[2px] after:left-[2px] after:bg-white after:border-gray-300 after:border after:rounded-full after:h-5 after:w-5 after:transition-all peer-checked:after:translate-x-full peer-checked:after:border-white`} />
    </label>
  );
}
