-- Run once per container, as the superuser, before the first reset.
REVOKE CONNECT, TEMPORARY ON DATABASE postgres, template1 FROM PUBLIC;
-- A mark that only a server that has not crashed still has: crash recovery empties an unlogged table. reset.sql looks for it, so a command that
-- crashed the server (a full data area, a mutant that kills a backend) is found even when the server came back and the build's own exit was 0.
CREATE UNLOGGED TABLE factory_mark AS SELECT 1 AS ok;
REVOKE ALL ON factory_mark FROM PUBLIC;
