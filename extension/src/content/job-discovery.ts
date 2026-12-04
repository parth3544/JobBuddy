/**
 * Job Discovery Content Script
 *
 * Runs on Internshala, Naukri, and Indeed job listing pages.
 * Scrapes visible job cards and injects a floating "Queue N jobs" button
 * so the user can send them to the auto-pilot queue with one click.
 *
 * Uses aggressive text/attribute-based selectors so it survives DOM churn.
 */

import type { ExtensionMessage } from "../types";

// ─── Platform detection ───────────────────────────────────────────────────────

type DiscoveryPlatform = "internshala" | "naukri" | "indeed" | "acciojobs" | "linkedin_profile" | "unknown";

function detectPlatform(): DiscoveryPlatform {
  const host = window.location.hostname.toLowerCase();
  const path = window.location.pathname.toLowerCase();
  if (host.includes("internshala.com")) return "internshala";
  if (host.includes("naukri.com")) return "naukri";
  if (host.includes("indeed.com")) return "indeed";
  if (host.includes("acciojob.com") || host.includes("acciojobs.in")) return "acciojobs";
  // LinkedIn profile activity pages — /in/username/recent-activity/all/
  if (host.includes("linkedin.com") && path.includes("/in/") && path.includes("activity")) return "linkedin_profile";
  return "unknown";
}

// ─── Job card scrapers ────────────────────────────────────────────────────────

interface DiscoveredJob {
  jobUrl: string;
  jobTitle?: string;
  companyName?: string;
  location?: string;
  easyApply: boolean;
  source: string;
}

function scrapeInternshala(): DiscoveredJob[] {
  const jobs: DiscoveredJob[] = [];
  const seen = new Set<string>();

  // Card containers — try multiple generations of their UI
  const containers = document.querySelectorAll<HTMLElement>(
    ".individual_internship, .individual_jobs, " +
    "[class*='internship-list-item'], [class*='job-list-item'], " +
    ".internship_meta, .job_meta"
  );

  for (const card of Array.from(containers)) {
    // Title link — href is the detail page URL
    const link = card.querySelector<HTMLAnchorElement>(
      ".profile a[href], .job-internship-name a[href], " +
      "h3 a[href], h2 a[href], a[class*='title'][href], a[href*='/detail/']"
    );
    if (!link?.href || seen.has(link.href)) continue;
    seen.add(link.href);

    const company =
      card.querySelector(".company-name, [class*='company'], [class*='employer']")
        ?.textContent?.trim();
    const location =
      card.querySelector(".location-name, [class*='location']")
        ?.textContent?.trim();

    const applyBtn = card.querySelector<HTMLElement>(
      "input[value*='Apply' i], button[class*='apply' i], a[class*='apply' i]"
    );
    const isEasyApply =
      (applyBtn?.textContent ?? "").toLowerCase().includes("easy apply") ||
      (applyBtn as HTMLInputElement)?.value?.toLowerCase().includes("easy apply") ||
      false;

    jobs.push({
      jobUrl: link.href,
      jobTitle: link.textContent?.trim(),
      companyName: company,
      location,
      easyApply: isEasyApply,
      source: "internshala",
    });
  }

  // Fallback: any /detail/ link if no containers matched
  if (jobs.length === 0) {
    document.querySelectorAll<HTMLAnchorElement>("a[href*='/detail/']").forEach((a) => {
      if (seen.has(a.href)) return;
      seen.add(a.href);
      jobs.push({ jobUrl: a.href, jobTitle: a.textContent?.trim(), easyApply: false, source: "internshala" });
    });
  }

  return jobs;
}

