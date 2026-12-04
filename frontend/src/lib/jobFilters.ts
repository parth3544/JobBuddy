import { QueuedJobItem } from "@/lib/api";
import { detectLevel, toUtcMs } from "@/lib/utils";

/**
 * Pure domain module for filtering and sorting queued jobs.
 *
 * Hides level-mapping, job-type inference, city normalization, salary parsing,
 * and keyword-overlap scoring behind a small, testable interface.
 */

export const CONFIG_LEVEL_MAP: Record<string, string[]> = {
  entry:  ["intern", "junior"],
  junior: ["junior", "intern"],
  mid:    ["mid"],
  senior: ["senior"],
  lead:   ["lead", "principal", "director", "manager"],
};

export type SortMode = "newest" | "score" | "salary";
export type ViewedFilterMode = "all" | "new" | "seen";

export interface JobFilterCriteria {
  searchQuery: string;
  sourceFilter: string;
  levelFilter: string;
  locationFilter: string;
  verdictFilter: string;
  viewedFilter: ViewedFilterMode;
  configLevels: string[];
  configJobTypes: string[];
  configLocation?: string | null;
  configRemoteOnly?: boolean;
}

function cleanLocationSegment(text: string): string {
  return text
    .toLowerCase()
    .replace(/\b(area|metropolitan|urban|city|district|region|division)\b/g, " ")
    .replace(/[^\w\s]/g, " ")
    .replace(/\s+/g, " ")
    .trim();
}

function extractLocationTokens(loc: string): string[] {
  return loc
    .split(/[,/|;·]+/)
    .map(cleanLocationSegment)
    .filter(Boolean);
}

function levenshteinRatio(a: string, b: string): number {
  if (a === b) return 1;
  if (a.length < 4 || b.length < 4) return 0;
  const dp = Array.from({ length: a.length + 1 }, () => new Array<number>(b.length + 1).fill(0));
  for (let i = 0; i <= a.length; i++) dp[i][0] = i;
  for (let j = 0; j <= b.length; j++) dp[0][j] = j;
  for (let i = 1; i <= a.length; i++) {
    for (let j = 1; j <= b.length; j++) {
      const cost = a[i - 1] === b[j - 1] ? 0 : 1;
      dp[i][j] = Math.min(dp[i - 1][j] + 1, dp[i][j - 1] + 1, dp[i - 1][j - 1] + cost);
      if (i > 1 && j > 1 && a[i - 1] === b[j - 2] && a[i - 2] === b[j - 1]) {
        dp[i][j] = Math.min(dp[i][j], dp[i - 2][j - 2] + 1);
      }
    }
  }
  const maxLen = Math.max(a.length, b.length);
  return 1 - dp[a.length][b.length] / maxLen;
}

export function splitConfigLocations(cfgLocation: string | null | undefined): string[] {
  const raw = (cfgLocation ?? "").trim();
  if (!raw) return [];
  return raw
    .split(/[;|•●]+/)
    .map((s) => s.trim())
    .filter(Boolean);
}

/**
 * Pure client-side fallback for location filtering (no static city lists).
 * Full dynamic geographic/metro matching runs server-side via Nominatim in location_matcher.py.
 */
export function locationMatchesConfig(
  jobLocation: string | null | undefined,
  cfgLocation: string | null | undefined,
  remoteOnly = false,
): boolean {
  const loc = (jobLocation ?? "").trim();
  const cfgTargets = splitConfigLocations(cfgLocation);
  const isRemoteJob = /\b(remote|work\s+from\s+home|wfh|anywhere)\b/i.test(loc);

  if (remoteOnly) return Boolean(loc) && isRemoteJob;
  if (cfgTargets.length === 0 || !loc || isRemoteJob) return true;

  const jobTokens = extractLocationTokens(loc);
  for (const target of cfgTargets) {
    const cfgTokens = extractLocationTokens(target);
    for (const ct of cfgTokens) {
      for (const jt of jobTokens) {
        if (ct === jt || levenshteinRatio(ct, jt) >= 0.8) return true;
      }
    }
  }
  return false;
}

export function wordMatchScore(title: string | null, keywords: string[]): number {
  if (!title || !keywords.length) return 0;
  const t = title.toLowerCase();
  return keywords.filter((kw) => t.includes(kw.toLowerCase())).length / keywords.length;
}

