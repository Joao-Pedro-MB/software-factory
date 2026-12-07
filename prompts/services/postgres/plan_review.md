
- Store. This build has a real Postgres in its gates. Reject a plan whose store is tested only through an in-memory fake or SQLite, that has no migration from the previous version with rows in it, or whose criteria say nothing about what a second connection sees after a write.
