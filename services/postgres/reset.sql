-- Run as the superuser after every sandboxed command (and before the first one): leaves exactly a role `app` and an empty database `app`.
-- A server that crashed during the command (and recovered) has lost the mark setup.sql made; a container that has none was started before it existed.
DO $$ BEGIN
  IF to_regclass('public.factory_mark') IS NOT NULL AND NOT EXISTS (SELECT 1 FROM public.factory_mark) THEN
    RAISE EXCEPTION 'factory-restarted: the server crashed and recovered during the command';
  END IF;
END $$;
-- A command that filled the data area may have been told "No space left on device" by an ERROR and left the server up (whether the write that failed was
-- the data or the write-ahead log is a matter of where the last segment began): the area is full all the same, and the command is told so. `area_mb`
-- is the size of the data area (the factory passes it); what is counted is what the databases and the log hold, with a margin for the rest.
SELECT (coalesce((SELECT sum(pg_database_size(oid)) FROM pg_database), 0) + coalesce((SELECT sum(size) FROM pg_ls_waldir()), 0))
       >= (:area_mb - 12) * 1024 * 1024 AS area_full \gset
\if :area_full
  DO $$ BEGIN RAISE EXCEPTION 'factory-full: the data area is full'; END $$;
\endif
SELECT pg_terminate_backend(pid) FROM pg_stat_activity WHERE usename = 'app';
-- A database the build made a template cannot be dropped: clear that first (the owner may set it), then drop it.
SELECT format('ALTER DATABASE %I IS_TEMPLATE false', datname), format('DROP DATABASE %I WITH (FORCE)', datname) FROM pg_database
  WHERE datname NOT IN ('postgres','template0','template1') \gexec
DROP ROLE IF EXISTS app;
CREATE ROLE app LOGIN CREATEDB NOSUPERUSER NOCREATEROLE NOREPLICATION NOBYPASSRLS CONNECTION LIMIT 30;
CREATE DATABASE app OWNER app TEMPLATE template1;
