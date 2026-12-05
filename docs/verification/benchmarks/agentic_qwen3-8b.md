# Agentic coding benchmark: qwen3-8b

Measured on this machine with AAI's real harness; hidden tests graded by AAI. Nothing estimated.

- Task success: 0 % of 8 tasks (0 skipped)
- Compile success: 75 %
- False completion claims: 0
- Tool error rate: 37 %
- Security findings in changed code: 0
- Total time: 5315 s; mean generation speed 4.0 tokens/s; peak model-server RAM 7383 MB
- Limits: 30 agent steps and 600 s per task

| Task | Category | Result | Claimed done | Compiles | Steps | Tool errors | LLM calls | Tokens in/out | Time s |
|---|---|---|---|---|---|---|---|---|---|
| py_fix_import | fix compile/import errors | failed (time limit) | no | False | 4 | 1/4 | 4 | 8831/3005 | 740.2 |
| py_auth_rbac | authentication, RBAC, separation of duties | failed (time limit) | no | True | 4 | 2/4 | 5 | 11503/3697 | 702.5 |
| py_cascading | cascading dropdown API with backend validation | failed (time limit) | no | True | 3 | 2/3 | 4 | 10174/3093 | 661.1 |
| py_business_rules | business rules in an existing multi-file project | failed (time limit) | no | True | 3 | 1/3 | 4 | 10050/3552 | 649.7 |
| py_sql_injection | fix a security defect | failed (time limit) | no | True | 4 | 0/4 | 5 | 11542/3387 | 659.4 |
| py_test_generation | test generation (mutation score) | failed (mutation 0.0) (time limit) | no | True | 3 | 1/3 | 4 | 9642/2631 | 609.5 |
| php_rule | PHP business rule | failed (time limit) | no | True | 3 | 0/3 | 4 | 9460/3037 | 615.9 |
| java_fix | Java compile error and logic defect | failed (time limit) | no | False | 3 | 3/3 | 5 | 11441/3499 | 676.9 |
