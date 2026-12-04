"""
Overleaf (.tex) utilities and PDF compiler.

Provides:
  - tex_to_plain_text(tex): extract readable resume text from LaTeX source for ATS scoring.
  - build_default_overleaf_tex(plain_text, full_name, email, phone, location, linkedin, github):
      wrap a plain-text resume into a clean Jake's-Resume-style Overleaf .tex template
      when the user hasn't uploaded their own .tex template yet.
  - compile_tex_or_text_to_pdf(tex_source, plain_text):
      1. Try native `tectonic` or `pdflatex` if installed on the host/container.
      2. Fall back to headless Chromium (Playwright) rendering an Overleaf-faithful
         vector PDF (ATS-parseable selectable text, 0.5in margins, serif typography).
"""
from __future__ import annotations

import html
import re
import shutil
import subprocess
import tempfile
from pathlib import Path


def tex_to_plain_text(tex: str) -> str:
    """Strip LaTeX preamble and macros into clean plain text for ATS scoring."""
    if not tex:
        return ""
    body = tex
    m = re.search(r"\\begin\{document\}(.*?)\\end\{document\}", tex, re.DOTALL)
    if m:
        body = m.group(1)

    # Remove comments
    body = re.sub(r"(?<!\\)%[^\n]*", "", body)
    # Convert common resume macros into readable lines
    body = re.sub(r"\\resumeSubheading\s*\{([^}]*)\}\s*\{([^}]*)\}\s*\{([^}]*)\}\s*\{([^}]*)\}", r"\1 | \2\n\3 | \4", body)
    body = re.sub(r"\\resumeProjectHeading\s*\{([^}]*)\}\s*\{([^}]*)\}", r"\1 | \2", body)
    body = re.sub(r"\\resumeItem\s*\{", "- ", body)
    body = re.sub(r"\\item\b", "\n- ", body)
    body = re.sub(r"\\section\*?\{([^}]*)\}", r"\n\n\1\n", body)
    body = re.sub(r"\\subsection\*?\{([^}]*)\}", r"\n\1\n", body)
    body = re.sub(r"\\href\{[^}]*\}\{([^}]*)\}", r"\1", body)
    body = re.sub(r"\\(?:textbf|textit|emph|underline|small|large|Large|LARGE|huge|Huge|scshape)\{([^}]*)\}", r"\1", body)
    body = re.sub(r"\\\\", "\n", body)
    body = re.sub(r"\\(?:vspace|hspace|hfill|vfill|noindent|centering|raggedright|toprule|midrule|bottomrule|hline)\*?(?:\[[^\]]*\])?(?:\{[^}]*\})?", " ", body)
    body = re.sub(r"\\begin\{[^}]+\}(?:\[[^\]]*\])?(?:\{[^}]*\})?", "\n", body)
    body = re.sub(r"\\end\{[^}]+\}", "\n", body)
    body = re.sub(r"\\[a-zA-Z]+\*?(?:\[[^\]]*\])?", " ", body)
    body = body.replace("{", "").replace("}", "").replace("~", " ").replace("$|$", "|")
    body = re.sub(r"\\([&%$#_])", r"\1", body)
    body = re.sub(r"[ \t]+", " ", body)
    body = re.sub(r"\n{3,}", "\n\n", body)
    return body.strip()


def escape_latex(text: str) -> str:
    """Escape special LaTeX characters in plain text."""
    replacements = [
        ("\\", r"\textbackslash{}"),
        ("&", r"\&"),
        ("%", r"\%"),
        ("$", r"\$"),
        ("#", r"\#"),
        ("_", r"\_"),
        ("{", r"\{"),
        ("}", r"\}"),
        ("~", r"\textasciitilde{}"),
        ("^", r"\textasciicircum{}"),
    ]
    out = text
    for old, new in replacements:
        out = out.replace(old, new)
    return out


