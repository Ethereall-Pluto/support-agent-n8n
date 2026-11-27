"""Build the n8n workflow JSON files from readable sources.

The knowledge base and the system prompt live in plain text files so they are
easy to edit and review. This script embeds them into the workflow JSON that
n8n imports. Run it after changing anything in knowledge-base/ or prompts/:

    python scripts/build_workflows.py
"""

import json
import uuid
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
KNOWLEDGE_BASE = ROOT / "knowledge-base" / "svitlo-home.md"
SYSTEM_PROMPT = ROOT / "prompts" / "system-prompt.md"
OUT_DIR = ROOT / "workflows"

COMPANY_NAME = "Svitlo Home"
LOG_SHEET_NAME = "Log"


def node(name, node_type, version, position, parameters, **extra):
    return {
        "id": str(uuid.uuid5(uuid.NAMESPACE_URL, f"support-agent/{name}")),
        "name": name,
        "type": node_type,
        "typeVersion": version,
        "position": position,
        "parameters": parameters,
        **extra,
    }


def config_code(knowledge_base: str) -> str:
    """JavaScript for the Config node: the one place a deployer edits."""
    settings = {
        "companyName": COMPANY_NAME,
        "operatorChatId": "PUT_OPERATOR_CHAT_ID_HERE",
        "sheetId": "PUT_GOOGLE_SHEET_ID_HERE",
        "knowledgeBase": knowledge_base,
    }
    return (
        "// === EDIT THESE SETTINGS ===\n"
        f"const config = {json.dumps(settings, indent=2, ensure_ascii=False)};\n"
        "// === END OF SETTINGS ===\n\n"
        "return $input.all().map(item => ({ json: { ...item.json, config } }));\n"
    )


ROUTE_CODE = """\
// Turns a raw Telegram update into one clean item and decides where it goes.
// route 0 = operator reply (/reply <chatId> <text>), 1 = /start, 2 = customer question.
const results = [];
for (const item of $input.all()) {
  const message = item.json.message;
  if (!message || !message.text) continue; // ignore stickers, photos, edits

  const config = item.json.config;
  const chatId = String(message.chat.id);
  const text = message.text.trim();
  const isOperator = chatId === String(config.operatorChatId);
  const user = [message.from.first_name, message.from.last_name].filter(Boolean).join(' ')
    || message.from.username || 'Customer';

  let route;
  if (isOperator && text.startsWith('/reply')) route = 0;
  else if (isOperator) continue; // other chatter in the operator chat is not for the bot
  else if (text === '/start') route = 1;
  else route = 2;

  results.push({ json: { route, chatId, user, text, config } });
}
return results;
"""

PARSE_REPLY_CODE = """\
// Operator writes: /reply 123456789 Your order has been shipped today.
const results = [];
for (const item of $input.all()) {
  const match = item.json.text.match(/^\\/reply\\s+(-?\\d+)\\s+([\\s\\S]+)$/);
  if (!match) {
    results.push({ json: { ...item.json, valid: false,
      replyText: 'Format: /reply <chat_id> <message>' } });
    continue;
  }
  results.push({ json: { ...item.json, valid: true,
    targetChatId: match[1], replyText: match[2].trim() } });
}
return results;
"""

COLLECT_CODE = """\
// Puts the agent's structured answer next to the original message data.
const source = $('Route Message').all();
return $input.all().map((item, i) => {
  const answer = item.json.output || {};
  return { json: {
    ...source[i].json,
    reply: answer.reply,
    category: answer.category || 'other',
    escalate: answer.escalate === true,
    escalationReason: answer.escalation_reason || '',
    timestamp: new Date().toISOString(),
  } };
});
"""

SUMMARY_CODE = """\
// Builds a daily report from the conversation log.
const config = $('Config (summary)').first().json.config;
const today = new Date().toISOString().slice(0, 10);
const rows = $input.all().map(i => i.json).filter(r => String(r.timestamp || '').startsWith(today));

const total = rows.length;
const escalated = rows.filter(r => String(r.escalated).toUpperCase() === 'TRUE').length;
const resolvedShare = total ? Math.round(((total - escalated) / total) * 100) : 0;
const byCategory = {};
for (const r of rows) byCategory[r.category || 'other'] = (byCategory[r.category || 'other'] || 0) + 1;
const categories = Object.entries(byCategory)
  .sort((a, b) => b[1] - a[1])
  .map(([name, count]) => `  - ${name}: ${count}`)
  .join('\\n') || '  - no questions today';

const text = [
  `Daily support report, ${config.companyName}, ${today}`,
  `Questions: ${total}`,
  `Answered by the assistant: ${total - escalated} (${resolvedShare}%)`,
  `Handed over to an operator: ${escalated}`,
  'By category:',
  categories,
].join('\\n');

return [{ json: { text, operatorChatId: config.operatorChatId } }];
"""

