"""
Smart Resume Tailor & Selector — adapts the user's resume to one job, honestly.

WHAT "TAILORED" MEANS HERE
  1. Keyword-driven: the job's skills (title + description + the user's search
     keywords) decide the order of the Skills section and of the bullets in each
     role / project, so the matching experience is read first.
  2. Trimmed: the Skills section keeps the skills this job asks for, plus a small
     budget of other technical skills. Soft-skill filler ("teamwork", "MS Office")
     and long unrelated skill dumps are removed. Removing is allowed; adding is not.
  3. In the user's template: when the user uploaded an Overleaf .tex file, the
     result is that same file — same preamble, macros and sections — with only the
     content edited (skills order, bullet order, wording).
  4. Not AI-sounding: a deterministic scrubber removes stock AI phrasing
     (AI_CLICHES), first person, em-dash chains and repeated bullet openings.

TRUTHFULNESS GUARD (always runs, LLM or not)
  enforce_source_facts() compares the output with the source resume. A line that
  introduces a technical skill or a number that the source does not contain is
  removed from a Skills list, or replaced by the closest source line, or dropped.
  So the tailored resume can never claim a skill, metric, date or employer the
  candidate did not write.

Works without any LLM key (deterministic reorder + trim + scrub). With a key,
the LLM rewrites wording under the same rules, then the same guards run.
"""
from __future__ import annotations

import asyncio
import re
from dataclasses import dataclass, field
from typing import Any, Sequence

from app.config import settings
from app.services.ats_scorer import (
    SKILL_ALIASES,
    _extract_jd_canonical_skills,
    _text_contains_term,
    score_resume,
)
from app.services.resume_ranker import rank_resumes_for_job
from app.services.tex_pdf import build_default_overleaf_tex, tex_to_plain_text

# ─── Tunables ─────────────────────────────────────────────────────────────────

#: Skills that are not asked for by the job but still kept (engineering skills
#: first, then the candidate's own order). Everything the job asks for is kept.
EXTRA_SKILL_BUDGET = 5

#: Design / office / tracker tools: removed unless the job text mentions them.
#: On an engineering resume they read as padding.
NON_CORE_TOOLS: frozenset[str] = frozenset({
    "photoshop", "adobe photoshop", "illustrator", "adobe illustrator", "figma", "canva",
    "sketch", "adobe xd", "excel", "ms excel", "microsoft excel", "powerpoint", "word",
    "jira", "trello", "confluence", "notion", "slack", "google docs", "google sheets",
})

#: Generic soft-skill filler removed from Skills unless the job text asks for it.
SOFT_SKILLS: frozenset[str] = frozenset({
    "communication", "communication skills", "teamwork", "team work", "team player",
    "leadership", "problem solving", "problem-solving", "critical thinking",
    "time management", "hard working", "hardworking", "hard-working", "adaptability",
    "multitasking", "multi-tasking", "quick learner", "fast learner", "self-motivated",
    "self motivated", "creativity", "attention to detail", "interpersonal skills",
    "ms office", "microsoft office", "ms word", "ms excel", "ms powerpoint",
    "microsoft word", "microsoft powerpoint", "presentation skills", "work ethic",
})

#: Canonical skills that are ordinary English words. They are not treated as
#: "invented" by the guard (the word "security" is not a fabricated claim).
GUARD_EXEMPT: frozenset[str] = frozenset({"Security", "Agile", "Scrum", "System Design"})

#: Stock phrasing that makes a resume read as machine-written.
#: (pattern, replacement) — "" deletes the phrase. Applied case-insensitively;
#: a replacement keeps the capital letter of the phrase it replaces.
AI_CLICHES: tuple[tuple[str, str], ...] = (
    (r"\bin today'?s (?:fast[-\s]paced|competitive|digital|ever[-\s]changing) (?:world|environment|industry|market|landscape)\s*,?\s*", ""),
    (r"\b(?:an?\s+)?proven track record (?:of|in)\s+", "experience in "),
    (r"\b(?:an?\s+)?proven track record\b", "experience"),
    (r"\bspearheaded\b", "led"),
    (r"\bspearheading\b", "leading"),
    (r"\bspearhead\b", "lead"),
    (r"\bleveraged\b", "used"),
    (r"\bleveraging\b", "using"),
    (r"\bleverages\b", "uses"),
    (r"\bleverage\b", "use"),
    (r"\butilized\b", "used"),
    (r"\butilizing\b", "using"),
    (r"\butilizes\b", "uses"),
    (r"\butilize\b", "use"),
    (r"\butilization\b", "use"),
    (r"\borchestrated\b", "coordinated"),
    (r"\borchestrating\b", "coordinating"),
    (r"\brevolutionized\b", "redesigned"),
    (r"\bsynergized\b", "aligned"),
    (r"\bsynerg(?:y|ies)\b", "collaboration"),
    (r"\bdelved into\b", "studied"),
    (r"\bdelving into\b", "studying"),
    (r"\bdelve into\b", "study"),
    (r"\bharnessed\b", "used"),
    (r"\bchampioned\b", "led"),
    (r"\bpassionate about\b", "focused on"),
    (r"\bin order to\b", "to"),
)

