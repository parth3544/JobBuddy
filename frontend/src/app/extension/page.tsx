"use client";
import { useState, useEffect } from "react";
import { api } from "@/lib/api";

const SUPPORTED_SITES = [
  { name: "LinkedIn Easy Apply", url: "linkedin.com", status: "full" },
  { name: "Greenhouse", url: "boards.greenhouse.io", status: "full" },
  { name: "Lever", url: "jobs.lever.co", status: "full" },
  { name: "Indeed Apply", url: "indeed.com", status: "full" },
  { name: "SmartRecruiters", url: "jobs.smartrecruiters.com", status: "full" },
  { name: "Workday", url: "*.myworkday.com", status: "partial" },
  { name: "Jobvite", url: "*.jobvite.com", status: "full" },
  { name: "iCIMS", url: "*.icims.com", status: "full" },
  { name: "Taleo", url: "*.taleo.net", status: "full" },
];

const INSTALL_STEPS = [
  {
    n: 1,
    title: "Download the extension",
    body: "Click the download button above. You'll get a .zip file.",
  },
  {
    n: 2,
    title: "Unzip the file",
    body: 'Extract the zip. You should see a folder named "dist" with a manifest.json inside.',
  },
  {
    n: 3,
    title: "Open Chrome extensions",
    body: "Go to chrome://extensions in your address bar (or Menu → More tools → Extensions).",
  },
  {
    n: 4,
    title: "Enable Developer Mode",
    body: "Toggle \"Developer mode\" in the top-right corner of the Extensions page.",
  },
  {
    n: 5,
    title: "Load unpacked",
    body: "Click \"Load unpacked\" and select the dist folder you extracted in step 2.",
  },
  {
    n: 6,
    title: "Log in via the extension popup",
    body: "Click the Job Applier AI icon in your toolbar. Enter the same email and password you use on this dashboard.",
  },
  {
    n: 7,
    title: "Go apply!",
    body: "Open any supported job page, click Easy Apply (on LinkedIn) or navigate to an application form. You will see an AI Fill button — click it.",
  },
];

export default function ExtensionPage() {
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
    <div className="max-w-2xl">
      <h1 className="text-2xl font-bold mb-1">Chrome Extension</h1>
      <p className="text-gray-500 mb-8">
        The extension detects job application forms and injects the{" "}
        <span className="font-medium text-blue-600">AI Fill</span> button.
        It works on LinkedIn Easy Apply and 8 other ATS platforms.
      </p>

      {/* Download card */}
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

      {/* Installation steps */}
      <h2 className="font-semibold text-gray-900 mb-4">Installation</h2>
      <ol className="space-y-4 mb-10">
        {INSTALL_STEPS.map((step) => (
          <li key={step.n} className="flex gap-4">
            <span className="flex-shrink-0 w-7 h-7 rounded-full bg-blue-600 text-white text-xs font-bold flex items-center justify-center mt-0.5">
              {step.n}
            </span>
            <div>
              <p className="font-medium text-gray-900 text-sm">{step.title}</p>
              <p className="text-sm text-gray-500 mt-0.5">{step.body}</p>
            </div>
          </li>
        ))}
      </ol>

      {/* Supported sites */}
      <h2 className="font-semibold text-gray-900 mb-4">Supported Platforms</h2>
      <div className="md:hidden space-y-2.5">
        {SUPPORTED_SITES.map((s) => (
          <div key={s.name} className="bg-white rounded-panel border border-gray-200 p-3.5 flex items-center justify-between gap-3">
            <div className="min-w-0">
              <p className="font-medium text-sm text-gray-900 truncate">{s.name}</p>
              <p className="text-xs font-mono text-gray-500 truncate">{s.url}</p>
            </div>
            {s.status === "full" ? (
              <span className="shrink-0 text-xs bg-green-100 text-green-700 px-2 py-0.5 rounded-full font-medium">
                Full
              </span>
            ) : (
              <span className="shrink-0 text-xs bg-amber-100 text-amber-700 px-2 py-0.5 rounded-full font-medium">
                Partial
              </span>
            )}
          </div>
        ))}
      </div>
      <div className="hidden md:block bg-white rounded-panel border border-gray-200 overflow-x-auto">
        <table className="w-full text-sm min-w-[520px]">
          <thead className="bg-gray-50 border-b border-gray-200">
            <tr>
              <th className="px-4 py-3 text-left font-medium text-gray-600">Platform</th>
              <th className="px-4 py-3 text-left font-medium text-gray-600">URL pattern</th>
              <th className="px-4 py-3 text-left font-medium text-gray-600">Support</th>
            </tr>
          </thead>
          <tbody className="divide-y divide-gray-100">
            {SUPPORTED_SITES.map((s) => (
              <tr key={s.name} className="hover:bg-gray-50">
                <td className="px-4 py-3 font-medium text-gray-900">{s.name}</td>
                <td className="px-4 py-3 text-gray-500 font-mono text-xs">{s.url}</td>
                <td className="px-4 py-3">
                  {s.status === "full" ? (
                    <span className="text-xs bg-green-100 text-green-700 px-2 py-0.5 rounded-full font-medium">
                      Full
                    </span>
                  ) : (
                    <span className="text-xs bg-amber-100 text-amber-700 px-2 py-0.5 rounded-full font-medium">
                      Partial
                    </span>
                  )}
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>

      <div className="mt-4 p-4 bg-amber-50 border border-amber-200 rounded-lg">
        <p className="text-sm text-amber-800">
          <strong>Note on Workday:</strong> Workday applications use a complex SPA with shadow DOM. The extension fills standard HTML inputs but some Workday-specific widgets (date pickers, custom selects) may need manual completion.
        </p>
      </div>

      {/* Rebuild instructions */}
      <div className="mt-8 p-4 bg-gray-50 rounded-lg border border-gray-200">
        <p className="text-sm font-medium text-gray-700 mb-2">Updating the extension after code changes</p>
        <pre className="text-xs font-mono text-gray-600 bg-white p-3 rounded border border-gray-200 overflow-x-auto">{`cd extension
npm run build
zip -r job-applier-extension.zip dist/ -x "*.map"
# Then reload the docker stack:
docker compose restart api`}</pre>
        <p className="text-xs text-gray-500 mt-2">
          In Chrome, go to chrome://extensions and click the ↺ refresh icon next to Job Applier AI.
        </p>
      </div>
    </div>
  );
}
