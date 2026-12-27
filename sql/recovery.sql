-- Optional Supabase setup after numbered migrations. Run as project owner.
-- Enable pg_cron and pg_net. In Vault add tomato_recovery_token (same value
-- as OUTBOX_RECOVERY_TOKEN). Replace the example URL with your fixed origin.
DO $setup$
DECLARE
    endpoint constant text := 'https://replace-me.invalid/_internal/recover';
BEGIN
    IF endpoint LIKE '%replace-me.invalid%' OR NOT EXISTS (
        SELECT 1 FROM vault.decrypted_secrets
        WHERE name='tomato_recovery_token' AND length(decrypted_secret)>=32
    ) THEN
        RAISE EXCEPTION 'Configure endpoint and Vault secret first';
    END IF;
    PERFORM cron.schedule('tomato-outbox', '5 seconds', format($job$
        SELECT net.http_post(
            url := %L,
            headers := jsonb_build_object(
                'Content-Type','application/json',
                'Authorization','Bearer ' || decrypted_secret
            ),
            body := '{}'::jsonb,
            timeout_milliseconds := 15000
        ) FROM vault.decrypted_secrets
        WHERE name='tomato_recovery_token' AND EXISTS (
            SELECT 1 FROM tomato.outbox WHERE processed_at IS NULL AND published_at IS NULL
            AND created_at < statement_timestamp()-interval '5 seconds'
        )
    $job$, endpoint));
END
$setup$;