#: Adjectives / filler deleted outright (with a fixed-up "a"/"an" before them).
_FILLER_WORDS = (
    "results-driven", "results driven", "detail-oriented", "detail oriented",
    "highly motivated", "self-motivated", "passionate", "cutting-edge",
    "cutting edge", "state-of-the-art", "best-in-class", "world-class", "game-changing",
    "innovative", "seamless", "seamlessly", "robust", "fast-paced", "go-getter",
)
# "dynamic" is filler except in real technical terms ("dynamic programming").
_DYNAMIC_FILLER = (
    r"dynamic(?!\s+(?:programming|pricing|routing|typing|analysis|loading|memory|content|forms?|pages?|imports?))"
)
_FILLER_RE = re.compile(
    r"\b(?:(?P<art>an?)\s+)?(?:"
    + "|".join([*(re.escape(w) for w in _FILLER_WORDS), _DYNAMIC_FILLER])
    + r")\b,?\s*(?=(?P<next>\w?))",
    re.IGNORECASE,
)

#: When 3+ bullets in a row open with the same verb, later ones get a plain synonym.
_OPENING_SYNONYMS: dict[str, tuple[str, ...]] = {
    "developed": ("Built", "Wrote"),
    "built": ("Developed", "Wrote"),
    "implemented": ("Added", "Built"),
    "created": ("Built", "Wrote"),
    "designed": ("Planned", "Drafted"),
    "worked": ("Contributed",),
    "managed": ("Ran", "Owned"),
    "improved": ("Raised", "Tuned"),
}

_HEADING_WORDS = (
    "summary", "professional summary", "profile", "objective", "about",
    "skills", "technical skills", "core competencies", "key skills", "tech stack",
    "experience", "work experience", "professional experience", "employment",
    "projects", "key projects", "academic projects", "personal projects",
    "education", "certifications", "achievements", "awards", "publications",
)
_HEADING_RE = re.compile(r"^\s*(?:" + "|".join(re.escape(h) for h in _HEADING_WORDS) + r")\s*:?\s*$", re.I)
_SKILLS_HEADING_RE = re.compile(r"skill|competenc|tech stack", re.I)
_BULLET_RE = re.compile(r"^(\s*(?:[-•*▪]\s+))(.*)$")
_NUM_RE = re.compile(r"\d+(?:[.,]\d+)*")

_HUMAN_WRITING_RULES = (
    "HUMAN WRITING & ATS RULES (CRITICAL):\n"
    "1. NEVER invent companies, job titles, dates, degrees, metrics, numbers or skills. Use ONLY facts in the source resume. "
    "Every number in your output must already appear in the source.\n"
    "2. Write like a real software engineer, not an AI. Never use: spearheaded, leveraged, utilized, orchestrated, "
    "synergy, results-driven, dynamic, passionate, cutting-edge, seamless, robust, delve, 'proven track record', "
    "'in today's fast-paced world'. Use plain past-tense verbs (Built, Wrote, Fixed, Reduced, Migrated, Tested, Shipped).\n"
    "3. Keep the candidate's own wording where it is already clear. No first person (I, my). No em dashes. "
    "Vary bullet openings. One idea per bullet.\n"
    "4. SKILLS SECTION: put the job's skills that the candidate has first. Remove skills this job does not need "
    "and soft-skill filler (teamwork, communication, MS Office). Never add a skill from the 'DOES NOT HAVE' list.\n"
    "5. PROJECTS SECTION and EXPERIENCE: reorder bullets so the ones that show the job's skills come first; "
    "rephrase them to name those skills plainly when the source supports it.\n"
)


# ─── Skill detection ──────────────────────────────────────────────────────────

def _contains_skill_alias(text: str, alias: str) -> bool:
    # "go" is an English word: only "Go" (capital) or "golang" counts as the language.
    if alias == "go":
        return bool(re.search(r"(?<![A-Za-z0-9])Go(?![A-Za-z0-9-])", text))
    return _text_contains_term(text, alias)


def find_skills(text: str) -> list[str]:
    """Canonical technical skills mentioned in `text`, in order of first mention."""
    hits: list[tuple[int, str]] = []
    seen: set[str] = set()
    for alias, canonical in SKILL_ALIASES.items():
        if canonical in seen:
            continue
        if _contains_skill_alias(text, alias):
            m = re.search(re.escape(alias), text, re.I)
            hits.append((m.start() if m else 0, canonical))
            seen.add(canonical)
    return [c for _, c in sorted(hits)]


def job_keywords(job_title: str, job_description: str, search_keywords: Sequence[str] = ()) -> list[str]:
    """
    The job's skills, most important first: skills in the title or the user's
    search keywords lead, then the description's skills by how often they appear.
    """
    head = " ".join([job_title or "", *[k for k in search_keywords if k]])
    from_head = _ordered_job_skills(head)
    from_desc = _ordered_job_skills(f"{job_title}\n{job_description}")
    return list(dict.fromkeys([*from_head, *from_desc]))


