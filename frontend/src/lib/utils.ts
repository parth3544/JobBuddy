// ─── Date formatting ──────────────────────────────────────────────────────────

// Backend serializes datetimes without a timezone suffix (Python datetime.utcnow()
// produces "2026-06-04T12:30:00" not "2026-06-04T12:30:00Z"). Browsers treat a
// bare ISO string as local time, so we append "Z" to force UTC interpretation.
function _toUtc(iso: string): Date {
  if (!iso) return new Date(NaN);
  return new Date(iso.endsWith("Z") || iso.includes("+") ? iso : iso + "Z");
}

export function toUtcMs(iso: string): number {
  return _toUtc(iso).getTime();
}

export function formatDate(iso: string, includeYear = false): string {
  return _toUtc(iso).toLocaleDateString("en-US", {
    month: "short",
    day: "numeric",
    ...(includeYear ? { year: "numeric" } : { hour: "2-digit", minute: "2-digit" }),
  });
}

// ─── Job level detection ──────────────────────────────────────────────────────

function _experienceToLevel(exp?: string | null): string {
  if (!exp) return "other";
  const lower = exp.toLowerCase();
  if (/\b(intern|internship|trainee|apprentice)\b/.test(lower)) return "intern";
  if (/\b(fresher|entry[- ]?level|new\s+grad|graduate|junior|jr\.?|associate)\b/.test(lower)) return "junior";
  if (/\b(mid[- ]?senior|mid[- ]?level)\b/.test(lower)) return "mid";
  if (/\b(director|vp|vice president|chief|head of)\b/.test(lower)) return "director";
  if (/\b(principal|staff|distinguished)\b/.test(lower)) return "principal";
  if (/\b(lead)\b/.test(lower)) return "lead";
  if (/\b(senior|sr\.?)\b/.test(lower)) return "senior";
  const m = exp.match(/(\d+)\s*[-–]\s*(\d+)/);
  if (m) {
    const mid = (parseInt(m[1]) + parseInt(m[2])) / 2;
    if (mid <= 1) return "intern";
    if (mid <= 3) return "junior";
    if (mid <= 6) return "mid";
    if (mid <= 10) return "senior";
    return "lead";
  }
  const m2 = exp.match(/(\d+)/);
  if (m2) {
    const yr = parseInt(m2[1]);
    if (yr === 0) return "intern";
    if (yr <= 2) return "junior";
    if (yr <= 5) return "mid";
    if (yr <= 10) return "senior";
    return "lead";
  }
  return "other";
}

export function detectLevel(title?: string | null, experience?: string | null): string {
  // Experience range is more reliable than title keywords — prefer it when available
  if (experience) {
    const fromExp = _experienceToLevel(experience);
    if (fromExp !== "other") return fromExp;
  }
  if (!title) return "other";
  // "Member of Technical Staff" — "staff" is part of the role name, not a
  // seniority signal (mirrors backend detect_level). Normalise to "mts".
  const t = title.toLowerCase().replace(/\bmember of (?:the )?technical staff\b/g, "mts");
  if (/\b(intern|internship|trainee|apprentice)\b/.test(t)) return "intern";
  if (/\b(vp|vice president|director|head of|chief)\b/.test(t)) return "director";
  if (/\b(principal|distinguished|fellow|staff)\b/.test(t)) return "principal";
  if (/\bmts[\s-]*([1-9])\b/.test(t)) {
    const n = Number(RegExp.$1);
    return n >= 3 ? "senior" : n === 2 ? "mid" : "junior";
  }
  if (/\blead\b(?! gen)/.test(t)) return "lead";
  if (/\b(manager|mgr)\b/.test(t)) return "manager";
  if (/\b(senior|sr\.?|sr )\b/.test(t)) return "senior";
  if (/\b(junior|jr\.?|jr |associate|entry.?level|graduate|fresher|new grad)\b/.test(t)) return "junior";
  // No explicit seniority word — don't assume mid-level; show as unspecified
  return "other";
}

export const LEVEL_LABELS: Record<string, string> = {
  intern: "Intern",
  junior: "Junior",
  mid: "Mid-level",
  senior: "Senior",
  lead: "Lead",
  principal: "Principal",
  director: "Director+",
  manager: "Manager",
  other: "Unspecified",
};

export const LEVEL_COLORS: Record<string, string> = {
  intern: "bg-purple-100 text-purple-700",
  junior: "bg-green-100 text-green-700",
  mid: "bg-blue-100 text-blue-700",
  senior: "bg-orange-100 text-orange-700",
  lead: "bg-amber-100 text-amber-700",
  principal: "bg-red-100 text-red-700",
  director: "bg-red-200 text-red-800",
  manager: "bg-gray-200 text-gray-700",
  other: "bg-gray-100 text-gray-500",
};

// ─── Job source labels ────────────────────────────────────────────────────────

export const SOURCE_LABELS: Record<string, string> = {
  linkedin: "LinkedIn",
  internshala: "Internshala",
  indeed: "Indeed",
  naukri: "Naukri",
  acciojobs: "AccioJobs",
  wellfound: "Wellfound",
  ycombinator: "Y Combinator",
  remoteok: "RemoteOK",
  himalayas: "Himalayas",
  career_page: "Career Page",
  extension: "Extension",
  manual: "Manual",
  google: "Google Jobs",
  linkedin_post: "LinkedIn Post",
  linkedin_profile: "LinkedIn Profile",
  google_form: "Google Form",
  youtube: "YouTube",
};

// ─── Match verdict ─────────────────────────────────────────────────────────────

export const VERDICT_STYLE: Record<string, string> = {
  apply: "bg-green-100 text-green-800 border-green-300",
  maybe: "bg-yellow-100 text-yellow-800 border-yellow-300",
  skip: "bg-red-100 text-red-700 border-red-300",
};

export const VERDICT_LABEL: Record<string, string> = {
  apply: "✓ Apply",
  maybe: "~ Maybe",
  skip: "✗ Skip",
};
