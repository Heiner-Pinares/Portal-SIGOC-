from decimal import Decimal, InvalidOperation, ROUND_HALF_UP


ALLOWED_PERIODS = {1, 3, 6, 12, 18, 24}


class ValidationError(ValueError):
    pass


def money(value):
    try:
        return Decimal(str(value)).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
    except (InvalidOperation, TypeError) as exc:
        raise ValidationError("El valor del descuento no es válido") from exc


def _decimal(value):
    try:
        return Decimal(str(value))
    except (InvalidOperation, TypeError, ValueError):
        return None


def operation_matches_row(operation, row):
    """Compara una operación calculada con la versión activa almacenada en DWO."""
    if not row:
        return False
    if str(row.get("periodo")) != str(operation["period"]):
        return False
    if str(row.get("tipo_descuento") or "").upper() != operation["dwo_discount_type"]:
        return False
    comparisons = (
        (row.get("dscto"), operation["dwo_discount"], Decimal("0.0001")),
        (row.get("dscto_igv"), operation["new_charge"], Decimal("0.02")),
        (row.get("dscto_sin_igv"), operation["new_charge_without_tax"], Decimal("0.02")),
    )
    for actual, expected, tolerance in comparisons:
        actual_decimal = _decimal(actual)
        expected_decimal = _decimal(expected)
        if actual_decimal is None or expected_decimal is None or abs(actual_decimal - expected_decimal) >= tolerance:
            return False
    return True


def calculate_preview(records, selected_keys, discount_type, discount_value, period, existing):
    if len(selected_keys) > 500:
        raise ValidationError("La selección supera el máximo de 500 servicios por lote")
    if discount_type not in {"fixed", "percent"}:
        raise ValidationError("Tipo de descuento no permitido")
    value = money(discount_value)
    if value <= 0:
        raise ValidationError("El descuento debe ser mayor que cero")
    try:
        period = int(period)
    except (TypeError, ValueError) as exc:
        raise ValidationError("Periodo inválido") from exc
    if period not in ALLOWED_PERIODS:
        raise ValidationError("Periodo no permitido en la simulación")
    if discount_type == "percent" and value > 100:
        raise ValidationError("El porcentaje no puede superar 100")

    by_key = {record.key: record for record in records}
    unknown = set(selected_keys) - set(by_key)
    if unknown:
        raise ValidationError("La selección contiene registros ajenos a la campaña")
    if not selected_keys:
        raise ValidationError("Selecciona al menos un servicio")
    if len(selected_keys) != len(set(selected_keys)):
        raise ValidationError("La selección contiene llaves duplicadas")

    operations = []
    counts = {"new": 0, "update": 0, "unchanged": 0, "errors": 0}
    for key in selected_keys:
        record = by_key[key]
        gross = record.charge_with_tax
        if discount_type == "fixed":
            discount = value
            dwo_discount = value
            dwo_discount_type = "M"
        else:
            discount = (gross * value / Decimal("100")).quantize(Decimal("0.01"))
            dwo_discount = ((Decimal("100") - value) / Decimal("100")).quantize(Decimal("0.0001"))
            dwo_discount_type = "P"
        if discount > gross:
            raise ValidationError(f"El descuento supera el cargo de {record.service_name}")
        new_charge = (gross - discount).quantize(Decimal("0.01"))
        new_charge_without_tax = (new_charge / Decimal("1.18")).quantize(Decimal("0.01"))
        current = existing.get(key)
        status = "new" if current is None else "update"
        operation = {
            "key": key, "campaign": record.campaign, "campaign_name": record.campaign_name,
            "campaign_start": record.campaign_start, "campaign_end": record.campaign_end,
            "plan": record.plan, "plan_name": record.plan_name, "sncode": record.sncode,
            "solution": record.solution, "tmcode": record.tmcode, "spcode": record.spcode,
            "service": record.service, "service_type": record.service_type,
            "service_name": record.service_name, "original_charge": f"{gross:.2f}",
            "original_charge_without_tax": f"{record.charge_without_tax:.2f}",
            "discount_type": discount_type, "discount_value": f"{discount:.2f}",
            "discount_input": f"{value:.2f}", "dwo_discount_type": dwo_discount_type,
            "dwo_discount": str(dwo_discount), "period": period,
            "new_charge": f"{new_charge:.2f}",
            "new_charge_without_tax": f"{new_charge_without_tax:.2f}", "status": status,
        }
        if current and operation_matches_row(operation, current):
            status = "unchanged"
            operation["status"] = status
        counts[status] += 1
        operations.append(operation)
    return {"counts": counts, "operations": operations}

