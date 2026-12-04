# Security audit

Target: OWASP ASVS Level 2 as a design bar. This is not a certification, a penetration test, or a claim that the app is fully secure.

Scope is this Food repository only. The exercise app was not available. Google Cloud was not used: the API is a Railway Docker service and the frontend is Vercel. Settings that live only in those dashboards are marked unverified.

Reviewed: 2026-12-04. Next review: 2026-03-04, or sooner if auth, imports, or the quota SQL change.

## Status

| Area | Before | After this change | Verification |
|---|---|---|---|
| JWT audience optional, issuer unchecked | Verified in `backend/auth.py` | Audience `authenticated` required. Issuer required when `SUPABASE_URL` is set. `service_role` and `alg: none` rejected. | `tests/test_security_controls.py`, `tests/test_auth_parity.py` |
| CORS `https://.*\.vercel.app` with credentials | Verified in `backend/main.py` | Exact `ALLOWED_ORIGINS`. Production default is `https://food-pantry-chi.vercel.app` only. | Unit test of `_cors_origins` |
| `POST /api/recipes/ingest-fallback` and `POST /api/pantry/parse` had no auth dependency | Verified | Both use `get_current_user_id`. Production returns 401 with no token. | Fallback test |
| Instagram normalizer accepted non-Instagram URLs and fetched them | Verified in `normalize_instagram_url` and `urlopen` | Canonical reel/post URL only. Media fetch pins a public resolved address and caps bytes. | URL and SSRF fixture tests |
| No shared quota; paid calls were unbounded | Verified | One Postgres transaction reserves the user and application counters together. Production fails closed if that function is missing. Kill switch `EXPENSIVE_FEATURES_ENABLED`. | Shared-store test, one-RPC test, 503 test |
| Account delete trusted the access token alone | Verified | Requires `DELETE` plus the current password via Supabase sign-in. | Updated auth test |
| Logout-all not implemented | Verified | `POST /api/account/sessions/revoke` plus a settings button. Residual access-token window documented in the runbook. | Token rejected after revoke in test |
| OpenAPI and error traces | Docs on by default. Unhandled errors already hid the stack from clients. | Docs off when `ENV=production`. API responses are `no-store`. | Code inspection. Live header check not run on production. |
| Service role bypasses RLS | Verified. Policies exist for the anon key. | Unchanged. App-level `user_id` filters remain the API control. | Existing isolation tests |
| CSP | None | `frame-ancestors` enforced. Broader policy is report-only until a browser pass shows no breakage. | Not deployed |
| Secret scan in CI | None | `scripts/secret_scan.py` on tracked files | Local run with the tests |
| Google Cloud / Secret Manager | Not in repo | Not added. Would be a new platform. | Repo inspection |
| MFA, leaked-password list, email rate limits | Supabase dashboard | Not changed from here | Unverified |
| Synchronous import, no worker | Verified | Left synchronous. A fake queue would not match Railway. | Code inspection |

## Findings that were fixed in code

1. **Any Vercel site could be a credentialed CORS origin.** Evidence: `allow_origin_regex=r"https://.*\.vercel\.app"`. Prerequisite: a victim browser on a malicious `*.vercel.app` page, and a token the page can attach. Bearer tokens are not cookies, so this was not classic CSRF, but it allowed any Vercel frontend to call the API if it obtained a token. Fix: exact origins.

2. **Tokens without an audience, or from another issuer sharing a secret, were accepted.** Evidence: `verify_aud: False` and no `iss` check. Fix: require `aud=authenticated` and `iss={SUPABASE_URL}/auth/v1`.

3. **Caption and grocery-photo extraction were unauthenticated in every environment, including production.** They call Gemini. Fix: the same auth dependency as the rest of the API, plus a quota reservation before the model call.

4. **User-supplied URLs could leave Instagram and be fetched with `urlopen`.** Provider video URLs were also fetched with no host or IP check. Fix: canonicalize first; `safe_get` for Open Graph and Apify media.

5. **Cost abuse had no shared counter and no kill switch.** Fix: `services/quotas.py` and `supabase/security_controls.sql`.

6. **Account deletion and “sign out everywhere” did not re-check the password or revoke tokens.** Fix: password reauth and a revocation stamp.

## Findings not closed

| Item | Why it remains | Review |
|---|---|---|
| Service-role queries bypass RLS | Rewriting every query onto the user JWT is a separate migration and can lock existing rows with a null `user_id`. | 2026-03-04 |
| yt-dlp still uses its own HTTP handler after the guard accepts the first URL | The downloader thread now rejects off-list hosts, non-443 ports, and private addresses before connecting. A CDN hostname that is on the allowlist can still be reached. | 2026-03-04 |
| Access tokens remain valid until `exp` on instances that cannot see the revocation row | Needs the SQL file applied. Supabase also keeps the access token valid until expiry for refresh-token revocation alone. | Before production deploy |
| Report-only CSP still allows inline scripts if it were the only policy | The enforced policy is frame ancestors, object, and base URI only. | After a staging browser pass |
| No customer data export | Deletion exists. Export was not added in this pass. | 2026-03-04 |
| Login throttling and MFA | Owned by Supabase Auth, not this API. Dashboard settings were not changed. | Operator |
| Preview Vercel deployments | Not given a separate Supabase project. Do not put production `ALLOWED_ORIGINS` on a preview, and do not point a preview at the production API until its origin is an explicit decision. | Before inviting preview users |
| HSTS `includeSubDomains` and preload | Not enabled. The header is `max-age=15552000` only. | Revisit if the DNS zone is dedicated |

