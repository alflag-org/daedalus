\set ON_ERROR_STOP on
BEGIN ISOLATION LEVEL REPEATABLE READ READ ONLY;
SELECT mandatory, optional FROM public.dbversion;
SELECT 'tables', count(*) FROM pg_catalog.pg_tables WHERE schemaname = 'public';
SELECT 'hosts', count(*), max(hostid) FROM public.hosts;
SELECT 'items', count(*), max(itemid) FROM public.items;
SELECT 'events', count(*), max(eventid) FROM public.events;

-- Compare the same frozen source and restored database without exporting sample values.
SELECT 'history', count(*), min(clock), max(clock) FROM public.history
UNION ALL SELECT 'history_uint', count(*), min(clock), max(clock) FROM public.history_uint
UNION ALL SELECT 'history_str', count(*), min(clock), max(clock) FROM public.history_str
UNION ALL SELECT 'history_text', count(*), min(clock), max(clock) FROM public.history_text
UNION ALL SELECT 'history_log', count(*), min(clock), max(clock) FROM public.history_log
UNION ALL SELECT 'history_bin', count(*), min(clock), max(clock) FROM public.history_bin
UNION ALL SELECT 'history_json', count(*), min(clock), max(clock) FROM public.history_json
UNION ALL SELECT 'trends', count(*), min(clock), max(clock) FROM public.trends
UNION ALL SELECT 'trends_uint', count(*), min(clock), max(clock) FROM public.trends_uint
ORDER BY 1;
COMMIT;
