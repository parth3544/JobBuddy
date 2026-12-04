interface ToggleProps {
  checked: boolean;
  onChange: (value: boolean) => void;
  /** Kept for older callers; every toggle uses fern now. */
  color?: "blue" | "green";
  label?: string;
}

export function Toggle({ checked, onChange, label }: ToggleProps) {
  return (
    <label className="relative inline-flex items-center cursor-pointer flex-shrink-0 p-1 -m-1">
      <input
        type="checkbox"
        role="switch"
        aria-label={label}
        checked={checked}
        onChange={(e) => onChange(e.target.checked)}
        className="sr-only peer"
      />
      <span
        aria-hidden="true"
        className="block w-11 h-6 rounded-full bg-line-2 transition-colors peer-checked:bg-fern peer-focus-visible:outline peer-focus-visible:outline-2 peer-focus-visible:outline-offset-2 peer-focus-visible:outline-fern"
      />
      <span
        aria-hidden="true"
        className="absolute left-[6px] top-[6px] h-5 w-5 rounded-full bg-white transition-transform peer-checked:translate-x-5"
      />
    </label>
  );
}
