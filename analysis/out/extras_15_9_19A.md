### Extras on 15/9-19 A, all 3 runs per system

| class | Agent (v2) | Conventional RAG | Direct LLM |
|---|---|---|---|
| a. target property the labels left out | 0 | 0 | 2 |
| b. non-target under the conventions | 6 | 10 | 0 |
| c. wrong value | 1 | 1 | 2 |
| d. labeled value, other test type | 18 | 20 | 4 |
| extras (3 runs) | 25 | 31 | 8 |
| predicted / matched (3 runs) | 47 / 22 | 57 / 26 | 11 / 3 |
| precision if d. were paired | 85.1 | 80.7 | 63.6 |

### Every extra

| class | why | property | value | page | Agent (v2) | Conventional RAG | Direct LLM |
|---|---|---|---|---|---|---|---|
| a | the text calls it the temperature in the reservoir | reservoir_temperature | 112.3 °C | p.33 | 0 | 0 | 2 |
| b | bottom-hole flowing temperature | reservoir_temperature | 110.8 °C | p.39 | 3 | 5 | 0 |
| b | bottom-hole flowing temperature | reservoir_temperature | 112.3 °C | p.39 | 3 | 5 | 0 |
| c | no label has this number | oil_density | 726 kg/m3 | p.39 | 1 | 1 | 1 |
| c | no label has this number | oil_viscosity | 9.79 mPas | p.39 | 0 | 0 | 1 |
| d | label DST, predicted SEPARATOR | solution_gor | 80 Sm³/Sm³ | p.39 | 1 | 0 | 0 |
| d | label DST, predicted SEPARATOR | solution_gor | 90 Sm³/Sm³ | p.39 | 1 | 0 | 0 |
| d | label FLASH, predicted DST | solution_gor | 111.8 Sm3/Sm3 | p.39 | 0 | 2 | 0 |
| d | label FLASH, predicted DST | solution_gor | 111.8 Sm³/Sm³ | p.39 | 1 | 0 | 0 |
| d | label UNKNOWN, predicted DST | bubble_point_pressure | 226.5 | p.39 | 2 | 3 | 0 |
| d | label UNKNOWN, predicted DST | bubble_point_pressure | 226.5 bar | p.39 | 1 | 0 | 1 |
| d | label UNKNOWN, predicted DST | bubble_point_pressure | 235.5 bar | p.39 | 3 | 2 | 1 |
| d | label UNKNOWN, predicted DST | bubble_point_pressure | 235.5 bar (BHS) | p.39 | 0 | 1 | 0 |
| d | label UNKNOWN, predicted DST | oil_density | 720 kg/m3 | p.39 | 4 | 6 | 1 |
| d | label UNKNOWN, predicted DST | oil_viscosity | 0.79 mPa s | p.39 | 5 | 6 | 0 |
| d | label UNKNOWN, predicted DST | oil_viscosity | 0.79 mPas | p.39 | 0 | 0 | 1 |