function scrapeNaukri(): DiscoveredJob[] {
  const jobs: DiscoveredJob[] = [];
  const seen = new Set<string>();

  // Naukri uses several card wrapper generations
  const containers = document.querySelectorAll<HTMLElement>(
    "article.jobTuple, .cust-job-tuple, .srp-jobtuple-wrapper, " +
    "[class*='job-tuple'], [class*='JobCard'], [class*='jobCard'], " +
    "[data-job-id]"
  );

  for (const card of Array.from(containers)) {
    const link = card.querySelector<HTMLAnchorElement>(
      "a.title[href], a[class*='title'][href], h2 a[href], h3 a[href]"
    );
    if (!link?.href || seen.has(link.href)) continue;
    seen.add(link.href);

    const company =
      card.querySelector(".comp-name, [class*='company'], [class*='compName']")
        ?.textContent?.trim();
    const location =
      card.querySelector(".loc, [class*='location'], [class*='Location']")
        ?.textContent?.trim();

    jobs.push({
      jobUrl: link.href.startsWith("http") ? link.href : `https://www.naukri.com${link.href}`,
      jobTitle: link.textContent?.trim(),
      companyName: company,
      location,
      easyApply: false,
      source: "naukri",
    });
  }

  // Fallback: any naukri.com job detail link
  if (jobs.length === 0) {
    document.querySelectorAll<HTMLAnchorElement>(
      "a[href*='naukri.com/'][href*='-jobs-'], a[href*='/job-listings-']"
    ).forEach((a) => {
      if (seen.has(a.href)) return;
      seen.add(a.href);
      jobs.push({ jobUrl: a.href, jobTitle: a.textContent?.trim(), easyApply: false, source: "naukri" });
    });
  }

  return jobs;
}

function scrapeIndeed(): DiscoveredJob[] {
  const jobs: DiscoveredJob[] = [];
  const seen = new Set<string>();

  const containers = document.querySelectorAll<HTMLElement>(
    "div.job_seen_beacon, li[data-jk], [data-testid='job-result'], " +
    "[class*='jobCard'], [class*='JobCard'], .tapItem"
  );

  for (const card of Array.from(containers)) {
    const link = card.querySelector<HTMLAnchorElement>(
      "h2 a[href*='/viewjob'], h2 a[href*='/rc/clk'], " +
      "a[data-testid='job-title'], [class*='jobTitle'] a"
    );
    if (!link?.href || seen.has(link.href)) continue;
    seen.add(link.href);

    const company =
      card.querySelector(
        ".companyName, [data-testid='company-name'], [class*='company']"
      )?.textContent?.trim();
    const location =
      card.querySelector(
        ".companyLocation, [data-testid='text-location'], [class*='location']"
      )?.textContent?.trim();

    const indeedEasyApply =
      card.querySelector("[class*='EasyApply'], [aria-label*='Easy Apply' i], [class*='easyApply']") !== null ||
      card.textContent?.toLowerCase().includes("easily apply") ||
      false;

    const url = link.href.startsWith("/")
      ? `https://www.indeed.com${link.href}`
      : link.href;

    jobs.push({
      jobUrl: url,
      jobTitle: link.textContent?.trim(),
      companyName: company,
      location,
      easyApply: indeedEasyApply,
      source: "indeed",
    });
  }

  return jobs;
}

/**
 * AccioJobs placement portal (placement.acciojob.com).
 * URL: /jobs/?category=ON_CAMPUS&filter=ALL
 *
 * Each job drive card links to /jobs/?jobDriveId={uuid}
 * We scrape drive cards visible on the current listing page.
 */
function scrapeAccioJobs(): DiscoveredJob[] {
  const jobs: DiscoveredJob[] = [];
  const seen = new Set<string>();
  const base = "https://placement.acciojob.com";

  // Job drive cards — AccioJobs uses React, so we look for any card-like
  // container that holds a company name and a role/position.
  // Fallback: any link pointing to /jobs/?jobDriveId=
  const driveLinks = Array.from(
    document.querySelectorAll<HTMLAnchorElement>("a[href*='jobDriveId'], a[href*='/jobs/']")
  );

  for (const link of driveLinks) {
    const href = link.href || "";
    if (!href.includes("jobDriveId") && !href.includes("/jobs/")) continue;
    const url = href.startsWith("http") ? href : `${base}${href}`;
    if (seen.has(url)) continue;
    seen.add(url);

    // Try to find company/role from the card containing this link
    const card = link.closest<HTMLElement>("[class*='card'], [class*='Card'], [class*='job'], [class*='Job'], li, article, div[data-id]");
    const title = (
      card?.querySelector("[class*='role'], [class*='Role'], [class*='position'], h2, h3")?.textContent?.trim() ||
      link.textContent?.trim() ||
      ""
    );
    const company = card?.querySelector("[class*='company'], [class*='Company'], [class*='org'], [class*='Org']")?.textContent?.trim() || "";
    const location = card?.querySelector("[class*='location'], [class*='city']")?.textContent?.trim() || "Remote / On-campus";

    if (!title && !company) continue;
    jobs.push({
      jobUrl: url,
      jobTitle: title || company,
      companyName: company,
      location,
      easyApply: false,
      source: "acciojobs",
    });
  }

  return jobs;
}

