# OpenVols frontend

React + TypeScript UI for OpenVols, built with Vite. It talks to the REST API in
`../backend` only through `/api`, which the Vite dev server proxies to uvicorn on
`localhost:8000`. Keeping the API same-origin lets the `HttpOnly` session cookie flow
without any CORS configuration.

## Running locally

Requires Node 22+.

```sh
# Terminal 1: the API (in-memory store by default). The session cookie is Secure
# by default, which plain-http development can't send back. The bootstrap email
# becomes a super admin at startup.
cd backend
OPENVOLS_API_COOKIE_SECURE=false OPENVOLS_API_BOOTSTRAP_ADMIN_EMAIL=admin@example.org \
UVICORN_RELOAD=1 uv run openvols-api

# Terminal 2: the UI at http://localhost:5173
cd frontend
npm install
npm run dev
```

Magic-link emails aren't sent yet (issue #57). In development, the "Check your email"
page links straight to `/auth/validate` so you can sign in as the address you entered.

Only a super admin can grant roles. Sign in as the bootstrap admin and grant one with
that session, e.g. `POST /api/roles {"user_id": <id>, "type": 1}` for a manager. See
`CONTRIBUTING.md` for a seeding script.

## Scripts

| Script            | What it does                                              |
|-------------------|-----------------------------------------------------------|
| `npm run dev`     | Dev server with the `/api` proxy                          |
| `npm run build`   | Typecheck and produce `dist/`                             |
| `npm run lint`    | ESLint                                                    |
| `npm test`        | Vitest                                                    |
| `npm run gen:api` | Regenerate `src/api/schema.d.ts` from `docs/openapi.json` |

Run `gen:api` whenever the backend's routes or models change. `docs/openapi.json` is kept
current by the repo's pre-commit hook.

## Layout

- `src/api/client.ts`: the typed `openapi-fetch` client and `ApiError`, which carries
  FastAPI's `detail`, including per-field 422 messages.
- `src/api/queries.ts`: every server read and write, as TanStack Query hooks. Pages never
  call the client directly, so cache invalidation lives in one place.
- `src/lib/`: display-only helpers. Approval and waitlist decisions stay in the backend.
- `src/routes/`: one module per page; `routes/manage/` holds the manager pages.

## CI

`.github/workflows/frontend.yml` runs on changes to `frontend/` or `docs/openapi.json`. It
runs lint, tests, and the build, and fails if `src/api/schema.d.ts` is stale (run
`npm run gen:api`). `lint.yml` fails if `docs/openapi.json` is stale relative to the
backend, so the whole chain from backend models to `openapi.json` to `schema.d.ts` is
enforced.
