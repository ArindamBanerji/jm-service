"""Transactional projection of effective verified labels and their category totals."""
from __future__ import annotations

from sqlalchemy import Connection, inspect


def _trigger(conn: Connection, table: str, name: str, operation: str, condition: str, body: str) -> None:
    if conn.dialect.name == "postgresql":
        conn.exec_driver_sql(f"""CREATE OR REPLACE FUNCTION {name}() RETURNS trigger
            LANGUAGE plpgsql AS $$ BEGIN {body} RETURN NULL; END $$""")
        conn.exec_driver_sql(f"""CREATE TRIGGER {name} AFTER {operation} ON {table}
            FOR EACH ROW WHEN ({condition}) EXECUTE FUNCTION {name}()""")
    else:
        conn.exec_driver_sql(f"""CREATE TRIGGER {name} AFTER {operation} ON {table}
            WHEN {condition} BEGIN {body} END""")


def source_triggers(conn: Connection) -> None:
    # Traverse towards successors only until the first verified label. Propagate
    # that decision back to the nearest verified predecessors. UNION also bounds
    # the traversal when a restored chain contains a cycle.
    for verb in ("INSERT", "UPDATE", "DELETE"):
        deleted = verb == "DELETE"
        rec = "OLD" if deleted else "NEW"
        scoped = f"p.tenant_id={rec}.tenant_id AND p.domain_id={rec}.domain_id"
        verified = "FALSE" if deleted else "NEW.verified_at IS NOT NULL"
        successor = "NULL" if deleted else "NEW.superseded_by"
        walk = f"""WITH RECURSIVE successors(next_id, verified) AS (
            SELECT p.superseded_by, p.verified_at IS NOT NULL FROM label_log p
            WHERE {scoped} AND p.label_id={successor}
            UNION SELECT p.superseded_by, p.verified_at IS NOT NULL FROM label_log p
            JOIN successors s ON p.label_id=s.next_id WHERE {scoped} AND NOT s.verified
        ), downstream(blocked) AS (SELECT EXISTS(SELECT 1 FROM successors WHERE verified)),
        ancestors(label_id, blocked, effective, climb) AS (
            SELECT {rec}.label_id, blocked OR ({verified}), ({verified}) AND NOT blocked, TRUE
            FROM downstream
            UNION SELECT p.label_id, a.blocked OR p.verified_at IS NOT NULL,
                p.verified_at IS NOT NULL AND NOT a.blocked, p.verified_at IS NULL
            FROM label_log p JOIN ancestors a ON p.superseded_by=a.label_id
            WHERE {scoped} AND a.climb
        )"""
        body = f"""DELETE FROM dlj_evidence WHERE tenant_id={rec}.tenant_id
            AND domain_id={rec}.domain_id AND label_id IN ({walk} SELECT label_id FROM ancestors);
            INSERT INTO dlj_evidence(id,tenant_id,domain_id,label_id,category,annotator_id,
                                     verified_at,scored_at,outcome)
            SELECT p.id,p.tenant_id,p.domain_id,p.label_id,p.category,p.annotator_id,
                   p.verified_at,p.scored_at,p.verified_outcome FROM label_log p
            WHERE {scoped} AND p.verified_outcome IS NOT NULL
            AND p.label_id IN ({walk} SELECT label_id FROM ancestors WHERE effective);"""
        condition = f"{rec}.verified_at IS NOT NULL OR {rec}.superseded_by IS NOT NULL"
        if verb == "INSERT":
            # Most observations have no revision links. Avoid constructing a
            # recursive plan for each independent label in a historical import.
            standalone = (f"NEW.superseded_by IS NULL AND NOT EXISTS "
                          f"(SELECT 1 FROM label_log p WHERE {scoped} AND p.superseded_by=NEW.label_id)")
            append = """INSERT INTO dlj_evidence
                SELECT NEW.id,NEW.tenant_id,NEW.domain_id,NEW.label_id,NEW.category,
                       NEW.annotator_id,NEW.verified_at,NEW.scored_at,NEW.verified_outcome
                WHERE NEW.verified_at IS NOT NULL AND NEW.verified_outcome IS NOT NULL;"""
            if conn.dialect.name == "postgresql":
                body = f"IF {standalone} THEN {append} ELSE {body} END IF;"
            else:
                _trigger(conn, "label_log", "dlj_evidence_append", verb,
                         f"NEW.verified_at IS NOT NULL AND {standalone}", append)
                condition = f"({condition}) AND NOT ({standalone})"
        operation = verb
        if verb == "UPDATE":
            condition += " OR OLD.verified_at IS NOT NULL OR OLD.superseded_by IS NOT NULL"
            operation += " OF verified_at, verified_outcome, superseded_by, category, annotator_id, scored_at"
        _trigger(conn, "label_log", "dlj_evidence_" + verb.lower(), operation, condition, body)


