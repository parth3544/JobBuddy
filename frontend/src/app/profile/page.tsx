"use client";
import { useState, useEffect, useRef, useCallback } from "react";
import Link from "next/link";
import {
  api,
  UserProfile,
  QAPair,
  RAGSources,
  ParsedResumeFields,
  ResumeUploadResult,
  AutoSearchConfigSummary,
  SavedResume,
  ResumeRankPreviewResponse,
} from "@/lib/api";
import { Button, AlertMessage, SectionCard } from "@/components/ui";
import { AIModelQuickSwitcher } from "@/components/AIModelQuickSwitcher";

// ─── Module-level constants ────────────────────────────────────────────────────

const PROFILE_FIELDS: { key: keyof UserProfile; label: string; placeholder: string }[] = [
  { key: "full_name",    label: "Full Name",    placeholder: "Parth Bajaj" },
  { key: "phone",        label: "Phone",        placeholder: "+1 555 0100" },
  { key: "location",     label: "Location",     placeholder: "San Francisco, CA" },
  { key: "linkedin_url", label: "LinkedIn URL", placeholder: "https://linkedin.com/in/..." },
  { key: "github_url",   label: "GitHub URL",   placeholder: "https://github.com/..." },
];

const QA_SUGGESTIONS = [
  "What is your notice period?",
  "Are you authorized to work in the US?",
  "What is your expected salary?",
  "Are you willing to relocate?",
  "Do you require visa sponsorship?",
  "What is your preferred work arrangement?",
];

// ─── Personal info section ────────────────────────────────────────────────────

function PersonalInfo({
  onProfileLoaded,
  pendingSuggestions,
  onSuggestionsApplied,
}: {
  onProfileLoaded?: (p: UserProfile) => void;
  pendingSuggestions?: Partial<UserProfile> | null;
  onSuggestionsApplied?: () => void;
}) {
  const [profile, setProfile] = useState<UserProfile | null>(null);
  const [editing, setEditing] = useState(false);
  const [form, setForm]       = useState<Partial<UserProfile>>({});
  const [saving, setSaving]   = useState(false);
  const [error, setError]     = useState("");
  const onProfileLoadedRef    = useRef(onProfileLoaded);
  const onSuggestionsAppliedRef = useRef(onSuggestionsApplied);
  onProfileLoadedRef.current = onProfileLoaded;
  onSuggestionsAppliedRef.current = onSuggestionsApplied;

  useEffect(() => {
    api.profile.get()
      .then((p) => {
        setProfile(p);
        setForm((prev) => (Object.keys(prev).length > 0 ? { ...p, ...prev } : p));
        onProfileLoadedRef.current?.(p);
      })
      .catch(() => {});
  }, []);

  useEffect(() => {
    if (pendingSuggestions && Object.keys(pendingSuggestions).length > 0) {
      setForm((f) => ({ ...f, ...pendingSuggestions }));
      setEditing(true);
      onSuggestionsAppliedRef.current?.();
    }
  }, [pendingSuggestions]);

  async function save() {
    setSaving(true); setError("");
    try {
      const updated = await api.profile.update({
        full_name:    form.full_name    ?? undefined,
        phone:        form.phone        ?? undefined,
        location:     form.location     ?? undefined,
        linkedin_url: form.linkedin_url ?? undefined,
        github_url:   form.github_url   ?? undefined,
      });
      setProfile(updated); setForm(updated); setEditing(false);
      onProfileLoaded?.(updated);
    } catch (e) {
      setError(e instanceof Error ? e.message : "Save failed.");
    } finally {
      setSaving(false);
    }
  }

  return (
    <SectionCard
      title="Personal Info"
      action={!editing && (
        <button onClick={() => setEditing(true)} className="text-sm text-blue-600 hover:underline">
          Edit
        </button>
      )}
    >
      {editing ? (
        <div className="space-y-3">
          {PROFILE_FIELDS.map(({ key, label, placeholder }) => (
            <div key={key}>
              <label className="block text-xs font-medium text-gray-600 mb-0.5">{label}</label>
              <input
                type="text"
                value={(form[key] as string) ?? ""}
                onChange={(e) => setForm({ ...form, [key]: e.target.value })}
                placeholder={placeholder}
                className="w-full border border-gray-300 rounded px-3 py-1.5 text-sm focus:outline-none focus:ring-2 focus:ring-blue-500"
              />
            </div>
          ))}
          <AlertMessage msg={error ? { type: "err", text: error } : null} />
          <div className="flex gap-2 pt-1">
            <Button size="sm" onClick={save} loading={saving} loadingText="Saving...">Save</Button>
            <Button size="sm" variant="secondary" onClick={() => { setEditing(false); setForm(profile ?? {}); }}>Cancel</Button>
          </div>
        </div>
      ) : (
        <dl className="grid grid-cols-1 sm:grid-cols-2 gap-x-6 gap-y-3 text-sm">
          {PROFILE_FIELDS.map(({ key, label }) => (
            <div key={key}>
              <dt className="text-xs text-gray-500">{label}</dt>
              <dd className="text-gray-900 mt-0.5 truncate">
                {(profile?.[key] as string) || <span className="text-gray-400 italic">not set</span>}
              </dd>
            </div>
          ))}
        </dl>
      )}
    </SectionCard>
  );
}

// ─── Parsed fields suggestion banner ──────────────────────────────────────────

