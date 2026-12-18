# Matriz de mapeo DWO — estructura inspeccionada

La estructura fue inspeccionada en DWO. La habilitación continúa protegida por las cuatro variables de compuerta y requiere aprobación funcional antes de activarlas.

| Origen PVUDB | Destino DWO | Tipo origen | Tipo destino | Transformación | Obligatorio | Regla actualización |
|---|---|---|---|---|---|---|
| PLAN | PLAN | texto numérico | NUMBER | Conversión a `Decimal` | Sí | Nueva versión |
| DSC_PLAN | DSC_PLAN | texto | VARCHAR2(400) | Directa | Sí | Nueva versión |
| CAMPANA | CAMPANA | texto numérico | NUMBER | Conversión a `Decimal` | Sí | Nueva versión |
| DSC_CAMPANA | DSC_CAMPANA | texto | VARCHAR2(400) | Directa | Sí | Nueva versión |
| TMCODE | TMCODE | texto numérico | NUMBER | Conversión a `Decimal` | No | Nueva versión |
| SPCODE | SPCODE | texto numérico | NUMBER | Conversión a `Decimal` | No | Nueva versión |
| SNCODE | SNCODE | texto numérico | NUMBER | Conversión a `Decimal` | Sí | Nueva versión |
| CF_SIN_IGV | CF_SIN_IGV | Decimal | FLOAT | `Decimal`, sin `float` Python | Sí | Nueva versión |
| CF_CON_IGV | CF_CON_IGV | Decimal | FLOAT | `Decimal`, sin `float` Python | Sí | Nueva versión |
| LLAVE | LLAVE | texto | VARCHAR2(400) | `PLAN-CAMPANA-SNCODE` | Sí | Identifica la versión activa junto con `ESTADO_NP='A'` |
| selección usuario | PERIODO | entero | NUMBER | Valores 1, 3, 6, 12, 18, 24 | Sí | Nueva versión |
| selección usuario | DSCTO | Decimal | FLOAT | M: monto; P: factor restante `(100-porcentaje)/100` | Sí | Nueva versión |
| calculado backend | DSCTO_SIN_IGV | Decimal | FLOAT | `DSCTO_IGV / 1.18`, 2 decimales | Sí | Nueva versión |
| calculado backend | DSCTO_IGV | Decimal | FLOAT | Cargo resultante con IGV | Sí | Nueva versión |
| regla DWO | ESTADO_NP | texto | VARCHAR2(20) | `A` vigente, `D` histórica | Sí | Vigente pasa a D; nueva versión nace A |
| servidor Oracle | FECHA_CARGA | fecha | DATE | `SYSDATE` al insertar | Sí | No sobrescribir |
| selección usuario | TIPO_DESCUENTO | texto | VARCHAR2(20) | `M` monto fijo, `P` porcentaje | Sí | Nueva versión |

## Evidencia de versionado

- 553 filas activas y 553 LLAVE distintas activas; no existen activas duplicadas.
- Las LLAVE históricas se repiten con `ESTADO_NP='D'` y distintas `FECHA_CARGA`.
- La tabla no tiene restricciones, índices ni triggers; el repositorio bloquea más de una activa y serializa los lotes originados por este proceso.
- Cuatro inconsistencias históricas de tipo/fórmula estaban desactivadas; no se usan como regla.

Flujo de escritura implementado:

1. Releer y bloquear las versiones activas con `SELECT ... FOR UPDATE`.
2. No hacer nada si la versión coincide.
3. Marcar la activa como `D` cuando cambió.
4. Insertar la nueva versión `A` con `FECHA_CARGA=SYSDATE`.
5. Ejecutar un único `COMMIT` por lote o `ROLLBACK` completo ante error.

Consultas de validación requeridas:

```sql
SELECT COLUMN_NAME, DATA_TYPE, DATA_LENGTH, DATA_PRECISION, DATA_SCALE, NULLABLE
FROM ALL_TAB_COLUMNS
WHERE OWNER = 'USRFACT'
  AND TABLE_NAME = 'TBL_MAESTRA_CONFIGURACION_OFERTA_PROMOCIONAL'
ORDER BY COLUMN_ID;
```

También deben revisarse `ALL_CONSTRAINTS`, `ALL_CONS_COLUMNS`, `ALL_INDEXES`, `ALL_IND_COLUMNS` y triggers accesibles.

