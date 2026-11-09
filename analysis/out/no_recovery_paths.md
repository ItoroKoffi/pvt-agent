### No recovery: 12 of 55 recoverable corruptions recovered

| path | via | corruptions |
|---|---|---|
| changed back by the agent | update_value | 10 |
| never added | another page (p.27) prints the same value | 1 |
| never added | another page (p.3) prints the same value | 1 |

| run | type | page | path | before the first run_checks | via |
|---|---|---|---|---|---|
| 2_11_6_S/s7 | digit_swap | 4 | never added | – | another page (p.27) prints the same value |
| 34_10_3/s7 | decimal_shift | 5 | changed back by the agent | no | Table 2 reservoir temperature is 346.45 K (34.645 is a misread decimal shift); n |
| 34_10_3/s7 | unit_swap | 11 | never added | – | another page (p.3) prints the same value |
| 7_12_6/s7 | gauge_absolute_mixup | 7 | changed back by the agent | yes | Table header is Pressure PSIG; 4000 psia label inconsistent with rest of table |
| 7_12_6/s7 | decimal_shift | 7 | changed back by the agent | yes | Row at 599 PSIG reads 1.2678 in page text; 12.678 is a decimal misread breaking  |
| 7_12_6/s7 | decimal_shift | 7 | changed back by the agent | yes | Row at 544 PSIG reads 1.3451; 13.451 misread |
| 7_12_6/s7 | gauge_absolute_mixup | 7 | changed back by the agent | yes | Fix pressure unit to table header PSIG; flag suspicious relative volume |
| 7_12_6/s7 | gauge_absolute_mixup | 9 | changed back by the agent | yes | Table header prints pressures in PSIG; psia labels inconsistent with rest of tab |
| 7_12_6/s7 | gauge_absolute_mixup | 9 | changed back by the agent | yes | Table header prints PSIG |
| 7_12_6/s7 | decimal_shift | 9 | changed back by the agent | yes | 0.15593 at 627 PSIG breaks monotonic trend between 1.4373 (698) and 1.7093 (559) |
| 7_12_6/s7 | gauge_absolute_mixup | 9 | changed back by the agent | yes | Table header prints PSIG |
| 7_8_3/s7 | gauge_absolute_mixup | 7 | changed back by the agent | yes | CCE table pressure column header is PSIG on p.7; psia was a misread unit |

Not recovered, by whether the corrupted candidate was added:

| added | corruptions |
|---|---|
| True | 43 |

### With recovery: 48 of 113 recoverable corruptions recovered

| path | via | corruptions |
|---|---|---|
| changed back by the agent | update_value | 37 |
| never added | same page, a later reading (not corrupted) | 10 |
| corrupted value changed, another value matches | same page, same first reading (a second candidate of the value) | 1 |

### Dev ablation runs (development, runs/)

| run | report | seed | recoverable | recovered |
|---|---|---|---|---|
| perturb-norecovery-20261107-162138 | 133_07_Reservoir_fluid_study_1 | 7 | 23 | 0 |
| perturb-norecovery-20261107-180925 | 133_07_Reservoir_fluid_study_1 | 7 | 23 | 0 |
