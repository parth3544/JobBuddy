"use client";
import { useState, useEffect } from "react";
import { api } from "@/lib/api";

export function ExtensionDownloadCard() {
  const [info, setInfo] = useState<{ available: boolean; size_bytes?: number } | null>(null);
  const [loading, setLoading] = useState(true);

  useEffect(() => {
    api.extension.info()
      .then(setInfo)
      .catch(() => setInfo({ available: false }))
      .finally(() => setLoading(false));
  }, []);

  const sizeMB = info?.size_bytes ? (info.size_bytes / 1024).toFixed(0) + " KB" : "";

  return (
    <div className="bg-white rounded-control border border-gray-200 p-6 mb-8">
      <div className="flex items-center justify-between">
        <div>
          <h2 className="font-semibold text-gray-900">Job Applier AI — v0.2.0</h2>
          <p className="text-sm text-gray-500 mt-0.5">
            Manifest V3 · Chrome · {sizeMB || "~16 KB"}
          </p>
        </div>
        {loading ? (
          <div className="px-5 py-2 bg-gray-100 rounded-lg text-sm text-gray-400">Checking…</div>
        ) : info?.available ? (
          <a
            href={api.extension.downloadUrl}
            download="job-applier-extension.zip"
            className="px-5 py-2.5 bg-blue-600 text-white rounded-lg text-sm font-medium hover:bg-blue-700 transition-colors flex items-center gap-2"
          >
            Download .zip
          </a>
        ) : (
          <div className="px-5 py-2.5 bg-amber-50 border border-amber-200 rounded-lg text-sm text-amber-700">
            Not built yet — run <code className="font-mono text-xs">npm run build</code> in extension/
          </div>
        )}
      </div>
    </div>
  );
}
