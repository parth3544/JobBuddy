"""
Smart autopilot policy — decides when the app may submit on its own and when it
must hand the job to the user.

THE PRINCIPLE
Autopilot only where it is safe; everywhere else, ask the user. "Safe" means
all of these are true:

  1. SITE     The form is public and fillable from the server (Greenhouse,
              Lever, Google Forms, plain career pages). Login sites (LinkedIn,
              Naukri, Internshala, Workday …) and JavaScript-only forms (Ashby,
              SmartRecruiters) go to the user's extension; a bot on the user's
              own account risks a ban. Rule source: queue_utils.classify_apply_mode.
  2. MATCH    The LLM match rating is at or above the user's minimum (default
              4/5 = "strong match"). Low-fit volume gets fewer interviews than
              a few good applications.
  3. COMPANY  The user did not apply to this company in the last N days
              (default 30). Repeat applications look like spam to recruiters.
  4. ANSWERS  Every answer comes from the profile or from Q&A pairs the user
              approved. A NEW AI guess on a REQUIRED field stops the job and goes
              to Needs Answer with the guess pre-filled, so the user approves it
              in one click — and the approved answer is reused on later jobs.
              An AI guess on an OPTIONAL field is left blank instead of asking.

Rules 1–3 gate the twice-daily scheduler only. When the user picks a job and
clicks Auto-Apply, the user already made that call. Rule 4 always applies,
because it is about what gets SENT, not about which job is chosen.

HOLD, NOT SKIP
A job that fails rules 1–3 stays "queued" with an "Autopilot held: …" note.
It is not "skipped" — the user can still apply to it with one click.
"""
from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Any, Iterable

from app.worker.queue_utils import classify_apply_mode

HOLD_PREFIX = "Autopilot held: "

# Answer sources that come from data the user wrote or approved.
SAFE_ANSWER_SOURCES = frozenset({"profile", "qa_exact", "qa_fuzzy"})

# With allow_ai_answers=True, an AI answer still needs this much confidence.
AI_ANSWER_MIN_CONFIDENCE = 0.9

_COMPANY_SUFFIX = re.compile(
    r"\b(inc|incorporated|llc|ltd|limited|pvt|private|corp|corporation|co|company|gmbh|plc|technologies|technology|labs)\b\.?",
    re.IGNORECASE,
)


@dataclass(frozen=True)
class AutopilotSettings:
    min_match_score: int = 4
    allow_ai_answers: bool = False
    company_cooldown_days: int = 30

    @classmethod
    def from_config(cls, cfg: Any) -> "AutopilotSettings":
        if cfg is None:
            return cls()
        d = cls()
        min_score = getattr(cfg, "autopilot_min_match_score", None)
        cooldown = getattr(cfg, "autopilot_company_cooldown_days", None)
        allow_ai = getattr(cfg, "autopilot_allow_ai_answers", None)
        return cls(
            min_match_score=d.min_match_score if min_score is None else int(min_score),
            allow_ai_answers=d.allow_ai_answers if allow_ai is None else bool(allow_ai),
            company_cooldown_days=d.company_cooldown_days if cooldown is None else int(cooldown),
        )


def normalize_company(name: str | None) -> str:
    """'Acme Technologies Pvt. Ltd.' and 'ACME' → 'acme'."""
    s = (name or "").lower()
    s = _COMPANY_SUFFIX.sub(" ", s)
    s = re.sub(r"[^a-z0-9 ]", " ", s)
    return re.sub(r"\s+", " ", s).strip()


def site_hold_reason(job_url: str, source: str | None) -> str | None:
    if classify_apply_mode(job_url, source) == "copilot":
        return "this site needs your login or a browser to fill its form. Use Open and fill with the browser helper."
    return None


def match_hold_reason(match_score: int | None, settings: AutopilotSettings) -> str | None:
    if match_score is None:
        return None
    if match_score < settings.min_match_score:
        return (
            f"match {match_score}/5 is below your autopilot minimum "
            f"({settings.min_match_score}/5). Apply yourself if you still want it."
        )
    return None


def company_hold_reason(
    company_name: str | None,
    recent_companies: set[str],
    blacklist: Iterable[str],
    settings: AutopilotSettings,
) -> str | None:
    norm = normalize_company(company_name)
    if not norm:
        return None
    if norm in {normalize_company(b) for b in blacklist if b}:
        return "this company is on your blacklist."
    if settings.company_cooldown_days > 0 and norm in recent_companies:
        return (
            f"you applied to {company_name} in the last {settings.company_cooldown_days} days."
        )
    return None


def scheduler_hold_reason(
    job: Any,
    settings: AutopilotSettings,
    recent_companies: set[str],
    blacklist: Iterable[str] = (),
) -> str | None:
    """Rules 1–3 with what is known BEFORE the task runs. None = may dispatch."""
    return (
        site_hold_reason(job.job_url, getattr(job, "source", None))
        or company_hold_reason(job.company_name, recent_companies, blacklist, settings)
        or match_hold_reason(getattr(job, "match_score", None), settings)
    )


def _get(a: Any, key: str, default: Any = None) -> Any:
    return a.get(key, default) if isinstance(a, dict) else getattr(a, key, default)


def is_safe_answer(answer: Any, settings: AutopilotSettings) -> bool:
    source = _get(answer, "source", "llm") or "llm"
    if source in SAFE_ANSWER_SOURCES:
        return True
    if not settings.allow_ai_answers:
        return False
    return float(_get(answer, "confidence", 0.0) or 0.0) >= AI_ANSWER_MIN_CONFIDENCE


def split_unsafe_answers(
    answers: list[Any],
    required_by_label: dict[str, bool],
    settings: AutopilotSettings,
) -> tuple[list[Any], list[Any]]:
    """
    Rule 4. Returns (answers_to_send, required_answers_needing_approval).

    - Safe answers are sent.
    - An unsafe answer to a REQUIRED field goes to the approval list (the job
      will pause with the AI suggestion pre-filled).
    - An unsafe answer to an OPTIONAL field is dropped: the field stays blank.
    - Empty answers are passed through; the existing low-confidence rule
      already handles them.
    """
    send: list[Any] = []
    needs_approval: list[Any] = []
    for a in answers:
        value = _get(a, "value", "")
        has_value = bool(value) if not isinstance(value, str) else bool(value.strip())
        if not has_value or is_safe_answer(a, settings):
            send.append(a)
            continue
        if required_by_label.get(_get(a, "label", ""), False):
            needs_approval.append(a)
        # optional + unsafe → leave the field blank
    return send, needs_approval
