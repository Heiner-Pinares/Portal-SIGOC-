from datetime import date
from decimal import Decimal, InvalidOperation
from threading import Lock

from app.services.offers import operation_matches_row


TABLE = "USRFACT.TBL_MAESTRA_CONFIGURACION_OFERTA_PROMOCIONAL"


class DWORepository:
    def __init__(self, pools, config):
        self.pools = pools
        self.config = config
        self._write_lock = Lock()

    def inspect_schema(self):
        with self.pools.pool("dwo").acquire() as connection:
            with connection.cursor() as cursor:
                cursor.execute(
                    """SELECT COLUMN_NAME, DATA_TYPE, DATA_LENGTH, DATA_PRECISION,
                                      DATA_SCALE, NULLABLE
                       FROM ALL_TAB_COLUMNS
                       WHERE OWNER = :owner
                         AND TABLE_NAME = :table_name
                       ORDER BY COLUMN_ID""",
                    owner="USRFACT",
                    table_name="TBL_MAESTRA_CONFIGURACION_OFERTA_PROMOCIONAL",
                )
                names = [item[0].lower() for item in cursor.description]
                return [dict(zip(names, row)) for row in cursor]

    def list_offers(self, query="", state="", page=1, page_size=20):
        where = []
        binds = {"offset": (page - 1) * page_size, "limit": page_size}
        if query:
            where.append("(TO_CHAR(CAMPANA) LIKE :query OR UPPER(DSC_PLAN) LIKE :query OR UPPER(LLAVE) LIKE :query)")
            binds["query"] = f"%{query.upper()}%"
        if state:
            where.append("ESTADO_NP = :state")
            binds["state"] = state
        clause = " WHERE " + " AND ".join(where) if where else ""
        sql = f"""SELECT * FROM {TABLE}{clause}
                  ORDER BY FECHA_CARGA DESC
                  OFFSET :offset ROWS FETCH NEXT :limit ROWS ONLY"""
        with self.pools.pool("dwo").acquire() as connection:
            with connection.cursor() as cursor:
                cursor.execute(sql, binds)
                columns = [item[0].lower() for item in cursor.description]
                return [dict(zip(columns, row)) for row in cursor]

    def list_campaigns(self):
        sql = f"""SELECT TO_CHAR(CAMPANA) AS CAMPANA,
                         MAX(DSC_CAMPANA) AS DSC_CAMPANA
                  FROM {TABLE}
                  WHERE CAMPANA IS NOT NULL
                    AND ESTADO_NP = 'A'
                  GROUP BY CAMPANA
                  ORDER BY CAMPANA"""
        with self.pools.pool("dwo").acquire() as connection:
            with connection.cursor() as cursor:
                cursor.execute(sql)
                columns = [item[0].lower() for item in cursor.description]
                return [dict(zip(columns, row)) for row in cursor]

    def list_offers_by_campaign(self, campaign, limit=1000):
        sql = f"""SELECT LLAVE, TO_CHAR(CAMPANA) AS CAMPANA, DSC_CAMPANA,
                         DSC_PLAN, SNCODE, FECHA_CARGA
                  FROM {TABLE}
                  WHERE TO_CHAR(CAMPANA) = :campaign
                    AND ESTADO_NP = 'A'
                  ORDER BY DSC_PLAN, SNCODE, LLAVE
                  OFFSET 0 ROWS FETCH NEXT :limit ROWS ONLY"""
        with self.pools.pool("dwo").acquire() as connection:
            with connection.cursor() as cursor:
                cursor.execute(sql, {"campaign": campaign, "limit": limit})
                columns = [item[0].lower() for item in cursor.description]
                return [dict(zip(columns, row)) for row in cursor]

    def existing_by_keys(self, keys):
        if not keys:
            return {}
        placeholders = ", ".join(f":k{index}" for index in range(len(keys)))
        binds = {f"k{index}": key for index, key in enumerate(keys)}
        sql = f"SELECT * FROM {TABLE} WHERE LLAVE IN ({placeholders}) AND ESTADO_NP = 'A'"
        with self.pools.pool("dwo").acquire() as connection:
            with connection.cursor() as cursor:
                cursor.execute(sql, binds)
                columns = [item[0].lower() for item in cursor.description]
                rows = [dict(zip(columns, row)) for row in cursor]
        result = {}
        for row in rows:
            key = str(row["llave"])
            if key in result:
                raise ValueError(f"LLAVE ambigua en DWO: {key}")
            result[key] = row
        return result

    def update_validity(self, key, starts_on, ends_on):
        self._assert_write_gate()
        # Las columnas reales de vigencia deben ser verificadas antes de habilitar este método.
        raise RuntimeError("Mapeo de vigencia DWO pendiente de confirmación")

    def update_state(self, key, state):
        self._assert_write_gate()
        # Los valores permitidos de ESTADO_NP deben provenir de metadatos/reglas confirmadas.
        raise RuntimeError("Valores ESTADO_NP pendientes de confirmación")

    def apply_batch(self, operations):
        self._assert_write_gate()
        if not operations:
            return {"inserted": 0, "updated": 0, "unchanged": 0, "versions_created": 0}
        keys = [operation["key"] for operation in operations]
        if len(keys) > 500 or len(keys) != len(set(keys)):
            raise ValueError("El lote DWO contiene llaves duplicadas o supera el máximo permitido")

        inserted = updated = unchanged = 0
        with self._write_lock:
            with self.pools.pool("dwo").acquire() as connection:
                try:
                    with connection.cursor() as cursor:
                        current = self._active_by_keys(cursor, keys, for_update=True)
                        for operation in operations:
                            row = current.get(operation["key"])
                            if row and operation_matches_row(operation, row):
                                unchanged += 1
                                continue
                            if row:
                                cursor.execute(
                                    f"""UPDATE {TABLE}
                                        SET ESTADO_NP = 'D'
                                        WHERE ROWID = CHARTOROWID(:sigoc_rowid)
                                          AND ESTADO_NP = 'A'""",
                                    {"sigoc_rowid": row["sigoc_rowid"]},
                                )
                                if cursor.rowcount != 1:
                                    raise RuntimeError(
                                        f"La versión activa cambió durante el guardado: {operation['key']}"
                                    )
                                updated += 1
                            else:
                                inserted += 1
                            cursor.execute(self._insert_sql(), self._operation_binds(operation))
                    connection.commit()
                except Exception:
                    connection.rollback()
                    raise
        return {
            "inserted": inserted,
            "updated": updated,
            "unchanged": unchanged,
            "versions_created": inserted + updated,
        }

    def _active_by_keys(self, cursor, keys, for_update=False):
        placeholders = ", ".join(f":k{index}" for index in range(len(keys)))
        binds = {f"k{index}": key for index, key in enumerate(keys)}
        lock = " FOR UPDATE" if for_update else ""
        cursor.execute(
            f"""SELECT ROWIDTOCHAR(ROWID) AS SIGOC_ROWID, T.*
                FROM {TABLE} T
                WHERE LLAVE IN ({placeholders})
                  AND ESTADO_NP = 'A'{lock}""",
            binds,
        )
        columns = [item[0].lower() for item in cursor.description]
        result = {}
        for values in cursor:
            row = dict(zip(columns, values))
            key = str(row["llave"])
            if key in result:
                raise ValueError(f"Más de una versión activa para LLAVE: {key}")
            result[key] = row
        return result

    @staticmethod
    def _insert_sql():
        return f"""INSERT INTO {TABLE} (
                       PLAN, DSC_PLAN, CAMPANA, DSC_CAMPANA,
                       FEC_INI_CAMPANA, FEC_FIN_CAMPANA, DSC_SOLUCION,
                       TMCODE, SPCODE, SNCODE, SERVICIO, DSC_SERVICIO,
                       CF_SIN_IGV, CF_CON_IGV, DSC_TIPO_SERVICIO, LLAVE,
                       PERIODO, DSCTO, DSCTO_SIN_IGV, DSCTO_IGV,
                       ESTADO_NP, FECHA_CARGA, TIPO_DESCUENTO
                   ) VALUES (
                       :plan, :plan_name, :campaign, :campaign_name,
                       :campaign_start, :campaign_end, :solution,
                       :tmcode, :spcode, :sncode, :service, :service_name,
                       :original_charge_without_tax, :original_charge,
                       :service_type, :key, :period, :dwo_discount,
                       :new_charge_without_tax, :new_charge,
                       'A', SYSDATE, :dwo_discount_type
                   )"""

    @classmethod
    def _operation_binds(cls, operation):
        return {
            "plan": cls._number(operation["plan"], "PLAN"),
            "plan_name": operation["plan_name"],
            "campaign": cls._number(operation["campaign"], "CAMPANA"),
            "campaign_name": operation["campaign_name"],
            "campaign_start": operation.get("campaign_start"),
            "campaign_end": operation.get("campaign_end"),
            "solution": operation.get("solution") or None,
            "tmcode": cls._number(operation.get("tmcode"), "TMCODE", optional=True),
            "spcode": cls._number(operation.get("spcode"), "SPCODE", optional=True),
            "sncode": cls._number(operation["sncode"], "SNCODE"),
            "service": cls._number(operation.get("service"), "SERVICIO", optional=True),
            "service_name": operation["service_name"],
            "original_charge_without_tax": cls._number(
                operation["original_charge_without_tax"], "CF_SIN_IGV"
            ),
            "original_charge": cls._number(operation["original_charge"], "CF_CON_IGV"),
            "service_type": operation.get("service_type") or None,
            "key": operation["key"],
            "period": int(operation["period"]),
            "dwo_discount": cls._number(operation["dwo_discount"], "DSCTO"),
            "new_charge_without_tax": cls._number(
                operation["new_charge_without_tax"], "DSCTO_SIN_IGV"
            ),
            "new_charge": cls._number(operation["new_charge"], "DSCTO_IGV"),
            "dwo_discount_type": operation["dwo_discount_type"],
        }

    @staticmethod
    def _number(value, column, optional=False):
        if value in (None, "") and optional:
            return None
        try:
            return Decimal(str(value))
        except (InvalidOperation, TypeError, ValueError) as exc:
            raise ValueError(f"{column} no contiene un valor numérico válido") from exc

    def _assert_write_gate(self):
        if not all(
            self.config[name]
            for name in (
                "DWO_WRITE_ENABLED", "DWO_MAPPING_VERIFIED",
                "DWO_BUSINESS_RULES_VERIFIED", "DWO_KEY_VERIFIED",
            )
        ):
            raise PermissionError("La compuerta de escritura DWO está cerrada")