def _ordered_job_skills(text: str) -> list[str]:
    """Job skills by mention count, ties broken by first mention (the scorer breaks them alphabetically)."""
    skills = _extract_jd_canonical_skills(text)
    first = {s: i for i, s in enumerate(find_skills(text))}
    counts = {s: len(skills) - i for i, s in enumerate(skills)}  # keep the scorer's count order as a base
    plain_counts: dict[str, int] = {}
    for alias, canon in SKILL_ALIASES.items():
        if canon in counts and _contains_skill_alias(text, alias):
            plain_counts[canon] = plain_counts.get(canon, 0) + len(
                re.findall(rf"(?<![A-Za-z0-9]){re.escape(alias)}(?![A-Za-z0-9])", text, re.I)
            )
    return sorted(counts, key=lambda s: (-plain_counts.get(s, 0), first.get(s, len(first))))


def _canonical(item: str) -> str | None:
    clean = item.strip().strip(".").lower()
    if clean in SKILL_ALIASES:
        return SKILL_ALIASES[clean]
    found = find_skills(item)
    return found[0] if len(found) == 1 else None


# ─── Skills trimming ──────────────────────────────────────────────────────────

@dataclass
class _TrimBudget:
    remaining: int
    removed: list[str] = field(default_factory=list)


def _split_items(list_text: str) -> tuple[list[str], str]:
    for sep, joiner in ((" | ", " | "), ("|", " | "), (";", "; "), ("•", " • "), (",", ", ")):
        if sep in list_text:
            return [p.strip() for p in list_text.split(sep.strip()) if p.strip()], joiner
    return ([list_text.strip()] if list_text.strip() else []), ", "


def _unescape_tex(s: str) -> str:
    return re.sub(r"\\([#&%_$])", r"\1", s)


def trim_skill_items(
    items: list[str],
    job_text: str,
    job_kw: list[str],
    budget: _TrimBudget,
) -> list[str]:
    """Matched skills first (job order), then up to budget.remaining others; filler removed."""
    importance = {k.lower(): i for i, k in enumerate(job_kw)}
    matched: list[tuple[int, int, str]] = []
    others: list[str] = []
    for pos, item in enumerate(items):
        plain = _unescape_tex(item).strip()
        low = plain.lower()
        canon = _canonical(plain)
        in_job = (canon is not None and canon.lower() in importance) or (
            len(plain) >= 2 and _text_contains_term(job_text, plain)
        )
        if (low in SOFT_SKILLS or low in NON_CORE_TOOLS) and not in_job:
            budget.removed.append(plain)
            continue
        if in_job:
            rank = importance.get(canon.lower(), len(importance)) if canon else len(importance)
            matched.append((rank, pos, item))
        else:
            others.append(item)
    kept = [it for _, _, it in sorted(matched)]
    # Spend the budget on recognised engineering skills first (stable order).
    others.sort(key=lambda it: 0 if _canonical(_unescape_tex(it)) else 1)
    for item in others:
        if budget.remaining > 0:
            kept.append(item)
            budget.remaining -= 1
        else:
            budget.removed.append(_unescape_tex(item).strip())
    return kept


def _trim_skill_line(line: str, job_text: str, job_kw: list[str], budget: _TrimBudget) -> str | None:
    """Trim one plain-text skills line. None = the line is now empty."""
    bullet = ""
    m = _BULLET_RE.match(line)
    body = line
    if m:
        bullet, body = m.group(1), m.group(2)
    label = ""
    lm = re.match(r"^([A-Za-z][A-Za-z /&+-]{1,30}:\s*)(.*)$", body)
    if lm:
        label, body = lm.group(1), lm.group(2)
    items, joiner = _split_items(body)
    if not items:
        return line
    kept = trim_skill_items(items, job_text, job_kw, budget)
    if not kept:
        return None
    return f"{bullet}{label}{joiner.join(kept)}"


# ─── Plain-text sections ──────────────────────────────────────────────────────

def _is_heading(line: str) -> bool:
    s = line.strip()
    if not s:
        return False
    if _HEADING_RE.match(s):
        return True
    return s.isupper() and 3 <= len(s) <= 35 and not any(c.isdigit() for c in s) and "|" not in s and "@" not in s


def _bullet_hits(line: str, job_kw_lower: set[str], job_text: str) -> int:
    return sum(1 for s in find_skills(line) if s.lower() in job_kw_lower)


def _reorder_bullet_runs(lines: list[str], job_kw: list[str], job_text: str, is_bullet) -> list[str]:
    """Stable-sort each run of consecutive bullets: lines showing more job skills first."""
    kw = {k.lower() for k in job_kw}
    out: list[str] = []
    run: list[str] = []

    def flush():
        if run:
            out.extend(sorted(run, key=lambda ln: -_bullet_hits(ln, kw, job_text)))
            run.clear()

    for ln in lines:
        if is_bullet(ln):
            run.append(ln)
        else:
            flush()
            out.append(ln)
    flush()
    return out