export function detectJobType(title?: string | null): string {
  if (!title) return "full-time";
  const t = title.toLowerCase();
  if (/\b(intern|internship|trainee|apprentice)\b/.test(t)) return "internship";
  if (/\b(contract|contractor|freelance)\b/.test(t)) return "contract";
  if (/\b(part.?time)\b/.test(t)) return "part-time";
  return "full-time";
}

/** Derive primary city from a location string: "Noida, Uttar Pradesh" → "Noida". */
export function primaryCity(loc: string | null): string {
  if (!loc) return "";
  if (/remote/i.test(loc)) return "Remote";
  return loc.split(",")[0].trim();
}

export function parseSalaryNum(sal: string | null): number {
  if (!sal || /not\s+disclosed|n\.?a\.?|confidential/i.test(sal)) return -1;
  const m = sal.replace(/,/g, "").match(/[\d.]+/);
  if (!m) return -1;
  let n = parseFloat(m[0]);
  if (/lpa/i.test(sal)) n = n * 1000;
  return n;
}

export function filterAvailableJobs(
  jobs: QueuedJobItem[],
  criteria: JobFilterCriteria,
  viewedIds: Set<string>,
): QueuedJobItem[] {
  const allowedByConfig: Set<string> | null =
    criteria.configLevels.length > 0
      ? new Set(criteria.configLevels.flatMap((l) => CONFIG_LEVEL_MAP[l] ?? [l]))
      : null;

  const q = criteria.searchQuery.toLowerCase();

  return jobs.filter((job) => {
    const level = job.job_level ?? detectLevel(job.job_title, job.experience_years);
    if (
      criteria.levelFilter === "__config__" &&
      allowedByConfig &&
      level !== "other" &&
      !allowedByConfig.has(level)
    ) {
      return false;
    }

    const jt = job.job_type ?? detectJobType(job.job_title);
    if (criteria.configJobTypes.length > 0 && !criteria.configJobTypes.includes(jt)) {
      return false;
    }

    if (criteria.levelFilter !== "__config__" && criteria.levelFilter && level !== criteria.levelFilter) {
      return false;
    }
    if (!locationMatchesConfig(job.location, criteria.configLocation, criteria.configRemoteOnly)) {
      return false;
    }
    if (criteria.sourceFilter && (job.source ?? "") !== criteria.sourceFilter) return false;
    if (criteria.locationFilter && primaryCity(job.location) !== criteria.locationFilter) return false;
    if (criteria.verdictFilter && job.match_verdict !== criteria.verdictFilter) return false;
    if (criteria.viewedFilter === "new" && viewedIds.has(job.id)) return false;
    if (criteria.viewedFilter === "seen" && !viewedIds.has(job.id)) return false;

    if (
      q &&
      !(
        (job.job_title ?? "").toLowerCase().includes(q) ||
        (job.company_name ?? "").toLowerCase().includes(q) ||
        (job.location ?? "").toLowerCase().includes(q)
      )
    ) {
      return false;
    }
    return true;
  });
}

export function sortAvailableJobs(
  jobs: QueuedJobItem[],
  sortBy: SortMode,
  configKeywords: string[],
): QueuedJobItem[] {
  return [...jobs].sort((a, b) => {
    if (sortBy === "salary") {
      const aS = parseSalaryNum(a.salary_text);
      const bS = parseSalaryNum(b.salary_text);
      if (aS < 0 && bS < 0) return 0;
      if (aS < 0) return 1;
      if (bS < 0) return -1;
      return bS - aS;
    }
    if (sortBy === "score") {
      const aScore = a.match_score ?? -wordMatchScore(a.job_title, configKeywords) * 4;
      const bScore = b.match_score ?? -wordMatchScore(b.job_title, configKeywords) * 4;
      return bScore - aScore;
    }
    const aMs = toUtcMs(a.queued_at);
    const bMs = toUtcMs(b.queued_at);
    if (!aMs && !bMs) return 0;
    if (!aMs) return 1;
    if (!bMs) return -1;
    return bMs - aMs;
  });
}

export function toggleInList<T>(list: T[], item: T): T[] {
  return list.includes(item) ? list.filter((x) => x !== item) : [...list, item];
}
