-- Supabase Cron setup for M4C (apply manually on the hosted Supabase project).
-- This is deliberately NOT a migration: local PostgreSQL harnesses do not have
-- pg_cron/pg_net, and a hosted project must configure secrets first.
--
-- 1. In Supabase Dashboard -> Database -> Extensions, enable `pg_cron`
--    and `pg_net` (schema: extensions).
-- 2. Store the Edge Function URL and service-role/anon key in Vault, or set
--    them as Edge Function secrets. Never hard-code them in SQL.
-- 3. Update the cron cadence below (default: every minute).

-- select vault.create_secret('https://<project>.supabase.co/functions/v1/scheduler-dispatch', 'blitz_dispatch_url');
-- select vault.create_secret('<service-role key>', 'blitz_service_role_key');

-- select cron.schedule(
--   'blitz-scheduler-dispatch',
--   '*/1 * * * *',
--   $$
--   select net.http_post(
--     url := (select decrypted_secret from vault.decrypted_secrets where name = 'blitz_dispatch_url'),
--     headers := jsonb_build_object(
--       'Content-Type', 'application/json',
--       'Authorization', 'Bearer ' || (select decrypted_secret from vault.decrypted_secrets where name = 'blitz_service_role_key')
--     ),
--     body := '{}'::jsonb,
--     timeout_milliseconds := 15000
--   );
--   $$
-- );

-- Edge Function secrets (set via Supabase CLI/dashboard, never in git):
--   API_PUBLIC_URL=https://<your-api-host>
--   INTERNAL_DISPATCH_SECRET=<same value as the FastAPI INTERNAL_DISPATCH_SECRET>
--   DISPATCH_MAX_WORKER_TICKS=5

-- Notes:
-- - Cron may run late, be duplicated or be skipped. All idempotency and
--   replay protection is enforced durably by FastAPI/PostgreSQL.
-- - The Edge Function signs every request; no shared static token is sent.
-- - Rotate INTERNAL_DISPATCH_SECRET in both locations together.