def tailor_plain_text(source: str, job_title: str, job_description: str, search_keywords: Sequence[str] = ()) -> tuple[str, list[str]]:
    """Deterministic tailoring of a plain-text resume. Returns (text, removed_skills)."""
    job_text = f"{job_title}\n{job_description}\n{' '.join(search_keywords)}"
    job_kw = job_keywords(job_title, job_description, search_keywords)
    budget = _TrimBudget(EXTRA_SKILL_BUDGET)
    lines = source.splitlines()
    out: list[str] = []
    in_skills = False
    for ln in lines:
        if _is_heading(ln):
            in_skills = bool(_SKILLS_HEADING_RE.search(ln))
            out.append(ln)
            continue
        if in_skills and ln.strip():
            trimmed = _trim_skill_line(ln, job_text, job_kw, budget)
            if trimmed is not None:
                out.append(trimmed)
            continue
        out.append(ln)
    out = _reorder_bullet_runs(out, job_kw, job_text, lambda ln: bool(_BULLET_RE.match(ln)))
    return "\n".join(out), budget.removed


# ─── AI-phrasing scrubber ─────────────────────────────────────────────────────

def _match_case(original: str, repl: str) -> str:
    if repl and original[:1].isupper():
        return repl[0].upper() + repl[1:]
    return repl


def _scrub_sentence(text: str) -> str:
    out = text
    for pat, repl in AI_CLICHES:
        out = re.sub(pat, lambda m, r=repl: _match_case(m.group(0), r), out, flags=re.IGNORECASE)

    def _filler(m: re.Match) -> str:
        art = m.group("art")
        if not art:
            return ""
        nxt = m.group("next") or ""
        new_art = "an" if nxt[:1].lower() in "aeiou" and nxt else "a"
        return _match_case(art, new_art) + " "

    out = _FILLER_RE.sub(_filler, out)
    return out


def _tidy(text: str) -> str:
    out = re.sub(r"[ \t]{2,}", " ", text)
    out = re.sub(r"\s+([,.;:])", r"\1", out)
    out = re.sub(r",\s*,", ",", out)
    out = re.sub(r"\b(and|or|with|of)\s*,", r"\1", out)
    out = re.sub(r"(?<=[a-z])\s*,\s*\.", ".", out)
    out = re.sub(r"[,;:\s]+$", "", out)  # a dangling comma left by a removed phrase
    return out.strip()


def scrub_ai_phrasing(text: str) -> str:
    """
    Deterministic pass that removes stock AI phrasing from a resume, line by line:
    clichés and filler adjectives, first person, em dashes, repeated openings.
    Newlines and bullet markers are preserved.
    """
    lines = text.splitlines()
    out: list[str] = []
    for ln in lines:
        m = _BULLET_RE.match(ln)
        prefix, body = (m.group(1), m.group(2)) if m else ("", ln)
        if not body.strip():
            out.append(ln)
            continue
        lead = re.match(r"^\s*", body).group(0)
        started_upper = body.strip()[:1].isupper()
        is_sentence = bool(m) or len(body) > 70 or body.rstrip().endswith(".")
        body = _scrub_sentence(body)
        # Em dashes: a comma inside a sentence, a separator in short header lines.
        body = re.sub(r"\s*(?:—|---)\s*", ", " if is_sentence else " | ", body)
        # First person in bullets / summary sentences.
        body = re.sub(r"^(\s*)(?:I|We)\s+(?=[a-z])", r"\1", body)
        body = re.sub(r"\b[Mm]y\b", "the", body) if m else body
        body = _tidy(body)
        if body and (m or started_upper):
            body = body[0].upper() + body[1:]
        out.append(f"{prefix}{lead if not m else ''}{body}" if body else "")
    return "\n".join(_vary_openings(out))


def _vary_openings(lines: list[str]) -> list[str]:
    """When 3+ bullets in one run open with the same verb, swap later ones for a synonym."""
    out = list(lines)
    i = 0
    while i < len(out):
        j = i
        while j < len(out) and _BULLET_RE.match(out[j]):
            j += 1
        if j - i >= 3:
            counts: dict[str, int] = {}
            for k in range(i, j):
                m = _BULLET_RE.match(out[k])
                first = (m.group(2).split() or [""])[0]
                key = first.lower().strip(",.")
                n = counts.get(key, 0)
                counts[key] = n + 1
                syns = _OPENING_SYNONYMS.get(key)
                if n >= 1 and syns:
                    new_first = syns[(n - 1) % len(syns)]
                    if key == "worked" and m.group(2).lower().startswith("worked on "):
                        rest = m.group(2)[len("worked on "):]
                        out[k] = f"{m.group(1)}Contributed to {rest}"
                    else:
                        out[k] = f"{m.group(1)}{new_first}{m.group(2)[len(first):]}"
        i = max(j, i + 1)
    return out


# Kept for older imports.
_clean_ai_cliches = scrub_ai_phrasing


# ─── Truthfulness guard ───────────────────────────────────────────────────────

