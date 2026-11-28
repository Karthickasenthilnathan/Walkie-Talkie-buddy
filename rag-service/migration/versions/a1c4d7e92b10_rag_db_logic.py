"""rag db logic: roles, trigger functions, RLS policies, grants

Things Alembic autogenerate cannot produce from the models.

Run this migration as the role that OWNS the tables (the normal migration role). Ownership matters:
rag.accessible_repo_ids() is SECURITY DEFINER and reads repositories/repository_members as that
owner, so those two tables deliberately do NOT use FORCE ROW LEVEL SECURITY (the owner must be able
to read them or the helper returns nothing / recurses through its own policy). Never make
rag_api or rag_worker the owner of the tables or of the function.

rag_api / rag_worker are NOLOGIN groups. Attach your real login roles either by setting
RAG_API_LOGIN_ROLE / RAG_WORKER_LOGIN_ROLE when running this migration, or manually:
    GRANT rag_api    TO <app_login_role>;
    GRANT rag_worker TO <worker_login_role>;
Login roles must not be superusers or have BYPASSRLS, or RLS is skipped.

Revision ID: a1c4d7e92b10
Revises: 8fce5f19ee8f
Create Date: 2026-11-25 17:00:00.000000

"""
from typing import Sequence, Union

import os

from alembic import op

revision: str = "a1c4d7e92b10"
down_revision: Union[str, Sequence[str], None] = "8fce5f19ee8f"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

