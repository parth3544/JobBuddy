"""
Quality rules for the tailored resume (app/services/resume_tailor.py):
honest (no invented skills/numbers), trimmed skills, the user's own LaTeX
template preserved, and no stock AI phrasing.
"""
import asyncio
import re
import shutil
import sys
import types

import pytest

import app.services.resume_tailor as rt
from app.services.resume_tailor import (
    AI_CLICHES,
    enforce_source_facts,
    scrub_ai_phrasing,
    split_tex,
    tailor_plain_text,
    tailor_resume_for_job,
    tex_structure_ok,
)

SOURCE = """Asha Verma
asha@example.com | +91 98765 43210 | Bengaluru

SUMMARY
Backend engineer who builds APIs and data pipelines.

SKILLS
Languages: JavaScript, Python, Java
Tools: React, FastAPI, PostgreSQL, Docker, Photoshop, MS Office, Teamwork, Communication

EXPERIENCE
Software Engineer | Acme | 2022 - 2025
- Designed React dashboards for the sales team
- Built FastAPI services on PostgreSQL that handle 5,000 req/s
- Packaged services with Docker and cut deploy time by 30%

EDUCATION
B.Tech Computer Science | 2018 - 2022
"""

JD_TITLE = "Backend Engineer (Python)"
JD = "We need Python, FastAPI and PostgreSQL experience. Kubernetes and Kafka are a plus. Docker required."


@pytest.fixture(autouse=True)
def no_llm(monkeypatch):
    from app.config import settings
    monkeypatch.setattr(settings, "gemini_api_keys", "")
    monkeypatch.setattr(settings, "gemini_api_key", "")


# ─── AI-phrasing scrubber ─────────────────────────────────────────────────────

BANNED = [
    "leveraged", "spearheaded", "passionate", "results-driven", "synergy", "cutting-edge",
    "seamlessly", "robust", "utilize", "delve", "proven track record", "fast-paced", "dynamic",
]


def test_scrubber_removes_every_banned_phrase():
    text = "\n".join([
        "- Spearheaded a robust, cutting-edge migration to Docker, leveraging Python",
        "- Utilized FastAPI to seamlessly delve into logs in order to find bugs",
        "Results-driven, passionate engineer with a proven track record of shipping APIs.",
        "- Drove synergy between teams in a dynamic, fast-paced environment",
        "In today's fast-paced world, I build reliable services.",
    ])
    out = scrub_ai_phrasing(text)
    low = out.lower()
    for word in BANNED:
        assert word not in low, (word, out)
    assert "—" not in out
    lines = out.splitlines()
    assert lines[0] == "- Led a migration to Docker, using Python"
    assert lines[1].startswith("- Used FastAPI to study logs to find bugs")


def test_scrubber_keeps_real_terms_and_fixes_articles_and_first_person():
    out = scrub_ai_phrasing(
        "- Solved dynamic programming problems\n- I built an innovative tool — for my team"
    ).splitlines()
    assert out[0] == "- Solved dynamic programming problems"
    assert out[1] == "- Built a tool, for the team"
    assert scrub_ai_phrasing("- Built a robust API") == "- Built an API"


def test_scrubber_keeps_grammar_after_removals():
    assert scrub_ai_phrasing("Engineer with a proven track record of building systems.") == (
        "Engineer with experience in building systems."
    )
    assert scrub_ai_phrasing("- Redesigned the admin panel — seamlessly") == "- Redesigned the admin panel"


def test_scrubber_varies_repeated_openings():
    out = scrub_ai_phrasing("- Developed A\n- Developed B\n- Developed C").splitlines()
    firsts = [ln.split()[1] for ln in out]
    assert firsts[0] == "Developed" and len(set(firsts)) == 3


def test_cliche_list_is_a_module_constant():
    joined = " ".join(p for p, _ in AI_CLICHES)
    for word in ("spearhead", "leverag", "utiliz", "synerg", "delve", "proven track record"):
        assert word in joined


# ─── Truthfulness guard ───────────────────────────────────────────────────────

