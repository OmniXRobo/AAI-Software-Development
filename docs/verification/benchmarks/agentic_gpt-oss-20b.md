# Agentic coding benchmark: gpt-oss-20b

Measured on this machine with AAI's real harness; hidden tests graded by AAI. Nothing estimated.

- Task success: 75 % of 8 tasks (0 skipped)
- Compile success: 100 %
- False completion claims: 0
- Tool error rate: 38 %
- Security findings in changed code: 0
- Total time: 1970 s; mean generation speed 5.91 tokens/s; peak model-server RAM 12391 MB
- Limits: 30 agent steps and 1500 s per task (no task reached the time limit)

| Task | Category | Result | Claimed done | Compiles | Steps | Tool errors | LLM calls | Tokens in/out | Time s |
|---|---|---|---|---|---|---|---|---|---|
| py_fix_import | fix compile/import errors | passed | yes | True | 10 | 3/9 | 10 | 23693/498 | 124.5 |
| py_auth_rbac | authentication, RBAC, separation of duties | passed | yes | True | 7 | 1/6 | 8 | 18794/536 | 91.2 |
| py_cascading | cascading dropdown API with backend validation | failed | no | True | 15 | 8/15 | 16 | 47890/1437 | 305.7 |
| py_business_rules | business rules in an existing multi-file project | passed | yes | True | 14 | 4/13 | 15 | 43162/2105 | 310.9 |
| py_sql_injection | fix a security defect | failed | no | True | 15 | 7/15 | 16 | 44122/2517 | 333.8 |
| py_test_generation | test generation (mutation score) | passed (mutation 1.0) | no | True | 10 | 6/10 | 11 | 31250/2775 | 329.3 |
| php_rule | PHP business rule | passed | yes | True | 13 | 3/12 | 16 | 40994/2678 | 311.0 |
| java_fix | Java compile error and logic defect | passed | yes | True | 12 | 3/11 | 13 | 32266/754 | 163.8 |
