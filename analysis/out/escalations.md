82 conflicting pairs that suggested ask_user, in 23 of 48 agent runs; ask_user calls in the clean runs: 0.

### What the agent did

| shown to the agent | what it did | conflict still there at the end | pairs |
|---|---|---|---|
| yes | nothing | yes | 35 |
| yes | added an 'unresolved' flag | yes | 20 |
| no (beyond the 40 shown) | nothing | yes | 14 |
| no (beyond the 40 shown) | added an 'unresolved' flag | yes | 4 |
| yes | added another flag | yes | 3 |
| yes | changed a reading field | no | 2 |
| yes | removed one | no | 1 |
| no (beyond the 40 shown) | changed a reading field | yes | 1 |
| no (beyond the 40 shown) | changed a reading field | no | 1 |
| yes | changed a reading field | yes | 1 |

By property:

| property | pairs |
|---|---|
| solution_gor | 45 |
| gas_gravity | 10 |
| bubble_point_pressure | 9 |
| oil_viscosity | 4 |
| stock_tank_api_or_density | 4 |
| oil_fvf | 4 |
| reservoir_temperature | 3 |
| oil_compressibility | 2 |
| oil_density | 1 |

Examples (shown to the agent):

| run | what it did | still there | finding |
|---|---|---|---|
| agent/15_9_19_A/r2 | added an 'unresolved' flag | yes | conflicting values for the same quantity: solution_gor 90 Sm³/Sm³ (DST, p.39) vs solution_gor 111.8 Sm³/Sm³ (DST, p.39); nothing in test type or basis |
| agent/15_9_19_A/r3 | changed a reading field | no | conflicting values for the same quantity: solution_gor 90 Sm³/Sm³ (DST, p.39) vs solution_gor 111.8 Sm³/Sm³ (DST, p.39); nothing in test type or basis |
| agent/15_9_19_A/r3 | changed a reading field | no | conflicting values for the same quantity: solution_gor 80 Sm³/Sm³ (DST, p.39) vs solution_gor 111.8 Sm³/Sm³ (DST, p.39); nothing in test type or basis |
| agent/2_4_3/r1 | added an 'unresolved' flag | yes | conflicting values for the same quantity: gas_gravity 0.7 (SEPARATOR at 1000 PSI GAUGE, p.10) vs gas_gravity 0.68 (SEPARATOR at 1000 psig, p.11); noth |
| agent/2_4_3/r2 | nothing | yes | conflicting values for the same quantity: gas_gravity 0.7 (SEPARATOR at 1000 PSI GAUGE, p.10) vs gas_gravity 0.68 (SEPARATOR at 1000 psig, p.11); noth |
| agent/2_4_3/r3 | nothing | yes | conflicting values for the same quantity: gas_gravity 0.7 (SEPARATOR at 1000 PSI GAUGE, p.10) vs gas_gravity 0.68 air=1 (SEPARATOR at 1000 psig, p.11) |
| agent/7_12_6/r1 | nothing | yes | conflicting values for the same quantity: oil_viscosity 0.236 centipoise (UNKNOWN, p.2) vs oil_viscosity 1.095 centipoise (UNKNOWN, p.2); nothing in t |
| agent/7_12_6/r1 | nothing | yes | conflicting values for the same quantity: bubble_point_pressure 1316 PSIG (CCE, p.9) vs bubble_point_pressure 1602 PSIG (CCE, p.11); nothing in test t |
