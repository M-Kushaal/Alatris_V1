# Deploying Alatris (Render + Vercel)

The API (FastAPI + Celery worker + Celery beat) runs on **Render** from `render.yaml`.
The web app (Next.js) runs on **Vercel**. Data services are already managed
(Neon / Upstash / Qdrant Cloud / Neo4j Aura); the one new piece is **S3-compatible
object storage** (Cloudflare R2 recommended).

Everything that can live in code is done. This file is the **manual checklist** — the
things only you can do (accounts, secrets, clicking deploy, OAuth consoles).

---

## 0. One-time: object storage (Cloudflare R2)
1. Cloudflare → R2 → create a bucket (e.g. `alatris`).
2. Create an R2 API token → note the **Access Key ID**, **Secret Access Key**, and the
   **S3 API endpoint** (`https://<account-id>.r2.cloudflarestorage.com`).

## 1. API → Render (Blueprint)
1. Render → **New → Blueprint** → connect this GitHub repo → branch **`prod-hardening`**.
   Render reads `render.yaml` and creates three services (`alatris-api`, `alatris-worker`,
   `alatris-beat`) + the `alatris-shared` env group.
2. It prompts for every secret in the group. Fill them in (see **§3** for the list/values).
   You can leave `GOOGLE_REDIRECT_URI` / `MSGRAPH_REDIRECT_URI` / `CORS_ORIGINS` blank for
   the first apply, then set them in §4 once you know the URLs.
3. **Apply.** `alatris-api` builds, runs `alembic upgrade head` against Neon, and serves.
   Note its URL, e.g. `https://alatris-api.onrender.com`.

## 2. Web → Vercel
1. Vercel → **Add New → Project** → import this repo.
2. **Root Directory = `apps/web`** (important — it's a monorepo). Framework auto-detects Next.js.
3. Env var: `NEXT_PUBLIC_API_URL = https://<your-render-api-host>`.
4. Deploy. Note the URL, e.g. `https://alatris.vercel.app`.

## 3. Secrets to set in the Render `alatris-shared` group
| Key | Value |
|---|---|
| `DATABASE_URL` | Neon connection string |
| `REDIS_URL` | Upstash `rediss://...` |
| `QDRANT_URL`, `QDRANT_API_KEY` | Qdrant Cloud cluster URL + key |
| `NEO4J_URI`, `NEO4J_USER`, `NEO4J_PASSWORD`, `NEO4J_DATABASE` | Aura (`neo4j+s://...`); `NEO4J_DATABASE` = instance id on Aura Free *(or set `NEO4J_ENABLED=false` to skip the graph)* |
| `OBJECT_STORE_ENDPOINT/_ACCESS_KEY/_SECRET_KEY/_BUCKET` | from R2 (§0) |
| `OPENAI_API_KEY` | **required** (OpenAI) |
| `GOOGLE_API_KEY` | **required** (Gemini) |
| `JWT_SECRET` | `python -c "import secrets;print(secrets.token_hex(32))"` |
| `TOKEN_ENC_KEY` | `python -c "from cryptography.fernet import Fernet;print(Fernet.generate_key().decode())"` |
| `APP_PASSWORD` | the password you'll log in with |
| `CORS_ORIGINS` | your Vercel URL (§2) |
| `INGEST_DOMAIN` | e.g. `deals.yourdomain.com` |
| `GOOGLE_CLIENT_ID/_SECRET`, `MSGRAPH_CLIENT_ID/_SECRET/_TENANT` | from the existing OAuth apps |
| `GOOGLE_REDIRECT_URI` | `https://<render-api-host>/v1/auth/google/callback` |
| `MSGRAPH_REDIRECT_URI` | `https://<render-api-host>/v1/auth/microsoft/callback` |

> Paid mode **won't boot** without `OPENAI_API_KEY` + `GOOGLE_API_KEY` and `EMBEDDING_DIM=1536`
> (already set in `render.yaml`). That's by design (fail-fast).

## 4. Close the loop (after you have both URLs)
1. In Render, set `CORS_ORIGINS` = the Vercel URL, and `GOOGLE_REDIRECT_URI` /
   `MSGRAPH_REDIRECT_URI` = the Render API URL callbacks above. Save (services redeploy).
2. In Vercel, confirm `NEXT_PUBLIC_API_URL` = the Render API URL. Redeploy if changed.
3. **Register the production OAuth callbacks (byte-exact):**
   - Google Cloud Console → the OAuth client → Authorized redirect URIs →
     `https://<render-api-host>/v1/auth/google/callback`
   - Azure Portal → the app registration → Redirect URIs →
     `https://<render-api-host>/v1/auth/microsoft/callback`
   - Move the Google OAuth consent screen out of "Testing" (or keep your accounts as Test users).

## 5. Smoke test
Open the Vercel URL → sign in (`APP_PASSWORD`) → create a deal → connect Gmail/Outlook
(consent) → send yourself a mail on the connected account → it appears as an item →
ask the brain a question and confirm a cited answer → download the deal export.

---

### Notes
- **Migrations** run automatically on each `alatris-api` boot (idempotent). Keep the API at
  **1 instance**; if you scale it, move `alembic upgrade head` to a Render pre-deploy command.
- **Cost:** Render workers need a paid instance type (3 small services). Neon/Upstash/Qdrant/
  Neo4j/R2 all have free tiers adequate for a pilot.
- **Without the graph:** set `NEO4J_ENABLED=false` — everything works; graph views degrade.