def install(conn: Connection) -> None:
    inspector = inspect(conn)
    if inspector.has_table("dlj_evidence") or not inspector.has_table("label_log"):
        return
    if conn.dialect.name == "postgresql":
        # Old replicas can still be writing. Fence the backfill and trigger
        # installation together so no committed verification falls between them.
        conn.exec_driver_sql("LOCK TABLE label_log IN SHARE ROW EXCLUSIVE MODE")
    # CTAS preserves each dialect's native UUID and timestamp representations.
    conn.exec_driver_sql("""CREATE TABLE dlj_evidence AS SELECT id,tenant_id,domain_id,label_id,
        category,annotator_id,verified_at,scored_at,verified_outcome AS outcome FROM label_log WHERE FALSE""")
    conn.exec_driver_sql("CREATE UNIQUE INDEX dlj_evidence_id ON dlj_evidence(id)")
    conn.exec_driver_sql("CREATE UNIQUE INDEX dlj_evidence_label ON dlj_evidence(tenant_id,domain_id,label_id)")
    conn.exec_driver_sql("""CREATE INDEX dlj_evidence_order ON dlj_evidence
        (tenant_id,domain_id,category,verified_at,scored_at,id)""")
    conn.exec_driver_sql("""CREATE INDEX IF NOT EXISTS dlj_label_parent ON label_log
        (tenant_id,domain_id,superseded_by) WHERE superseded_by IS NOT NULL""")
    conn.exec_driver_sql("""CREATE TABLE dlj_evidence_total (
        tenant_id TEXT NOT NULL, domain_id TEXT NOT NULL, category TEXT NOT NULL, scope TEXT NOT NULL,
        observations BIGINT NOT NULL, correct BIGINT NOT NULL, PRIMARY KEY(tenant_id,domain_id,category,scope))""")
    for verb, rec, delta in (("INSERT", "NEW", 1), ("DELETE", "OLD", -1)):
        key = f"{rec}.tenant_id,{rec}.domain_id,{rec}.category"
        match = f"tenant_id={rec}.tenant_id AND domain_id={rec}.domain_id AND category={rec}.category"
        body = ""
        for scope in ("''", f"':' || {rec}.annotator_id"):
            if delta == 1:
                body += f"""INSERT INTO dlj_evidence_total SELECT {key},{scope},1,
                    CASE WHEN NEW.outcome THEN 1 ELSE 0 END WHERE ({scope}) IS NOT NULL
                    ON CONFLICT(tenant_id,domain_id,category,scope) DO UPDATE SET
                    observations=dlj_evidence_total.observations+1,
                    correct=dlj_evidence_total.correct+excluded.correct;"""
            else:
                body += f"""UPDATE dlj_evidence_total SET observations=observations-1,
                    correct=correct-CASE WHEN OLD.outcome THEN 1 ELSE 0 END WHERE {match} AND scope={scope};
                    DELETE FROM dlj_evidence_total WHERE {match} AND scope={scope} AND observations=0;"""
        _trigger(conn, "dlj_evidence", "dlj_total_" + verb.lower(), verb, f"{rec}.category IS NOT NULL", body)

    # Mark each predecessor of verified evidence once. This backfills old
    # databases in the same migration transaction that installs the triggers.
    conn.exec_driver_sql("""INSERT INTO dlj_evidence
        WITH RECURSIVE replaced(label_id,tenant_id,domain_id) AS (
            SELECT p.label_id,p.tenant_id,p.domain_id FROM label_log p JOIN label_log v
            ON p.domain_id=v.domain_id AND p.tenant_id=v.tenant_id AND p.superseded_by=v.label_id
            WHERE v.verified_at IS NOT NULL
            UNION SELECT p.label_id,p.tenant_id,p.domain_id FROM label_log p JOIN replaced r
            ON p.domain_id=r.domain_id AND p.tenant_id=r.tenant_id AND p.superseded_by=r.label_id)
        SELECT id,tenant_id,domain_id,label_id,category,annotator_id,verified_at,scored_at,verified_outcome
        FROM label_log p WHERE verified_at IS NOT NULL AND verified_outcome IS NOT NULL
        AND NOT EXISTS (SELECT 1 FROM replaced r WHERE
        r.label_id=p.label_id AND r.domain_id=p.domain_id AND r.tenant_id=p.tenant_id)""")
    source_triggers(conn)
    if conn.dialect.name == "postgresql":
        conn.exec_driver_sql("""CREATE OR REPLACE FUNCTION dlj_clear_evidence() RETURNS trigger
            LANGUAGE plpgsql AS $$ BEGIN TRUNCATE dlj_evidence, dlj_evidence_total; RETURN NULL; END $$""")
        conn.exec_driver_sql("""CREATE TRIGGER dlj_clear_evidence AFTER TRUNCATE ON label_log
            FOR EACH STATEMENT EXECUTE FUNCTION dlj_clear_evidence()""")