function ParsedFieldsBanner({
  parsed,
  suggestions,
  searchConfig,
  onApply,
  onDismiss,
}: {
  parsed: ParsedResumeFields;
  suggestions: Partial<UserProfile>;
  searchConfig?: AutoSearchConfigSummary;
  onApply: (s: Partial<UserProfile>) => void;
  onDismiss: () => void;
}) {
  const hasSuggestions = Object.keys(suggestions).length > 0;

  return (
    <div className="bg-blue-50 border border-blue-200 rounded-lg p-4 mb-6">
      <div className="flex items-start justify-between">
        <div className="flex-1">
          <p className="text-sm font-medium text-blue-800 mb-2">
            Resume parsed — we found the following information:
          </p>
          <div className="grid grid-cols-1 sm:grid-cols-2 gap-x-6 gap-y-1.5 text-xs text-blue-700 mb-3">
            {parsed.name           && <span><strong>Name:</strong> {parsed.name}</span>}
            {parsed.email          && <span><strong>Email:</strong> {parsed.email}</span>}
            {parsed.phone          && <span><strong>Phone:</strong> {parsed.phone}</span>}
            {parsed.location       && <span><strong>Location:</strong> {parsed.location}</span>}
            {parsed.linkedin_url   && <span><strong>LinkedIn:</strong> {parsed.linkedin_url}</span>}
            {parsed.github_url     && <span><strong>GitHub:</strong> {parsed.github_url}</span>}
            {parsed.years_of_experience != null && (
              <span><strong>Experience:</strong> ~{parsed.years_of_experience} year{parsed.years_of_experience !== 1 ? "s" : ""}</span>
            )}
            {parsed.skills.length > 0 && (
              <span className="col-span-2">
                <strong>Skills:</strong> {parsed.skills.slice(0, 8).join(", ")}{parsed.skills.length > 8 ? ` +${parsed.skills.length - 8} more` : ""}
              </span>
            )}
          </div>
          {searchConfig && (
            <div className="bg-green-50 border border-green-200 rounded p-3 mb-3 text-xs text-green-800">
              <div className="flex items-center justify-between gap-2 flex-wrap mb-1">
                <span className="font-semibold">
                  Search config auto-set from your resume
                  {searchConfig.model_used
                    ? ` (via ${searchConfig.model_used})`
                    : " (via resume parser)"}
                </span>
                <Link href="/jobs" className="underline font-medium text-green-900 hover:text-green-700">
                  Edit Search Preferences →
                </Link>
              </div>
              <div className="space-y-0.5 text-green-700">
                {searchConfig.keywords.length > 0 && (
                  <p><strong>Keywords:</strong> {searchConfig.keywords.join(", ")}</p>
                )}
                {searchConfig.location && (
                  <p><strong>Location:</strong> {searchConfig.location}</p>
                )}
                {searchConfig.experience_levels.length > 0 && (
                  <p><strong>Experience:</strong> {searchConfig.experience_levels.join(", ")}</p>
                )}
                {searchConfig.job_types.length > 0 && (
                  <p><strong>Job Types:</strong> {searchConfig.job_types.join(", ")}</p>
                )}
              </div>
            </div>
          )}
          {hasSuggestions && (
            <button onClick={() => onApply(suggestions)}
              className="px-3 py-1.5 bg-blue-600 text-white rounded text-xs font-medium hover:bg-blue-700 mr-2">
              Import missing fields to profile
            </button>
          )}
        </div>
        <button onClick={onDismiss} className="text-blue-400 hover:text-blue-600 ml-3 text-lg leading-none">x</button>
      </div>
    </div>
  );
}

// ─── Resume upload section ────────────────────────────────────────────────────

type UploadStatus = "idle" | "uploading" | "done" | "error";