def _numbers(text: str) -> set[str]:
    return {n.replace(",", "") for n in _NUM_RE.findall(text)}


def _tokens(text: str) -> set[str]:
    return {t for t in re.findall(r"[a-z0-9+#.]+", text.lower()) if len(t) > 2}


def _best_source_line(line: str, source_lines: list[str]) -> str | None:
    toks = _tokens(line)
    if not toks:
        return None
    best, best_score = None, 0.0
    for src in source_lines:
        st = _tokens(src)
        if not st:
            continue
        score = len(toks & st) / len(toks | st)
        if score > best_score:
            best, best_score = src, score
    return best if best_score >= 0.35 else None


def enforce_source_facts(
    output: str,
    source: str,
    *,
    as_plain=lambda s: s,
    skills_line=lambda ln: False,
) -> tuple[str, list[str]]:
    """
    Remove anything the source resume does not support.

    For each output line: technical skills (canonical, see SKILL_ALIASES) and
    numbers must exist in the source. Unsupported skills in a Skills list are
    removed from the list. Any other line with an unsupported skill or number is
    replaced by the closest source line, or dropped.
    Returns (clean_output, blocked_terms).
    """
    src_plain = as_plain(source)
    src_skills = {s.lower() for s in find_skills(src_plain)}
    src_numbers = _numbers(src_plain)
    source_lines = [ln for ln in source.splitlines() if ln.strip()]
    blocked: list[str] = []
    out: list[str] = []
    for ln in output.splitlines():
        plain = as_plain(ln)
        invented = [s for s in find_skills(plain) if s.lower() not in src_skills and s not in GUARD_EXEMPT]
        new_nums = sorted(_numbers(plain) - src_numbers)
        if not invented and not new_nums:
            out.append(ln)
            continue
        blocked.extend(invented + new_nums)
        if skills_line(ln) and invented and not new_nums:
            cleaned = ln
            for skill in invented:
                for alias, canon in SKILL_ALIASES.items():
                    if canon == skill:
                        cleaned = re.sub(
                            rf"(?:,\s*|\|\s*|;\s*)?(?<![A-Za-z0-9]){re.escape(alias)}(?![A-Za-z0-9])\s*",
                            "",
                            cleaned,
                            flags=re.IGNORECASE,
                        )
            cleaned = re.sub(r":\s*,\s*", ": ", cleaned)
            cleaned = re.sub(r"(,\s*){2,}", ", ", cleaned).rstrip(", ")
            if cleaned.strip():
                out.append(cleaned)
            continue
        replacement = _best_source_line(ln, source_lines)
        if replacement is not None and replacement not in out:
            out.append(replacement)
    return "\n".join(out), list(dict.fromkeys(blocked))


# ─── LaTeX template handling ──────────────────────────────────────────────────

_DOC_RE = re.compile(r"(?s)^(.*?\\begin\{document\})(.*)(\\end\{document\}.*)$")
_TEX_ITEM_RE = re.compile(r"^\s*\\(?:resumeItem|item)\b")
_TEX_SKILL_LIST_RE = re.compile(
    r"^(?P<pre>.*?(?:\}\s*\{\s*:?|:)\s*)(?P<items>(?:[^{}\\]|\\[#&%_$])*?,(?:[^{}\\]|\\[#&%_$])*?)(?P<post>\s*\}*\s*(?:\\\\.*)?)$"
)


def split_tex(tex: str) -> tuple[str, str, str] | None:
    m = _DOC_RE.match(tex or "")
    return (m.group(1), m.group(2), m.group(3)) if m else None


def _tex_line_plain(line: str) -> str:
    return tex_to_plain_text(line)


def _braces_balanced(s: str) -> bool:
    depth = 0
    for i, ch in enumerate(s):
        if ch in "{}" and i > 0 and s[i - 1] == "\\":
            continue
        if ch == "{":
            depth += 1
        elif ch == "}":
            depth -= 1
            if depth < 0:
                return False
    return depth == 0


def tex_structure_ok(tex: str) -> bool:
    """Cheap compile check: one document, balanced braces, matching begin/end environments."""
    parts = split_tex(tex)
    if not parts:
        return False
    body = re.sub(r"(?<!\\)%[^\n]*", "", parts[1])
    if not _braces_balanced(body):
        return False
    begins = re.findall(r"\\begin\{([^}]+)\}", body)
    ends = re.findall(r"\\end\{([^}]+)\}", body)
    return sorted(begins) == sorted(ends)


def _tex_section_title(line: str) -> str | None:
    m = re.search(r"\\section\*?\{([^}]*)\}", line)
    return m.group(1) if m else None


