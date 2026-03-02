# n8n Cloud Pro — Project Instructions for Claude

## Project Overview
Automated n8n workflow management system.
Uses four AI agents (Research → Plan → Execute → Verify) to detect and fix n8n failures.
All workflows versioned in GitHub. CI/CD via GitHub Actions.

## n8n Connection

### Instance URL
```
N8N_URL=https://evestar.app.n8n.cloud
```

### Active Workflows
| ID | URL |
|----|-----|
| `7cx3nXjyN7MGEFUJ` | https://evestar.app.n8n.cloud/workflow/7cx3nXjyN7MGEFUJ |

### API Key Setup
1. In n8n Cloud: **Settings → API → Create API Key**
2. Add to GitHub Secrets and local `.env`

---

## MCP Servers (n8n ↔ Claude Code)

Two MCPs are used — install **both**:

### MCP 1 — Workflow Manager (`leonardsellem/n8n-mcp-server`)
Manages real workflows: list, create, update, delete, execute.
```bash
npm install -g @leonardsellem/n8n-mcp-server
```

### MCP 2 — Node Docs (`czlonkowski/n8n-mcp`)
Access to 1,000+ n8n node docs, properties, workflow templates. No API key needed.
```bash
# uses npx, no global install needed
```

### Claude Code Config
File: `%APPDATA%\Claude\claude_desktop_config.json`

```json
{
  "mcpServers": {
    "n8n-manager": {
      "command": "npx",
      "args": ["-y", "@leonardsellem/n8n-mcp-server"],
      "env": {
        "N8N_API_URL": "https://evestar.app.n8n.cloud/api/v1",
        "N8N_API_KEY": "<your-api-key>"
      }
    },
    "n8n-docs": {
      "command": "npx",
      "args": ["-y", "n8n-mcp"],
      "env": {
        "MCP_MODE": "stdio",
        "LOG_LEVEL": "error",
        "DISABLE_CONSOLE_OUTPUT": "true",
        "N8N_API_URL": "https://evestar.app.n8n.cloud/api/v1",
        "N8N_API_KEY": "<your-api-key>"
      }
    }
  }
}
```

---

## Agent Architecture

```
Issue Detected (health-check or manual)
        │
        ▼
  Research Agent          agents/research/agent.py
  ├─ Fetches failed executions from n8n API
  ├─ Inspects workflow structure
  ├─ Analyzes errors with Claude
  └─ Outputs: reports/research_<ts>.md + .json
        │
        ▼
  Plan Agent              agents/plan/agent.py
  ├─ Reads research report
  ├─ Creates task list per workflow (T1, T2, ...)
  ├─ Each task: action, node, change, risk, rollback
  └─ Outputs: reports/plan_<ts>.md + .json
        │
        ▼
  Execute Agent           agents/execute/agent.py
  ├─ Reads plan JSON
  ├─ Applies fixes via n8n API (Claude rewrites workflow JSON)
  ├─ Exports updated workflows to workflows/
  └─ Outputs: reports/execute_<ts>.md + updated JSONs
        │
        ▼
  Verify Agent            agents/verify/agent.py
  ├─ Checks n8n health endpoint
  ├─ Validates workflow JSON structure
  ├─ Checks recent executions for failures
  └─ Outputs: reports/verify_<ts>.md
```

### Running Agents Locally
```bash
# Setup
pip install -r agents/requirements.txt
export N8N_URL="https://evestar.app.n8n.cloud"
export N8N_API_KEY="your-key"
export ANTHROPIC_API_KEY="your-key"

# Full pipeline
python agents/research/agent.py
python agents/plan/agent.py
python agents/execute/agent.py --dry-run   # test without changes
python agents/execute/agent.py             # apply fixes
python agents/verify/agent.py --mode post

# Individual checks
python agents/verify/agent.py --mode health
python agents/research/agent.py --workflow-id <id>
```

---

## CI/CD Pipelines

| File | Trigger | Purpose |
|------|---------|---------|
| `ci.yml` | PR to main | Validate workflow JSONs, pre-deploy verify |
| `cd.yml` | Push to main | Deploy workflows/ to n8n Cloud |
| `health-check.yml` | Daily 08:00 UTC | Health check, auto-open issue on failure |
| `auto-fix.yml` | Issue labeled `auto-detected` or manual | Full Research→Plan→Execute→Verify |

### GitHub Secrets Required
```
N8N_URL              https://evestar.app.n8n.cloud
N8N_API_KEY          your-n8n-api-key
ANTHROPIC_API_KEY    your-anthropic-api-key
```
Set at: **GitHub repo → Settings → Secrets and variables → Actions**

---

## Project Structure
```
n8neve/
├── CLAUDE.md                      ← This file
├── .gitignore
├── .github/
│   ├── workflows/
│   │   ├── ci.yml                 ← Validate on PR
│   │   ├── cd.yml                 ← Deploy on merge
│   │   ├── health-check.yml       ← Daily health check
│   │   └── auto-fix.yml           ← Full fix pipeline
│   └── ISSUE_TEMPLATE/
│       └── workflow-bug.md
├── agents/
│   ├── requirements.txt
│   ├── shared/
│   │   ├── n8n_client.py          ← n8n Cloud API wrapper
│   │   ├── claude_client.py       ← Anthropic Claude wrapper
│   │   └── report.py              ← Report utilities
│   ├── research/agent.py          ← Research Agent
│   ├── plan/agent.py              ← Plan Agent
│   ├── execute/agent.py           ← Execute Agent
│   └── verify/agent.py            ← Verify Agent
├── workflows/                     ← n8n workflow JSONs (versioned)
├── reports/                       ← Agent outputs (gitignored)
└── .planning/
    ├── PROJECT.md
    └── phases/
```

---

## Workflow Development Guidelines
- **Export** modified workflows to `workflows/` as JSON
- **Naming**: `[category]_[description].json` — e.g. `tg_notify.json`
- **Never commit** secrets or credentials
- **Test** with `execute --dry-run` before applying real fixes

## Triggering Auto-Fix
1. Via GitHub Issues: add label `auto-detected`
2. Via GitHub Actions: **Actions → Auto-Fix → Run workflow**
3. Via Claude Code (MCP): "fix workflow <id>" or "run research agent"

## Node Categories
| Category | Nodes |
|----------|-------|
| Triggers | Webhook, Schedule, Email Trigger |
| AI/LLM | Anthropic (Claude), OpenAI, AI Agent |
| Data | HTTP Request, Code, Set, Merge |
| Storage | Google Sheets, Airtable, Supabase |
| Comms | Telegram, Slack, Gmail |
| Files | Google Drive, S3 |

## Required Credentials in n8n Cloud
- [ ] Anthropic API Key
- [ ] Telegram Bot Token
- [ ] Google OAuth (Sheets, Drive, Gmail)
- [ ] Supabase / PostgreSQL
- [ ] OpenAI API Key (optional)
- [ ] Slack OAuth (optional)

## Security
- Never commit real API keys or credentials
- Use n8n built-in Credentials system for all secrets
- `reports/` and `.env` are gitignored
