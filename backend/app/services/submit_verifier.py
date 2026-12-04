"""
Decide whether a headless form submit actually went through.

WHY?
The cloud apply path clicked the first Submit/Apply button and then recorded
the application as "submitted", without a look at the page after the click.
A form that showed a validation error, or a button that only opened a modal,
was still counted as applied. The history then showed applications that the
employer never received.

This module is pure (no Playwright), so tests can feed it page snapshots.

THREE RESULTS
- "submitted"     a confirmation message or a confirmation URL is on the page.
- "rejected"      the page shows validation errors. Nothing was sent; it is
                  safe to retry after the user fixes the answers.
- "unverified"    no clear signal. The form MAY have gone through, so the
                  caller must NOT retry automatically (a retry can double-apply).
"""
import re

_SUCCESS_TEXT = re.compile(
    r"thank(s| you)[^.]{0,40}\b(appl|submi|interest)"
    r"|application (has been |was )?(successfully )?(received|submitted|sent|complete)"
    r"|(we('ve| have)|we) received your application"
    r"|successfully (submitted|applied)"
    r"|you('ve| have) (successfully )?applied"
    r"|your application (is|has been) (on its way|in)",
    re.IGNORECASE,
)

_SUCCESS_URL = re.compile(
    r"(thank[-_]?you|thanks|confirmation|confirmed|success|submitted|application[-_]?received|/applied)",
    re.IGNORECASE,
)

_ERROR_TEXT = re.compile(
    r"(this field is required|is required|required field|please (fill|complete|enter|select|provide)"
    r"|invalid (email|phone|value|format)|must be (a valid|at least)|fix the errors|there (was|were) (an )?errors?)",
    re.IGNORECASE,
)


def classify_submit_result(
    before_url: str,
    after_url: str,
    page_text: str,
    error_texts: list[str] | None = None,
    submit_still_visible: bool = False,
) -> tuple[str, str]:
    """
    Classify the page state after a submit click.

    Args:
        before_url: page URL just before the click.
        after_url: page URL after the click and a short wait.
        page_text: visible body text after the click.
        error_texts: texts of visible error elements ([aria-invalid], [role=alert], .error …).
        submit_still_visible: True when the same submit button is still on the page.
    """
    text = page_text or ""
    errors = [e.strip() for e in (error_texts or []) if e and e.strip()]

    if _SUCCESS_TEXT.search(text):
        return "submitted", "Submitted — confirmation message seen on the page"

    url_changed = (after_url or "").rstrip("/") != (before_url or "").rstrip("/")
    if url_changed and _SUCCESS_URL.search(after_url or "") and not _SUCCESS_URL.search(before_url or ""):
        return "submitted", "Submitted — redirected to a confirmation page"

    error_hits = [e for e in errors if _ERROR_TEXT.search(e)] or (
        [m.group(0) for m in _ERROR_TEXT.finditer(text)][:3] if submit_still_visible else []
    )
    if error_hits:
        sample = "; ".join(dict.fromkeys(e[:80] for e in error_hits))[:240]
        return "rejected", f"Form showed validation errors after submit: {sample}"

    return (
        "unverified",
        "Submit clicked, but no confirmation was seen. Check the employer portal before you apply again.",
    )