def tailor_tex_body(body: str, job_title: str, job_description: str, search_keywords: Sequence[str] = ()) -> tuple[str, list[str]]:
    """Deterministic tailoring inside \\begin{document}: trim/reorder skills, reorder bullets, scrub text."""
    job_text = f"{job_title}\n{job_description}\n{' '.join(search_keywords)}"
    job_kw = job_keywords(job_title, job_description, search_keywords)
    budget = _TrimBudget(EXTRA_SKILL_BUDGET)
    out: list[str] = []
    in_skills = False
    for ln in body.splitlines():
        title = _tex_section_title(ln)
        if title is not None:
            in_skills = bool(_SKILLS_HEADING_RE.search(title))
            out.append(ln)
            continue
        if in_skills:
            m = _TEX_SKILL_LIST_RE.match(ln)
            if m:
                items, joiner = _split_items(m.group("items"))
                kept = trim_skill_items(items, job_text, job_kw, budget)
                if kept:
                    out.append(f"{m.group('pre')}{joiner.join(kept)}{m.group('post')}")
                    continue
                if re.search(r"\\\\\s*$", ln) or "\\textbf" in ln:
                    continue  # whole category emptied: drop its line
            out.append(ln)
            continue
        if _TEX_ITEM_RE.match(ln) and _braces_balanced(ln):
            out.append(_scrub_tex_line(ln))
        else:
            out.append(ln)
    out = _reorder_bullet_runs(
        out,
        job_kw,
        job_text,
        lambda ln: bool(_TEX_ITEM_RE.match(ln)) and _braces_balanced(ln),
    )
    return "\n".join(out), budget.removed


def _scrub_tex_line(line: str) -> str:
    """Scrub the text of one \\resumeItem{...}/\\item line without touching the macro."""
    m = re.match(r"^(\s*\\(?:resumeItem|item)\s*\{?)(.*?)(\}?\s*)$", line)
    if not m:
        return line
    head, text, tail = m.groups()
    cleaned = _tidy(re.sub(r"\s*(?:—|---)\s*", ", ", _scrub_sentence(text)))
    if cleaned:
        cleaned = cleaned[0].upper() + cleaned[1:]
    return f"{head}{cleaned}{tail}"


# ─── LLM call ─────────────────────────────────────────────────────────────────

async def _llm_complete(prompt: str, llm_settings: Any | None) -> str:
    """Server Gemini keys first (round-robin + quota rotation), else the user's own LLM key."""
    from app.agent.llm_client import run_with_key_rotation

    keys = settings.get_gemini_api_keys()
    if keys:
        from app.services.ats_scorer import _ordered_keys_round_robin

        async def _call(api_key: str) -> str:
            from google import genai
            client = genai.Client(api_key=api_key)
            resp = await asyncio.to_thread(
                client.models.generate_content,
                model=settings.gemini_model or "gemini-2.5-flash",
                contents=prompt,
            )
            return resp.text or ""

        return await run_with_key_rotation(_ordered_keys_round_robin(keys), _call)

    if llm_settings is not None:
        from app.agent.llm_client import get_api_keys, get_llm
        from langchain_core.messages import HumanMessage

        user_keys = get_api_keys(llm_settings)
        if user_keys:
            resp = await run_with_key_rotation(
                user_keys,
                lambda key: get_llm(llm_settings.provider, key, llm_settings.model_name).ainvoke(
                    [HumanMessage(content=prompt)]
                ),
            )
            return getattr(resp, "content", "") or ""
    return ""


def _has_llm(llm_settings: Any | None) -> bool:
    if settings.get_gemini_api_keys():
        return True
    if llm_settings is None:
        return False
    try:
        from app.agent.llm_client import get_api_keys
        return bool(get_api_keys(llm_settings))
    except Exception:
        return False


def _build_prompt(*, is_tex: bool, source: str, job_title: str, company_name: str, job_ctx: str,
                  have: list[str], missing: list[str], candidate_skills: list[str]) -> str:
    common = (
        "You are an expert technical resume editor.\n"
        f"{_HUMAN_WRITING_RULES}"
        f"TARGET ROLE: {job_title or 'Software Role'}\n"
        f"COMPANY: {company_name or 'Company'}\n"
        f"JD SKILLS TO PRIORITIZE IN SKILLS & PROJECTS (candidate HAS these): {', '.join(have) or 'none'}\n"
        f"JOB SKILLS THE CANDIDATE DOES NOT HAVE (never add): {', '.join(missing) or 'none'}\n"
        f"CANDIDATE'S SKILLS (the only skills allowed): {', '.join(candidate_skills) or 'see resume'}\n\n"
        f"JOB DESCRIPTION:\n{job_ctx[:3500]}\n\n"
    )
    if is_tex:
        return (
            common
            + "6. This is the candidate's own Overleaf template. Keep the EXACT preamble, \\documentclass, packages, "
            "custom macros (\\resumeSubheading, \\resumeItem, ...), section order and layout. Change only text "
            "content: summary, skills order/trim, bullet order and wording.\n"
            "7. Output ONLY the complete .tex source (no markdown fences, no commentary).\n\n"
            f"OVERLEAF .TEX TEMPLATE:\n{source[:12000]}"
        )
    return (
        common
        + "6. Keep standard ATS headings (SUMMARY, SKILLS, EXPERIENCE, PROJECTS, EDUCATION) and the same roles, "
        "employers and dates.\n"
        "7. Output ONLY the plain-text tailored resume (no markdown fences, no commentary).\n\n"
        f"BASE RESUME:\n{source[:7000]}"
    )


