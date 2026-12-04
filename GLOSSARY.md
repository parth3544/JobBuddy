# JobBuddy Domain Glossary

- **Job Sources & Domains**: The platforms (LinkedIn, Internshala, Google Jobs, AccioJobs, Wellfound, etc.), categorized career page URLs, and social post channels that discovery scrapers sweep. Configured in **Settings**.
- **Career Page Category**: A domain or industry grouping (such as `AI / ML`, `FinTech`, `SaaS`, `Developer Tools`, or `General`) assigned to a tracked career page so users can organize, filter, and trigger job discovery by category.
- **Batch Autopilot Apply**: Server-side processing of user-selected jobs that resolves form fields using Profile, Q&A memory, and AI, saves completed applications, and routes any job with unresolved required questions to **Needs Answer**.
- **Search Preferences**: Keywords, location, remote filter, experience levels, job types, and salary floor used to filter discovered jobs. Configured in **Settings**.
- **Automation & Limits**: Daily apply cap, search interval, lookback window, auto-search toggle, and auto-pilot mode. Configured in **Settings**.
- **Canonical Field Intent**: A normalized, alias-mapped identifier for a form field label (e.g., `email`, `e-mail address`, and `confirm email` all map to the same canonical intent) used to deduplicate fields within a form and across jobs.
- **Needs Answer**: The queue of blocking questions from paused jobs that could not be resolved by Profile, Q&A memory, or LLM+RAG. Answering once saves to `qa_pairs` and unblocks matching jobs.
- **ATS Score Check**: A stateless evaluation of a resume's machine-parseability, section structure, quantified impact, and optional keyword alignment against a target job description. _Avoid_: ATS analysis, job match.
- **ATS Form Analysis**: Inspection of an external application page's rendered DOM to extract form fields for copilot autofill. _Avoid_: ATS check, ATS scoring.
- **Background Job Search**: Server-side discovery and enrichment of matching openings across configured job boards, triggered automatically when search preferences change and on a recurring schedule. _Avoid_: extension scraping.
- **HR Email Draft**: A tailored recruiter outreach email generated from the user's resume and a target job, saved directly to the user's Gmail Drafts folder for manual review and sending. _Avoid_: auto-sent email, spam blast.