class DemoDWORepository:
    def __init__(self):
        self.rows = {
            "PL100-3504-1001": {
                "llave": "PL100-3504-1001", "campana": "3504", "dsc_campana": "CAMPAÑA DEMO 3504",
                "dsc_plan": "Internet Fibra 400 Mbps", "sncode": "1001", "dscto": "10.00",
                "estado_np": "A", "fecha_carga": "2026-11-01T10:00:00",
            },
            "PL200-356-2001": {
                "llave": "PL200-356-2001", "campana": "356", "dsc_campana": "CAMPAÑA DEMO 356",
                "dsc_plan": "Claro TV Superior Pro", "sncode": "2001", "dscto": "15.00",
                "estado_np": "A", "fecha_carga": "2026-11-02T10:00:00",
            }
        }

    def existing_by_keys(self, keys):
        return {key: self.rows[key] for key in keys if key in self.rows}

    def list_offers(self, query="", state="", page=1, page_size=20):
        rows = list(self.rows.values())
        if query:
            needle = query.lower()
            rows = [row for row in rows if needle in " ".join(map(str, row.values())).lower()]
        if state:
            rows = [row for row in rows if row.get("estado_np") == state]
        start = (page - 1) * page_size
        return rows[start:start + page_size]

    def list_campaigns(self):
        campaigns = {}
        for row in self.rows.values():
            campaigns[str(row["campana"])] = row.get("dsc_campana") or ""
        return [
            {"campana": code, "dsc_campana": description}
            for code, description in sorted(campaigns.items())
        ]

    def list_offers_by_campaign(self, campaign, limit=1000):
        rows = [row for row in self.rows.values() if str(row.get("campana")) == str(campaign)]
        rows.sort(key=lambda row: (str(row.get("dsc_plan") or ""), str(row.get("sncode") or ""), row["llave"]))
        return rows[:limit]

    def inspect_schema(self):
        return []

    def update_validity(self, key, starts_on, ends_on):
        if key not in self.rows:
            raise KeyError(key)
        if starts_on > ends_on:
            raise ValueError("La fecha de inicio no puede ser posterior a la fecha de fin")
        self.rows[key]["fecha_inicio_demo"] = date.fromisoformat(starts_on).isoformat()
        self.rows[key]["fecha_fin_demo"] = date.fromisoformat(ends_on).isoformat()
        return self.rows[key]

    def update_state(self, key, state):
        if state not in {"A", "D"}:
            raise ValueError("Estado de demostración no permitido")
        self.rows[key]["estado_np"] = state
        return self.rows[key]

    def apply_batch(self, operations):
        inserted = updated = unchanged = 0
        for operation in operations:
            key = operation["key"]
            row = self.rows.get(key)
            if row is None:
                self.rows[key] = operation.copy()
                inserted += 1
            elif all(str(row.get(k)) == str(v) for k, v in operation.items() if k in row):
                unchanged += 1
            else:
                row.update(operation)
                updated += 1
        return {"inserted": inserted, "updated": updated, "unchanged": unchanged}