# ─── Main entry ───────────────────────────────────────────────────────────────

def _skills_line_predicate(text: str, *, is_tex: bool):
    """Return a predicate that is True for lines inside the Skills section of `text`."""
    skill_lines: set[str] = set()
    in_skills = False
    for ln in text.splitlines():
        title = _tex_section_title(ln) if is_tex else (ln if _is_heading(ln) else None)
        if title is not None:
            in_skills = bool(_SKILLS_HEADING_RE.search(title))
            continue
        if in_skills:
            skill_lines.add(ln)
    return lambda ln: ln in skill_lines


async def tailor_resume_for_job(
    base_resume_text: str,
    job_title: str = "",
    company_name: str = "",
    job_description: str = "",
    overleaf_tex: str | None = None,
    profile_meta: dict[str, str] | None = None,
    search_keywords: Sequence[str] = (),
    llm_settings: Any | None = None,
) -> dict[str, Any]:
    """
    Create a job-specific, honest version of the resume (and of the user's
    Overleaf template when one is uploaded).

    Returns {tailored_text, tailored_tex, used_overleaf_template, before_score,
             after_score, matched_keywords, missing_keywords, used_ai,
             target_keywords, removed_skills, blocked_terms}.
    """
    raw_tex = (overleaf_tex or "").strip()
    tex_parts = split_tex(raw_tex)
    has_custom_tex = tex_parts is not None
    clean_base = tex_to_plain_text(raw_tex) if has_custom_tex else (base_resume_text or "").strip()
    empty = {
        "tailored_text": "", "tailored_tex": "", "used_overleaf_template": False,
        "before_score": 0, "after_score": 0, "matched_keywords": [], "missing_keywords": [],
        "used_ai": False, "target_keywords": [], "removed_skills": [], "blocked_terms": [],
    }
    if not clean_base:
        return empty

    keywords = [k for k in (search_keywords or []) if k]
    job_ctx = "\n".join(p.strip() for p in (job_title, company_name, job_description) if p and p.strip())
    before = score_resume(clean_base, job_ctx)
    job_kw = job_keywords(job_title, job_description, keywords)
    candidate_skills = find_skills(clean_base)
    cand_lower = {s.lower() for s in candidate_skills}
    have = [k for k in job_kw if k.lower() in cand_lower]
    missing = [k for k in job_kw if k.lower() not in cand_lower]

    # ── Deterministic result (always computed: fallback + safety net) ────────
    if has_custom_tex:
        pre, body, end = tex_parts
        det_body, det_removed = tailor_tex_body(body, job_title, job_description, keywords)
        det_tex = f"{pre}{det_body.rstrip(chr(10))}\n{end}"
        if not tex_structure_ok(det_tex):
            det_tex, det_removed = raw_tex, []
        det_text = tex_to_plain_text(det_tex)
    else:
        det_text, det_removed = tailor_plain_text(clean_base, job_title, job_description, keywords)
        det_text = scrub_ai_phrasing(det_text)
        det_tex = ""

    tailored_text, tailored_tex, removed, blocked, used_ai = det_text, det_tex, det_removed, [], False

    # ── LLM rewrite under the same rules, then the same guards ───────────────
    if _has_llm(llm_settings) and len(job_ctx) >= 15:
        prompt = _build_prompt(
            is_tex=has_custom_tex, source=raw_tex if has_custom_tex else clean_base,
            job_title=job_title, company_name=company_name, job_ctx=job_ctx,
            have=have, missing=missing, candidate_skills=candidate_skills,
        )
        try:
            raw = await _llm_complete(prompt, llm_settings)
            cleaned = re.sub(r"^```(?:\w+)?\s*|\s*```$", "", (raw or "").strip())
            if has_custom_tex:
                parts = split_tex(cleaned)
                if parts:
                    # The template's preamble is the user's: never accept a changed one.
                    llm_body = parts[1]
                    guarded_body, blocked_ai = enforce_source_facts(
                        llm_body, tex_parts[1],
                        as_plain=_tex_line_plain,
                        skills_line=_skills_line_predicate(llm_body, is_tex=True),
                    )
                    final_body, removed_ai = tailor_tex_body(guarded_body, job_title, job_description, keywords)
                    candidate_tex = f"{tex_parts[0]}{final_body.rstrip(chr(10))}\n{tex_parts[2]}"
                    candidate_text = tex_to_plain_text(candidate_tex)
                    if tex_structure_ok(candidate_tex) and len(candidate_text) >= max(100, int(len(clean_base) * 0.4)):
                        tailored_tex, tailored_text = candidate_tex, candidate_text
                        removed, blocked, used_ai = removed_ai, blocked_ai, True
            else:
                guarded, blocked_ai = enforce_source_facts(
                    cleaned, clean_base, skills_line=_skills_line_predicate(cleaned, is_tex=False),
                )
                trimmed, removed_ai = tailor_plain_text(guarded, job_title, job_description, keywords)
                candidate_text = scrub_ai_phrasing(trimmed)
                if len(candidate_text) >= max(100, int(len(clean_base) * 0.4)):
                    tailored_text, removed, blocked, used_ai = candidate_text, removed_ai, blocked_ai, True
        except Exception:
            pass  # keep the deterministic result

    after = score_resume(tailored_text, job_ctx)
    # Trimming may lower generic density scores, which is fine; losing a job
    # keyword the candidate had is not. Then fall back to the deterministic result.
    if len(after.matched_keywords) < len(before.matched_keywords) and used_ai:
        tailored_text, tailored_tex, removed, blocked, used_ai = det_text, det_tex, det_removed, [], False
        after = score_resume(tailored_text, job_ctx)
    if len(after.matched_keywords) < len(before.matched_keywords):
        tailored_text = clean_base
        tailored_tex = raw_tex if has_custom_tex else ""
        removed, blocked = [], []
        after = before

    if not tailored_tex:
        meta = profile_meta or {}
        tailored_tex = build_default_overleaf_tex(
            tailored_text,
            full_name=meta.get("full_name", ""),
            email=meta.get("email", ""),
            phone=meta.get("phone", ""),
            location=meta.get("location", ""),
            linkedin=meta.get("linkedin_url", ""),
            github=meta.get("github_url", ""),
        )

    return {
        "tailored_text": tailored_text,
        "tailored_tex": tailored_tex,
        "used_overleaf_template": has_custom_tex,
        "before_score": before.overall_score,
        "after_score": after.overall_score,
        "matched_keywords": after.matched_keywords,
        "missing_keywords": after.missing_keywords[:8],
        "used_ai": used_ai,
        "target_keywords": have,
        "removed_skills": list(dict.fromkeys(removed)),
        "blocked_terms": blocked,
    }