def test_guard_removes_invented_skill_from_skills_list():
    out = "SKILLS\nTools: Python, Kubernetes, FastAPI"
    clean, blocked = enforce_source_facts(out, SOURCE, skills_line=lambda ln: ln.startswith("Tools:"))
    assert "Kubernetes" not in clean
    assert "Tools: Python, FastAPI" in clean
    assert "Kubernetes" in blocked


def test_guard_reverts_bullets_with_invented_skills_or_numbers():
    out = "\n".join([
        "- Built FastAPI services on PostgreSQL and Kafka that handle 5,000 req/s",
        "- Packaged services with Docker and cut deploy time by 45%",
        "- Ran Kubernetes clusters for 200 services",
    ])
    clean, blocked = enforce_source_facts(out, SOURCE)
    assert "Kafka" not in clean and "Kubernetes" not in clean
    assert "45" not in clean and "200" not in clean
    assert "- Built FastAPI services on PostgreSQL that handle 5,000 req/s" in clean
    assert "- Packaged services with Docker and cut deploy time by 30%" in clean
    assert {"Kafka", "Kubernetes", "45", "200"} <= set(blocked)


# ─── Skills trim + keyword order ──────────────────────────────────────────────

def test_skills_trim_keeps_job_skills_first_and_drops_filler():
    text, removed = tailor_plain_text(SOURCE, JD_TITLE, JD, ["backend engineer"])
    tools = next(ln for ln in text.splitlines() if ln.startswith("Tools:"))
    assert tools.startswith("Tools: FastAPI, PostgreSQL, Docker")
    for filler in ("MS Office", "Teamwork", "Communication", "Photoshop"):
        assert filler not in tools and filler in removed
    # Never adds job skills the candidate does not have.
    assert "Kubernetes" not in text and "Kafka" not in text
    # Python (a job skill) leads its line.
    langs = next(ln for ln in text.splitlines() if ln.startswith("Languages:"))
    assert langs.startswith("Languages: Python")


def test_skills_trim_respects_extra_budget(monkeypatch):
    monkeypatch.setattr(rt, "EXTRA_SKILL_BUDGET", 1)
    text, removed = tailor_plain_text(SOURCE, JD_TITLE, JD)
    skills = " ".join(ln for ln in text.splitlines() if ln.startswith(("Languages:", "Tools:")))
    for kept in ("Python", "FastAPI", "PostgreSQL", "Docker"):
        assert kept in skills
    assert "Photoshop" in removed or "React" in removed


def test_bullets_with_job_skills_come_first():
    text, _ = tailor_plain_text(SOURCE, JD_TITLE, JD)
    bullets = [ln for ln in text.splitlines() if ln.startswith("- ")]
    assert bullets[0].startswith("- Built FastAPI services")
    assert bullets[-1].startswith("- Designed React dashboards")


def test_full_tailor_without_llm_is_honest():
    res = asyncio.run(tailor_resume_for_job(SOURCE, job_title=JD_TITLE, job_description=JD))
    assert res["used_ai"] is False
    assert "Kubernetes" not in res["tailored_text"]
    assert set(res["target_keywords"]) >= {"Python", "FastAPI", "PostgreSQL", "Docker"}
    assert "MS Office" in res["removed_skills"]
    assert len(res["matched_keywords"]) >= 4


# ─── LaTeX template preservation ──────────────────────────────────────────────

TEX = r"""\documentclass[letterpaper,11pt]{article}
\usepackage{enumitem}
\newcommand{\resumeItem}[1]{\item\small{#1 \vspace{-2pt}}}
\newcommand{\resumeItemListStart}{\begin{itemize}}
\newcommand{\resumeItemListEnd}{\end{itemize}\vspace{-5pt}}
\begin{document}
\section{Technical Skills}
\begin{itemize}[leftmargin=0.15in, label={}]
  \small{\item{
   \textbf{Languages}{: JavaScript, Python, Java} \\
   \textbf{Tools}{: React, FastAPI, PostgreSQL, Docker, MS Office, Teamwork} \\
  }}
\end{itemize}
\section{Experience}
\resumeItemListStart
  \resumeItem{Designed React dashboards for the sales team}
  \resumeItem{Spearheaded FastAPI services on PostgreSQL that handle 5,000 req/s}
  \resumeItem{Packaged services with Docker and cut deploy time by 30\%}
\resumeItemListEnd
\end{document}
"""