ESCALATION_TEXT = (
    "=Handover needed\n"
    "Customer: {{ $('Collect Answer').item.json.user }} (chat {{ $('Collect Answer').item.json.chatId }})\n"
    "Category: {{ $('Collect Answer').item.json.category }}\n"
    "Reason: {{ $('Collect Answer').item.json.escalationReason }}\n\n"
    "Message:\n{{ $('Collect Answer').item.json.text }}\n\n"
    "Reply with:\n/reply {{ $('Collect Answer').item.json.chatId }} your message"
)

OUTPUT_SCHEMA_EXAMPLE = json.dumps(
    {
        "reply": "Orders placed before 14:00 are dispatched the same day.",
        "category": "delivery",
        "escalate": False,
        "escalation_reason": "",
    },
    indent=2,
)

TELEGRAM_CREDENTIALS = {"telegramApi": {"id": "", "name": "Telegram Bot"}}
SHEETS_CREDENTIALS = {"googleSheetsOAuth2Api": {"id": "", "name": "Google Sheets"}}
ANTHROPIC_CREDENTIALS = {"anthropicApi": {"id": "", "name": "Anthropic"}}
GEMINI_CREDENTIALS = {"googlePalmApi": {"id": "", "name": "Google Gemini (free tier)"}}


def telegram_send(name, position, chat_id, text):
    return node(
        name, "n8n-nodes-base.telegram", 1.2, position,
        {
            "chatId": chat_id,
            "text": text,
            "additionalFields": {"appendAttribution": False},
        },
        credentials=TELEGRAM_CREDENTIALS,
    )


def sticky(name, position, content, width=360, height=240, color=7):
    return node(
        name, "n8n-nodes-base.stickyNote", 1, position,
        {"content": content, "width": width, "height": height, "color": color},
    )


def sheet_locator(expression):
    return {"__rl": True, "mode": "id", "value": expression}