function ResumeSection({ onParsed }: { onParsed: (result: ResumeUploadResult) => void }) {
  const inputRef = useRef<HTMLInputElement>(null);
  const texInputRef = useRef<HTMLInputElement>(null);
  const [status, setStatus]         = useState<UploadStatus>("idle");
  const [fileName, setFileName]     = useState<string | null>(null);
  const [embeddingStatus, setEmbeddingStatus] = useState<string>("");
  const [sources, setSources]       = useState<RAGSources | null>(null);
  const [hasExistingResume, setHasExistingResume] = useState(false);
  const [overleafFilename, setOverleafFilename] = useState<string | null>(null);
  const [texUploading, setTexUploading] = useState(false);
  const [error, setError]           = useState("");
  const [reindexing, setReindexing] = useState(false);
  const [pdfUrl, setPdfUrl]         = useState<string | null>(null);
  const [loadingPdf, setLoadingPdf] = useState(false);

  useEffect(() => {
    return () => {
      if (pdfUrl) URL.revokeObjectURL(pdfUrl);
    };
  }, [pdfUrl]);

  async function handleViewPdf() {
    setLoadingPdf(true);
    setError("");
    try {
      const blob = await api.profile.fetchResumePdfBlob();
      const nextUrl = URL.createObjectURL(blob);
      setPdfUrl((prev) => {
        if (prev) URL.revokeObjectURL(prev);
        return nextUrl;
      });
    } catch (err) {
      setError(err instanceof Error ? err.message : "Could not load resume PDF.");
    } finally {
      setLoadingPdf(false);
    }
  }

  function loadSources() {
    api.profile.ragSources().then(setSources).catch(() => {});
  }

  useEffect(() => {
    loadSources();
    api.profile.get().then((p) => setHasExistingResume(!!p.resume_text)).catch(() => {});
    api.profile.getOverleafTemplate()
      .then((t) => setOverleafFilename(t.has_template ? (t.filename || "resume.tex") : null))
      .catch(() => {});
  }, [status]);

  async function handleTexUpload(e: React.ChangeEvent<HTMLInputElement>) {
    const file = e.target.files?.[0];
    if (!file) return;
    setTexUploading(true);
    setError("");
    try {
      const res = await api.profile.uploadOverleafTemplate(file);
      setOverleafFilename(res.filename);
      setHasExistingResume(true);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Overleaf .tex upload failed.");
    } finally {
      setTexUploading(false);
      if (texInputRef.current) texInputRef.current.value = "";
    }
  }

  async function handleTexRemove() {
    setError("");
    try {
      await api.profile.deleteOverleafTemplate();
      setOverleafFilename(null);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to remove Overleaf template.");
    }
  }

  async function handleUpload(e: React.ChangeEvent<HTMLInputElement>) {
    const file = e.target.files?.[0];
    if (!file) return;
    setFileName(file.name);
    setStatus("uploading");
    setError("");
    try {
      const result = await api.profile.uploadResume(file);
      setEmbeddingStatus(result.embedding_status);
      setStatus("done");
      onParsed(result);
      loadSources();
    } catch (e) {
      setError(e instanceof Error ? e.message : "Upload failed.");
      setStatus("error");
    }
    if (inputRef.current) inputRef.current.value = "";
  }

  async function handleReindex() {
    setReindexing(true);
    try {
      const r = await api.profile.reindexResume();
      setEmbeddingStatus(r.message);
      loadSources();
    } catch (e) {
      setError(e instanceof Error ? e.message : "Reindex failed.");
    } finally {
      setReindexing(false);
    }
  }

  const resumeChunks = sources?.sources?.["resume"] ?? 0;

  return (
    <SectionCard
      title="Resume"
      description="Upload a text-based PDF. The AI reads it to answer job application questions. Uploading a new file replaces the previous one."
      action={hasExistingResume && status === "idle" && (
        <span className="text-xs bg-green-100 text-green-700 px-2 py-0.5 rounded-full font-medium">
          Resume on file
        </span>
      )}
    >
      <AIModelQuickSwitcher className="mb-4" />
      <div className="flex items-center gap-3 mb-3 flex-wrap">
        <Button onClick={() => inputRef.current?.click()} loading={status === "uploading"} loadingText="Uploading...">
          {hasExistingResume ? "Replace Resume" : "Upload PDF"}
        </Button>
        <Button
          type="button"
          variant="secondary"
          onClick={handleViewPdf}
          disabled={!hasExistingResume}
          loading={loadingPdf}
          loadingText="Loading PDF..."
        >
          View PDF
        </Button>
        <input ref={inputRef} type="file" accept=".pdf" onChange={handleUpload} className="hidden" />
        {fileName && <span className="text-sm text-gray-600">{fileName}</span>}
        {hasExistingResume && (
          <button onClick={handleReindex} disabled={reindexing}
            className="text-xs text-gray-400 hover:text-blue-600 ml-auto disabled:opacity-50">
            {reindexing ? "Refreshing..." : "Refresh resume index"}
          </button>
        )}
      </div>

      {status === "done" && <p className="text-sm text-green-600 mb-2">Upload complete. {embeddingStatus}</p>}
      <AlertMessage msg={error ? { type: "err", text: error } : null} className="mb-2" />

      {pdfUrl && (
        <div className="mt-4 mb-4 border border-gray-200 rounded-control overflow-hidden bg-gray-50">
          <div className="flex items-center justify-between px-3 py-2 bg-white border-b border-gray-200 text-xs">
            <span className="font-semibold text-gray-700">Uploaded Resume PDF</span>
            <div className="flex items-center gap-3">
              <a href={pdfUrl} target="_blank" rel="noopener noreferrer" className="text-indigo-600 hover:underline font-medium">
                Open in New Tab
              </a>
              <a href={pdfUrl} download={fileName || "resume.pdf"} className="text-indigo-600 hover:underline font-medium">
                Download
              </a>
              <button
                type="button"
                onClick={() => {
                  URL.revokeObjectURL(pdfUrl);
                  setPdfUrl(null);
                }}
                className="text-gray-400 hover:text-gray-700 font-semibold"
              >
                Close ✕
              </button>
            </div>
          </div>
          <iframe src={pdfUrl} title="Uploaded Resume PDF" className="w-full h-[540px] bg-white" />
        </div>
      )}

      <div className="mt-3 pt-3 border-t border-gray-100 flex flex-wrap items-center gap-2.5">
        <Button
          size="sm"
          variant="secondary"
          onClick={() => texInputRef.current?.click()}
          loading={texUploading}
          loadingText="Uploading .tex..."
        >
          {overleafFilename ? "Replace Overleaf .tex" : "Upload Overleaf .tex Template"}
        </Button>
        <input ref={texInputRef} type="file" accept=".tex" onChange={handleTexUpload} className="hidden" />
        {overleafFilename ? (
          <span className="inline-flex items-center gap-2 text-xs bg-indigo-50 text-indigo-700 px-2.5 py-1 rounded-full font-medium">
            Overleaf template: {overleafFilename}
            <button
              type="button"
              onClick={handleTexRemove}
              className="text-indigo-500 hover:text-red-600 font-bold"
              title="Remove Overleaf template"
            >
              ×
            </button>
          </span>
        ) : (
          <span className="text-xs text-gray-500">
            Optional: upload your Overleaf <code>.tex</code> so tailored resumes keep your exact LaTeX layout.
          </span>
        )}
      </div>

      {sources && sources.total_chunks > 0 && (
        <div className="text-xs text-gray-400">
          Knowledge base: <strong className="text-gray-600">{sources.total_chunks}</strong> chunks indexed
          {resumeChunks > 0 && <span> · {resumeChunks} from resume</span>}
          {Object.entries(sources.sources).filter(([k]) => k.startsWith("qa_")).length > 0 && (
            <span> · {Object.entries(sources.sources).filter(([k]) => k.startsWith("qa_")).length} Q&amp;A pairs</span>
          )}
        </div>
      )}
      {sources && sources.total_chunks === 0 && hasExistingResume && (
        <p className="text-xs text-amber-600">
          Resume saved, but still needs to be indexed — click Refresh resume index above, or add an AI key in{" "}
          <a href="/settings" className="underline">Settings</a> first.
        </p>
      )}
    </SectionCard>
  );
}

// ─── Embedding management section ─────────────────────────────────────────────

function KnowledgeBaseEmptyState({ hasResume, hasLLM, onReindex, reindexing }: {
  hasResume: boolean;
  hasLLM: boolean;
  onReindex: () => void;
  reindexing: boolean;
}) {
  if (!hasResume) {
    return (
      <div className="text-sm text-gray-500 bg-gray-50 rounded-lg p-4 border border-dashed border-gray-200">
        No resume uploaded yet. Upload a PDF above to build your knowledge base.
      </div>
    );
  }
  if (!hasLLM) {
    return (
      <div className="text-sm bg-amber-50 border border-amber-200 rounded-lg p-4">
        <p className="font-medium text-amber-800 mb-1">Resume saved, not yet indexed</p>
        <p className="text-amber-700">
          Go to <a href="/settings" className="underline font-medium">Settings</a> to add a
          Gemini or OpenAI API key, then come back and click Refresh resume index.
        </p>
      </div>
    );
  }
  return (
    <div className="text-sm bg-blue-50 border border-blue-200 rounded-lg p-4">
      <p className="font-medium text-blue-800 mb-1">Knowledge base is empty</p>
      <p className="text-blue-700 mb-3">
        Your resume is saved, but hasn&apos;t been indexed yet. Click below to index it now.
      </p>
      <Button size="sm" onClick={onReindex} loading={reindexing} loadingText="Refreshing...">
        Refresh resume index
      </Button>
    </div>
  );
}

