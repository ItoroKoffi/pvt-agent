### Unit mismatches in the clean runs (all 24 runs per system)

| class | Agent (v2) | Conventional RAG | Direct LLM |
|---|---|---|---|
| a. same unit, spelled differently | 380 (59.2%) | 157 (52.0%) | 51 (61.4%) |
| b. convertible, but a different unit | 7 (1.1%) | 4 (1.3%) | 1 (1.2%) |
| c. wrong unit | 21 (3.3%) | 4 (1.3%) | 16 (19.3%) |
| d. missing (the label has a unit) | 86 (13.4%) | 78 (25.8%) | 12 (14.5%) |
| e. unit text where the label has none | 134 (20.9%) | 55 (18.2%) | 3 (3.6%) |
| f. label unit not a parseable unit | 14 (2.2%) | 4 (1.3%) | 0 (0.0%) |
| all unit mismatches | 642 | 302 | 83 |
| matched pairs | 2545 | 1879 | 656 |
| unit accuracy if a. and e. counted as right | 95.0 | 95.2 | 95.6 |
| official unit accuracy | 74.8 | 83.9 | 87.3 |

### Agent: where its mismatched units came from

| origin | mismatches | a | b | c | d | e | f |
|---|---|---|---|---|---|---|---|
| unit as extracted | 354 | 133 | 4 | 0 | 83 | 134 | 0 |
| unit changed after an R1 finding | 276 | 247 | 3 | 9 | 3 | 0 | 14 |
| unit changed, R1 hadn't named it | 12 | 0 | 0 | 12 | 0 | 0 | 0 |

Most frequent, Agent (v2):

| class | detail | label unit | predicted unit | pairs |
|---|---|---|---|---|
| e | column symbol or unit where the page prints none | `None` | `V/Vsat` | 91 |
| a | typography; a spelling the frozen parser doesn't know | `Gms/Cc` | `g/cm3` | 70 |
| d |  | `PER BARREL OF RESIDUAL OIL` | `None` | 69 |
| a | basis words dropped | `m3/m3 Residual Oil` | `m3/m3` | 63 |
| a | typography; a spelling the frozen parser doesn't know | `V/VPb` | `V/Vb` | 59 |
| a | basis words dropped; a spelling the frozen parser doesn't know | `bbl/Std bbl` | `bbl/bbl` | 46 |
| a | typography | `mPa·s` | `mPa.s` | 43 |
| e | column symbol or unit where the page prints none | `None` | `V/Vsat.` | 42 |
| a | typography; a spelling the frozen parser doesn't know | `CENTIPOISES` | `cP` | 36 |
| a | typography | `g/cc` | `[g/cc]` | 17 |

Most frequent, Conventional RAG:

| class | detail | label unit | predicted unit | pairs |
|---|---|---|---|---|
| a | typography | `mPa·s` | `mPa.s` | 66 |
| e | column symbol or unit where the page prints none | `None` | `V/Vsat` | 55 |
| d |  | `PER BARREL OF RESIDUAL OIL` | `None` | 53 |
| a | basis words dropped | `m3/m3 Residual Oil` | `m3/m3` | 42 |
| a | basis words dropped | `m3/m3 Residual Oil` | `m³/m³` | 21 |
| a | typography | `psi-1` | `psi^-1` | 20 |
| d |  | `air=1` | `None` | 12 |
| d |  | `V/VR` | `None` | 5 |
| a | typography | `air = 1` | `(air = 1)` | 4 |
| f | label unit is a phrase (e.g. a basis), not a unit | `g/u` | `g/cc` | 4 |

Most frequent, Direct LLM:

| class | detail | label unit | predicted unit | pairs |
|---|---|---|---|---|
| a | typography; a spelling the frozen parser doesn't know | `mPa·s` | `mPa:s` | 19 |
| a | typography; a spelling the frozen parser doesn't know | `V/VPb` | `V/Vb` | 17 |
| a | typography | `bar-1` | `bar^-1` | 10 |
| d |  | `bbl/Std bbl` | `None` | 8 |
| c | predicted text is not a unit of this property | `psi-1` | `x 10-6` | 5 |
| c | predicted text is not a unit of this property | `psi-1` | `10^-6 psi^-1` | 3 |
| d |  | `g/cm3` | `None` | 3 |
| c | predicted text is not a unit of this property | `Vol/Vol/PSI` | `x 10^-6 Vol/Vol/PSI` | 3 |
| c | predicted text is not a unit of this property | `Vol/Vol/PSI` | `x 10-6 Vol/Vol/PSI` | 3 |
| a | typography | `mPa·s` | `mPa-s` | 3 |