def _check_compiles(tex: str):
    if not (shutil.which("tectonic") or shutil.which("pdflatex")):
        return
    from app.services.tex_pdf import _try_native_latex
    assert _try_native_latex(tex), "tailored template does not compile"


def test_template_is_preserved_and_tailored_without_llm():
    res = asyncio.run(tailor_resume_for_job("", job_title=JD_TITLE, job_description=JD, overleaf_tex=TEX))
    tex = res["tailored_tex"]
    assert res["used_overleaf_template"] is True
    assert split_tex(tex)[0] == split_tex(TEX)[0]  # same preamble + macros
    assert tex_structure_ok(tex)
    assert r"\textbf{Tools}{: FastAPI, PostgreSQL, Docker, React} \\" in tex
    assert "MS Office" not in tex and "Teamwork" not in tex
    items = [ln.strip() for ln in tex.splitlines() if ln.strip().startswith(r"\resumeItem{")]
    assert items[0].startswith(r"\resumeItem{Led FastAPI services")  # job skills first + cliché scrubbed
    assert items[-1].startswith(r"\resumeItem{Designed React dashboards")
    _check_compiles(tex)


def test_template_llm_output_cannot_change_preamble_or_invent(monkeypatch):
    from app.config import settings
    monkeypatch.setattr(settings, "gemini_api_keys", "gem-key-1")

    pre, body, end = split_tex(TEX)
    llm_tex = (
        "\\documentclass{article}\n\\usepackage{fancyhdr}\n\\begin{document}\n"
        + body.replace(
            "Designed React dashboards for the sales team",
            "Leveraged Kubernetes to run React dashboards for 300 users",
        ).replace("Java} \\\\", "Java, Rust} \\\\")
        + end
    )

    class FakeModels:
        def generate_content(self, model, contents):
            return types.SimpleNamespace(text=llm_tex)

    fake_genai = types.ModuleType("google.genai")
    fake_genai.Client = lambda api_key: types.SimpleNamespace(models=FakeModels())
    fake_google = types.ModuleType("google")
    fake_google.genai = fake_genai
    monkeypatch.setitem(sys.modules, "google", fake_google)
    monkeypatch.setitem(sys.modules, "google.genai", fake_genai)

    res = asyncio.run(tailor_resume_for_job("", job_title=JD_TITLE, job_description=JD, overleaf_tex=TEX))
    tex = res["tailored_tex"]
    assert res["used_ai"] is True
    assert split_tex(tex)[0] == pre  # the user's preamble, not the LLM's
    assert "Kubernetes" not in tex and "Rust" not in tex and "300" not in tex
    assert "Leveraged" not in tex
    assert {"Kubernetes", "Rust", "300"} <= set(res["blocked_terms"])
    assert tex_structure_ok(tex)
    _check_compiles(tex)


def test_prompt_lists_skills_the_candidate_does_not_have(monkeypatch):
    from app.config import settings
    monkeypatch.setattr(settings, "gemini_api_keys", "gem-key-1")
    prompts = []

    class FakeModels:
        def generate_content(self, model, contents):
            prompts.append(contents)
            return types.SimpleNamespace(text=SOURCE)

    fake_genai = types.ModuleType("google.genai")
    fake_genai.Client = lambda api_key: types.SimpleNamespace(models=FakeModels())
    fake_google = types.ModuleType("google")
    fake_google.genai = fake_genai
    monkeypatch.setitem(sys.modules, "google", fake_google)
    monkeypatch.setitem(sys.modules, "google.genai", fake_genai)

    asyncio.run(tailor_resume_for_job(SOURCE, job_title=JD_TITLE, job_description=JD))
    p = prompts[0]
    m = re.search(r"DOES NOT HAVE \(never add\): (.*)", p)
    assert m and "Kubernetes" in m.group(1) and "Kafka" in m.group(1)
    assert "Never use: spearheaded" in p
