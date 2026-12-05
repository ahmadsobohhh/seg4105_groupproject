"""Optional LLM summary (RACI 3.6: log and ticket summarisation).

Disabled unless ANTHROPIC_API_KEY is set. Any failure (no key, network, timeout, bad response)
returns None and the platform keeps the built-in extractive summary, so the demo never depends
on an external service. Ticket text is sent to the provider only when an operator opts in.
"""

import json
import os
import urllib.request

API_URL = "https://api.anthropic.com/v1/messages"


def summarize(title, description, log_info, opener=urllib.request.urlopen):
    key = os.environ.get("ANTHROPIC_API_KEY")
    if not key:
        return None
    prompt = (
        "Summarise this software bug report for a triage engineer in at most two sentences. "
        "State the symptom, the impact, and the most likely failing component. Plain text only.\n\n"
        f"Title: {title}\nDescription: {description[:3000]}\n"
        f"Log analysis: {json.dumps(log_info) if log_info else 'none'}"
    )
    body = json.dumps({
        "model": os.environ.get("TRIAGE_LLM_MODEL", "claude-haiku-5-5"),
        "max_tokens": 160,
        "messages": [{"role": "user", "content": prompt}],
    }).encode()
    request = urllib.request.Request(API_URL, data=body, method="POST", headers={
        "content-type": "application/json", "x-api-key": key, "anthropic-version": "2023-06-01"})
    try:
        with opener(request, timeout=10) as response:
            data = json.loads(response.read())
        text = " ".join(part.get("text", "") for part in data.get("content", []) if part.get("type") == "text")
        return text.strip()[:400] or None
    except Exception:  # noqa: BLE001 - any failure falls back to the extractive summary
        return None
