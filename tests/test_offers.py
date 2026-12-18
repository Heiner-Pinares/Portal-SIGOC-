from decimal import Decimal

import pytest

from app.domain import ServiceRecord
from app.services.offers import ValidationError, calculate_preview
from app.repositories.pvudb import PVUDBRepository


def record(charge="100.00"):
    return ServiceRecord(
        plan="P1", plan_name="Plan", campaign="3504", campaign_name="Campaña",
        campaign_start=None, campaign_end=None, solution="Solución", tmcode="1",
        spcode="2", sncode="3", service="4", service_name="Internet",
        charge_without_tax=Decimal("84.75"), charge_with_tax=Decimal(charge),
        service_type="CORE", key="P1-3504-SN1",
    )


def test_fixed_discount_preview():
    preview = calculate_preview([record()], ["P1-3504-SN1"], "fixed", "10", 12, {})
    assert preview["counts"]["new"] == 1
    assert preview["operations"][0]["new_charge"] == "90.00"


def test_percentage_discount_preview():
    preview = calculate_preview([record()], ["P1-3504-SN1"], "percent", "15", 6, {})
    assert preview["operations"][0]["discount_value"] == "15.00"
    assert preview["operations"][0]["dwo_discount"] == "0.8500"
    assert preview["operations"][0]["dwo_discount_type"] == "P"
    assert preview["operations"][0]["new_charge"] == "85.00"
    assert preview["operations"][0]["new_charge_without_tax"] == "72.03"


@pytest.mark.parametrize("discount_type,value,period", [("fixed", "-1", 12), ("percent", "101", 12), ("fixed", "10", 7)])
def test_invalid_discount_is_rejected(discount_type, value, period):
    with pytest.raises(ValidationError):
        calculate_preview([record()], ["P1-3504-SN1"], discount_type, value, period, {})


def test_duplicate_selection_is_rejected():
    with pytest.raises(ValidationError):
        calculate_preview([record()], ["P1-3504-SN1", "P1-3504-SN1"], "fixed", "10", 12, {})


def test_existing_identical_record_is_unchanged():
    existing = {"P1-3504-SN1": {
        "dscto": "10.00", "periodo": 12, "tipo_descuento": "M",
        "dscto_igv": "90.00", "dscto_sin_igv": "76.27",
    }}
    preview = calculate_preview([record()], ["P1-3504-SN1"], "fixed", "10", 12, existing)
    assert preview["counts"]["unchanged"] == 1


def test_authorized_sql_keeps_union_and_bound_parameter():
    repository = PVUDBRepository(None, "sql/pvudb_campaign.sql")
    sql = repository._load_sql()
    assert "UNION ALL" in sql.upper()
    assert ":codigo_campana" in sql
    assert "CAMPANA IN (3504,3216,3454" not in sql


def test_batch_limit_is_enforced():
    with pytest.raises(ValidationError):
        calculate_preview([record()], [f"key-{n}" for n in range(501)], "fixed", "10", 12, {})

