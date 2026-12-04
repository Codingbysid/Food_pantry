# Security architecture

This describes the Food app in this repository (Pantry). It is not a certification.
The exercise app is a separate codebase and was not inspected.

## What is actually deployed

| Piece | Where | Evidence |
|---|---|---|
| Frontend | Vercel, `frontend/` | `DEPLOYMENT.md`, `https://food-pantry-chi.vercel.app` |
| API | Railway Docker, not a Google Cloud service in this repo | `railway.toml`, `Dockerfile`, `start.sh`, `/health` reads `RAILWAY_GIT_COMMIT_SHA` |
| Database and auth | Supabase Postgres and Supabase Auth | `backend/auth.py`, `supabase/*.sql` |
| Model | Gemini via `google-genai`, default `gemini-3.8-flash` | `backend/services/extractor.py`, `adapter.py` |
| Reel metadata fallback | Apify actor `apify/instagram-scraper`, only after yt-dlp fails | `backend/services/extractor.py` |
| Reel download | yt-dlp against a canonical Instagram URL | same file |

No Cloud Run, Cloud Functions, GKE, Cloud Tasks, or Secret Manager configuration exists in this repository. Google Cloud was not selected because the running API is Railway. Putting secrets in Secret Manager would be a new platform, not a fit for the current host.

## Trust boundaries

```text
Browser (Supabase JS session in local storage)
  |  Authorization: Bearer <access token>
  |  CORS does not carry the token; the app sets the header
  v
Vercel frontend  -- does not proxy the API
  |
  v
Railway API (public URL; Vercel firewall does not cover it)
  |  verifies JWT signature, expiry, audience, issuer, role
  |  ignores client user ids in production
  |  service-role Supabase key
  v
Supabase Postgres (RLS enabled, bypassed by the service role)
Gemini, Apify, Instagram / CDN
```

The browser calls the Railway URL directly (`NEXT_PUBLIC_API_URL`). Authentication is enforced on that URL. A request that never touches Vercel still needs a valid Supabase access token.

## Session choice

The app already uses Supabase Auth. Passwords are stored and hashed by Supabase, not by this API. This change does not add a second password database or custom cryptography.

The access token is sent as a bearer header. It is not a cookie, so cookie CSRF does not apply to API mutations. A malicious website cannot attach the token unless it can read the Supabase session (XSS). Mitigations in this change:

- React renders recipe text as text.
- The frontend sets an enforced `frame-ancestors 'none'` policy and a report-only content security policy. The report-only policy is not an enforcement boundary yet.
- Account deletion asks for the current password and checks it with `sign_in_with_password` before the admin delete.
- Sign out all devices stores a revocation stamp and asks Supabase to revoke refresh tokens.

Residual window: this API verifies the access token locally. Supabase invalidates refresh tokens on global sign-out. An access token that was already issued still has a valid signature until `exp` (Supabase’s default is about one hour). After sign-out-all, this API rejects that token when the revocation stamp is visible to the instance. The stamp is process-local until `supabase/security_controls.sql` is applied; after that, production reads `auth_session_revocations`. A failed read of that table does not lock every request; the local stamp still applies on the instance that handled the logout.

There is no server-side session cookie and no `__Host-` cookie. Adding one would require a same-origin backend-for-frontend and would change the working login. That was not introduced.

## Authorization

`get_current_user_id` returns the `sub` of a verified token. Production rejects a missing token and ignores `X-User-Id`. Routes scope recipes, pantry, shopping, adaptations, profile, and cook events with `visible_to` / `user_id`. Knowing a UUID is not enough: another user’s row returns 404 or is omitted.

The service-role key bypasses row level security. The policies in `supabase/auth_user_scoping.sql` protect direct client access with the anon key. They do not constrain the API. Every new query has to keep the user filter. That is a remaining design risk, not a demonstrated cross-user read in the current routes.

Client JSON cannot set `user_id`, role, or a subscription tier. Those fields are not on the write models.

## Imports

`POST /api/recipes/ingest-url` requires a verified user in production, accepts only a canonical `https://www.instagram.com/{reel|p}/{id}/` URL, then reserves a daily quota, then runs extraction. The extraction is still synchronous in the request. There is no queue, outbox, or worker process in this repository. The pseudocode worker was not invented on top of Railway.

Provider-returned media URLs are fetched with `safe_get`: HTTPS, allowlisted CDN hostnames, no credentials, no custom port, DNS answers that are all public, and the TCP connection pinned to that public address. Redirects are checked again. The body is capped. Authorization headers and cookies are not forwarded.

yt-dlp is only started with the canonical Instagram URL, only the Instagram extractor is enabled, and environment proxies are disabled. `GuardedYoutubeDL` rejects a request URL that is not an allowlisted HTTPS host on port 443. While that download runs, `socket.create_connection` on the downloader thread connects only to a public address returned for that host. Other threads are unchanged. A redirect to a private, link-local, or off-list destination fails closed.

Apify is called only at `https://api.apify.com` with the server token. The actor id is restricted to a safe character set.

## Quotas

Development uses one in-process counter shared by every thread in that process. Production calls `reserve_api_usage` once per action. That Postgres function locks the user row and the application row in a single transaction, then increments both or neither. Two Railway instances therefore share the same counters. If the function is missing, the user id is not a UUID, or the call errors, imports, chat, adaptation, and pantry parsing return 503 and do not call Gemini. Set `EXPENSIVE_FEATURES_ENABLED=0` to stop those features without a code rollback. `QUOTA_STORE=memory` forces the in-process counter. `QUOTA_STORE=supabase` forces the shared function outside production.

Initial limits, chosen for a small beta rather than a published customer plan:

- 20 imports per user per UTC day
- 40 chat, adapt, and pantry-parse calls per user per UTC day
- 500 of those actions per day for the whole app

A failed provider call still consumes the reservation. That avoids a retry loop that refunds itself. These are application counters, not a Gemini or Apify billing cap.

## AI output

Gemini is called with a response schema and no tools. Captions and user messages are fenced as untrusted source text. Parsed JSON is validated by Pydantic. Strings that claim the result is allergy-safe, allergen-free, medically cleared, or doctor approved get an explicit warning that the result is not certified. Prompt instructions are not treated as a security boundary.
