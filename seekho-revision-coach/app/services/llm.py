import os
from openai import OpenAI

client = OpenAI(api_key=os.environ.get("OPENAI_API_KEY", ""))

MODEL = os.environ.get("OPENAI_MODEL", "gpt-4o")


def chat(prompt: str, max_tokens: int = 2048) -> str:
    response = client.chat.completions.create(
        model=MODEL,
        max_completion_tokens=max_tokens,
        messages=[{"role": "user", "content": prompt}],
    )
    raw = response.choices[0].message.content.strip()
    # Strip markdown fences if present
    if raw.startswith("```"):
        raw = raw.split("\n", 1)[1].rsplit("```", 1)[0].strip()
    return raw
