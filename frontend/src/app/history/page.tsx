"use client";
import React, { useState, useEffect } from "react";
import { api, Application } from "@/lib/api";
import { ConfidenceBadge } from "@/components/ConfidenceBadge";
import { StatusBadge } from "@/components/StatusBadge";
import { AlertMessage } from "@/components/ui";
import { formatDate } from "@/lib/utils";

export default function HistoryPage() {
  const [apps, setApps]       = useState<Application[]>([]);
  const [loading, setLoading] = useState(true);
  const [error, setError]     = useState("");
  const [expanded, setExpanded] = useState<string | null>(null);

  useEffect(() => {
    api.history.list()
      .then(setApps)
      .catch((err: Error) => setError(err.message || "Could not load history."))
      .finally(() => setLoading(false));
  }, []);

  return (
    <div>
      <h1 className="text-2xl font-bold mb-1">Application History</h1>
      <p className="text-gray-500 mb-6">Every job applied to, with AI confidence scores.</p>

      <AlertMessage msg={error ? { type: "err", text: error } : null} className="mb-4" />

      <div className="bg-white rounded-2xl border border-gray-200 overflow-x-auto">
        <table className="w-full text-sm min-w-[600px]">
          <thead className="bg-gray-50 border-b border-gray-200">
            <tr>
              <th className="px-4 py-3 text-left font-medium text-gray-600">Date</th>
              <th className="px-4 py-3 text-left font-medium text-gray-600">Job Title</th>
              <th className="px-4 py-3 text-left font-medium text-gray-600">Company</th>
              <th className="px-4 py-3 text-left font-medium text-gray-600">Platform</th>
              <th className="px-4 py-3 text-left font-medium text-gray-600">Status</th>
              <th className="px-4 py-3 text-left font-medium text-gray-600">Confidence</th>
            </tr>
          </thead>
          <tbody className="divide-y divide-gray-100">
            {loading && (
              <tr>
                <td className="px-4 py-4 text-gray-400" colSpan={6}>Loading...</td>
              </tr>
            )}
            {!loading && apps.length === 0 && (
              <tr>
                <td className="px-4 py-4 text-gray-400" colSpan={6}>
                  No applications yet. Install the extension and apply to your first job.
                </td>
              </tr>
            )}
            {apps.map((app) => (
              <React.Fragment key={app.id}>
                <tr
                  className="hover:bg-gray-50 cursor-pointer"
                  onClick={() => setExpanded(expanded === app.id ? null : app.id)}
                >
                  <td className="px-4 py-3 text-gray-600">{formatDate(app.created_at, true)}</td>
                  <td className="px-4 py-3 font-medium text-gray-900">
                    {app.job_title ?? <span className="text-gray-400">—</span>}
                  </td>
                  <td className="px-4 py-3 text-gray-600">
                    {app.company_name ?? <span className="text-gray-400">—</span>}
                  </td>
                  <td className="px-4 py-3 capitalize text-gray-600">{app.platform}</td>
                  <td className="px-4 py-3"><StatusBadge status={app.status} /></td>
                  <td className="px-4 py-3"><ConfidenceBadge score={app.avg_confidence} /></td>
                </tr>
                {expanded === app.id && (
                  <tr className="bg-gray-50">
                    <td colSpan={6} className="px-4 py-3">
                      <div className="text-xs font-medium text-gray-500 mb-2">
                        Details filled in application ({Object.keys(app.ai_answers ?? {}).length} field(s))
                      </div>
                      {Object.keys(app.ai_answers ?? {}).length > 0 ? (
                        <div className="grid grid-cols-1 sm:grid-cols-2 gap-2">
                          {Object.entries(app.ai_answers ?? {}).map(([label, ans]) => (
                            <div key={label} className="bg-white border border-gray-200 rounded p-2">
                              <div className="flex items-center justify-between mb-0.5">
                                <span className="font-medium text-gray-700 text-xs">{label}</span>
                                <ConfidenceBadge score={ans.confidence} />
                              </div>
                              <div className="text-gray-600 text-xs">
                                {Array.isArray(ans.value) ? ans.value.join(", ") : ans.value}
                              </div>
                            </div>
                          ))}
                        </div>
                      ) : (
                        <p className="text-xs text-gray-400 italic">No form field details recorded.</p>
                      )}
                      <a href={app.job_url} target="_blank" rel="noopener noreferrer"
                        className="mt-2 inline-block text-xs text-blue-600 hover:underline">
                        View job posting
                      </a>
                    </td>
                  </tr>
                )}
              </React.Fragment>
            ))}
          </tbody>
        </table>
      </div>
    </div>
  );
}
