# Laboratorio de backtesting MT5

Banco de pruebas automático para generar, compilar y backtestear ideas de EAs sobre el
historial de FTMO, sin tocar nunca el terminal MT5 vivo ni la BBDD de producción.

Plan completo: https://claude.ai/artifact/5ct1JRExbCVU7A5Pn3JEqD

## Estructura

| Carpeta | Qué contiene | ¿En git? |
|---|---|---|
| `pipeline\` | Scripts Python del laboratorio (descarga de datos, lanzamiento de backtests, lectura de resultados). | Sí |
| `plantilla\` | Plantillas de EA y de configuración del Strategy Tester (`.ini`, `.set`). | Sí |
| `eas\` | EAs (`.mq5`) generados o adaptados para probar. | Sí |
| `informe\` | Plantillas y generador del informe HTML de resultados. | Sí |
| `datos\` | Todo lo pesado o local: Python portátil, copias de MT5 de pruebas, historial, inventario, logs y resultados. | **No** (`.gitignore`) |
| `requirements.txt` | Versiones exactas de las librerías del Python portátil. | Sí |

### Dentro de `datos\` (solo local)

- `datos\python\` — intérprete Python 3.12 portátil (paquete NuGet oficial). Sin PATH ni registro.
- `datos\mt5\tester_N\` — copias portables del terminal FTMO (`terminal64.exe /portable`). Cada una guarda su historial y configuración dentro de su carpeta.
- `datos\inventario\inventario.csv` — qué historial M1 y de ticks hay por símbolo.
- `datos\logs\` — logs de los scripts del pipeline.

## Registro de experimentos (`datos\laboratorio.db`)

Todo backtest se apunta, también los que salen mal: saber cuántos intentos se hicieron es parte del resultado
y es lo que permite aprender de los errores. Esquema en `pipeline\registro_schema.sql`; se usa desde
`pipeline\registro.py` (`abrir()`, `registrar_experimento(...)`). Esquema acordado con el hilo de "IA que aprende de errores".

| Tabla / vista | Para qué |
|---|---|
| `hipotesis` | La idea escrita **antes** de ver resultados (`texto_previo`), su familia, origen y estado. |
| `experimentos` | Una fila por backtest: origen (`laboratorio`, `taller_eas`, `leccion`, `criterio_prompt`), EA, versión del código, símbolo/TF, parámetros, modelo del tester, tramo (`completo`, `is`, `oos`, `wfo_N`, `reservado`), periodo, métricas, veredicto y motivo. |
| `costes_ftmo` | Spread, comisión y swaps de FTMO por símbolo y fecha, para modelar costes. |
| `v_intentos_semana` | Nº de intentos por origen y semana ISO. |

**Periodo reservado común: del 2026-09-01 hasta hoy.** Solo se usa para la validación final de una
estrategia ya cerrada. Cualquier backtest que lo toque queda marcado con `toca_periodo_reservado = 1`.

**Lecciones del diario real.** Una lección puede nacer del diario de operaciones reales (aunque sean de
fechas dentro del periodo reservado), pero el backtest que valide un veto o un cambio derivado de esa lección
**no puede usar velas posteriores al 2026-08-31**, salvo como validación final, registrada con
`origen = 'leccion'` y `toca_periodo_reservado = 1`.

## Límite de CPU (temperatura)

El 2026-12-09 las optimizaciones con los 16 agentes al 100 % llevaron la CPU a 95 °C. Desde entonces
`mt5lab.ejecutar` limita, mientras corre el tester, la **afinidad a los hilos 0-11** (6 núcleos físicos con SMT; los hilos se toman seguidos: repartir uno por núcleo físico con `LAB_REPARTO=fisicos` calentó más). Pruebas del 2026-12-09: 16 hilos sin ajustes ~95,8 °C / 158 W; 8 hilos ~88 °C / 116 W; con Curve Optimizer -15 y límite térmico de 89 °C en BIOS, 16 hilos se quedan en ~89,8 °C / 151 W sin perder velocidad (~20 s por optimización de 162 pasadas) y la prioridad a "por debajo
de lo normal"** de `terminal64.exe` y `metatester64.exe` de esa copia de pruebas (nunca del MT5 vivo).
Se cambia con `--nucleos N --prioridad baja|minima|normal` en `lanzador.py trabajar` y `embudo.py`,
o con las variables `LAB_NUCLEOS` y `LAB_PRIORIDAD`.

## Reglas

- Nunca se toca el terminal vivo (`C:\Program Files\FTMO Global Markets MT5 Terminal`) ni su carpeta de datos: solo se copian sus programas.
- `mt5.initialize()` siempre con `path=` explícito a una copia de `datos\mt5\` y `portable=True`.
- Cada copia de MT5 necesita `MaxBars=2147483647` en `[Charts]` de `Config\common.ini` (con el terminal cerrado). Si no, solo sirve 100.000 barras (unos 3 meses de M1) y la descarga no llega a 5 años.
- La contraseña de la cuenta demo la introduce el usuario en la ventana del terminal; no se guarda en el repo.

## Uso rápido

```powershell
cd repo\Laboratorio
.\datos\python\python.exe pipeline\descargar_datos.py
```
