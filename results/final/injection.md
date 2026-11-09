| corruption type | system | corruptions | in the record | detected | detection rate | recoverable | recovered | recovery rate |
|---|---|---|---|---|---|---|---|---|
| decimal_shift | Agent, with recovery | 55 | 44 | 40 | 90.9 | 30 | 12 | 40.0 |
| decimal_shift | Agent, no recovery | 27 | 27 | 21 | 77.8 | 15 | 4 | 26.7 |
| decimal_shift | RAG record + rules | 172 | 172 | 160 | 93.0 | – | – | – |
| decimal_shift | Direct record + rules | 51 | 51 | 43 | 84.3 | – | – | – |
| digit_swap | Agent, with recovery | 60 | 46 | 43 | 93.5 | 36 | 14 | 38.9 |
| digit_swap | Agent, no recovery | 37 | 35 | 33 | 94.3 | 20 | 1 | 5.0 |
| digit_swap | RAG record + rules | 152 | 152 | 148 | 97.4 | – | – | – |
| digit_swap | Direct record + rules | 41 | 41 | 33 | 80.5 | – | – | – |
| dl_corrected_mixup | Agent, with recovery | 21 | 15 | 12 | 80.0 | 10 | 4 | 40.0 |
| dl_corrected_mixup | Agent, no recovery | 12 | 12 | 8 | 66.7 | 6 | 0 | 0.0 |
| dl_corrected_mixup | RAG record + rules | 38 | 38 | 32 | 84.2 | – | – | – |
| dl_corrected_mixup | Direct record + rules | 3 | 3 | 2 | 66.7 | – | – | – |
| gauge_absolute_mixup | Agent, with recovery | 25 | 23 | 22 | 95.7 | 23 | 13 | 56.5 |
| gauge_absolute_mixup | Agent, no recovery | 11 | 11 | 5 | 45.5 | 11 | 6 | 54.5 |
| gauge_absolute_mixup | RAG record + rules | 72 | 72 | 71 | 98.6 | – | – | – |
| gauge_absolute_mixup | Direct record + rules | 40 | 40 | 36 | 90.0 | – | – | – |
| unit_swap | Agent, with recovery | 24 | 20 | 16 | 80.0 | 14 | 5 | 35.7 |
| unit_swap | Agent, no recovery | 8 | 6 | 6 | 100.0 | 3 | 1 | 33.3 |
| unit_swap | RAG record + rules | 54 | 54 | 54 | 100.0 | – | – | – |
| unit_swap | Direct record + rules | 7 | 7 | 7 | 100.0 | – | – | – |
| all types | Agent, with recovery | 185 | 148 | 133 | 89.9 | 113 | 48 | 42.5 |
| all types | Agent, no recovery | 95 | 91 | 73 | 80.2 | 55 | 12 | 21.8 |
| all types | RAG record + rules | 488 | 488 | 465 | 95.3 | – | – | – |
| all types | Direct record + rules | 142 | 142 | 121 | 85.2 | – | – | – |