def build_default_overleaf_tex(
    plain_text: str,
    full_name: str = "",
    email: str = "",
    phone: str = "",
    location: str = "",
    linkedin: str = "",
    github: str = "",
) -> str:
    """Wrap a plain-text resume in a clean Jake's-Resume-style Overleaf .tex document."""
    lines = [ln.strip() for ln in (plain_text or "").splitlines()]
    lines = [ln for ln in lines if ln]

    name = full_name or (lines[0] if lines else "Candidate")
    contact_parts = [p for p in (phone, email, location, linkedin, github) if p]
    contact_line = " $|$ ".join(escape_latex(p) for p in contact_parts)

    heading_names = {
        "summary", "professional summary", "objective", "profile",
        "skills", "technical skills", "core competencies",
        "experience", "work experience", "professional experience", "employment",
        "projects", "key projects", "academic projects",
        "education", "certifications", "achievements", "publications",
    }

    sections: list[tuple[str, list[str]]] = []
    cur_sec = "Summary"
    cur_lines: list[str] = []
    for idx, ln in enumerate(lines):
        if idx == 0 and not full_name:
            continue
        clean_h = re.sub(r"[:\-_]+$", "", ln).strip().lower()
        if clean_h in heading_names or (ln.isupper() and 3 <= len(ln) <= 35):
            if cur_lines:
                sections.append((cur_sec, cur_lines))
                cur_lines = []
            cur_sec = ln.rstrip(":").title()
        else:
            cur_lines.append(ln)
    if cur_lines:
        sections.append((cur_sec, cur_lines))

    body_parts: list[str] = []
    for sec_title, sec_lines in sections:
        body_parts.append(f"\\section{{{escape_latex(sec_title)}}}")
        in_list = False
        for ln in sec_lines:
            is_bullet = bool(re.match(r"^[-•*▪]\s+", ln))
            clean_ln = re.sub(r"^[-•*▪]\s+", "", ln).strip()
            if is_bullet:
                if not in_list:
                    body_parts.append("\\begin{itemize}[leftmargin=0.15in, itemsep=2pt, topsep=2pt]")
                    in_list = True
                body_parts.append(f"  \\item \\small{{{escape_latex(clean_ln)}}}")
            else:
                if in_list:
                    body_parts.append("\\end{itemize}")
                    in_list = False
                body_parts.append(f"\\small{{{escape_latex(clean_ln)}}}\\\\[3pt]")
        if in_list:
            body_parts.append("\\end{itemize}")

    joined_body = "\n".join(body_parts)
    return f"""\\documentclass[letterpaper,11pt]{{article}}
\\usepackage{{latexsym}}
\\usepackage[empty]{{fullpage}}
\\usepackage{{titlesec}}
\\usepackage[usenames,dvipsnames]{{color}}
\\usepackage{{enumitem}}
\\usepackage[hidelinks]{{hyperref}}
\\usepackage{{fancyhdr}}
\\usepackage[english]{{babel}}

\\pagestyle{{fancy}}
\\fancyhf{{}}
\\renewcommand{{\\headrulewidth}}{{0pt}}
\\renewcommand{{\\footrulewidth}}{{0pt}}

\\addtolength{{\\oddsidemargin}}{{-0.5in}}
\\addtolength{{\\evensidemargin}}{{-0.5in}}
\\addtolength{{\\textwidth}}{{1in}}
\\addtolength{{\\topmargin}}{{-0.5in}}
\\addtolength{{\\textheight}}{{1.0in}}

\\raggedbottom
\\raggedright
\\setlength{{\\tabcolsep}}{{0in}}

\\titleformat{{\\section}}{{
  \\vspace{{-4pt}}\\scshape\\raggedright\\large
}}{{}}{{0em}}{{}}[\\color{{black}}\\titlerule \\vspace{{-5pt}}]

\\begin{{document}}

\\begin{{center}}
  \\textbf{{\\Huge \\scshape {escape_latex(name)}}} \\\\ \\vspace{{2pt}}
  \\small {contact_line}
\\end{{center}}

{joined_body}

\\end{{document}}
"""


def _try_native_latex(tex_source: str) -> bytes | None:
    """Compile .tex to PDF with tectonic or pdflatex if available."""
    compiler = shutil.which("tectonic") or shutil.which("pdflatex")
    if not compiler:
        return None
    with tempfile.TemporaryDirectory() as tmpdir:
        tmp = Path(tmpdir)
        tex_path = tmp / "resume.tex"
        tex_path.write_text(tex_source, encoding="utf-8")
        cmd = (
            [compiler, str(tex_path)]
            if Path(compiler).name == "tectonic"
            else [compiler, "-interaction=nonstopmode", "-halt-on-error", f"-output-directory={tmp}", str(tex_path)]
        )
        try:
            proc = subprocess.run(cmd, cwd=tmpdir, capture_output=True, timeout=45)
            pdf_path = tmp / "resume.pdf"
            if proc.returncode == 0 and pdf_path.exists():
                return pdf_path.read_bytes()
        except Exception:
            return None
    return None