// ── LinkedIn profile post scraper ─────────────────────────────────────────────

/** URL patterns that indicate a job application link inside a LinkedIn post */
const JOB_URL_RE = new RegExp(
  "https?://(" +
  "docs\\.google\\.com/forms/[^\\s\"'<>]+" +
  "|forms\\.google\\.com/[^\\s\"'<>]+" +
  "|boards\\.greenhouse\\.io/[^\\s\"'<>]+" +
  "|jobs\\.lever\\.co/[^\\s\"'<>]+" +
  "|jobs\\.ashbyhq\\.com/[^\\s\"'<>]+" +
  "|linkedin\\.com/jobs/view/[^\\s\"'<>]+" +
  "|[a-z0-9-]+\\.wd\\d+\\.myworkdayjobs\\.com/[^\\s\"'<>]+" +
  "|internshala\\.com/(?:internship|job)/[^\\s\"'<>]+" +
  ")",
  "gi"
);

const HIRING_WORDS = [
  "hiring", "we are hiring", "actively hiring", "referral", "google form",
  "fill this form", "apply here", "apply now", "job opening", "internship",
  "fresher", "off campus", "dm for", "opening at",
];

function scrapeLinkedInProfilePosts(): DiscoveredJob[] {
  const jobs: DiscoveredJob[] = [];
  const seen = new Set<string>();

  // Each post in the activity feed
  const posts = document.querySelectorAll<HTMLElement>(
    ".feed-shared-update-v2, " +
    "[data-urn*='activity'], " +
    ".occludable-update, " +
    ".profile-creator-shared-feed-update__container, " +
    "li.profile-creator-shared-feed-update"
  );

  for (const post of Array.from(posts)) {
    const text = post.innerText || post.textContent || "";
    const textLower = text.toLowerCase();

    // Skip posts without any hiring-related signal
    const hasHiringSignal = HIRING_WORDS.some((w) => textLower.includes(w));
    if (!hasHiringSignal) continue;

    // Extract explicit job URLs from post text and links
    const postHtml = post.innerHTML;
    const urlMatches = postHtml.match(JOB_URL_RE) ?? [];
    const anchors = Array.from(post.querySelectorAll<HTMLAnchorElement>("a[href]"))
      .map((a) => a.href)
      .filter((href) => href && !href.includes("linkedin.com/in/"));

    const candidateUrls = [...new Set([...urlMatches, ...anchors])];

    if (candidateUrls.length > 0) {
      for (const url of candidateUrls) {
        if (seen.has(url)) continue;
        seen.add(url);
        // Extract title hint from post text
        const titleMatch = textLower.match(
          /\b(software engineer|backend|frontend|full.?stack|sde|developer|intern|data\s+\w+|devops|qa)\b/
        );
        jobs.push({
          jobUrl: url,
          jobTitle: titleMatch ? titleMatch[0].replace(/\b\w/g, (c: string) => c.toUpperCase()) : "Job Opening (LinkedIn Post)",
          companyName: undefined,
          location: undefined,
          easyApply: url.includes("linkedin.com"),
          source: "linkedin_post",
        });
      }
    } else {
      // No direct URL — use the post's share URL as reference
      const postLink = post.querySelector<HTMLAnchorElement>("a[href*='/posts/'], a[href*='/activity/']");
      if (postLink && postLink.href && !seen.has(postLink.href)) {
        seen.add(postLink.href);
        const snippet = text.slice(0, 200).trim();
        jobs.push({
          jobUrl: postLink.href,
          jobTitle: "LinkedIn Post: " + snippet.slice(0, 60) + (snippet.length > 60 ? "…" : ""),
          companyName: undefined,
          location: undefined,
          easyApply: false,
          source: "linkedin_post",
        });
      }
    }
  }

  return jobs;
}