async def select_best_resume_for_apply(
    *,
    saved_resumes: Sequence[Any],
    base_resume_text: str | None,
    resume_mode: str = "auto_select",
    job_title: str = "",
    company_name: str = "",
    job_description: str = "",
    overleaf_tex: str | None = None,
    profile_meta: dict[str, str] | None = None,
) -> dict[str, Any]:
    """
    Smart resume decision for Auto-Apply:
    1. If multiple SavedResumes exist and mode='auto_select', rank them against the JD.
    2. Unless mode='fixed', tailor the chosen Overleaf/text resume (anti-AI-slop, high ATS)
       and keep it when its ATS score >= base.
    """
    best_text, best_label, strategy = pick_source_resume(
        saved_resumes=saved_resumes,
        base_resume_text=base_resume_text,
        resume_mode=resume_mode,
        job_title=job_title,
        job_description=job_description,
    )

    if not best_text and not (overleaf_tex or "").strip():
        return {"resume_text": "", "tailored_tex": "", "label": "None", "strategy": "empty", "score": 0, "before_score": 0, "after_score": 0}

    if resume_mode == "fixed":
        ats = score_resume(best_text, f"{job_title}\n{job_description}")
        return {
            "resume_text": best_text,
            "tailored_tex": overleaf_tex or "",
            "label": best_label,
            "strategy": "fixed",
            "score": ats.overall_score,
            "before_score": ats.overall_score,
            "after_score": ats.overall_score,
        }

    tailored = await tailor_resume_for_job(
        best_text,
        job_title=job_title,
        company_name=company_name,
        job_description=job_description,
        overleaf_tex=overleaf_tex,
        profile_meta=profile_meta,
    )
    if tailored["after_score"] >= tailored["before_score"]:
        return {
            "resume_text": tailored["tailored_text"],
            "tailored_tex": tailored.get("tailored_tex", ""),
            "label": f"{best_label} (Tailored)",
            "strategy": "auto_tailored" if tailored["used_ai"] else "keyword_ordered",
            "score": tailored["after_score"],
            "before_score": tailored["before_score"],
            "after_score": tailored["after_score"],
        }

    return {
        "resume_text": best_text,
        "tailored_tex": overleaf_tex or "",
        "label": best_label,
        "strategy": strategy,
        "score": tailored["before_score"],
        "before_score": tailored["before_score"],
        "after_score": tailored["before_score"],
    }


def pick_source_resume(
    *,
    saved_resumes: Sequence[Any],
    base_resume_text: str | None,
    resume_mode: str = "auto_select",
    job_title: str = "",
    job_description: str = "",
) -> tuple[str, str, str]:
    """Rank saved resumes for the job (no tailoring). Returns (text, label, strategy)."""
    best_text = (base_resume_text or "").strip()
    best_label = "Profile Resume"
    strategy = "base"
    if saved_resumes:
        sel = rank_resumes_for_job(
            saved_resumes,
            job_title=job_title,
            job_description=job_description,
            mode=resume_mode,
        )
        if sel.selected and getattr(sel.selected, "resume_text", "").strip():
            best_text = sel.selected.resume_text.strip()
            best_label = getattr(sel.selected, "label", "Saved Resume")
            strategy = f"ranked:{sel.mode}"
    return best_text, best_label, strategy
