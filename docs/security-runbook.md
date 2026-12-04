# Security runbook

Do not paste secret values into tickets, logs, or chat. Rotate by creating a new value, deploying it, checking a real user action, then revoking the old value.

## Key compromise

| Secret | Where it lives | What to do |
|---|---|---|
| `GEMINI_API_KEY` | Railway only | Create a new key in Google AI Studio, set it on Railway, redeploy, run one caption import, then delete the old key. |
| `SUPABASE_KEY` / service role | Railway only | Rotate in the Supabase dashboard, update Railway, redeploy, confirm a signed-in pantry read, then revoke the old key. |
| `SUPABASE_JWT_SECRET` | Railway only | Rotating it signs everyone out. Update Railway, redeploy, and confirm new logins work. |
| `APIFY_API_TOKEN` | Railway only | Rotate in Apify, update Railway, confirm a failed yt-dlp import still reaches the caption fallback. |
| `YT_DLP_COOKIES_B64` | Railway only | Treat it as a session secret. Clear it if the burner account is untrusted. Do not collect Instagram passwords. |
| `NEXT_PUBLIC_SUPABASE_ANON_KEY` | Vercel, visible in the browser | This is the publishable key. If a service-role value was ever placed here, rotate the service role. Rotating the anon key requires a Vercel rebuild. |

This repository’s scan did not find a committed service-role token or private key. Deleting a secret from a file is not enough if it was ever pushed; rotate it.

## Session revocation

1. User chooses **Sign out all devices**, or you call `POST /api/account/sessions/revoke` with their current access token.
2. The API writes a revocation stamp and asks Supabase to revoke refresh tokens.
3. Ask the user to sign in again.
4. Expect already-issued access tokens to fail on this API once the stamp is visible. Until `supabase/security_controls.sql` is applied, another Railway instance may still accept them until `exp`.
5. Supabase dashboard → Authentication → Users → sign out user is the provider-side backup.

Account deletion requires the word `DELETE` and the current password. It calls `sign_in_with_password` and then `auth.admin.delete_user`. Backup rows in Supabase backups are not removed by this API call. Tell the user that backups can retain data after the live rows are gone. There is no separate export endpoint yet.

## Cost abuse

1. Set Railway `EXPENSIVE_FEATURES_ENABLED=0` and redeploy, or restart if the variable is read at request time (it is read per request).
2. Imports, chat, adaptation, and pantry photo/list parsing return 503. Saved recipes and pantry edits keep working.
3. Confirm Gemini and Apify dashboards stop climbing.
4. After `security_controls.sql` is applied, per-user limits are shared across instances. Before that, production fails closed on those routes because the quota function is missing. Do not deploy this API revision to production until that SQL has been applied, or paid features will stay on 503.
5. Provider billing alerts are not a hard cap. The kill switch and the daily counters are the controls this app can enforce.

## Provider outage

- Gemini or Apify errors return the existing fallback or a generic 502 with a request id. The request id is safe to copy; the response does not include the provider token.
- Instagram blocking yt-dlp is expected. The UI asks for a caption or screenshot. Do not add a proxy or a personal Instagram login to get around it.
- Supabase down: authenticated reads and writes fail. `/health` can still return ok because it does not check Supabase.

## Rollback

1. Redeploy the previous Railway image and the previous Vercel deployment.
2. The new SQL tables and function are additive. Leave them in place during a rollback. Do not drop `auth.users` or recipe tables.
3. Account deletion now requires a password. Rolling back the API without rolling back the frontend will make the new delete button fail. Roll both back together.
4. No column was dropped and no user rows are rewritten by this change.

## Recovery checks

- `GET /health` returns `status: ok` and a revision.
- A real user can sign in, open pantry, and save a manual recipe.
- A second user cannot open the first user’s recipe id.
- An unsigned or expired bearer token receives 401 on `GET /api/recipes`.
- `EXPENSIVE_FEATURES_ENABLED=1` and one caption fallback completes.

## Console steps that were not performed

- Supabase SQL `security_controls.sql` was not applied to the live project.
- Railway environment variables were not changed. Production is still the previous build.
- Vercel preview protection and a separate preview API were not configured. `ALLOWED_ORIGINS` must list every browser origin that may call the API. Preview deployments do not inherit production access in the new code, but that code is not live yet.
- Supabase leaked-password protection, MFA, and the access-token lifetime were not changed in the dashboard. MFA for an operator account has to be turned on in Supabase Auth; this app has no separate admin role.
- Google Secret Manager was not created. Railway variables remain the secret store for this stack.
- No production traffic test, load test, or destructive auth test was run against the live API.
