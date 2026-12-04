# Free ($0/month) Deployment Guide

This stack runs **JobBuddy** at **$0/month** with zero API keys stored in the frontend:

- **Frontend**: [Vercel](https://vercel.com) (Hobby Free Tier)
- **Backend**: [Render](https://render.com) (Free Web Service via `render.yaml`)
- **Database**: [Neon](https://neon.tech) or [Supabase](https://supabase.com) (Free PostgreSQL)
- **Redis**: [Upstash](https://upstash.com) (Free Serverless Redis)
- **Keep-Alive**: `.github/workflows/keep-alive.yml` (pings `/health` every 14 minutes)

## 1. Create Free PostgreSQL (Neon) & Redis (Upstash)
1. **Neon**: Create a free project and copy the connection string. Replace `postgresql://` with `postgresql+asyncpg://` for `DATABASE_URL`.
2. **Upstash**: Create a free Redis database and copy its `rediss://...` URL for `REDIS_URL`.

## 2. Deploy Backend on Render (Free Tier)
1. Go to **Render → New → Blueprint**, connect `parth3544/JobBuddy`, and select `render.yaml`.
2. Fill in the environment variables:
   - `DATABASE_URL`: your Neon `postgresql+asyncpg://...` URL
   - `REDIS_URL`: your Upstash `rediss://...` URL
   - `SECRET_KEY`: 32+ char random string (`openssl rand -hex 32`)
   - `ENCRYPTION_KEY`: generate with `python -c "from cryptography.fernet import Fernet; print(Fernet.generate_key().decode())"`
   - `CORS_ORIGINS`: comma-separated frontend URLs, e.g. `https://your-vercel-domain.vercel.app` (no brackets)
   - `GEMINI_API_KEY`: optional fallback key (user keys are stored encrypted per-user in Postgres, never in frontend)
3. Note your Render URL, e.g. `https://jobbuddy-api.onrender.com`.

## 3. Deploy Frontend on Vercel (Free Tier)
1. Go to **Vercel → Add New Project**, import `parth3544/JobBuddy`.
2. Set **Root Directory** to `frontend`.
3. Add **Server-side Environment Variable** (do NOT prefix with `NEXT_PUBLIC_` for secrets):
   - `BACKEND_URL` = `https://jobbuddy-api.onrender.com`
4. Deploy! Next.js rewrites `/api/*` server-side to `BACKEND_URL`.

## 4. Enable GitHub Actions Keep-Alive
1. On GitHub, open **Repository → Settings → Secrets and variables → Actions → Variables**.
2. Create a repository **Variable** named `BACKEND_HEALTH_URL` with value:
   `https://jobbuddy-api.onrender.com/health`
3. The workflow `.github/workflows/keep-alive.yml` will ping `/health` every 14 minutes so Render's free instance stays active.
