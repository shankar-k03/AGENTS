# ImportProfit AI

ImportProfit AI is an existing HTML/JavaScript frontend served by Vite, a FastAPI backend, Supabase Auth/PostgreSQL, and NVIDIA-hosted AI models.

## Local setup

1. Copy `backend/.env.example` to `backend/.env` and set the Supabase project URL, server-only service-role key, and NVIDIA API key. Never put either secret key in the frontend environment.
2. Copy `frontend/.env.example` to `frontend/.env` and set the same Supabase project URL, the Supabase **publishable/anon** key, and the backend URL. The browser must never receive the service-role key or NVIDIA key.
3. Install backend dependencies and start the API from the project root:

   ```powershell
   python -m venv .venv
   .\.venv\Scripts\python.exe -m pip install -r backend\requirements-lock.txt
   .\.venv\Scripts\python.exe -m uvicorn backend.main:app --reload --host 127.0.0.1 --port 8000
   ```

4. In a second PowerShell terminal, install frontend dependencies and start Vite:

   ```powershell
   npm.cmd --prefix frontend install
   npm.cmd --prefix frontend run dev
   ```

5. Open `http://127.0.0.1:5500`. Vite serves `frontend/index.html` and its `frontend/theme.css` stylesheet. The backend health endpoint is `http://127.0.0.1:8000/health`.

## Tests

Run the API and calculation tests with:

```powershell
.\.venv\Scripts\python.exe -m unittest discover -s backend\tests -v
```

Run the frontend parser and inline-script checks with:

```powershell
npm.cmd --prefix frontend test
```

## Database migration

 The application includes `supabase/migrations/202612040001_business_command_desk.sql`. Supplier contacts, product archives, idempotent sale and purchase requests, AI conversation history, approvals, notifications, automation records, and inventory movement tracking depend on its additive schema and RPC functions. Product archives require owner approval and keep historical records. **This migration has already been applied to the hosted Supabase project `AGENT`** and the resulting schema, RLS policies, and RPC function grants were verified on 5 December 2026. Do not reapply it manually to that project.

All 17 public tables have RLS enabled and an owner-scoped policy. Authenticated API requests are verified through Supabase Auth; the request JWT is forwarded to PostgREST so database operations execute in the user's security context. The service-role client is reserved for trusted operations without a user request. Never expose the service-role key or NVIDIA API key to the browser.

## Environment variables

| File | Variable | Purpose |
| --- | --- | --- |
| `backend/.env` | `SUPABASE_URL` | Supabase project URL |
| `backend/.env` | `SUPABASE_SERVICE_ROLE_KEY` | Server-only database client and token verification |
| `backend/.env` | `NVIDIA_API_KEY` | Server-only NVIDIA inference access |
| `backend/.env` | `AI_MODEL` | Optional NVIDIA chat model override |
| `backend/.env` | `LOG_LEVEL` | Python log level; defaults to `INFO` |
| `backend/.env` | `FRONTEND_ORIGIN` | Allowed browser origin; comma-separated origins can be supplied as `FRONTEND_ORIGINS` |
| `frontend/.env` | `VITE_SUPABASE_URL` | Supabase Auth endpoint |
| `frontend/.env` | `VITE_SUPABASE_PUBLISHABLE_KEY` | Browser-safe Supabase publishable/anon key |
| `frontend/.env` | `VITE_API_BASE` | FastAPI base URL |

Only publishable Supabase keys belong in the frontend. Keep `.env` files out of version control and deployment logs. The backend has direct dependency constraints in `backend/requirements.txt` and a fully resolved lock in `backend/requirements-lock.txt`.

## Deployment notes

- Deploy the frontend as a static site with the `frontend` directory as its Vite root and `npm run build` as the build command. Publish the generated `frontend/dist` directory.
- Deploy the backend as a Python 3.13 ASGI service with `uvicorn backend.main:app --host 0.0.0.0 --port $PORT` (adapt the port binding to the host's requirements). Set backend secrets in the host's secret manager, not in the image or repository.
- Set the production frontend origin in `FRONTEND_ORIGIN` or `FRONTEND_ORIGINS`, and set the frontend `VITE_API_BASE` to the deployed API URL before building.
- Configure Supabase Auth redirect URLs for the deployed frontend and verify token expiry, email confirmation, and account recovery settings.
- Back up PostgreSQL before applying the migration. Test restore procedures and verify table ownership, RLS policies, function grants, and user isolation using separate accounts.
- `/health` is a process health check only; it does not verify Supabase or NVIDIA availability. The in-memory AI request limit is per process and resets on restart. Scheduled automation is not running in the cloud: API runs are manual until a durable scheduler is configured.
- No external hosting, database migration, website publishing, or paid service has been triggered by local development.
