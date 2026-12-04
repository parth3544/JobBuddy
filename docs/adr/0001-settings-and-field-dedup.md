# ADR 0001: Consolidate Discovery Config in Settings & Deduplicate Form Fields

## Context
1. Configuration was split awkwardly: API keys/tokens lived in **Settings**, while platforms, career page URLs, post sources, and automation limits lived in **Jobs → Search Config** (~15 fields upfront).
2. Multi-step or complex job forms often repeat equivalent fields (e.g., `Email` / `Confirm Email`, `Phone` / `Mobile`), causing redundant LLM calls or duplicate `Needs Answer` prompts.

## Decision
1. **Move all configuration into Settings** under three sub-tabs: `AI & Keys`, `Job Sources & Domains` (with an **Advanced Sources** accordion for manual URLs/blacklists), and `Automation & Limits`.
2. **Keep Jobs focused** on `Available Jobs`, `Post Sources`, `Apply Queue`, and `Needs Answer`, plus a NavBar badge when paused jobs need answers.
3. **Deduplicate form fields** in `backend/app/agent/orchestrator.py` by canonical field intent before running Tiers 1–4, fanning the single resolved `FieldAnswer` out to every matching DOM field.
