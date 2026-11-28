# AI Support Agent on n8n + Claude

A ready-to-deploy customer support assistant for Telegram, built in **n8n**. It answers customers from a company knowledge base with **Claude**, hands difficult cases to a human operator, logs every conversation to **Google Sheets**, and sends the team a daily report.

The demo company is **Svitlo Home**, a fictional online lighting store. Swap the knowledge base for your own FAQ and the same workflows serve any small business.

![Support agent workflow](docs/agent-workflow.png)

## What it does

| Situation | What happens |
|---|---|
| Customer asks something covered by the FAQ | Claude answers in the customer's language, in 1–4 sentences |
| Question needs order data, a refund, or isn't in the FAQ | The bot says an operator will reply and posts the case to the operator chat |
| Customer is angry or asks for a human | Same handover, with a short reason for the operator |
| Operator types `/reply <chat_id> <text>` | The message goes to that customer from the bot |
| Every answer | A row in Google Sheets: time, customer, question, answer, category, handed over or not |
| Every evening at 20:00 | Report to the operator chat: number of questions, share answered by the assistant, top categories |

The agent keeps the last 8 messages of each chat in memory, so follow-up questions ("and how much is it?") work.

## How it's built

**Workflow 1: Support Agent** (`workflows/support-agent.json`)

1. **Telegram Trigger** receives messages.
2. **Config** (Code node) holds the settings: company name, operator chat, sheet ID, knowledge base. This is the only node a deployer edits.
3. **Route Message** (Code node) normalises the update and picks a route: operator reply, `/start`, or customer question. Non-text messages and operator small talk are dropped.
4. **Support Agent** (AI Agent node) with three sub-nodes:
   - **Claude** as the language model (Claude Haiku: fast and cheap). A **Gemini** node is included as a free alternative.
   - **Conversation Memory**: a window of the last 8 messages, keyed by chat ID.
   - **Answer Format**: a structured output parser. The model must return `reply`, `category`, `escalate`, `escalation_reason` as JSON, so the next steps never parse free text.
5. **Reply to Customer**, then **Log to Google Sheets**, then **Needs Operator?**, which posts the case to the operator chat if `escalate` is true.

**Workflow 2: Daily Report** (`workflows/daily-report.json`): Schedule, then read the `Log` sheet, then count today's rows in a Code node, then send the report to Telegram.

![Daily report workflow](docs/daily-report-workflow.png)

### Design decisions

- **The model only answers and classifies.** Routing, logging and handover are ordinary nodes, so the bot's behaviour is predictable and easy to debug.
- **Structured output instead of free text.** The model returns a fixed JSON shape, so the `escalate` decision is a boolean, not a guess from the wording.
- **The prompt forbids inventing facts.** Anything outside the knowledge base, and anything that needs order data, is handed to a person.
- **Sources live in readable files.** The prompt (`prompts/system-prompt.md`) and the FAQ (`knowledge-base/`) are plain text; `scripts/build_workflows.py` builds the n8n JSON from them. CI checks that the JSON is up to date.
- **The JavaScript is tested.** `tests/code-nodes.test.mjs` runs the code from the Code nodes exactly as stored in the workflow JSON: routing, `/reply` parsing, merging the agent's answer, and the daily report maths.

## Deploy

You need a server with Docker and a domain. Telegram only delivers messages over HTTPS. A free `*.duckdns.org` subdomain works; Caddy gets the certificate automatically.

```bash
git clone https://github.com/Ethereall-Pluto/support-agent-n8n.git
cd support-agent-n8n/deploy
cp .env.example .env          # set DOMAIN and N8N_ENCRYPTION_KEY
docker compose up -d
```

Open `https://<your-domain>`, create the n8n owner account, then:

1. **Import** both files from `workflows/` (Workflows → Import from File).
2. **Add credentials** in n8n:
   - **Telegram**: a bot token from [@BotFather](https://t.me/BotFather).
   - **Google Sheets**: OAuth2 or a service account ([n8n guide](https://docs.n8n.io/integrations/builtin/credentials/google/)).
   - **Language model**, one of:
     - **Anthropic**: an API key from [console.anthropic.com](https://console.anthropic.com) (paid, a few cents per hundred answers with Haiku);
     - **Google Gemini**: a free API key from [Google AI Studio](https://aistudio.google.com/). Connect the *Gemini (free alternative)* node to the agent's *Chat Model* input instead of *Claude*.
3. **Create a Google Sheet** with a tab named `Log` and this header row:
   `timestamp | chat_id | user | question | answer | category | escalated`
4. **Fill in Config** in both workflows: `operatorChatId` (the Telegram chat or group where operators work; [@userinfobot](https://t.me/userinfobot) shows your ID) and `sheetId` (the long ID in the sheet's URL).
5. **Activate** both workflows and message your bot.

### Use a different language model

The agent's model is a separate sub-node on its *Chat Model* input, so the provider can be swapped without touching the rest of the workflow. Delete the **Claude** node, add another chat model node, connect it to *Chat Model*, and add its credential.

| Option | Cost | Notes |
|---|---|---|
| Anthropic (Claude) | paid | default; reliable JSON output |
| OpenAI, Mistral, DeepSeek, xAI Grok, Cohere | paid | built-in n8n nodes |
| Google Gemini | free tier | key from Google AI Studio; node already included |
| Groq | free tier | fast open models |
| OpenRouter | some models free | one key gives access to many providers |
| Ollama | free | runs the model on your own machine or server; needs a capable CPU/GPU |
| AWS Bedrock, Google Vertex, Azure (Microsoft Foundry) | paid | for companies already on these clouds |
| Any OpenAI-compatible API | varies | use the **OpenAI Chat Model** node with a custom *Base URL* in the credential |

The agent must return strict JSON (`reply`, `category`, `escalate`, `escalation_reason`). Large models do this reliably. With small or local models, turn on **Auto-Fix** in the *Answer Format* node: n8n then asks the model to correct a malformed answer instead of failing the run.

### Use your own company

Replace `knowledge-base/svitlo-home.md` with your FAQ, set `COMPANY_NAME` in `scripts/build_workflows.py`, and rebuild:

```bash
python scripts/build_workflows.py
```

For small FAQ edits you can also change the `knowledgeBase` text directly in the Config node inside n8n.

## Development

```bash
python scripts/build_workflows.py   # rebuild workflows/*.json from sources
node --test tests/*.test.mjs         # test the Code node logic
```

## Project structure

```
deploy/            docker-compose (n8n + Caddy), Caddyfile, .env.example
knowledge-base/    FAQ of the demo company
prompts/           system prompt for the agent
scripts/           builds the n8n workflow JSON from the sources
tests/             tests for the JavaScript in the Code nodes
workflows/         importable n8n workflows
docs/              screenshots
```

---

Built by [Oleksandr Pokryshchuk](https://ethereall-pluto.github.io/) · [LinkedIn](https://www.linkedin.com/in/oleksandr-pokryshchuk-4723ab3b6/)
