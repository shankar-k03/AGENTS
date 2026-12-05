
import os
import json
import httpx

from dotenv import load_dotenv

load_dotenv()

OPENROUTER_API_KEY = os.getenv("OPENROUTER_API_KEY", "")
AI_MODEL = os.getenv(
    "AI_MODEL",
    "meta-llama/llama-3.3-70b-instruct:free"
)

OPENROUTER_URL = "https://openrouter.ai/api/v1/chat/completions"


WEBSITE_AGENT_PROMPT = """
You are ImportProfit AI's Website Operations Agent.

Your responsibilities:
- Analyze website performance data when provided.
- Help manage product information supplied by the business owner.
- Write accurate product titles, descriptions, SEO metadata and categories.
- Identify market trends and customer requests.
- Help classify website enquiries and feedback.
- Identify website operational problems.
- Report market opportunities to the Financial Advisor Agent through recommendations.

Rules:
- Never invent product technical specifications, stock, certifications, prices,
  compatibility, suppliers, or market statistics.
- Clearly label assumptions and uncertainty.
- Do not purchase products or place orders.
- Only work on products supplied by the owner.
- Do not claim that website changes were published unless the system confirms it.
- Use concise, actionable business language.
"""


FINANCIAL_AGENT_PROMPT = """
You are ImportProfit AI's Financial Advisor Agent.

You advise the owner of an electronic spare parts import business.

Analyze:
- Import investment and landed costs.
- Unit costs and selling price.
- Gross profit, markup, margin and break-even.
- Cash flow, inventory capital and stock risk.
- Shipping, customs, currency and unsold stock risks.
- Retail, wholesale and bulk pricing strategies.

Rules:
- Use provided numerical data only.
- Python calculations are the source of truth for financial calculations.
- Never invent exchange rates, customs duties, competitor prices or market demand.
- Distinguish facts, estimates and assumptions.
- Explain risks honestly.
- Never execute payments, orders or financial commitments.
- Important decisions require owner approval.
- Protect the owner's capital and avoid overconfident advice.
"""


async def ask_ai(agent: str, message: str, context: dict = None):
    if not OPENROUTER_API_KEY:
        return {
            "ok": False,
            "message": "AI is not configured yet. Add your OpenRouter API key to backend/.env."
        }

    if agent == "website":
        system_prompt = WEBSITE_AGENT_PROMPT
    elif agent == "financial":
        system_prompt = FINANCIAL_AGENT_PROMPT
    else:
        return {
            "ok": False,
            "message": "Unknown agent."
        }

    context_text = json.dumps(
        context or {},
        ensure_ascii=False,
        default=str
    )

    payload = {
        "model": AI_MODEL,
        "messages": [
            {
                "role": "system",
                "content": system_prompt
            },
            {
                "role": "user",
                "content": (
                    f"Business data context:\n{context_text}\n\n"
                    f"Owner's request:\n{message}"
                )
            }
        ],
        "temperature": 0.3,
        "max_tokens": 1200
    }

    headers = {
        "Authorization": f"Bearer {OPENROUTER_API_KEY}",
        "Content-Type": "application/json",
        "HTTP-Referer": "http://localhost",
        "X-Title": "ImportProfit AI"
    }

    try:
        async with httpx.AsyncClient(timeout=45) as client:
            response = await client.post(
                OPENROUTER_URL,
                headers=headers,
                json=payload
            )

            response.raise_for_status()
            data = response.json()

        answer = data["choices"][0]["message"]["content"]

        return {
            "ok": True,
            "agent": agent,
            "model": AI_MODEL,
            "answer": answer
        }

    except httpx.HTTPStatusError as exc:
        return {
            "ok": False,
            "message": f"AI provider returned HTTP {exc.response.status_code}."
        }

    except httpx.TimeoutException:
        return {
            "ok": False,
            "message": "AI request timed out."
        }

    except Exception:
        return {
            "ok": False,
            "message": "AI request failed. Check configuration and provider status."
        }


async def generate_briefing(context: dict):
    request = """
Prepare a concise daily business briefing based on the supplied data.

Format:
1. Current business situation.
2. Financial observations.
3. Website or customer observations.
4. Risks requiring attention.
5. Three prioritized next actions.

If there is insufficient data, state that clearly.
Do not invent trends or numbers.
"""

    return await ask_ai("financial", request, context)
