import pytest

from app.repositories.dwo import DWORepository


WRITE_CONFIG = {
    "DWO_WRITE_ENABLED": True,
    "DWO_MAPPING_VERIFIED": True,
    "DWO_BUSINESS_RULES_VERIFIED": True,
    "DWO_KEY_VERIFIED": True,
}


def operation():
    return {
        "key": "14681-3386-7671",
        "plan": "14681",
        "plan_name": "Plan HFC",
        "campaign": "3386",
        "campaign_name": "Campaña HFC",
        "campaign_start": None,
        "campaign_end": None,
        "solution": "2 PLAY DIGITAL",
        "tmcode": "100",
        "spcode": "200",
        "sncode": "7671",
        "service": "300",
        "service_name": "Internet",
        "service_type": "CORE",
        "original_charge_without_tax": "84.75",
        "original_charge": "100.00",
        "period": 12,
        "dwo_discount": "10.00",
        "dwo_discount_type": "M",
        "new_charge_without_tax": "76.27",
        "new_charge": "90.00",
    }


class FakeCursor:
    def __init__(self, active_rows=None, fail_insert=False):
        self.active_rows = active_rows or []
        self.fail_insert = fail_insert
        self.executions = []
        self.description = []
        self.rows = []
        self.rowcount = 0

    def __enter__(self):
        return self

    def __exit__(self, *_args):
        return False

    def execute(self, sql, binds=None, **kwargs):
        parameters = binds if binds is not None else kwargs
        self.executions.append((sql, parameters))
        normalized = " ".join(sql.split()).upper()
        if normalized.startswith("SELECT ROWIDTOCHAR"):
            self.description = [
                ("SIGOC_ROWID",), ("LLAVE",), ("PERIODO",), ("TIPO_DESCUENTO",),
                ("DSCTO",), ("DSCTO_IGV",), ("DSCTO_SIN_IGV",),
            ]
            self.rows = self.active_rows
        elif normalized.startswith("UPDATE"):
            self.rowcount = 1
        elif normalized.startswith("INSERT") and self.fail_insert:
            raise RuntimeError("ORA-00001")

    def __iter__(self):
        return iter(self.rows)


class FakeConnection:
    def __init__(self, cursor):
        self.fake_cursor = cursor
        self.committed = False
        self.rolled_back = False

    def __enter__(self):
        return self

    def __exit__(self, *_args):
        return False

    def cursor(self):
        return self.fake_cursor

    def commit(self):
        self.committed = True

    def rollback(self):
        self.rolled_back = True


class FakePool:
    def __init__(self, connection):
        self.connection = connection

    def acquire(self):
        return self.connection


class FakePools:
    def __init__(self, connection):
        self.connection = connection

    def pool(self, name):
        assert name == "dwo"
        return FakePool(self.connection)


def repository(active_rows=None, fail_insert=False):
    cursor = FakeCursor(active_rows=active_rows, fail_insert=fail_insert)
    connection = FakeConnection(cursor)
    return DWORepository(FakePools(connection), WRITE_CONFIG), connection, cursor


def test_new_offer_is_inserted_and_committed():
    repo, connection, cursor = repository()
    result = repo.apply_batch([operation()])

    assert result == {"inserted": 1, "updated": 0, "unchanged": 0, "versions_created": 1}
    assert connection.committed is True
    statements = [" ".join(sql.split()).upper() for sql, _ in cursor.executions]
    assert any(statement.startswith("INSERT INTO") for statement in statements)
    assert not any(statement.startswith("UPDATE") for statement in statements)
    insert_sql, insert_binds = next(
        (sql, binds) for sql, binds in cursor.executions if "INSERT INTO" in sql.upper()
    )
    assert "ESTADO_NP, FECHA_CARGA, TIPO_DESCUENTO" in insert_sql
    assert "'A', SYSDATE" in insert_sql
    assert str(insert_binds["dwo_discount"]) == "10.00"


def test_changed_offer_deactivates_active_version_and_inserts_new_one():
    active = [("AAABBB", operation()["key"], 6, "M", 5, 95, 80.51)]
    repo, connection, cursor = repository(active_rows=active)
    result = repo.apply_batch([operation()])

    assert result["updated"] == 1
    assert result["versions_created"] == 1
    statements = [" ".join(sql.split()).upper() for sql, _ in cursor.executions]
    assert any("SET ESTADO_NP = 'D'" in statement for statement in statements)
    assert any(statement.startswith("INSERT INTO") for statement in statements)
    assert connection.committed is True


def test_unchanged_offer_creates_no_new_version():
    active = [("AAABBB", operation()["key"], 12, "M", 10, 90, 76.27)]
    repo, connection, cursor = repository(active_rows=active)
    result = repo.apply_batch([operation()])

    assert result == {"inserted": 0, "updated": 0, "unchanged": 1, "versions_created": 0}
    assert len(cursor.executions) == 1
    assert connection.committed is True


def test_duplicate_active_versions_abort_and_rollback():
    row = ("AAABBB", operation()["key"], 12, "M", 10, 90, 76.27)
    repo, connection, _cursor = repository(active_rows=[row, row])

    with pytest.raises(ValueError, match="Más de una versión activa"):
        repo.apply_batch([operation()])
    assert connection.rolled_back is True
    assert connection.committed is False


def test_insert_error_rolls_back_entire_batch():
    repo, connection, _cursor = repository(fail_insert=True)

    with pytest.raises(RuntimeError, match="ORA-00001"):
        repo.apply_batch([operation()])
    assert connection.rolled_back is True
    assert connection.committed is False
