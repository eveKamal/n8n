# n8n Automation Hub

AI-powered n8n workflow management with automated fix pipeline.

## Agent Pipeline

```
Research → Plan → Execute → Verify
```

| Agent | File | Role |
|-------|------|------|
| Research | `agents/research/agent.py` | Analyze n8n failures with Claude |
| Plan | `agents/plan/agent.py` | Create fix task list |
| Execute | `agents/execute/agent.py` | Apply fixes via n8n API |
| Verify | `agents/verify/agent.py` | Validate health + results |

## CI/CD

| Pipeline | Trigger |
|----------|---------|
| CI Validate | PR to main |
| CD Deploy | Push to main |
| Health Check | Daily 08:00 UTC |
| Auto-Fix | Issue labeled `auto-detected` |

## Setup

### 1. GitHub Secrets
```
N8N_URL              https://yourinstance.app.n8n.cloud
N8N_API_KEY          your-n8n-api-key
ANTHROPIC_API_KEY    your-anthropic-api-key
```

### 2. Local Development
```bash
pip install -r agents/requirements.txt
cp .env.example .env   # fill in your keys
python agents/verify/agent.py --mode health
```

### 3. MCP (Claude Code integration)
See `CLAUDE.md` for MCP server setup.

## Triggering Auto-Fix
- Add label `auto-detected` to a GitHub issue
- Or: **Actions → Auto-Fix → Run workflow**
