# RS Rating propio

Fuerza relativa (1 a 99) de las acciones de EE.UU. contra SPY, calculada cada noche hábil.

- **Fórmula:** la de [Fred6725/relative-strength](https://github.com/Fred6725/relative-strength), licencia Apache 2.0 (derivado del proyecto de Skyte). Código reescrito.
- **Precios:** Alpaca; si falla, Yahoo. Nunca se mezclan en una misma corrida.
- **Se publica** solo el resultado, en `output/`. Si faltan datos no se publica nada y quedan los anteriores.

| Archivo | Contenido |
|---|---|
| `output/rs_stocks.csv` | Ranking completo |
| `output/breakpoints.csv` | Los 7 breakpoints para el indicador |
| `output/estado.json` | Fecha de cierre, fuente y cantidad de acciones |
| `datos/referencia_fred_2026-12-09.csv` | Última publicación de Fred: sirve para la prueba y para sector e industria |

No es recomendación de inversión.
