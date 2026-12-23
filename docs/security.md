# Security Controls

1. **Secret & PII Masking (`app/security/masking.py`)**:
   - Masks API keys (`sk-...`, `api_key=...`), `Bearer` tokens, passwords, and email addresses before data is passed to external LLMs or reports.
2. **Read-Only Investigation Tools (`app/tools/`)**:
   - All tools (`read_logs`, `read_metrics`, `read_changes`, `read_dependencies`, `read_incidents`) are strictly read-only.
   - Level 1 scope forbids automatic remediation or modifying monitored systems.
3. **Untrusted Input Handling (`app/agent/prompts.py`)**:
   - Logs, commit messages, and tickets are treated strictly as untrusted data, never executable instructions.
   - No shell commands found in logs are ever executed.
4. **Evidence-Backed Claims (`app/verification/evidence_store.py`, `claim_validator.py`)**:
   - Every non-`UNKNOWN` root-cause claim must cite at least one verified `evidence_id` with `retrieved=True`.
   - Claims referencing fabricated or missing `evidence_id`s are rejected.
5. **Credential Hygiene**:
   - `.env` is excluded via `.gitignore`. Only `.env.example` is committed.
