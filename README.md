# Ralph Engine — Deterministic AI Coding Agent

Not prompts. Code. Enforcement lives in the tool execution layer, not in the LLM context.

## Architecture

```
User Prompt → LLM → Tool Call → [PRE-GATE] → Execute → [VERIFY] → [POST-GATE] → Result
                                  ↑                        ↑            ↑
                             Can BLOCK              Can REJECT    Updates state
```

The LLM never sees the gates. It can't forget them, argue with them, or ignore them.

## Quick Start

```bash
pip install -r requirements.txt
python ralph.py
```

## Design Principles

1. **Deterministic enforcement** — Gates are CODE, not prompts
2. **Comprehensive verification** — Every Write/Edit triggers syntax+reference check
3. **Persistent compliance** — State survives sessions, errors accumulate
4. **Self-auditing** — Built-in SelfAudit tool the LLM can invoke
5. **Clean architecture** — Enforcement is a separate layer from reasoning
