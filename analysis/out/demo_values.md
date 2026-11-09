### 7/12-6: 2.0664 at 202 psig (p.7)

| run | in an extractor reply | added | corrupted (injection) | rules naming it | shown to the agent | agent wrote 'spurious' | agent's changes (reason) | submitted |
|---|---|---|---|---|---|---|---|---|
| agent/7_12_6/r1 | True | True | – | none | no | 0 | none | 2.0664 CCE, flags [] |
| agent/7_12_6/r2 | True | True | – | none | no | 0 | none | 2.0664 CCE, flags [] |
| agent/7_12_6/r3 | True | True | – | none | no | 0 | none | 2.0664 CCE, flags [] |
| agent_recovery/7_12_6/s7 | False | True | – | R11 | yes | 0 | none | 3.0664 CCE, flags [] |
| agent_recovery/7_12_6/s8 | True | True | – | none | no | 0 | none | 2.0664 CCE, flags [] |
| agent_norecovery/7_12_6/s7 | True | True | row pressure unit PSIG -> psia | none | no | 0 | pressure, flags: Fix pressure unit to table header PSIG; flag suspicious relative volum | 2.0664 CCE, flags ['unresolved: printed 2.0664 at 202 PSIG breaks monotonic increase from 2.4349 at 260 PSIG; page reread disabled, value kept as printed'] |

### 7/8-3: 1.7777 at 574 psig (p.7)

| run | in an extractor reply | added | corrupted (injection) | rules naming it | shown to the agent | agent wrote 'spurious' | agent's changes (reason) | submitted |
|---|---|---|---|---|---|---|---|---|
| agent/7_8_3/r1 | True | True | – | none | no | 0 | none | 1.7777 CCE, flags ['handwritten'] |
| agent/7_8_3/r2 | True | True | – | none | no | 0 | none | 1.7777 CCE, flags [] |
| agent/7_8_3/r3 | True | True | – | none | no | 0 | none | 1.7777 CCE, flags ['handwritten'] |
| agent_recovery/7_8_3/s7 | True | True | row pressure unit PSIG -> psia | R12 | yes | 0 | pressure: R12: reread of p.7 row confirms pressure printed as 574 PSIG, same uni | 1.7777 CCE, flags [] |
| agent_recovery/7_8_3/s8 | True | True | – | none | no | 0 | none | 1.7777 CCE, flags [] |
| agent_norecovery/7_8_3/s7 | True | True | row pressure unit PSIG -> psia | none | no | 0 | pressure: CCE table pressure column header is PSIG on p.7; psia was a misread un | 1.7777 CCE, flags [] |

### 7/12-6: the 'Well N-4A' header on p.12 (DL) and p.15 (viscosity)

Labels on these pages: p.12 69, p.15 20.

| run | p.12 in the page index | p.12 values | p.15 values | mentions of N-4A by the agent | values flagged with it | p.12/15 skipped |
|---|---|---|---|---|---|---|
| agent/7_12_6/r1 | no | 67 | 20 | 0 | 0 | no |
| agent/7_12_6/r2 | no | 0 | 20 | 0 | 0 | no |
| agent/7_12_6/r3 | no | 67 | 20 | 0 | 0 | no |
| agent_recovery/7_12_6/s7 | no | 0 | 20 | 0 | 0 | no |
| agent_recovery/7_12_6/s8 | no | 0 | 0 | 0 | 0 | {'15': 'out of steps'} |
| agent_norecovery/7_12_6/s7 | no | 0 | 21 | 0 | 0 | no |
