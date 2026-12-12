"""Incremental score-event and interval totals for both product databases."""
from __future__ import annotations

from sqlalchemy import Connection, inspect

from db.evidence_schema import _trigger


def parent_id(value: str, postgres: bool) -> str:
    if postgres:
        return (f"CASE WHEN {value} ~* '^[0-9a-f]{{8}}-[0-9a-f]{{4}}-[0-9a-f]{{4}}-"
                f"[0-9a-f]{{4}}-[0-9a-f]{{12}}$' THEN CAST({value} AS UUID) END")
    return f"replace({value}, '-', '')"


def _day(value: str, pg: bool) -> str:
    return f"to_char({value} AT TIME ZONE 'UTC','YYYY-MM-DD')" if pg else f"substr({value},1,10)"


def _rollup(edges: str, pg: bool) -> str:
    # Each edge ends on one scoring event. A window starting on that day
    # excludes the interval if its predecessor is before midnight.
    seconds = ("extract(epoch FROM (at_time-prev_time))" if pg else
               "round((julianday(at_time)-julianday(prev_time))*86400, 3)")
    day, previous_day = _day("at_time", pg), _day("prev_time", pg)
    return f"""INSERT INTO dlj_throughput(tenant_id,domain_id,scope,day,labels,seconds,gaps,
            boundary_seconds,boundary_gaps)
        WITH edges AS ({edges}), timed AS (
            SELECT *, {day} AS day, {previous_day} AS prev_day, {seconds} AS dt FROM edges
        ), contributions AS (
            SELECT tenant_id,domain_id,scope,day,labels,
                CASE WHEN scope<>'' AND dt>0 AND dt<=300 THEN sign*dt ELSE 0 END AS seconds,
                CASE WHEN scope<>'' AND dt>0 AND dt<=300 THEN sign ELSE 0 END AS gaps,
                CASE WHEN scope<>'' AND day<>prev_day AND dt>0 AND dt<=300 THEN sign*dt ELSE 0 END AS boundary_seconds,
                CASE WHEN scope<>'' AND day<>prev_day AND dt>0 AND dt<=300 THEN sign ELSE 0 END AS boundary_gaps
                FROM timed
        ), buckets AS (SELECT * FROM contributions UNION ALL
            SELECT tenant_id,domain_id,scope,'*',labels,seconds,gaps,boundary_seconds,boundary_gaps
            FROM contributions WHERE scope<>'')
        SELECT tenant_id,domain_id,scope,day,sum(labels),sum(seconds),sum(gaps),sum(boundary_seconds),
            sum(boundary_gaps) FROM buckets WHERE TRUE GROUP BY tenant_id,domain_id,scope,day
        ON CONFLICT(tenant_id,domain_id,scope,day) DO UPDATE SET
            labels=dlj_throughput.labels+excluded.labels, seconds=dlj_throughput.seconds+excluded.seconds,
            gaps=dlj_throughput.gaps+excluded.gaps,
            boundary_seconds=dlj_throughput.boundary_seconds+excluded.boundary_seconds,
            boundary_gaps=dlj_throughput.boundary_gaps+excluded.boundary_gaps;"""


def _edge_trigger(conn: Connection, insert: bool) -> None:
    pg = conn.dialect.name == "postgresql"
    rec, sign, verb = ("NEW", 1, "INSERT") if insert else ("OLD", -1, "DELETE")
    scope = f"tenant_id={rec}.tenant_id AND domain_id={rec}.domain_id AND scope={rec}.scope"
    def neighbor(operator: str, order: str) -> str:
        return f"""SELECT scored_at FROM dlj_score_time WHERE {scope}
            AND (scored_at,id){operator}({rec}.scored_at,{rec}.id)
            ORDER BY scored_at {order},id {order} LIMIT 1"""
    # Inserting t between p and n replaces edge p->n by p->t and t->n.
    # Deletion applies precisely the inverse deltas, even for out-of-order writes.
    edges = f"""WITH neighbors AS (SELECT ({neighbor('<', 'DESC')}) AS p, ({neighbor('>', 'ASC')}) AS n)
        SELECT {rec}.tenant_id AS tenant_id,{rec}.domain_id AS domain_id,{rec}.scope AS scope,
            {rec}.scored_at AS at_time,p AS prev_time,{sign} AS labels,{sign} AS sign FROM neighbors
        UNION ALL SELECT {rec}.tenant_id,{rec}.domain_id,{rec}.scope,n,{rec}.scored_at,0,{sign} FROM neighbors WHERE n IS NOT NULL
        UNION ALL SELECT {rec}.tenant_id,{rec}.domain_id,{rec}.scope,n,p,0,{-sign} FROM neighbors WHERE n IS NOT NULL"""
    body = _rollup(edges, pg)
    if not insert:
        body += (f" DELETE FROM dlj_throughput WHERE {scope} AND labels=0 AND "
                 f"(day='*' OR day={_day(f'{rec}.scored_at', pg)});")
    _trigger(conn, "dlj_score_time", "dlj_gap_" + verb.lower(), verb, "TRUE", body)


