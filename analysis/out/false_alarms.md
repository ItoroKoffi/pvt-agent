### How many clean values a check named

| system | clean values | named (official, with R11) | % | named by rules other than R11 | % | named only by R11 | % |
|---|---|---|---|---|---|---|---|
| Agent, with recovery | 1607 | 835 | 52.0 | 824 | 51.3 | 11 | 0.7 |
| Agent, no recovery | 832 | 436 | 52.4 | 429 | 51.6 | 7 | 0.8 |
| RAG record + rules | 4116 | 2028 | 49.3 | 2010 | 48.8 | 18 | 0.4 |
| Direct record + rules | 1450 | 523 | 36.1 | 523 | 36.1 | 0 | 0.0 |

### By rule (share of clean values; a value named by several rules counts for each)

| rule | Agent, with recovery | Agent, no recovery | RAG record + rules | Direct record + rules |
|---|---|---|---|---|
| R1 | 755 (47.0%) | 389 (46.8%) | 1782 (43.3%) | 346 (23.9%) |
| R2 | 0 (0.0%) | 1 (0.1%) | 10 (0.2%) | 8 (0.6%) |
| R3 | 4 (0.2%) | 6 (0.7%) | 9 (0.2%) | 0 (0.0%) |
| R4 | 25 (1.6%) | 12 (1.4%) | 36 (0.9%) | 30 (2.1%) |
| R5 | 2 (0.1%) | 0 (0.0%) | 1 (0.0%) | 0 (0.0%) |
| R6 | 8 (0.5%) | 3 (0.4%) | 16 (0.4%) | 3 (0.2%) |
| R7 | 0 (0.0%) | 0 (0.0%) | 8 (0.2%) | 1 (0.1%) |
| R8 | 15 (0.9%) | 0 (0.0%) | 41 (1.0%) | 8 (0.6%) |
| R9 | 30 (1.9%) | 18 (2.2%) | 90 (2.2%) | 133 (9.2%) |
| R10 | 1 (0.1%) | 0 (0.0%) | 12 (0.3%) | 0 (0.0%) |
| R12 | 17 (1.1%) | 4 (0.5%) | 52 (1.3%) | 0 (0.0%) |
| R11 only (official - recomputed) | 11 (0.7%) | 7 (0.8%) | 18 (0.4%) | 0 (0.0%) |

Named by this rule alone (no other rule but possibly R11):

| rule | Agent, with recovery | Agent, no recovery | RAG record + rules | Direct record + rules |
|---|---|---|---|---|
| R1 | 727 | 389 | 1751 | 344 |
| R2 | 0 | 0 | 10 | 6 |
| R3 | 3 | 4 | 6 | 0 |
| R4 | 23 | 12 | 36 | 30 |
| R5 | 1 | 0 | 1 | 0 |
| R6 | 4 | 3 | 8 | 3 |
| R7 | 0 | 0 | 7 | 1 |
| R8 | 10 | 0 | 33 | 6 |
| R9 | 25 | 16 | 86 | 127 |
| R10 | 1 | 0 | 8 | 0 |
| R12 | 0 | 3 | 21 | 0 |

### R1 on clean values, by what the unit text is

| R1 finding | Agent, with recovery | Agent, no recovery | RAG record + rules | Direct record + rules |
|---|---|---|---|---|
| value: bare pressure unit (gauge or absolute?) | 18 | 11 | 65 | 15 |
| value: not a unit (phrase, symbol, multiplier) | 52 | 15 | 63 | 51 |
| pressure condition: bare pressure unit (gauge or absolute?) | 237 | 141 | 854 | 116 |
| value: no unit printed | 71 | 40 | 161 | 14 |
| value: a spelling the frozen parser doesn't know | 263 | 135 | 476 | 127 |
| pressure condition: not a unit (phrase, symbol, multiplier) | 113 | 47 | 158 | 21 |
| gauge/absolute mix-up between bubble points | 1 | 0 | 5 | 2 |
| (R1 is the only rule naming it) | 727 | 389 | 1751 | 344 |

Most frequent R1 units, Agent, with recovery:

| R1 finding | unit text | clean values |
|---|---|---|
| pressure condition: bare pressure unit (gauge or absolute?) | `bar` | 196 |
| pressure condition: not a unit (phrase, symbol, multiplier) | `BAR (psig)` | 113 |
| value: no unit printed | `None` | 71 |
| value: a spelling the frozen parser doesn't know | `centipoises` | 66 |
| value: a spelling the frozen parser doesn't know | `Gms/Cc` | 51 |
| value: a spelling the frozen parser doesn't know | `bbl/Std bbl` | 40 |
| value: a spelling the frozen parser doesn't know | `V/Vpb` | 37 |
| pressure condition: bare pressure unit (gauge or absolute?) | `BAR` | 32 |
| value: a spelling the frozen parser doesn't know | `CENTIPOISES` | 30 |
| value: bare pressure unit (gauge or absolute?) | `bar` | 14 |

Most frequent R1 units, Agent, no recovery:

| R1 finding | unit text | clean values |
|---|---|---|
| pressure condition: bare pressure unit (gauge or absolute?) | `bar` | 110 |
| pressure condition: not a unit (phrase, symbol, multiplier) | `BAR (psig)` | 47 |
| value: no unit printed | `None` | 40 |
| value: a spelling the frozen parser doesn't know | `CENTIPOISES` | 32 |
| pressure condition: bare pressure unit (gauge or absolute?) | `BAR` | 31 |
| value: a spelling the frozen parser doesn't know | `Gms/Cc` | 26 |
| value: a spelling the frozen parser doesn't know | `V/Vpb` | 20 |
| value: a spelling the frozen parser doesn't know | `bbl/Std bbl` | 18 |
| value: a spelling the frozen parser doesn't know | `centipoises` | 18 |
| value: bare pressure unit (gauge or absolute?) | `bar` | 9 |

Most frequent R1 units, RAG record + rules:

| R1 finding | unit text | clean values |
|---|---|---|
| pressure condition: bare pressure unit (gauge or absolute?) | `bar` | 690 |
| value: no unit printed | `None` | 161 |
| pressure condition: not a unit (phrase, symbol, multiplier) | `BAR (psig)` | 158 |
| value: a spelling the frozen parser doesn't know | `Gms/Cc` | 153 |
| value: a spelling the frozen parser doesn't know | `V/Vpb` | 117 |
| pressure condition: bare pressure unit (gauge or absolute?) | `BAR` | 113 |
| value: a spelling the frozen parser doesn't know | `centipoises` | 101 |
| value: a spelling the frozen parser doesn't know | `CENTIPOISES` | 76 |
| pressure condition: bare pressure unit (gauge or absolute?) | `PSI` | 51 |
| value: bare pressure unit (gauge or absolute?) | `bar` | 45 |

Most frequent R1 units, Direct record + rules:

| R1 finding | unit text | clean values |
|---|---|---|
| pressure condition: bare pressure unit (gauge or absolute?) | `bar` | 116 |
| value: a spelling the frozen parser doesn't know | `centipoises` | 49 |
| value: a spelling the frozen parser doesn't know | `mPa:s` | 36 |
| value: a spelling the frozen parser doesn't know | `Gms/Cc` | 26 |
| pressure condition: not a unit (phrase, symbol, multiplier) | `BAR (psig)` | 21 |
| value: bare pressure unit (gauge or absolute?) | `bar` | 15 |
| value: no unit printed | `None` | 14 |
| value: not a unit (phrase, symbol, multiplier) | `x 10-6` | 10 |
| value: a spelling the frozen parser doesn't know | `air=1.000` | 8 |
| value: not a unit (phrase, symbol, multiplier) | `10^-6 psi^-1` | 6 |

### Detection of corrupted values, with and without R1-only detections

| system | corruption type | in the record | detected (official) | detected by R1 alone | detected by another rule |
|---|---|---|---|---|---|
| Agent, with recovery | decimal_shift | 44 | 40 (90.9%) | 20 | 20 (45.5%) |
| Agent, with recovery | digit_swap | 46 | 43 (93.5%) | 9 | 34 (73.9%) |
| Agent, with recovery | dl_corrected_mixup | 15 | 12 (80.0%) | 9 | 3 (20.0%) |
| Agent, with recovery | gauge_absolute_mixup | 23 | 22 (95.7%) | 0 | 22 (95.7%) |
| Agent, with recovery | unit_swap | 20 | 16 (80.0%) | 1 | 15 (75.0%) |
| Agent, with recovery | **all types** | 148 | 133 (89.9%) | 39 | 94 (63.5%) |
| Agent, no recovery | decimal_shift | 27 | 21 (77.8%) | 10 | 11 (40.7%) |
| Agent, no recovery | digit_swap | 35 | 33 (94.3%) | 7 | 26 (74.3%) |
| Agent, no recovery | dl_corrected_mixup | 12 | 8 (66.7%) | 5 | 3 (25.0%) |
| Agent, no recovery | gauge_absolute_mixup | 11 | 5 (45.5%) | 0 | 5 (45.5%) |
| Agent, no recovery | unit_swap | 6 | 6 (100.0%) | 0 | 6 (100.0%) |
| Agent, no recovery | **all types** | 91 | 73 (80.2%) | 22 | 51 (56.0%) |
| RAG record + rules | decimal_shift | 172 | 160 (93.0%) | 69 | 91 (52.9%) |
| RAG record + rules | digit_swap | 152 | 148 (97.4%) | 22 | 126 (82.9%) |
| RAG record + rules | dl_corrected_mixup | 38 | 32 (84.2%) | 16 | 16 (42.1%) |
| RAG record + rules | gauge_absolute_mixup | 72 | 71 (98.6%) | 1 | 70 (97.2%) |
| RAG record + rules | unit_swap | 54 | 54 (100.0%) | 8 | 46 (85.2%) |
| RAG record + rules | **all types** | 488 | 465 (95.3%) | 116 | 349 (71.5%) |
| Direct record + rules | decimal_shift | 51 | 43 (84.3%) | 16 | 27 (52.9%) |
| Direct record + rules | digit_swap | 41 | 33 (80.5%) | 22 | 11 (26.8%) |
| Direct record + rules | dl_corrected_mixup | 3 | 2 (66.7%) | 2 | 0 (0.0%) |
| Direct record + rules | gauge_absolute_mixup | 40 | 36 (90.0%) | 0 | 36 (90.0%) |
| Direct record + rules | unit_swap | 7 | 7 (100.0%) | 5 | 2 (28.6%) |
| Direct record + rules | **all types** | 142 | 121 (85.2%) | 45 | 76 (53.5%) |