function scrapeJobs(platform: DiscoveryPlatform): DiscoveredJob[] {
  switch (platform) {
    case "internshala":      return scrapeInternshala();
    case "naukri":           return scrapeNaukri();
    case "indeed":           return scrapeIndeed();
    case "acciojobs":        return scrapeAccioJobs();
    case "linkedin_profile": return scrapeLinkedInProfilePosts();
    default:                 return [];
  }
}

// ─── Floating queue button ────────────────────────────────────────────────────

const BTN_ID = "ja-discover-btn";

function updateOrInjectButton(platform: DiscoveryPlatform): void {
  const jobs = scrapeJobs(platform);
  if (jobs.length === 0) {
    document.getElementById(BTN_ID)?.remove();
    return;
  }

  let btn = document.getElementById(BTN_ID) as HTMLButtonElement | null;
  if (!btn) {
    btn = document.createElement("button");
    btn.id = BTN_ID;
    btn.setAttribute("aria-label", "Queue discovered jobs for auto-apply");
    btn.style.cssText = [
      "position:fixed", "bottom:24px", "left:24px", "z-index:2147483647",
      "background:#0f766e", "color:#fff", "border:none", "border-radius:20px",
      "padding:8px 18px", "font-size:13px", "font-weight:600", "cursor:pointer",
      "box-shadow:0 2px 10px rgba(0,0,0,0.25)", "transition:background 0.15s",
    ].join(";");
    btn.onmouseenter = () => { (btn as HTMLButtonElement).style.background = "#0d9488"; };
    btn.onmouseleave = () => { (btn as HTMLButtonElement).style.background = "#0f766e"; };
    document.body.appendChild(btn);
  }

  btn.textContent = `Queue ${jobs.length} job${jobs.length > 1 ? "s" : ""}`;

  btn.onclick = async () => {
    btn!.textContent = "Queuing...";
    btn!.disabled = true;

    const message: ExtensionMessage = { type: "QUEUE_JOBS", jobs };
    chrome.runtime.sendMessage(message, (response: ExtensionMessage) => {
      if (response?.type === "QUEUE_JOBS_DONE") {
        btn!.textContent = `Queued ${response.added} (${response.skipped} skipped)`;
        setTimeout(() => {
          btn!.remove();
          setTimeout(() => updateOrInjectButton(platform), 1000);
        }, 3000);
      } else {
        btn!.textContent = "Error — retry";
        btn!.disabled = false;
      }
    });
  };
}

// ─── Init and scroll watch ────────────────────────────────────────────────────

function init(): void {
  const platform = detectPlatform();
  if (platform === "unknown") return;

  updateOrInjectButton(platform);

  // Re-scan after scroll (infinite scroll / lazy load)
  let scrollTimer: ReturnType<typeof setTimeout> | null = null;
  window.addEventListener("scroll", () => {
    if (scrollTimer) clearTimeout(scrollTimer);
    scrollTimer = setTimeout(() => updateOrInjectButton(platform), 800);
  }, { passive: true });

  // Re-scan on DOM changes (SPA navigation, dynamic card injection)
  let mutationTimer: ReturnType<typeof setTimeout> | null = null;
  new MutationObserver(() => {
    if (mutationTimer) clearTimeout(mutationTimer);
    mutationTimer = setTimeout(() => updateOrInjectButton(platform), 600);
  }).observe(document.body, { childList: true, subtree: true });
}

if (document.readyState === "loading") {
  document.addEventListener("DOMContentLoaded", init);
} else {
  init();
}
