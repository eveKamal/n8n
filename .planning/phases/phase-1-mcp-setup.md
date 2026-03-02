# Phase 1: MCP Setup

## Goal
Connect n8n Cloud Pro (`evestar.app.n8n.cloud`) to Claude Code via two MCP servers so Claude can manage workflows directly.

## n8n Instance
- **URL**: https://evestar.app.n8n.cloud
- **Active workflow**: https://evestar.app.n8n.cloud/workflow/7cx3nXjyN7MGEFUJ

---

## Two MCPs to Install

### MCP 1 — `n8n-manager` (leonardsellem/n8n-mcp-server)
**Purpose**: Manage real n8n workflows — list, create, update, delete, execute.
**GitHub**: https://github.com/leonardsellem/n8n-mcp-server

### MCP 2 — `n8n-docs` (czlonkowski/n8n-mcp)
**Purpose**: Browse 1,000+ n8n node docs, properties, workflow templates.
**GitHub**: https://github.com/czlonkowski/n8n-mcp

---

## Step-by-Step Setup

### Step 1: Get n8n API Key
1. Login: https://evestar.app.n8n.cloud
2. Go to **Settings → n8n API**
3. Click **Create an API key**
4. Copy the key (shown only once — save it!)

### Step 2: Install MCP 1
```bash
npm install -g @leonardsellem/n8n-mcp-server
```

### Step 3: Configure Claude Code
Edit: `%APPDATA%\Claude\claude_desktop_config.json`

```json
{
  "mcpServers": {
    "n8n-manager": {
      "command": "npx",
      "args": ["-y", "@leonardsellem/n8n-mcp-server"],
      "env": {
        "N8N_API_URL": "https://evestar.app.n8n.cloud/api/v1",
        "N8N_API_KEY": "<paste-your-api-key-here>"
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
        "N8N_API_KEY": "<paste-your-api-key-here>"
      }
    }
  }
}
```

### Step 4: Restart Claude Code
Close and reopen. Check MCP tools appear in the tools panel.

### Step 5: Verify
In Claude Code chat:
- `"list all n8n workflows"` → should return workflows from evestar instance
- `"get node docs for HTTP Request"` → should return node documentation

---

## What Each MCP Can Do

| Tool | MCP | Description |
|------|-----|-------------|
| List workflows | n8n-manager | See all workflows in evestar instance |
| Create workflow | n8n-manager | Build new workflow via API |
| Update workflow | n8n-manager | Fix/edit existing workflow |
| Execute workflow | n8n-manager | Trigger manual run |
| Get executions | n8n-manager | View execution history & errors |
| Node docs | n8n-docs | Get 1000+ node properties/schemas |
| Workflow templates | n8n-docs | Browse 2700+ workflow examples |

---

## Status
- [ ] API key obtained from evestar.app.n8n.cloud
- [ ] `@leonardsellem/n8n-mcp-server` installed
- [ ] `claude_desktop_config.json` updated with both MCPs
- [ ] Claude Code restarted
- [ ] Verified: "list all n8n workflows" returns results
- [ ] Workflow `7cx3nXjyN7MGEFUJ` accessible via Claude
