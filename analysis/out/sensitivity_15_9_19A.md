### 15/9-19 A, 3 clean runs per system pooled

| system | labels | labeled values | predicted | matched | recall | correct recall | precision |
|---|---|---|---|---|---|---|---|
| Agent (v2) | official | 15 | 47 | 22 | 48.9 | 48.9 | 46.8 |
| Agent (v2) | minimal | 16 | 47 | 24 | 50.0 | 50.0 | 51.1 |
| Agent (v2) | strict | 14 | 47 | 18 | 42.9 | 42.9 | 38.3 |
| Agent (v2) | inclusive | 17 | 47 | 26 | 51.0 | 51.0 | 55.3 |
| Conventional RAG | official | 15 | 57 | 26 | 57.8 | 55.6 | 45.6 |
| Conventional RAG | minimal | 16 | 57 | 29 | 60.4 | 58.3 | 50.9 |
| Conventional RAG | strict | 14 | 56 | 24 | 57.1 | 57.1 | 42.9 |
| Conventional RAG | inclusive | 17 | 57 | 32 | 62.7 | 60.8 | 56.1 |
| Direct LLM | official | 15 | 11 | 3 | 6.7 | 6.7 | 27.3 |
| Direct LLM | minimal | 16 | 11 | 5 | 10.4 | 10.4 | 45.5 |
| Direct LLM | strict | 14 | 11 | 5 | 11.9 | 11.9 | 45.5 |
| Direct LLM | inclusive | 17 | 11 | 5 | 9.8 | 9.8 | 45.5 |

### All 8 test reports, micro-averaged (only 15/9-19 A's labels differ)

| system | labels | labeled values (x3 runs) | recall | correct recall | precision |
|---|---|---|---|---|---|
| Agent (v2) | official | 3198 | 79.6 | 77.3 | 89.9 |
| Agent (v2) | minimal | 3201 | 79.6 | 77.3 | 90.0 |
| Agent (v2) | strict | 3195 | 79.5 | 77.3 | 89.8 |
| Agent (v2) | inclusive | 3204 | 79.6 | 77.3 | 90.1 |
| Conventional RAG | official | 3198 | 58.8 | 58.0 | 83.3 |
| Conventional RAG | minimal | 3201 | 58.8 | 58.0 | 83.5 |
| Conventional RAG | strict | 3195 | 58.7 | 58.0 | 83.3 |
| Conventional RAG | inclusive | 3204 | 58.8 | 58.1 | 83.6 |
| Direct LLM | official | 3198 | 20.5 | 18.9 | 86.1 |
| Direct LLM | minimal | 3201 | 20.6 | 19.0 | 86.4 |
| Direct LLM | strict | 3195 | 20.6 | 19.0 | 86.4 |
| Direct LLM | inclusive | 3204 | 20.5 | 19.0 | 86.4 |
