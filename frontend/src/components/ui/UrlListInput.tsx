"use client";
import { useState, KeyboardEvent } from "react";

interface UrlListInputProps {
  label: string;
  hint?: string;
  placeholder?: string;
  urls: string[];
  onAdd: (url: string) => void;
  onRemove: (url: string) => void;
  badge?: string;
}

export function UrlListInput({ label, hint, placeholder, urls, onAdd, onRemove, badge }: UrlListInputProps) {
  const [value, setValue] = useState("");

  function handleAdd() {
    const trimmed = value.trim();
    if (trimmed && !urls.includes(trimmed)) { onAdd(trimmed); }
    setValue("");
  }

  function handleKey(e: KeyboardEvent<HTMLInputElement>) {
    if (e.key === "Enter") { e.preventDefault(); handleAdd(); }
  }

  return (
    <div>
      <label className="block text-xs font-medium text-gray-600 mb-1">{label}</label>
      {hint && <p className="text-xs text-gray-400 mb-2">{hint}</p>}
      <div className="flex gap-2 mb-2">
        <input
          type="url"
          value={value}
          onChange={(e) => setValue(e.target.value)}
          onKeyDown={handleKey}
          placeholder={placeholder}
          className="flex-1 border border-gray-300 rounded-lg px-3 py-2 text-sm focus:outline-none focus:ring-2 focus:ring-blue-500"
        />
        <button
          type="button"
          onClick={handleAdd}
          className="px-4 py-2 bg-gray-100 rounded-lg text-sm hover:bg-gray-200"
        >
          Add
        </button>
      </div>
      <div className="flex flex-col gap-1">
        {urls.map((url) => (
          <div key={url} className="inline-flex items-center gap-2 bg-white text-gray-700 text-xs px-3 py-1.5 rounded border border-gray-200">
            {badge && (
              <span className="text-gray-400 text-[10px] font-bold uppercase tracking-wide flex-shrink-0">
                {badge}
              </span>
            )}
            <span className="truncate flex-1 text-gray-600">{url}</span>
            <button
              type="button"
              onClick={() => onRemove(url)}
              className="text-gray-300 hover:text-red-500 flex-shrink-0"
              aria-label="Remove"
            >
              x
            </button>
          </div>
        ))}
      </div>
    </div>
  );
}
