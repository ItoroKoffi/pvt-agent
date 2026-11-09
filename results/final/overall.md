| system | runs | gold values | predicted | matched | ignored restatements | value | unit | recall | precision | page | correct recall | submit rate | mean cost / run | ask_user total | failed extractor calls |
|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|
| Agent (v2) | 24 | 3198 | 2830 | 2545 | 43 | 97.2 | 74.8 | 79.6 | 89.9 | 99.3 | 77.3 | 79.2 | $0.032 | 0 | 0 |
| Conventional RAG | 24 | 3198 | 2255 | 1879 | 47 | 98.7 | 83.9 | 58.8 | 83.3 | 98.5 | 58.0 | 100.0 | $0.000 | 0 | 3 |
| Direct LLM (OCR text) | 24 | 3198 | 762 | 656 | 34 | 92.4 | 87.3 | 20.5 | 86.1 | 98.0 | 18.9 | 91.7 | $0.000 | 0 | 37 |
