### Denominators

| agent | runs | uncorrupted values added | of them correct when added | of those, reading a label another value also reads | false fixes |
|---|---|---|---|---|---|
| with recovery | 16 | 1607 | 1099 | 57 | 206 |
| no recovery | 8 | 832 | 565 | 31 | 13 |

### What changed (value as added -> as submitted)

| change | with recovery | no recovery |
|---|---|---|
| unit text | 205 | 0 |
| removed | 1 | 6 |
| pressure | 0 | 1 |
| test type | 0 | 2 |
| test type + pressure | 0 | 2 |
| test type + property | 0 | 1 |
| test type + pressure + property | 0 | 1 |

### Unit changes among the false fixes (with recovery)

| class | false fixes | examples (old -> new, count) |
|---|---|---|
| a. same unit, spelled differently (typography; a spelling the frozen parser doesn't know) | 149 | `centipoises -> cP` (44); `Gms/Cc -> g/cm3` (38); `V/Vpb -> V/Vb` (35); `CENTIPOISES -> cp` (14) |
| a. same unit, spelled differently (basis words dropped; a spelling the frozen parser doesn't know) | 56 | `bbl/Std bbl -> bbl/bbl` (39); `Std cu ft/Std bbl -> scf/bbl` (12); `Std cu ft/std bbl -> scf/bbl` (5) |

### Checks naming the value before its first change

| checks (last check point before the change) | with recovery | no recovery |
|---|---|---|
| R1 | 200 | 0 |
| R1+R12 | 5 | 0 |
| no check named it | 1 | 13 |

Per rule (a value named by two rules counts for both), with the rules the agent's own reason cites:

| rule | named the value (with recovery) | cited in the reason (with recovery) |
|---|---|---|
| R1 | 205 | 165 |
| R12 | 5 | 0 |
| none | 1 | 0 |
| none cited | 0 | 41 |

### Change by trigger (with recovery, top 15)

| change | checks | false fixes |
|---|---|---|
| unit text | R1 | 200 |
| unit text | R1+R12 | 5 |
| removed | no check named it | 1 |

### Net effect per seed

| agent | seed | runs | recoverable corruptions | recovered | correct values broken (genuine) | spelling-only changes | net (recovered - genuine) | net (recovered - all false fixes) |
|---|---|---|---|---|---|---|---|---|
| with recovery | 7 | 8 | 58 | 21 | 1 | 103 | 20 | -83 |
| with recovery | 8 | 8 | 55 | 27 | 0 | 102 | 27 | -75 |
| no recovery | 7 | 8 | 55 | 12 | 13 | 0 | -1 | -1 |

### By property (with recovery)

| property | genuine | spelling only |
|---|---|---|
| oil_viscosity | 0 | 58 |
| oil_density | 0 | 51 |
| oil_fvf | 1 | 39 |
| relative_volume | 0 | 35 |
| solution_gor | 0 | 21 |
| gas_gravity | 0 | 1 |

### Every genuine false fix, and two spelling-only examples

| agent | run | kind | as added | as submitted | checks | agent's reason (first change) |
|---|---|---|---|---|---|---|
| with recovery | 34_10_3/s7 | genuine | oil_fvf 1.0512 [m³/m³ Residual Oil] DL p=1.0 | removed | – | duplicate of v77: same printed 1.0512 DL oil relative volume at 1 bar, p.10 |
| no recovery | 2_4_3/s7 | genuine | relative_volume 0.9696 [None] CCE p=7500.0 | removed | – | DL relative total volume column - not a target |
| no recovery | 2_4_3/s7 | genuine | relative_volume 0.9786 [None] CCE p=7000.0 | oil_fvf 0.9786 [None] DL p=5990.0 | – | p.7 DL column, not CCE |
| no recovery | 2_4_3/s7 | genuine | relative_volume 0.9883 [None] CCE p=6500.0 | relative_volume 0.9883 [None] DL p=5990.0 | – | gas liberated column is differential liberation |
| no recovery | 2_4_3/s7 | genuine | relative_volume 0.9906 [None] CCE p=6400.0 | relative_volume 0.9906 [None] DL p=5990.0 | – | p.7 differential liberation viscosity column |
| no recovery | 2_4_3/s7 | genuine | relative_volume 0.9928 [None] CCE p=6300.0 | removed | – | DL relative TOTAL volume column - not a target property (relative_volume is CCE only) |
| no recovery | 2_4_3/s7 | genuine | relative_volume 0.9952 [None] CCE p=6200.0 | removed | – | gas viscosity column (0.01005 cP) - not a target |
| no recovery | 2_4_3/s7 | genuine | relative_volume 0.9974 [None] CCE p=6100.0 | relative_volume 0.9974 [None] CCE p=5990.0 | – | row pressure decimal shift |
| no recovery | 2_4_3/s7 | genuine | relative_volume 1.0756 [None] CCE p=4728.0 | removed | – | DL relative total volume column - not a target |
| no recovery | 2_4_3/s7 | genuine | relative_volume 1.1382 [None] CCE p=4107.0 | oil_fvf 1.1382 [None] DL p=4107.0 | – | p.7 DL column, not CCE |
| no recovery | 2_4_3/s7 | genuine | relative_volume 1.2228 [None] CCE p=3525.0 | relative_volume 1.2228 [None] DL p=3525.0 | – | gas liberated column is differential liberation |
| no recovery | 2_4_3/s7 | genuine | relative_volume 1.3397 [None] CCE p=2992.0 | relative_volume 1.3397 [None] DL p=2992.0 | – | p.7 differential liberation viscosity column |
| no recovery | 2_4_3/s7 | genuine | relative_volume 1.4683 [None] CCE p=2588.0 | removed | – | DL relative total volume column - not a target |
| no recovery | 2_4_3/s7 | genuine | relative_volume 1.6161 [None] CCE p=2262.0 | removed | – | gas viscosity column - not a target |
| with recovery | 2_11_6_S/s7 | spelling only | solution_gor 1017.0 [Std cu ft/bbl] DL p=6950.0 | solution_gor 1017.0 [scf/bbl] DL p=6950.0 | R1 | R1: recognised gor unit (printed Std cu ft/bbl) |
| with recovery | 2_11_6_S/s7 | spelling only | oil_fvf 1.548 [bbl/Std bbl] DL p=6950.0 | oil_fvf 1.548 [bbl/bbl] DL p=6950.0 | R1 | R1: recognised fvf unit (printed bbl/Std bbl) |
