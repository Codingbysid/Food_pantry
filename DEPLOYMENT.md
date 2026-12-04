# Deployment

Push application commits to `Codingbysid/Food_pantry` on `main`. The existing
Vercel frontend and Railway API integrations reported successful deployments
for `d1e0ba1`. Verify their status on each new commit; a GitHub push alone is
not proof that both deployments succeeded.

## Services

- Vercel: frontend root directory `frontend`; build with `npm run build`.
  `NEXT_PUBLIC_API_URL` must point to the HTTPS Railway API, not localhost.
  Public frontend variables are embedded at build time, so changing them
  requires a new build.
- Railway: repository root, existing Dockerfile and `start.sh`.
  `/health` reports process health and the deployed Git revision when Railway
  supplies it. It does not test Supabase, Gemini or Instagram extraction.
- Supabase: SQL files in `supabase/` are NOT automatically applied by either
  application host. Review schema changes against the deployed database and
  apply migrations separately with a backup. Do not rerun bootstrap SQL on an
  existing database or claim ownership migrations are enabled without checking.
  Apply `supabase/security_controls.sql` before deploying the API revision that
  reserves quotas. Without that function, production imports and chat return
  503 instead of calling Gemini. See `docs/security-runbook.md`.

## Required backend configuration

Set `SUPABASE_URL`, `SUPABASE_SERVICE_ROLE_KEY` (or the existing `SUPABASE_KEY`),
and `GEMINI_API_KEY` in Railway, never Git. Keep the service role key out of
Vercel public variables. Instagram cookies are optional and secret.
Check the configured Gemini model is available to the account when AI calls
fail; a successful application deployment does not establish model access.

## Verification

The GitHub workflow runs backend tests, frontend lint, typechecking and build.
Existing host auto-deployments may run concurrently with CI; this workflow
does not itself gate deployment or configure branch protection.

After each push:
1. Confirm both provider statuses refer to the new commit.
2. Check Railway `/health` and its revision.
3. Open the frontend and verify pantry reads and writes in a test account.
4. Test one Reel import and one pantry-aware adaptation with actual provider
   credentials. Mocked tests do not establish live integration success.
5. Check quantity conversion, shopping transfer and cook confirmation/undo.

If a provider fails, inspect its build/runtime logs before retrying. Avoid
printing credentials or raw upstream exceptions into client responses.