function EmbeddingManagement() {
  const [sources, setSources]       = useState<RAGSources | null>(null);
  const [loading, setLoading]       = useState(true);
  const [hasResume, setHasResume]   = useState(false);
  const [hasLLM, setHasLLM]         = useState(false);
  const [reindexing, setReindexing] = useState(false);
  const [deleteTarget, setDeleteTarget] = useState<string | null>(null);
  const [showDeleteAll, setShowDeleteAll] = useState(false);
  const [password, setPassword]     = useState("");
  const [deleting, setDeleting]     = useState(false);
  const [msg, setMsg]               = useState<{ type: "ok" | "err"; text: string } | null>(null);

  function loadAll() {
    setLoading(true);
    Promise.all([
      api.profile.ragSources(),
      api.profile.get().catch(() => null),
      api.settings.getLLM().catch(() => null),
    ]).then(([src, profile, llm]) => {
      setSources(src);
      setHasResume(!!profile?.resume_text);
      setHasLLM(!!llm?.provider);
    }).finally(() => setLoading(false));
  }

  function loadSources() {
    api.profile.ragSources().then(setSources).catch(() => {});
  }

  useEffect(loadAll, []);

  async function handleReindex() {
    setReindexing(true); setMsg(null);
    try {
      const r = await api.profile.reindexResume();
      setMsg({ type: "ok", text: r.message });
      loadSources();
    } catch (e) {
      setMsg({ type: "err", text: e instanceof Error ? e.message : "Reindex failed." });
    } finally {
      setReindexing(false);
    }
  }

  async function handleDeleteSource(source: string) {
    setDeleting(true); setMsg(null);
    try {
      await api.profile.deleteRagSource(source);
      setMsg({ type: "ok", text: `Deleted "${source}" from knowledge base.` });
      setDeleteTarget(null);
      loadSources();
    } catch (e) {
      setMsg({ type: "err", text: e instanceof Error ? e.message : "Delete failed." });
    } finally {
      setDeleting(false);
    }
  }

  async function handleDeleteAll(e: React.FormEvent) {
    e.preventDefault();
    setDeleting(true); setMsg(null);
    try {
      await api.profile.deleteAllRag(password);
      setMsg({ type: "ok", text: "All embeddings deleted. Upload a new resume to rebuild." });
      setShowDeleteAll(false);
      setPassword("");
      loadSources();
    } catch (e) {
      setMsg({ type: "err", text: e instanceof Error ? e.message : "Delete failed." });
    } finally {
      setDeleting(false);
    }
  }

  const sourceEntries = Object.entries(sources?.sources ?? {});
  const isEmpty = sourceEntries.length === 0;

  return (
    <SectionCard
      title="Knowledge Base Management"
      description="View and remove what is stored in your vector knowledge base. Deleting a source removes its embeddings only — your resume text and Q&A pairs in the database are kept."
    >
      {loading ? (
        <p className="text-sm text-gray-400">Loading...</p>
      ) : isEmpty ? (
        <div className="mb-4">
          <KnowledgeBaseEmptyState
            hasResume={hasResume}
            hasLLM={hasLLM}
            onReindex={handleReindex}
            reindexing={reindexing}
          />
        </div>
      ) : (
        <div className="overflow-x-auto mb-4">
          <table className="w-full text-sm">
            <thead>
              <tr className="text-left border-b border-gray-100">
                <th className="pb-2 font-medium text-gray-600">Source</th>
                <th className="pb-2 font-medium text-gray-600">Chunks</th>
                <th className="pb-2 w-20"></th>
              </tr>
            </thead>
            <tbody className="divide-y divide-gray-50">
              {sourceEntries.map(([src, count]) => (
                <tr key={src} className="group">
                  <td className="py-2.5 pr-4 text-gray-700 font-mono text-xs break-all">{src}</td>
                  <td className="py-2.5 pr-4 text-gray-500">{count}</td>
                  <td className="py-2.5">
                    {deleteTarget === src ? (
                      <span className="flex items-center gap-2 text-xs">
                        <span className="text-gray-500">Confirm?</span>
                        <button onClick={() => handleDeleteSource(src)} disabled={deleting}
                          className="text-red-600 hover:underline disabled:opacity-50">Yes</button>
                        <button onClick={() => setDeleteTarget(null)} className="text-gray-400 hover:underline">No</button>
                      </span>
                    ) : (
                      <button onClick={() => setDeleteTarget(src)}
                        className="text-xs text-gray-400 sm:text-gray-300 hover:text-red-500 transition-colors sm:opacity-0 sm:group-hover:opacity-100">
                        Delete
                      </button>
                    )}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}

      <AlertMessage msg={msg} className="mb-3" />

      {!showDeleteAll ? (
        <button onClick={() => setShowDeleteAll(true)} className="text-xs text-red-400 hover:text-red-600">
          Delete all embeddings...
        </button>
      ) : (
        <form onSubmit={handleDeleteAll} className="bg-red-50 border border-red-200 rounded p-4 space-y-3 mt-2">
          <p className="text-sm font-medium text-red-700">
            This will permanently delete all vectors from your knowledge base.
            Enter your account password to confirm.
          </p>
          <input
            type="password"
            value={password}
            onChange={(e) => setPassword(e.target.value)}
            placeholder="Your account password"
            required
            className="w-full border border-red-200 rounded px-3 py-1.5 text-sm focus:outline-none focus:ring-2 focus:ring-red-400"
          />
          <div className="flex gap-2">
            <Button size="sm" type="submit" variant="danger" disabled={deleting || !password} loading={deleting} loadingText="Deleting...">
              Delete all embeddings
            </Button>
            <Button size="sm" type="button" variant="secondary" onClick={() => { setShowDeleteAll(false); setPassword(""); }}>
              Cancel
            </Button>
          </div>
        </form>
      )}
    </SectionCard>
  );
}

// ─── Q&A edit modal ───────────────────────────────────────────────────────────

function QAModal({
  pair,
  onClose,
  onSaved,
}: {
  pair: QAPair | null;
  onClose: () => void;
  onSaved: (p: QAPair) => void;
}) {
  const [question, setQuestion] = useState(pair?.question ?? "");
  const [answer, setAnswer]     = useState(pair?.answer ?? "");
  const [category, setCategory] = useState(pair?.category ?? "");
  const [saving, setSaving]     = useState(false);
  const [error, setError]       = useState("");

  const isEdit = pair !== null;

  async function handleSubmit(e: React.FormEvent) {
    e.preventDefault();
    if (!question.trim() || !answer.trim()) return;
    setSaving(true); setError("");
    try {
      let saved: QAPair;
      if (isEdit) {
        saved = await api.profile.updateQA(pair.id, {
          question: question.trim(),
          answer: answer.trim(),
          category: category.trim() || undefined,
        });
      } else {
        saved = await api.profile.addQA(question.trim(), answer.trim(), category.trim() || undefined);
      }
      onSaved(saved);
    } catch (e) {
      setError(e instanceof Error ? e.message : "Save failed.");
    } finally {
      setSaving(false);
    }
  }

  return (
    <div className="fixed inset-0 z-50 flex items-center justify-center bg-black/40" onClick={onClose}>
      <div className="bg-white rounded-control shadow-xl w-full max-w-lg mx-4 p-6" onClick={(e) => e.stopPropagation()}>
        <div className="flex items-center justify-between mb-5">
          <h3 className="font-semibold text-gray-900">{isEdit ? "Edit Q&A Pair" : "Add Q&A Pair"}</h3>
          <button onClick={onClose} className="text-gray-400 hover:text-gray-600 text-xl leading-none">x</button>
        </div>

        <form onSubmit={handleSubmit} className="space-y-4">
          <div>
            <label className="block text-xs font-medium text-gray-600 mb-1">Question</label>
            <input
              type="text"
              value={question}
              onChange={(e) => setQuestion(e.target.value)}
              placeholder="e.g. What is your notice period?"
              className="w-full border border-gray-300 rounded px-3 py-2 text-sm focus:outline-none focus:ring-2 focus:ring-blue-500"
              autoFocus
              required
            />
            {!isEdit && (
              <div className="flex flex-wrap gap-1 mt-1.5">
                {QA_SUGGESTIONS.map((s) => (
                  <button key={s} type="button" onClick={() => setQuestion(s)}
                    className="text-xs bg-gray-50 border border-gray-200 rounded px-2 py-0.5 hover:border-blue-400 text-gray-500">
                    {s}
                  </button>
                ))}
              </div>
            )}
          </div>

          <div>
            <label className="block text-xs font-medium text-gray-600 mb-1">Answer</label>
            <textarea
              value={answer}
              onChange={(e) => setAnswer(e.target.value)}
              placeholder="e.g. I can start in 2 weeks."
              rows={3}
              className="w-full border border-gray-300 rounded px-3 py-2 text-sm focus:outline-none focus:ring-2 focus:ring-blue-500 resize-none"
              required
            />
          </div>

          <div>
            <label className="block text-xs font-medium text-gray-600 mb-1">
              Category <span className="text-gray-400">(optional)</span>
            </label>
            <input
              type="text"
              value={category}
              onChange={(e) => setCategory(e.target.value)}
              placeholder="e.g. compensation, availability, skills"
              className="w-full border border-gray-300 rounded px-3 py-2 text-sm focus:outline-none focus:ring-2 focus:ring-blue-500"
            />
          </div>

          <AlertMessage msg={error ? { type: "err", text: error } : null} />

          <div className="flex gap-2 pt-1">
            <Button type="submit" className="flex-1" loading={saving} loadingText="Saving...">
              {isEdit ? "Save Changes" : "Add Pair"}
            </Button>
            <Button type="button" variant="secondary" onClick={onClose}>Cancel</Button>
          </div>
        </form>
      </div>
    </div>
  );
}

// ─── Q&A section ──────────────────────────────────────────────────────────────

function QASection() {
  const [pairs, setPairs]         = useState<QAPair[]>([]);
  const [loading, setLoading]     = useState(true);
  const [modalPair, setModalPair] = useState<QAPair | null | undefined>(undefined);
  const [deleteConfirm, setDeleteConfirm] = useState<string | null>(null);
  const [mergeToast, setMergeToast] = useState<string | null>(null);
  const [approvingId, setApprovingId] = useState<string | null>(null);

  const reviewPairs = pairs.filter((p) => p.needs_review);
  const trustedPairs = pairs.filter((p) => !p.needs_review);

  function load() {
    setLoading(true);
    api.profile.listQA().then(setPairs).catch(() => {}).finally(() => setLoading(false));
  }
  useEffect(load, []);

  async function handleApprove(id: string) {
    setApprovingId(id);
    try {
      const updated = await api.profile.approveQA(id);
      setPairs((prev) => prev.map((p) => p.id === id ? updated : p));
    } catch { /* silently ignore */ }
    finally { setApprovingId(null); }
  }

  function handleSaved(saved: QAPair & { _merged?: boolean }) {
    const merged = saved._merged;
    setPairs((prev) => {
      const idx = prev.findIndex((p) => p.id === saved.id);
      if (idx >= 0) { const next = [...prev]; next[idx] = saved; return next; }
      return [...prev, saved];
    });
    setModalPair(undefined);
    if (merged) {
      setMergeToast("Similar question already existed — answer updated instead of creating a duplicate.");
      setTimeout(() => setMergeToast(null), 5000);
    }
  }

  async function handleDelete(id: string) {
    try {
      await api.profile.deleteQA(id);
      setPairs((prev) => prev.filter((p) => p.id !== id));
      setDeleteConfirm(null);
    } catch { /* silently ignore */ }
  }

  return (
    <>
      {modalPair !== undefined && (
        <QAModal pair={modalPair} onClose={() => setModalPair(undefined)} onSaved={handleSaved} />
      )}

      {/* AI-generated answers waiting for user review */}
      {!loading && reviewPairs.length > 0 && (
        <SectionCard
          title="Review AI-Saved Answers"
          description={`The AI auto-saved ${reviewPairs.length} answer${reviewPairs.length > 1 ? "s" : ""} while filling forms. Review and approve or delete each one.`}
        >
          <div className="md:hidden space-y-2.5">
            {reviewPairs.map((p) => (
              <div key={p.id} className="rounded-lg border border-amber-200 bg-amber-50/50 p-3 space-y-2 text-sm">
                <p className="font-medium text-gray-800 break-words">{p.question}</p>
                <p className="text-gray-600 break-words">{p.answer}</p>
                <div className="flex items-center gap-3 pt-1">
                  <button
                    onClick={() => handleApprove(p.id)}
                    disabled={approvingId === p.id}
                    className="text-xs text-green-700 border border-green-300 bg-green-50 hover:bg-green-100 rounded px-2.5 py-1 disabled:opacity-50"
                  >
                    {approvingId === p.id ? "…" : "Approve"}
                  </button>
                  {deleteConfirm === p.id ? (
                    <>
                      <button onClick={() => handleDelete(p.id)} className="text-xs text-red-600 hover:underline">Delete</button>
                      <button onClick={() => setDeleteConfirm(null)} className="text-xs text-gray-400 hover:underline">Cancel</button>
                    </>
                  ) : (
                    <button onClick={() => setDeleteConfirm(p.id)} className="text-xs text-gray-500 hover:text-red-600">Delete</button>
                  )}
                </div>
              </div>
            ))}
          </div>
          <div className="hidden md:block overflow-x-auto">
            <table className="w-full text-sm">
              <thead>
                <tr className="text-left border-b border-amber-100">
                  <th className="pb-2 font-medium text-gray-600 w-2/5">Question</th>
                  <th className="pb-2 font-medium text-gray-600">AI Answer</th>
                  <th className="pb-2 w-36"></th>
                </tr>
              </thead>
              <tbody className="divide-y divide-amber-50">
                {reviewPairs.map((p) => (
                  <tr key={p.id} className="bg-amber-50/50">
                    <td className="py-2.5 pr-4 text-gray-700 align-top">{p.question}</td>
                    <td className="py-2.5 pr-4 text-gray-600 align-top">{p.answer}</td>
                    <td className="py-2.5 align-top" onClick={(e) => e.stopPropagation()}>
                      <span className="flex items-center gap-2">
                        <button
                          onClick={() => handleApprove(p.id)}
                          disabled={approvingId === p.id}
                          className="text-xs text-green-700 border border-green-300 bg-green-50 hover:bg-green-100 rounded px-2 py-0.5 disabled:opacity-50"
                        >
                          {approvingId === p.id ? "…" : "Approve"}
                        </button>
                        {deleteConfirm === p.id ? (
                          <>
                            <button onClick={() => handleDelete(p.id)} className="text-xs text-red-600 hover:underline">Delete</button>
                            <button onClick={() => setDeleteConfirm(null)} className="text-xs text-gray-400 hover:underline">Cancel</button>
                          </>
                        ) : (
                          <button onClick={() => setDeleteConfirm(p.id)} className="text-xs text-gray-400 hover:text-red-500">Delete</button>
                        )}
                      </span>
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </SectionCard>
      )}

      <SectionCard
        title="Q&A Knowledge Base"
        description="Saved answers used automatically when filling forms. Click any row to edit."
        action={<Button size="sm" onClick={() => setModalPair(null)}>+ Add Pair</Button>}
      >
        {mergeToast && (
          <div className="mb-3 text-sm bg-amber-50 border border-amber-200 text-amber-800 px-3 py-2 rounded">
            {mergeToast}
          </div>
        )}

        {loading ? (
          <p className="text-sm text-gray-400">Loading...</p>
        ) : trustedPairs.length === 0 ? (
          <p className="text-sm text-gray-400 italic">
            No approved Q&amp;A pairs yet. Add common questions like notice period and salary expectations.
            The AI also auto-saves answers it discovers while filling forms — approve them above.
          </p>
        ) : (
          <>
            <div className="md:hidden space-y-2.5">
              {trustedPairs.map((p) => (
                <div
                  key={p.id}
                  onClick={() => deleteConfirm !== p.id && setModalPair(p)}
                  className="rounded-lg border border-gray-200 bg-white p-3 space-y-1.5 text-sm cursor-pointer active:bg-gray-50"
                >
                  <div className="flex items-start justify-between gap-2">
                    <p className="font-medium text-gray-800 break-words min-w-0">{p.question}</p>
                    <span className={`shrink-0 text-xs px-1.5 py-0.5 rounded ${
                      p.category === "auto"
                        ? "bg-purple-100 text-purple-700"
                        : p.category === "user"
                        ? "bg-blue-50 text-blue-600"
                        : "text-gray-400"
                    }`}>
                      {p.category ?? "—"}
                    </span>
                  </div>
                  <p className="text-gray-600 break-words">{p.answer}</p>
                  <div className="pt-1 flex justify-end" onClick={(e) => e.stopPropagation()}>
                    {deleteConfirm === p.id ? (
                      <span className="flex items-center gap-2 text-xs">
                        <button onClick={() => handleDelete(p.id)} className="text-red-600 hover:underline">Delete</button>
                        <button onClick={() => setDeleteConfirm(null)} className="text-gray-400 hover:underline">Cancel</button>
                      </span>
                    ) : (
                      <button onClick={() => setDeleteConfirm(p.id)} className="text-xs text-gray-400 hover:text-red-500">
                        Delete
                      </button>
                    )}
                  </div>
                </div>
              ))}
            </div>
            <div className="hidden md:block overflow-x-auto">
              <table className="w-full text-sm">
                <thead>
                  <tr className="text-left border-b border-gray-100">
                    <th className="pb-2 font-medium text-gray-600 w-2/5">Question</th>
                    <th className="pb-2 font-medium text-gray-600">Answer</th>
                    <th className="pb-2 font-medium text-gray-600 w-24">Category</th>
                    <th className="pb-2 w-16"></th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-gray-50">
                  {trustedPairs.map((p) => (
                    <tr key={p.id} className="hover:bg-blue-50 cursor-pointer"
                      onClick={() => deleteConfirm !== p.id && setModalPair(p)}
                      title="Click to edit">
                      <td className="py-2.5 pr-4 text-gray-700 align-top">{p.question}</td>
                      <td className="py-2.5 pr-4 text-gray-600 align-top">{p.answer}</td>
                      <td className="py-2.5 pr-4 align-top">
                        <span className={`text-xs px-1.5 py-0.5 rounded ${
                          p.category === "auto"
                            ? "bg-purple-100 text-purple-700"
                            : p.category === "user"
                            ? "bg-blue-50 text-blue-600"
                            : "text-gray-400"
                        }`}>
                          {p.category ?? "—"}
                        </span>
                      </td>
                      <td className="py-2.5 align-top" onClick={(e) => e.stopPropagation()}>
                        {deleteConfirm === p.id ? (
                          <span className="flex items-center gap-1.5 text-xs">
                            <button onClick={() => handleDelete(p.id)} className="text-red-600 hover:underline">Delete</button>
                            <button onClick={() => setDeleteConfirm(null)} className="text-gray-400 hover:underline">Cancel</button>
                          </span>
                        ) : (
                          <button onClick={() => setDeleteConfirm(p.id)}
                            className="text-xs text-gray-300 hover:text-red-500 px-1" title="Delete">
                            x
                          </button>
                        )}
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          </>
        )}
      </SectionCard>
    </>
  );
}

// ─── Saved Resumes & Ranking Mode Section ──────────────────────────────────────

function SavedResumesSection({
  resumeMode,
  onModeChange,
}: {
  resumeMode: "auto_select" | "fixed";
  onModeChange: (mode: "auto_select" | "fixed") => void;
}) {
  const [resumes, setResumes] = useState<SavedResume[]>([]);
  const [label, setLabel] = useState("");
  const [targetRole, setTargetRole] = useState("");
  const [resumeText, setResumeText] = useState("");
  const [pdfFile, setPdfFile] = useState<File | null>(null);
  const [isDefault, setIsDefault] = useState(false);
  const [saving, setSaving] = useState(false);
  const [modeSaving, setModeSaving] = useState(false);
  const [error, setError] = useState("");

  const [testTitle, setTestTitle] = useState("");
  const [testDesc, setTestDesc] = useState("");
  const [rankPreview, setRankPreview] = useState<ResumeRankPreviewResponse | null>(null);
  const [savedPdfUrl, setSavedPdfUrl] = useState<string | null>(null);
  const [savedPdfLabel, setSavedPdfLabel] = useState<string>("");

  async function handleViewSavedPdf(r: SavedResume) {
    setError("");
    try {
      const blob = await api.profile.fetchSavedResumePdfBlob(r.id);
      const nextUrl = URL.createObjectURL(blob);
      setSavedPdfUrl((prev) => {
        if (prev) URL.revokeObjectURL(prev);
        return nextUrl;
      });
      setSavedPdfLabel(r.label);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Could not load resume PDF.");
    }
  }
  const [ranking, setRanking] = useState(false);

  const loadResumes = useCallback(() => {
    api.profile.listResumes().then(setResumes).catch(() => {});
  }, []);

  useEffect(loadResumes, [loadResumes]);

  async function handleModeSwitch(nextMode: "auto_select" | "fixed") {
    setModeSaving(true);
    setError("");
    try {
      await api.profile.update({ resume_mode: nextMode });
      onModeChange(nextMode);
    } catch (e) {
      setError(e instanceof Error ? e.message : "Failed to update resume mode.");
    } finally {
      setModeSaving(false);
    }
  }

  async function handleAddResume(e: React.FormEvent) {
    e.preventDefault();
    if (!label.trim()) {
      setError("Enter a label such as 'Python Developer'.");
      return;
    }
    setSaving(true);
    setError("");
    try {
      if (pdfFile) {
        await api.profile.uploadSavedResume({
          label: label.trim(),
          target_role: targetRole.trim() || undefined,
          is_default: isDefault,
          file: pdfFile,
        });
      } else {
        if (resumeText.trim().length < 50) {
          setError("Paste at least 50 characters of resume text or choose a PDF.");
          setSaving(false);
          return;
        }
        await api.profile.createResume({
          label: label.trim(),
          target_role: targetRole.trim() || undefined,
          resume_text: resumeText.trim(),
          is_default: isDefault,
        });
      }
      setLabel("");
      setTargetRole("");
      setResumeText("");
      setPdfFile(null);
      setIsDefault(false);
      loadResumes();
    } catch (e) {
      setError(e instanceof Error ? e.message : "Failed to save resume.");
    } finally {
      setSaving(false);
    }
  }

  async function handleSetDefault(id: string) {
    await api.profile.updateResume(id, { is_default: true });
    loadResumes();
  }

  async function handleDelete(id: string) {
    await api.profile.deleteResume(id);
    loadResumes();
  }

  async function handleTestRanking(e: React.FormEvent) {
    e.preventDefault();
    setRanking(true);
    setError("");
    try {
      const res = await api.profile.rankResumes(testTitle, testDesc);
      setRankPreview(res);
    } catch (e) {
      setError(e instanceof Error ? e.message : "Failed to rank resumes.");
    } finally {
      setRanking(false);
    }
  }

  return (
    <SectionCard title="Role-Specific Resumes & Selection Mode">
      <div className="mb-5 rounded-control border border-gray-200 bg-gray-50 p-4">
        <div className="flex flex-wrap items-center justify-between gap-3">
          <div>
            <p className="text-sm font-semibold text-gray-900">Resume Selection Mode</p>
            <p className="text-xs text-gray-500">
              Resumes are never rewritten per apply — choose whether to auto-rank your saved resumes per job or always use your default resume.
            </p>
          </div>
          <div className="inline-flex rounded-lg border border-gray-200 bg-white p-1">
            <button
              type="button"
              disabled={modeSaving}
              onClick={() => handleModeSwitch("auto_select")}
              className={`rounded-md px-3 py-1.5 text-xs font-medium transition-colors ${
                resumeMode === "auto_select"
                  ? "bg-blue-600 text-white"
                  : "text-gray-600 hover:text-gray-900"
              }`}
            >
              Auto-rank by Job
            </button>
            <button
              type="button"
              disabled={modeSaving}
              onClick={() => handleModeSwitch("fixed")}
              className={`rounded-md px-3 py-1.5 text-xs font-medium transition-colors ${
                resumeMode === "fixed"
                  ? "bg-blue-600 text-white"
                  : "text-gray-600 hover:text-gray-900"
              }`}
            >
              Fixed Default
            </button>
          </div>
        </div>
      </div>

      <AlertMessage msg={error ? { type: "err", text: error } : null} className="mb-3" />

      {resumes.length > 0 && (
        <div className="mb-5 space-y-2">
          {resumes.map((r) => (
            <div
              key={r.id}
              className="flex flex-wrap items-center justify-between gap-3 rounded-lg border border-gray-200 px-3.5 py-2.5 text-sm"
            >
              <div>
                <div className="flex items-center gap-2">
                  <span className="font-medium text-gray-900">{r.label}</span>
                  {r.is_default && (
                    <span className="rounded-full bg-blue-50 px-2 py-0.5 text-[11px] font-medium text-blue-700">
                      Default
                    </span>
                  )}
                  {r.target_role && (
                    <span className="rounded-full bg-gray-100 px-2 py-0.5 text-[11px] text-gray-600">
                      {r.target_role}
                    </span>
                  )}
                </div>
                <p className="text-xs text-gray-400">{r.char_count} characters</p>
              </div>
              <div className="flex items-center gap-3 text-xs">
                <button
                  type="button"
                  onClick={() => handleViewSavedPdf(r)}
                  className="font-medium text-indigo-600 hover:underline"
                >
                  View PDF
                </button>
                {!r.is_default && (
                  <button
                    type="button"
                    onClick={() => handleSetDefault(r.id)}
                    className="font-medium text-blue-600 hover:underline"
                  >
                    Set Default
                  </button>
                )}
                <button
                  type="button"
                  onClick={() => handleDelete(r.id)}
                  className="font-medium text-red-500 hover:underline"
                >
                  Delete
                </button>
              </div>
            </div>
          ))}
        </div>
      )}

      {savedPdfUrl && (
        <div className="mb-5 border border-gray-200 rounded-control overflow-hidden bg-gray-50">
          <div className="flex items-center justify-between px-3 py-2 bg-white border-b border-gray-200 text-xs">
            <span className="font-semibold text-gray-700">{savedPdfLabel} — PDF</span>
            <div className="flex items-center gap-3">
              <a href={savedPdfUrl} target="_blank" rel="noopener noreferrer" className="text-indigo-600 hover:underline font-medium">
                Open in New Tab
              </a>
              <a href={savedPdfUrl} download={`${savedPdfLabel || "resume"}.pdf`} className="text-indigo-600 hover:underline font-medium">
                Download
              </a>
              <button
                type="button"
                onClick={() => {
                  URL.revokeObjectURL(savedPdfUrl);
                  setSavedPdfUrl(null);
                }}
                className="text-gray-400 hover:text-gray-700 font-semibold"
              >
                Close ✕
              </button>
            </div>
          </div>
          <iframe src={savedPdfUrl} title="Saved Resume PDF" className="w-full h-[520px] bg-white" />
        </div>
      )}

      <form onSubmit={handleAddResume} className="space-y-3 border-t border-gray-100 pt-4">
        <p className="text-xs font-semibold text-gray-500">
          Add Saved Resume (e.g. Python Developer)
        </p>
        <div className="grid grid-cols-1 gap-3 sm:grid-cols-2">
          <input
            type="text"
            value={label}
            onChange={(e) => setLabel(e.target.value)}
            placeholder="Label (e.g. Python Developer)"
            className="rounded-lg border border-gray-200 px-3 py-2 text-sm"
          />
          <input
            type="text"
            value={targetRole}
            onChange={(e) => setTargetRole(e.target.value)}
            placeholder="Target role keywords (optional)"
            className="rounded-lg border border-gray-200 px-3 py-2 text-sm"
          />
        </div>
        <div className="flex flex-wrap items-center gap-3 text-xs text-gray-600">
          <input
            type="file"
            accept=".pdf,application/pdf"
            onChange={(e) => setPdfFile(e.target.files?.[0] ?? null)}
            className="w-full max-w-full text-xs text-gray-600 file:mr-3 file:rounded-lg file:border-0 file:bg-fern-soft file:px-3 file:py-1.5 file:text-xs file:font-medium file:text-fern hover:file:bg-fern-soft/80"
          />
          <label className="flex items-center gap-1.5">
            <input
              type="checkbox"
              checked={isDefault}
              onChange={(e) => setIsDefault(e.target.checked)}
            />
            Set as default resume
          </label>
        </div>
        {!pdfFile && (
          <textarea
            rows={4}
            value={resumeText}
            onChange={(e) => setResumeText(e.target.value)}
            placeholder="Or paste resume text here (min 50 characters)..."
            className="w-full rounded-lg border border-gray-200 px-3 py-2 text-sm"
          />
        )}
        <Button type="submit" disabled={saving}>
          {saving ? "Saving..." : "Save Resume to List"}
        </Button>
      </form>

      {resumes.length > 0 && (
        <form onSubmit={handleTestRanking} className="mt-5 space-y-2 border-t border-gray-100 pt-4">
          <p className="text-xs font-semibold text-gray-500">
            Preview Internal Ranking for a Job
          </p>
          <input
            type="text"
            value={testTitle}
            onChange={(e) => setTestTitle(e.target.value)}
            placeholder="Job Title (e.g. Senior Python Developer)"
            className="w-full rounded-lg border border-gray-200 px-3 py-1.5 text-sm"
          />
          <textarea
            rows={2}
            value={testDesc}
            onChange={(e) => setTestDesc(e.target.value)}
            placeholder="Paste job description..."
            className="w-full rounded-lg border border-gray-200 px-3 py-1.5 text-sm"
          />
          <Button type="submit" disabled={ranking}>
            {ranking ? "Ranking..." : "Test Resume Ranking"}
          </Button>
          {rankPreview && (
            <div className="mt-2 rounded-lg bg-blue-50 p-3 text-xs text-blue-900 space-y-1">
              <p className="font-semibold">{rankPreview.reason}</p>
              {rankPreview.ranked.map((item, idx) => (
                <p key={item.id}>
                  #{idx + 1} {item.label}: score {item.score} ({item.reason})
                </p>
              ))}
            </div>
          )}
        </form>
      )}
    </SectionCard>
  );
}

// ─── Page ─────────────────────────────────────────────────────────────────────

export default function ProfilePage() {
  const [parsedResult, setParsedResult] = useState<ResumeUploadResult | null>(null);
  const [pendingSuggestions, setPendingSuggestions] = useState<Partial<UserProfile> | null>(null);
  const [resumeMode, setResumeMode] = useState<"auto_select" | "fixed">("auto_select");

  return (
    <div>
      <h1 className="text-2xl font-bold mb-1">Profile</h1>
      <p className="text-gray-500 mb-6">
        Manage your resume and saved answers for job applications.
      </p>

      {parsedResult && (
        <ParsedFieldsBanner
          parsed={parsedResult.parsed_fields}
          suggestions={parsedResult.profile_suggestions}
          searchConfig={parsedResult.search_config}
          onApply={(suggestions) => { setPendingSuggestions(suggestions); setParsedResult(null); }}
          onDismiss={() => setParsedResult(null)}
        />
      )}

      <PersonalInfo
        onProfileLoaded={(p) => setResumeMode(p.resume_mode === "fixed" ? "fixed" : "auto_select")}
        pendingSuggestions={pendingSuggestions}
        onSuggestionsApplied={() => setPendingSuggestions(null)}
      />
      <ResumeSection onParsed={setParsedResult} />
      <SavedResumesSection resumeMode={resumeMode} onModeChange={setResumeMode} />
      <EmbeddingManagement />
      <QASection />
    </div>
  );
}
