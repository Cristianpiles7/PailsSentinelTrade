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
