### Clean runs

| metric | dev (v2, 2 runs) | test (24 runs) |
|---|---|---|
| runs | 2 | 24 |
| labels per report | 142 | 133 |
| value | 99.6 | 97.2 |
| unit | 96.7 | 74.8 |
| recall | 94.7 | 79.6 |
| precision | 95.7 | 89.9 |
| page | 100.0 | 99.3 |
| submitted | 2 of 2 | 19 of 24 |
| steps (mean) | 39.0 | 39.6 |
| cost / run | $0.030 | $0.032 |

### Error injection (dev: 6407/9-1, seed 7)

| agent | metric | dev (v2, 1 run) | test |
|---|---|---|---|
| agent, recovery | detected | 16 of 20 (80.0%) | 133 of 148 (89.9%) |
| agent, recovery | recovered | 17 of 24 (70.8%) | 48 of 113 (42.5%) |
| agent, recovery | false fixes | 0 of 132 (0.0%) | 206 of 1099 (18.7%) |
| agent, recovery | clean values named | 6 of 135 (4.4%) | 835 of 1607 (52.0%) |
| agent, norecovery | detected | 20 of 24 (83.3%) | 73 of 91 (80.2%) |
| agent, norecovery | recovered | 0 of 23 (0.0%) | 12 of 55 (21.8%) |
| agent, norecovery | false fixes | 0 of 124 (0.0%) | 13 of 565 (2.3%) |
| agent, norecovery | clean values named | 10 of 125 (8.0%) | 436 of 832 (52.4%) |

### Detected corruptions, with recovery: recovered, or why not

|  | dev (1 run) | test (16 runs) |
|---|---|---|
| recovered | 15 | 32 |
| not recovered: finding never shown (beyond the 40), agent changed it, not to the true reading | 0 | 1 |
| not recovered: finding never shown (beyond the 40), agent left it | 0 | 8 |
| not recovered: finding never shown (beyond the 40), agent only flagged it | 0 | 1 |
| not recovered: finding shown, agent changed it, not to the true reading | 0 | 18 |
| not recovered: finding shown, agent left it | 0 | 12 |
| not recovered: finding shown, agent only flagged it | 1 | 4 |
| not recovered: finding shown, agent removed it | 0 | 2 |

### Labeled units, by how the frozen parser takes them

|  | dev | test |
|---|---|---|
| labeled values | 284 | 1066 |
| unit not recognised by the frozen parser | 0.0% | 16.8% |
| bare gauge/absolute-ambiguous pressure unit | 0.4% | 1.0% |
| no unit printed | 51.4% | 43.3% |
| condition pressures the frozen parser can't settle (ambiguous or unknown) | 7 of 262 (2.7%) | 255 of 995 (25.6%) |