def install(conn: Connection) -> None:
    view = inspect(conn)
    if view.has_table("dlj_score_time") or not view.has_table("label_log"):
        return
    pg = conn.dialect.name == "postgresql"
    if pg:
        conn.exec_driver_sql("LOCK TABLE label_log IN SHARE ROW EXCLUSIVE MODE")
    conn.exec_driver_sql("""CREATE TABLE dlj_score_time AS SELECT id,tenant_id,domain_id,
        coalesce(annotator_id,'') AS scope,scored_at FROM label_log WHERE FALSE""")
    conn.exec_driver_sql("CREATE UNIQUE INDEX dlj_score_id ON dlj_score_time(id)")
    conn.exec_driver_sql("CREATE INDEX dlj_score_timeline ON dlj_score_time(tenant_id,domain_id,scope,scored_at,id)")
    conn.exec_driver_sql("""CREATE TABLE dlj_throughput(tenant_id TEXT NOT NULL,domain_id TEXT NOT NULL,
        scope TEXT NOT NULL,day TEXT NOT NULL,labels BIGINT NOT NULL,seconds DOUBLE PRECISION NOT NULL,
        gaps BIGINT NOT NULL,boundary_seconds DOUBLE PRECISION NOT NULL,boundary_gaps BIGINT NOT NULL,
        PRIMARY KEY(tenant_id,domain_id,scope,day))""")
    conn.exec_driver_sql("CREATE INDEX dlj_throughput_day ON dlj_throughput(tenant_id,domain_id,day,scope)")

    def origin(rec: str) -> str:
        parent = parent_id(f"{rec}.prior_revision_id", pg)
        return f"""{rec}.scored_at IS NOT NULL AND ({rec}.prior_revision_id IS NULL OR NOT EXISTS (
            SELECT 1 FROM label_log p WHERE p.id={parent} AND p.tenant_id={rec}.tenant_id
            AND p.domain_id={rec}.domain_id AND p.scored_at IS NOT NULL))"""

    columns = "id,tenant_id,domain_id,scope,scored_at"
    def values(rec: str) -> str:
        return f"{rec}.id,{rec}.tenant_id,{rec}.domain_id,coalesce(':'||{rec}.annotator_id,''),{rec}.scored_at"

    conn.exec_driver_sql(f"INSERT INTO dlj_score_time({columns}) SELECT {values('l')} FROM label_log l WHERE {origin('l')}")
    conn.exec_driver_sql(_rollup("""SELECT tenant_id,domain_id,scope,scored_at AS at_time,
        lag(scored_at) OVER(PARTITION BY tenant_id,domain_id,scope ORDER BY scored_at,id) AS prev_time,
        1 AS labels,1 AS sign FROM dlj_score_time""", pg))
    # Every domain has a fence before the first queue read, including restored domains.
    conn.exec_driver_sql("INSERT INTO dlj_sample_state(domain_id) SELECT domain_id FROM domains WHERE TRUE ON CONFLICT DO NOTHING")
    _trigger(conn, "domains", "dlj_sample_domain", "INSERT", "TRUE",
             "INSERT INTO dlj_sample_state(domain_id) VALUES (NEW.domain_id) ON CONFLICT DO NOTHING;")
    for table, operations in (("label_log", ("INSERT", "UPDATE OF factors_json,category,annotator_id,scored_at,verified_at,superseded_by,confidence,recommended_action", "DELETE")),
                              ("engines", ("INSERT", "UPDATE OF state_json", "DELETE"))):
        for operation in operations:
            verb = operation.split()[0]
            rec = "OLD" if verb == "DELETE" else "NEW"
            body = f"UPDATE dlj_sample_state SET ready=FALSE,generation=generation+1 WHERE domain_id={rec}.domain_id;"
            if table == "label_log" and verb == "UPDATE":
                body += " DELETE FROM dlj_sample_rank WHERE label_id=NEW.id;"
            if table == "label_log" and verb != "DELETE":
                body += """ INSERT INTO dlj_sample_dirty(label_id,domain_id)
                    SELECT NEW.id,NEW.domain_id WHERE NEW.superseded_by IS NULL AND NEW.scored_at IS NOT NULL
                    AND NEW.verified_at IS NULL ON CONFLICT(label_id) DO NOTHING;"""
            _trigger(conn, table, f"dlj_sample_{table}_{verb.lower()}", operation, "TRUE", body)
    for verb in ("INSERT", "UPDATE", "DELETE"):
        rec = "OLD" if verb == "DELETE" else "NEW"
        operation = "UPDATE OF state,current_label_log_id" if verb == "UPDATE" else verb
        _trigger(conn, "prediction", "dlj_sample_prediction_" + verb.lower(), operation, "TRUE",
                 f"""UPDATE dlj_sample_state SET ready=FALSE,generation=generation+1
                 WHERE domain_id=(SELECT domain_id FROM domains WHERE id={rec}.project_id);""")
    _edge_trigger(conn, True)
    _edge_trigger(conn, False)
    insert_sql = f"INSERT INTO dlj_score_time({columns}) SELECT {values('NEW')} WHERE {origin('NEW')};"
    for verb in ("INSERT", "UPDATE", "DELETE"):
        rec = "OLD" if verb == "DELETE" else "NEW"
        body = ""
        if pg:
            body = f"PERFORM pg_advisory_xact_lock(hashtextextended('dlj-throughput/' || {rec}.domain_id, 0)); "
        if verb != "INSERT":
            body += "DELETE FROM dlj_score_time WHERE id=OLD.id; "
        if verb != "DELETE":
            body += insert_sql
        # A legacy import can insert a parent after its child, and historical
        # repairs can change an unclassified parent into a scored one. Refresh
        # that direct successor under the same lock as the parent's score.
        key = f"CAST({rec}.id AS TEXT)" if pg else (
            f"substr({rec}.id,1,8)||'-'||substr({rec}.id,9,4)||'-'||substr({rec}.id,13,4)"
            f"||'-'||substr({rec}.id,17,4)||'-'||substr({rec}.id,21,12)")
        child = f"l.domain_id={rec}.domain_id AND l.tenant_id={rec}.tenant_id AND l.prior_revision_id=({key})"
        if verb == "UPDATE":
            child += " AND ((NEW.scored_at IS NULL) <> (OLD.scored_at IS NULL))"
        body += f" DELETE FROM dlj_score_time WHERE id IN (SELECT l.id FROM label_log l WHERE {child});"
        body += f" INSERT INTO dlj_score_time({columns}) SELECT {values('l')} FROM label_log l WHERE {child} AND {origin('l')};"
        operation = verb if verb != "UPDATE" else "UPDATE OF scored_at,prior_revision_id,annotator_id"
        _trigger(conn, "label_log", "dlj_score_" + verb.lower(), operation, "TRUE", body)
    if pg:
        conn.exec_driver_sql("""CREATE FUNCTION dlj_reset_throughput() RETURNS trigger LANGUAGE plpgsql AS $body$
            BEGIN TRUNCATE dlj_score_time,dlj_throughput;
            UPDATE dlj_sample_state SET ready=FALSE,generation=generation+1; RETURN NULL; END $body$""")
        conn.exec_driver_sql("""CREATE TRIGGER dlj_reset_throughput AFTER TRUNCATE ON label_log
            FOR EACH STATEMENT EXECUTE FUNCTION dlj_reset_throughput()""")