# One statement per op.execute (works with psycopg2 AND asyncpg).
UPGRADE_STATEMENTS = [
# ---- roles -----------------------------------------------------------------
"""DO $$ BEGIN
  IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'rag_api')    THEN CREATE ROLE rag_api    NOLOGIN; END IF;
  IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'rag_worker') THEN CREATE ROLE rag_worker NOLOGIN; END IF;
END $$""",
# ---- helper functions ------------------------------------------------------
"""CREATE OR REPLACE FUNCTION rag.current_user_id() RETURNS uuid
LANGUAGE sql STABLE AS
$$ SELECT nullif(current_setting('app.current_user_id', true), '')::uuid $$""",
"""CREATE OR REPLACE FUNCTION rag.set_updated_at() RETURNS trigger
LANGUAGE plpgsql AS
$$ BEGIN NEW.updated_at = now(); RETURN NEW; END $$""",
"""CREATE TRIGGER trg_repositories_updated BEFORE UPDATE ON rag.repositories
  FOR EACH ROW EXECUTE FUNCTION rag.set_updated_at()""",
"""CREATE TRIGGER trg_files_updated BEFORE UPDATE ON rag.files
  FOR EACH ROW EXECUTE FUNCTION rag.set_updated_at()""",
# ---- scope-inheritance triggers (fill repository_id / overlay_owner_id) ----
"""CREATE OR REPLACE FUNCTION rag.inherit_scope_from_file() RETURNS trigger
LANGUAGE plpgsql AS $$
BEGIN
  SELECT repository_id, overlay_owner_id INTO NEW.repository_id, NEW.overlay_owner_id
  FROM rag.files WHERE id = NEW.file_id;
  RETURN NEW;
END $$""",
"""CREATE OR REPLACE FUNCTION rag.inherit_scope_from_version() RETURNS trigger
LANGUAGE plpgsql AS $$
BEGIN
  SELECT repository_id, overlay_owner_id INTO NEW.repository_id, NEW.overlay_owner_id
  FROM rag.file_versions WHERE id = NEW.file_version_id;
  RETURN NEW;
END $$""",
"""CREATE OR REPLACE FUNCTION rag.inherit_scope_from_chunk() RETURNS trigger
LANGUAGE plpgsql AS $$
BEGIN
  SELECT repository_id, overlay_owner_id INTO NEW.repository_id, NEW.overlay_owner_id
  FROM rag.chunks WHERE id = NEW.chunk_id;
  RETURN NEW;
END $$""",
"""CREATE TRIGGER trg_file_versions_scope BEFORE INSERT ON rag.file_versions
  FOR EACH ROW EXECUTE FUNCTION rag.inherit_scope_from_file()""",
"""CREATE TRIGGER trg_chunks_scope BEFORE INSERT ON rag.chunks
  FOR EACH ROW EXECUTE FUNCTION rag.inherit_scope_from_version()""",
"""CREATE TRIGGER trg_chunk_embeddings_scope BEFORE INSERT ON rag.chunk_embeddings
  FOR EACH ROW EXECUTE FUNCTION rag.inherit_scope_from_chunk()""",
"""CREATE TRIGGER trg_file_imports_scope BEFORE INSERT ON rag.file_imports
  FOR EACH ROW EXECUTE FUNCTION rag.inherit_scope_from_version()""",
# ---- RLS -------------------------------------------------------------------
"""CREATE OR REPLACE FUNCTION rag.accessible_repo_ids() RETURNS SETOF uuid
LANGUAGE sql STABLE SECURITY DEFINER SET search_path = rag, pg_temp AS $$
  SELECT m.repository_id
  FROM rag.repository_members m
  JOIN rag.repositories r ON r.id = m.repository_id
  WHERE m.user_id = rag.current_user_id()
    AND r.status <> 'deletion_pending'          -- deletion blocks new queries immediately
$$""",
"""DO $$
DECLARE t text;
BEGIN
  FOREACH t IN ARRAY ARRAY['files','file_versions','chunks','chunk_embeddings','file_imports'] LOOP
    EXECUTE format('ALTER TABLE rag.%I ENABLE ROW LEVEL SECURITY', t);
    EXECUTE format('ALTER TABLE rag.%I FORCE ROW LEVEL SECURITY', t);
    EXECUTE format($p$CREATE POLICY api_read ON rag.%I FOR SELECT TO rag_api
      USING (repository_id IN (SELECT rag.accessible_repo_ids())
             AND (overlay_owner_id IS NULL OR overlay_owner_id = rag.current_user_id()))$p$, t);
  END LOOP;
END $$""",
"ALTER TABLE rag.repositories ENABLE ROW LEVEL SECURITY",
# NOTE: no FORCE on repositories / repository_members - see module docstring.
"""CREATE POLICY api_read ON rag.repositories FOR SELECT TO rag_api
  USING (id IN (SELECT rag.accessible_repo_ids()) OR owner_user_id = rag.current_user_id())""",
"""CREATE POLICY api_insert ON rag.repositories FOR INSERT TO rag_api
  WITH CHECK (owner_user_id = rag.current_user_id())""",
"ALTER TABLE rag.repository_members ENABLE ROW LEVEL SECURITY",
"""CREATE POLICY api_read ON rag.repository_members FOR SELECT TO rag_api
  USING (user_id = rag.current_user_id())""",
"ALTER TABLE rag.rag_queries ENABLE ROW LEVEL SECURITY",
"ALTER TABLE rag.rag_queries FORCE ROW LEVEL SECURITY",
"""CREATE POLICY api_all ON rag.rag_queries FOR ALL TO rag_api
  USING (user_id = rag.current_user_id()) WITH CHECK (user_id = rag.current_user_id())""",
"ALTER TABLE rag.rag_query_citations ENABLE ROW LEVEL SECURITY",
"ALTER TABLE rag.rag_query_citations FORCE ROW LEVEL SECURITY",
"""CREATE POLICY api_all ON rag.rag_query_citations FOR ALL TO rag_api
  USING (EXISTS (SELECT 1 FROM rag.rag_queries q WHERE q.id = query_id AND q.user_id = rag.current_user_id()))
  WITH CHECK (EXISTS (SELECT 1 FROM rag.rag_queries q WHERE q.id = query_id AND q.user_id = rag.current_user_id()))""",
"""DO $$
DECLARE t text;
BEGIN
  FOREACH t IN ARRAY ARRAY['repositories','repository_members','files','file_versions','chunks',
                           'chunk_embeddings','file_imports','rag_queries','rag_query_citations'] LOOP
    EXECUTE format('CREATE POLICY worker_all ON rag.%I FOR ALL TO rag_worker USING (true) WITH CHECK (true)', t);
  END LOOP;
END $$""",
# ---- grants ----------------------------------------------------------------
"GRANT USAGE ON SCHEMA rag TO rag_api, rag_worker",
# rag_api gets SELECT only on RLS-protected tables + the model registry. NOT developer_devices
# (token hashes), commits, indexing_jobs, webhook_deliveries or audit_log: those have no RLS.
"""GRANT SELECT ON rag.repositories, rag.repository_members, rag.files, rag.file_versions,
  rag.chunks, rag.chunk_embeddings, rag.file_imports, rag.rag_queries, rag.rag_query_citations,
  rag.embedding_models TO rag_api""",
"GRANT INSERT ON rag.repositories, rag.rag_queries, rag.rag_query_citations, rag.audit_log TO rag_api",
"GRANT UPDATE ON rag.rag_queries TO rag_api",
"GRANT SELECT, INSERT, UPDATE, DELETE ON ALL TABLES IN SCHEMA rag TO rag_worker",
"REVOKE UPDATE, DELETE, TRUNCATE ON rag.audit_log FROM rag_api, rag_worker",
]


def upgrade() -> None:
    for stmt in UPGRADE_STATEMENTS:
        op.execute(stmt)

    # Attach real login roles to the NOLOGIN groups (optional; fails loudly if the role is missing).
    quote = op.get_bind().dialect.identifier_preparer.quote
    for env_var, group in (("RAG_API_LOGIN_ROLE", "rag_api"), ("RAG_WORKER_LOGIN_ROLE", "rag_worker")):
        login_role = os.environ.get(env_var)
        if login_role:
            op.execute(f"GRANT {group} TO {quote(login_role)}")


def downgrade() -> None:
    # Policies/triggers/grants disappear when the tables are dropped by the previous migration's
    # downgrade; only the standalone functions need explicit removal.
    for fn in ("rag.accessible_repo_ids()", "rag.inherit_scope_from_chunk()",
               "rag.inherit_scope_from_version()", "rag.inherit_scope_from_file()",
               "rag.set_updated_at()", "rag.current_user_id()"):
        op.execute(f"DROP FUNCTION IF EXISTS {fn} CASCADE")