def build_agent_workflow(knowledge_base: str, system_prompt: str) -> dict:
    log_columns = ["timestamp", "chat_id", "user", "question", "answer", "category", "escalated"]
    nodes = [
        node("Telegram Trigger", "n8n-nodes-base.telegramTrigger", 1.5, [0, 300],
             {"updates": ["message"], "additionalFields": {}},
             credentials=TELEGRAM_CREDENTIALS, webhookId=str(uuid.uuid5(uuid.NAMESPACE_URL, "support-agent/webhook"))),
        node("Config", "n8n-nodes-base.code", 2, [220, 300], {"jsCode": config_code(knowledge_base)}),
        node("Route Message", "n8n-nodes-base.code", 2, [440, 300], {"jsCode": ROUTE_CODE}),
        node("Switch", "n8n-nodes-base.switch", 3.5, [660, 300],
             {"mode": "expression", "numberOutputs": 3, "output": "={{ $json.route }}"}),
        # Operator branch
        node("Parse /reply", "n8n-nodes-base.code", 2, [900, 60], {"jsCode": PARSE_REPLY_CODE}),
        telegram_send("Forward to Customer", [1120, 60],
                      "={{ $json.valid ? $json.targetChatId : $json.chatId }}", "={{ $json.replyText }}"),
        # /start branch
        telegram_send("Send Welcome", [900, 260], "={{ $json.chatId }}",
                      "=Hi {{ $json.user }}! I'm the {{ $json.config.companyName }} assistant. "
                      "Ask me about delivery, payment, returns or our products. "
                      "If I can't help, I'll pass you to a person."),
        # Customer branch
        node("Support Agent", "@n8n/n8n-nodes-langchain.agent", 3.1, [900, 480],
             {
                 "promptType": "define",
                 "text": "={{ $json.text }}",
                 "hasOutputParser": True,
                 "options": {"systemMessage": system_prompt},
             }),
        node("Claude", "@n8n/n8n-nodes-langchain.lmChatAnthropic", 1.6, [780, 720],
             {"model": {"__rl": True, "mode": "id", "value": "claude-haiku-5-5"},
              "options": {"maxTokensToSample": 600, "temperature": 0.2}},
             credentials=ANTHROPIC_CREDENTIALS),
        node("Gemini (free alternative)", "@n8n/n8n-nodes-langchain.lmChatGoogleGemini", 1.2, [780, 900],
             {"options": {"temperature": 0.2}}, credentials=GEMINI_CREDENTIALS),
        node("Conversation Memory", "@n8n/n8n-nodes-langchain.memoryBufferWindow", 1.4, [940, 720],
             {"sessionIdType": "customKey", "sessionKey": "={{ $('Route Message').item.json.chatId }}",
              "contextWindowLength": 8}),
        node("Answer Format", "@n8n/n8n-nodes-langchain.outputParserStructured", 1.3, [1100, 720],
             {"schemaType": "fromJson", "jsonSchemaExample": OUTPUT_SCHEMA_EXAMPLE, "autoFix": False}),
        node("Collect Answer", "n8n-nodes-base.code", 2, [1260, 480], {"jsCode": COLLECT_CODE}),
        telegram_send("Reply to Customer", [1480, 480], "={{ $json.chatId }}", "={{ $json.reply }}"),
        node("Log to Google Sheets", "n8n-nodes-base.googleSheets", 4.7, [1700, 480],
             {
                 "operation": "append",
                 "documentId": sheet_locator("={{ $('Collect Answer').item.json.config.sheetId }}"),
                 "sheetName": {"__rl": True, "mode": "name", "value": LOG_SHEET_NAME},
                 "columns": {
                     "mappingMode": "defineBelow",
                     "value": {
                         "timestamp": "={{ $('Collect Answer').item.json.timestamp }}",
                         "chat_id": "={{ $('Collect Answer').item.json.chatId }}",
                         "user": "={{ $('Collect Answer').item.json.user }}",
                         "question": "={{ $('Collect Answer').item.json.text }}",
                         "answer": "={{ $('Collect Answer').item.json.reply }}",
                         "category": "={{ $('Collect Answer').item.json.category }}",
                         "escalated": "={{ $('Collect Answer').item.json.escalate }}",
                     },
                     "matchingColumns": [],
                     "schema": [
                         {"id": c, "displayName": c, "required": False, "defaultMatch": False,
                          "display": True, "type": "string", "canBeUsedToMatch": True}
                         for c in log_columns
                     ],
                 },
                 "options": {},
             },
             credentials=SHEETS_CREDENTIALS),
        node("Needs Operator?", "n8n-nodes-base.if", 2.4, [1920, 480],
             {
                 "conditions": {
                     "options": {"caseSensitive": True, "leftValue": "", "typeValidation": "loose", "version": 3},
                     "conditions": [{
                         "id": str(uuid.uuid5(uuid.NAMESPACE_URL, "support-agent/escalate-condition")),
                         "leftValue": "={{ $('Collect Answer').item.json.escalate }}",
                         "rightValue": "",
                         "operator": {"type": "boolean", "operation": "true", "singleValue": True},
                     }],
                     "combinator": "and",
                 },
                 "looseTypeValidation": True,
                 "options": {},
             }),
        telegram_send("Notify Operator", [2140, 400],
                      "={{ $('Collect Answer').item.json.config.operatorChatId }}", ESCALATION_TEXT),
        sticky("Note: setup", [-40, -120],
               "## Setup\n1. Add credentials: Telegram, Google Sheets, and Claude **or** Gemini.\n"
               "2. Open **Config** and fill in `operatorChatId` and `sheetId`.\n"
               "3. The Google Sheet needs a tab named `Log` with headers:\n"
               "`timestamp, chat_id, user, question, answer, category, escalated`\n"
               "4. Activate the workflow.", width=520, height=260, color=4),
        sticky("Note: model", [420, 660],
               "## Language model\n**Claude** is connected by default.\n"
               "To run for free, connect **Gemini (free alternative)** to the agent's "
               "*Chat Model* input instead (free API key from Google AI Studio).",
               width=320, height=300, color=6),
        sticky("Note: operator", [860, -120],
               "## Operator replies\nIn the operator chat: `/reply <chat_id> <text>` "
               "sends the text to that customer.", width=420, height=160, color=5),
    ]

    connections = {
        "Telegram Trigger": {"main": [[{"node": "Config", "type": "main", "index": 0}]]},
        "Config": {"main": [[{"node": "Route Message", "type": "main", "index": 0}]]},
        "Route Message": {"main": [[{"node": "Switch", "type": "main", "index": 0}]]},
        "Switch": {"main": [
            [{"node": "Parse /reply", "type": "main", "index": 0}],
            [{"node": "Send Welcome", "type": "main", "index": 0}],
            [{"node": "Support Agent", "type": "main", "index": 0}],
        ]},
        "Parse /reply": {"main": [[{"node": "Forward to Customer", "type": "main", "index": 0}]]},
        "Claude": {"ai_languageModel": [[{"node": "Support Agent", "type": "ai_languageModel", "index": 0}]]},
        "Conversation Memory": {"ai_memory": [[{"node": "Support Agent", "type": "ai_memory", "index": 0}]]},
        "Answer Format": {"ai_outputParser": [[{"node": "Support Agent", "type": "ai_outputParser", "index": 0}]]},
        "Support Agent": {"main": [[{"node": "Collect Answer", "type": "main", "index": 0}]]},
        "Collect Answer": {"main": [[{"node": "Reply to Customer", "type": "main", "index": 0}]]},
        "Reply to Customer": {"main": [[{"node": "Log to Google Sheets", "type": "main", "index": 0}]]},
        "Log to Google Sheets": {"main": [[{"node": "Needs Operator?", "type": "main", "index": 0}]]},
        "Needs Operator?": {"main": [[{"node": "Notify Operator", "type": "main", "index": 0}], []]},
    }

    return {
        "name": f"{COMPANY_NAME} — AI Support Agent",
        "nodes": nodes,
        "connections": connections,
        "settings": {"executionOrder": "v1"},
        "pinData": {},
    }


