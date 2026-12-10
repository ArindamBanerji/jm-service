"""Copy declared table definitions into ordered Alembic operations."""
from alembic import op
from sqlalchemy import CheckConstraint, MetaData, UniqueConstraint, text
from sqlalchemy.schema import ColumnCollectionConstraint
from migrations.historical_tables import metadata

def create(names: tuple[str, ...], *, excluded: dict[str, set[str]] | None = None,
           legacy_plans: bool = False) -> None:
    dialect = op.get_bind().dialect.name
    for name in names:
        source = metadata.tables[name]
        table = source.to_metadata(MetaData())
        if legacy_plans:
            # Revision 004 must retain its original schema even as live metadata evolves.
            for constraint in list(table.constraints):
                if constraint.name in {"ck_usage_plan", "ck_pending_plan", "ck_meter_plan"}:
                    table.constraints.remove(constraint)
            if name == "monthly_usage":
                table.c.plan.server_default = None
                table.append_constraint(CheckConstraint(
                    "plan IN ('explorer','builder','volume','volume_full','enterprise')",
                    name="ck_usage_plan"))
        omitted = (excluded or {}).get(name, set())
        if name == "spaces" and "deleted_at" in omitted:
            table.append_constraint(UniqueConstraint("tenant_id", "name", name="uq_space_name"))
        pg_only = {"ck_space_shape", "ck_space_tensors", "ck_space_tensor_size",
                   "ck_reference_tags", "ck_decision_factors", "ck_usage_month"}
        constraints = [constraint for constraint in table.constraints
                       if constraint.name not in omitted
                       and not (isinstance(constraint, ColumnCollectionConstraint)
                                and any(column.name in omitted for column in constraint.columns))
                       if not (constraint.name in pg_only and dialect != "postgresql")
                       and not (isinstance(constraint.name, str) and constraint.name.endswith("_sqlite") and dialect != "sqlite")]
        op.create_table(name, *(column for column in table.columns if column.name not in omitted), *constraints)
        if name == "decisions" and dialect == "postgresql":
            op.alter_column("decisions", "reference_tags", server_default=text("'{}'"))
        for index in source.indexes:
            if index.name in omitted:
                continue
            kwargs = {}
            if index.dialect_options["postgresql"].get("where") is not None:
                kwargs["postgresql_where"] = index.dialect_options["postgresql"]["where"]
            if index.dialect_options["sqlite"].get("where") is not None:
                kwargs["sqlite_where"] = index.dialect_options["sqlite"]["where"]
            op.create_index(index.name, name, [c.name for c in index.columns], unique=index.unique, **kwargs)

def drop(names: tuple[str, ...]) -> None:
    for name in reversed(names):
        op.drop_table(name)
