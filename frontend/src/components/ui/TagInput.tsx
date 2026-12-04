"use client";
import { useState, KeyboardEvent } from "react";

interface TagInputProps {
  label: string;
  hint?: string;
  placeholder?: string;
  tags: string[];
  onAdd: (value: string) => void;
  onRemove: (value: string) => void;
  tagColor?: "blue" | "red" | "gray";
  inputType?: string;
}

const TAG_COLORS = {
  blue: "bg-blue-100 text-blue-800",
  red:  "bg-red-100 text-red-700",
  gray: "bg-gray-100 text-gray-700",
};

export function TagInput({
  label, hint, placeholder, tags, onAdd, onRemove,
  tagColor = "gray", inputType = "text",
}: TagInputProps) {
  const [value, setValue] = useState("");

  function handleAdd() {
    const trimmed = value.trim();
    if (trimmed && !tags.includes(trimmed)) { onAdd(trimmed); }
    setValue("");
  }

  function handleKey(e: KeyboardEvent<HTMLInputElement>) {
    if (e.key === "Enter") { e.preventDefault(); handleAdd(); }
  }

  return (
    <div>
      <label className="block text-sm font-medium text-gray-700 mb-1">{label}</label>
      {hint && <p className="text-xs text-gray-400 mb-2">{hint}</p>}
      <div className="flex gap-2 mb-2">
        <input
          type={inputType}
          value={value}
          onChange={(e) => setValue(e.target.value)}
          onKeyDown={handleKey}
          placeholder={placeholder}
          className="flex-1 min-w-0 border border-gray-300 rounded-control px-3 h-11 text-sm"
        />
        <button
          type="button"
          onClick={handleAdd}
          className="shrink-0 h-11 px-4 bg-gray-100 rounded-control text-sm font-semibold hover:bg-gray-200"
        >
          Add
        </button>
      </div>
      {tags.length > 0 && (
        <div className="flex flex-wrap gap-1">
          {tags.map((tag) => (
            <span
              key={tag}
              className={`inline-flex items-center gap-1 text-xs px-2 py-1 rounded-full ${TAG_COLORS[tagColor]}`}
            >
              {tag}
              <button
                type="button"
                onClick={() => onRemove(tag)}
                className="hover:text-red-600 leading-none"
                aria-label={`Remove ${tag}`}
              >
                x
              </button>
            </span>
          ))}
        </div>
      )}
      {tags.length === 0 && (
        <p className="text-xs text-gray-400 italic">None added yet.</p>
      )}
    </div>
  );
}