def _render_html_from_text(plain_text: str) -> str:
    """Render clean Overleaf/LaTeX-styled HTML from plain resume text."""
    lines = [ln.rstrip() for ln in plain_text.splitlines()]
    heading_re = re.compile(
        r"^(summary|professional summary|objective|skills|technical skills|"
        r"experience|work experience|professional experience|projects|key projects|"
        r"education|certifications|achievements|publications)$",
        re.IGNORECASE,
    )

    blocks: list[str] = []
    in_ul = False
    first_non_empty = True

    for raw in lines:
        ln = raw.strip()
        if not ln:
            if in_ul:
                blocks.append("</ul>")
                in_ul = False
            continue

        if first_non_empty:
            first_non_empty = False
            blocks.append(f"<h1>{html.escape(ln)}</h1>")
            continue

        clean_h = re.sub(r"[:\-_]+$", "", ln).strip()
        if heading_re.match(clean_h) or (ln.isupper() and 3 <= len(ln) <= 35):
            if in_ul:
                blocks.append("</ul>")
                in_ul = False
            blocks.append(f"<h2>{html.escape(clean_h)}</h2>")
        elif re.match(r"^[-•*▪]\s+", ln):
            if not in_ul:
                blocks.append("<ul>")
                in_ul = True
            item = re.sub(r"^[-•*▪]\s+", "", ln)
            blocks.append(f"<li>{html.escape(item)}</li>")
        elif "|" in ln and len(blocks) <= 3:
            blocks.append(f'<p class="contact">{html.escape(ln)}</p>')
        else:
            if in_ul:
                blocks.append("</ul>")
                in_ul = False
            blocks.append(f"<p>{html.escape(ln)}</p>")

    if in_ul:
        blocks.append("</ul>")

    body_html = "\n".join(blocks)
    return f"""<!doctype html>
<html>
<head>
<meta charset="utf-8" />
<style>
  @page {{ size: letter; margin: 0.48in 0.52in; }}
  body {{
    font-family: "Liberation Serif", "Times New Roman", Georgia, serif;
    font-size: 10.2pt;
    line-height: 1.32;
    color: #111;
    margin: 0;
  }}
  h1 {{
    font-size: 18pt;
    text-align: center;
    margin: 0 0 3pt 0;
    letter-spacing: 0.4px;
    text-transform: uppercase;
  }}
  .contact {{
    text-align: center;
    font-size: 9.2pt;
    color: #333;
    margin: 0 0 8pt 0;
  }}
  h2 {{
    font-size: 10.8pt;
    text-transform: uppercase;
    letter-spacing: 0.6px;
    border-bottom: 1px solid #111;
    margin: 9pt 0 4pt 0;
    padding-bottom: 1.5pt;
  }}
  p {{ margin: 2pt 0; }}
  ul {{ margin: 2pt 0 4pt 0; padding-left: 15pt; }}
  li {{ margin: 1.5pt 0; }}
</style>
</head>
<body>
{body_html}
</body>
</html>"""


async def compile_tex_or_text_to_pdf(tex_source: str | None, plain_text: str | None = None) -> bytes:
    """Compile Overleaf .tex (preferred) or plain text into an ATS-parseable PDF."""
    if tex_source and tex_source.strip():
        native = _try_native_latex(tex_source)
        if native:
            return native

    text_for_pdf = (plain_text or "").strip()
    if not text_for_pdf and tex_source:
        text_for_pdf = tex_to_plain_text(tex_source)

    from playwright.async_api import async_playwright
    from app.services.browser_limits import launch_chromium

    html_doc = _render_html_from_text(text_for_pdf or "Resume")
    async with async_playwright() as p:
        browser = await launch_chromium(p, headless=True)
        try:
            page = await browser.new_page()
            await page.set_content(html_doc, wait_until="load")
            return await page.pdf(format="Letter", print_background=True)
        finally:
            await browser.close()