## Route matrix

Authentication “bearer” means a verified Supabase access token. In `ENV=development` or `test` only, `X-User-Id` is accepted when no Authorization header is sent. Production never accepts that header. Validation is the Pydantic model plus the extra checks noted. Quotas apply only in the API process; “daily” means the new counter.

| Method | Route | Auth | Authorization | Validation | Limit | Sensitivity | External cost |
|---|---|---|---|---|---|---|---|
| GET | `/health` | Public | None | None | None | Revision only | None |
| GET | `/` | Public | None | None | None | None | None |
| POST | `/api/recipes/ingest-url` | Bearer | User scoped duplicate check | Canonical Instagram URL | 20/day import + global | Recipe, caption | yt-dlp, Apify, Gemini |
| POST | `/api/recipes/ingest-fallback` | Bearer | No row until save | Image signature, 4 files, 5 MB, caption length | 20/day import | Caption, photos | Gemini |
| POST | `/api/recipes` | Bearer | `user_id` from token | Recipe schema limits | None | Recipe | None |
| GET | `/api/recipes` | Bearer | Owner filter | Tag query | None | Recipes | None |
| GET/PATCH/DELETE | `/api/recipes/{id}` | Bearer | Owner or 404 | Recipe schema | None | Recipe | None |
| POST | `/api/recipes/{id}/adapt` | Bearer | Owner recipe and pantry | Message length | 40/day AI | Pantry, allergies | Gemini |
| GET/POST | `/api/recipes/{id}/adaptations` | Bearer | Owner | Adaptation schema | None | Adaptation | None |
| POST | `/api/chat` | Bearer | Owner pantry and recipe | Message length | 40/day AI | Pantry, allergies | Gemini |
| GET | `/api/recommendations/tonight` | Bearer | Owner rows | Tag | None | Pantry, recipes | None |
| POST | `/api/pantry/parse` | Bearer | No write | Image signature, text length | 40/day AI | Grocery text, photo | Gemini |
| POST | `/api/pantry/confirm` | Bearer | Writes `user_id` | Item schema | None | Pantry | None |
| GET/PATCH/DELETE | `/api/pantry` and `/api/pantry/{id}` | Bearer | Owner | Item schema | None | Pantry | None |
| POST | `/api/pantry/staples/sync`, `/match` | Bearer | Owner | Name list | None | Pantry | None |
| POST | `/api/pantry/{id}/add-stock`, `set-remaining`, `mark-out` | Bearer | Owner | Quantity | None | Stock | None |
| POST | `/api/pantry/quantity-check`, `/cook/preview` | Bearer | Owner pantry | Ingredient list | None | Stock | None |
| POST | `/api/pantry/cook/confirm`, undo routes | Bearer | Owner rows, idempotency key | Cook lines | None | Stock | None |
| GET/POST/PATCH/DELETE | `/api/shopping-list` | Bearer | Owner | Item schema | None | Shopping | None |
| POST | `/api/shopping-list/move-to-pantry`, `/transfer`, `/from-deficits` | Bearer | Owner | Transfer schema | None | Shopping, pantry | None |
| GET/PUT | `/api/profile` | Bearer | Owner profile | Tag lists | None | Allergies, diet | None |
| DELETE | `/api/account` | Bearer + password | That user only | `DELETE` and password | None | Account | Supabase Auth |
| POST | `/api/account/sessions/revoke` | Bearer | That user only | None | None | Sessions | Supabase Auth |

There is no admin route, webhook, or billing endpoint. Cook confirm is the state-changing cook path; GET routes do not mutate inventory.

Tests covering this matrix live in `backend/tests/`. Isolation and forged-token cases were already in `test_auth_parity.py` and `test_reliability.py`. New cases are in `test_security_controls.py`.

## What was run

- Backend `pytest`: 102 passed, 22 subtests. Providers and production were mocked. No live Instagram, Apify, Gemini, or production account was attacked.
- Frontend `npm run lint`, `npx tsc --noEmit`, and `npm run build` (Next.js 16.4.6) succeeded.
- `scripts/secret_scan.py` on tracked files found no private keys or service-role tokens.

Not run: a signed-in browser pass of the new settings controls. They are not on the production site, and this revision was not deployed. Supabase MFA, leaked-password protection, and Vercel preview protection were not inspected in the dashboards.