def remove(conn: Connection) -> None:
    pg = conn.dialect.name == "postgresql"
    for table, names in (("label_log", ["dlj_score_insert", "dlj_score_update", "dlj_score_delete"]),
                         ("dlj_score_time", ["dlj_gap_insert", "dlj_gap_delete"]),
                         ("domains", ["dlj_sample_domain"]),
                         ("prediction", ["dlj_sample_prediction_" + v for v in ("insert","update","delete")]),
                         ("label_log", ["dlj_sample_label_log_" + v for v in ("insert","update","delete")]),
                         ("engines", ["dlj_sample_engines_" + v for v in ("insert","update","delete")])):
        for name in names:
            if inspect(conn).has_table(table):
                conn.exec_driver_sql(f"DROP TRIGGER IF EXISTS {name}" + (f" ON {table}" if pg else ""))
            if pg:
                conn.exec_driver_sql(f"DROP FUNCTION IF EXISTS {name}()")
    if pg:
        if inspect(conn).has_table("label_log"):
            conn.exec_driver_sql("DROP TRIGGER IF EXISTS dlj_reset_throughput ON label_log")
        conn.exec_driver_sql("DROP FUNCTION IF EXISTS dlj_reset_throughput()")
    for table in ("dlj_score_time", "dlj_throughput"):
        conn.exec_driver_sql(f"DROP TABLE IF EXISTS {table}")