def build_summary_workflow(knowledge_base: str) -> dict:
    nodes = [
        node("Every Evening", "n8n-nodes-base.scheduleTrigger", 1.4, [0, 300],
             {"rule": {"interval": [{"field": "days", "triggerAtHour": 20}]}}),
        node("Config (summary)", "n8n-nodes-base.code", 2, [220, 300], {"jsCode": config_code(knowledge_base)}),
        node("Read Log", "n8n-nodes-base.googleSheets", 4.7, [440, 300],
             {
                 "operation": "read",
                 "documentId": sheet_locator("={{ $json.config.sheetId }}"),
                 "sheetName": {"__rl": True, "mode": "name", "value": LOG_SHEET_NAME},
                 "options": {},
             },
             credentials=SHEETS_CREDENTIALS, alwaysOutputData=True),
        node("Build Report", "n8n-nodes-base.code", 2, [660, 300], {"jsCode": SUMMARY_CODE}),
        telegram_send("Send Report", [880, 300], "={{ $json.operatorChatId }}", "={{ $json.text }}"),
        sticky("Note: summary", [-40, 60],
               "## Daily report\nEvery day at 20:00 reads today's rows from the `Log` sheet and "
               "sends the operator a summary: questions, share answered by the assistant, "
               "handovers, top categories.\nUses the same Config values as the agent workflow.",
               width=520, height=200, color=4),
    ]
    connections = {
        "Every Evening": {"main": [[{"node": "Config (summary)", "type": "main", "index": 0}]]},
        "Config (summary)": {"main": [[{"node": "Read Log", "type": "main", "index": 0}]]},
        "Read Log": {"main": [[{"node": "Build Report", "type": "main", "index": 0}]]},
        "Build Report": {"main": [[{"node": "Send Report", "type": "main", "index": 0}]]},
    }
    return {
        "name": f"{COMPANY_NAME} — Daily Support Report",
        "nodes": nodes,
        "connections": connections,
        "settings": {"executionOrder": "v1"},
        "pinData": {},
    }


def main():
    knowledge_base = KNOWLEDGE_BASE.read_text(encoding="utf-8")
    system_prompt = SYSTEM_PROMPT.read_text(encoding="utf-8")
    # The prompt pulls the knowledge base from Config at run time, so editing
    # Config inside n8n is enough; no rebuild needed for small FAQ changes.
    system_prompt = "=" + system_prompt.replace("{{KNOWLEDGE_BASE}}", "{{ $json.config.knowledgeBase }}")

    OUT_DIR.mkdir(exist_ok=True)
    outputs = {
        "support-agent.json": build_agent_workflow(knowledge_base, system_prompt),
        "daily-report.json": build_summary_workflow(knowledge_base),
    }
    for filename, workflow in outputs.items():
        path = OUT_DIR / filename
        path.write_text(json.dumps(workflow, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
        print(f"wrote {path.relative_to(ROOT)}")


if __name__ == "__main__":
    main()
