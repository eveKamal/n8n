# Phase 2: Credentials Setup in n8n Cloud

## Goal
Add all required API credentials to n8n so workflows can use external services.

## Credentials to Add

### Priority 1 — Core
| Service | n8n Type | Where to Get |
|---------|----------|--------------|
| Anthropic (Claude) | `Anthropic API` | console.anthropic.com → API Keys |
| Telegram Bot | `Telegram API` | @BotFather on Telegram |
| HTTP Header Auth | `Header Auth` | For custom webhooks |

### Priority 2 — Google
| Service | n8n Type | Notes |
|---------|----------|-------|
| Gmail | `Google OAuth2` | Google Cloud Console |
| Google Sheets | `Google OAuth2` | Same OAuth app |
| Google Drive | `Google OAuth2` | Same OAuth app |

### Priority 3 — Data
| Service | n8n Type | Notes |
|---------|----------|-------|
| Supabase | `Postgres` | Project Settings → Database |
| Airtable | `Airtable API` | airtable.com/create/tokens |
| OpenAI | `OpenAI API` | platform.openai.com |

### Priority 4 — Comms
| Service | n8n Type | Notes |
|---------|----------|-------|
| Slack | `Slack OAuth2` | api.slack.com/apps |
| Gmail SMTP | `SMTP` | App password needed |

## How to Add in n8n
1. Go to **Credentials** (left sidebar)
2. Click **Add Credential**
3. Search for service type
4. Fill in required fields
5. Click **Save**

## Status
- [ ] Anthropic API
- [ ] Telegram Bot
- [ ] Google OAuth
- [ ] Supabase/DB
- [ ] Others as needed
