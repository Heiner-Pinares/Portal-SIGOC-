import pytest

from app import create_app
from app.repositories.dwo import DWORepository
from app.repositories.pvudb import PVUDBRepository


def test_production_requires_secret(tmp_path):
    with pytest.raises(RuntimeError, match="APP_SECRET_KEY"):
        create_app({
            "TESTING": True,
            "APP_ENV": "production",
            "SECRET_KEY": "development-only-change-me",
            "DATABASE_PATH": str(tmp_path / "test.db"),
            "AUDIT_LOG_PATH": str(tmp_path / "audit.log"),
        })


def test_dwo_write_gate_stays_closed():
    repository = DWORepository(None, {
        "DWO_WRITE_ENABLED": True,
        "DWO_MAPPING_VERIFIED": False,
        "DWO_BUSINESS_RULES_VERIFIED": True,
        "DWO_KEY_VERIFIED": True,
    })
    with pytest.raises(PermissionError, match="cerrada"):
        repository._assert_write_gate()


def test_pvudb_query_filters_only_core_services():
    repository = PVUDBRepository(None, "sql/pvudb_campaign.sql")
    sql = repository._load_sql().upper()
    assert "UPPER(TRIM(DSC_TIPO_SERVICIO)) = 'CORE'" in sql
