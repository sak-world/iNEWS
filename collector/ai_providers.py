"""PARKED (feature branch only): free-AI provider fallback chain for iNEWS.

Keys come ONLY from environment / GitHub secrets:
  GEMINI_API_KEY, GROQ_API_KEY, OPENROUTER_API_KEY
Never hardcode a key, never accept a key from chat, never log a key.

Routing (Elite's split, 2027-01-01):
  Live Wire 96 runs/day, one batched request per run:
      Gemini Flash-Lite -> Groq -> OpenRouter
  Nightly edition, once, separate quota:
      Gemini Flash -> Groq -> OpenRouter
If every provider is missing/failing, callers must keep the previous
output and log loudly. Never publish headline-repeat summaries.
"""
import json
import os
import urllib.request

# Model names are configuration, not facts: free tiers rename models.
# Verify against each provider console before promoting to main.
MODELS = {
    ("livewire", "gemini"): os.environ.get("GEMINI_LIVEWIRE_MODEL", "gemini-3.5-flash-lite"),
    ("edition", "gemini"): os.environ.get("GEMINI_EDITION_MODEL", "gemini-3.8-flash"),
    ("livewire", "groq"): os.environ.get("GROQ_MODEL", "openai/gpt-oss-120b"),
    ("edition", "groq"): os.environ.get("GROQ_MODEL", "openai/gpt-oss-120b"),
    ("livewire", "openrouter"): os.environ.get("OPENROUTER_MODEL", "openrouter/free"),
    ("edition", "openrouter"): os.environ.get("OPENROUTER_MODEL", "openrouter/free"),
}
KEY_ENV = {"gemini": "GEMINI_API_KEY", "groq": "GROQ_API_KEY",
           "openrouter": "OPENROUTER_API_KEY"}
ORDER = ("gemini", "groq", "openrouter")


class ProviderError(RuntimeError):
    pass


def _post(url, payload, headers, timeout=60):
    req = urllib.request.Request(
        url, data=json.dumps(payload).encode("utf-8"),
        headers={"Content-Type": "application/json", **headers}, method="POST")
    with urllib.request.urlopen(req, timeout=timeout) as resp:  # noqa: S310 (fixed hosts)
        return json.loads(resp.read().decode("utf-8"))


def call_provider(provider, job, prompt, transport=None):
    """One batched request. `transport` is injectable for offline tests."""
    key = os.environ.get(KEY_ENV[provider], "").strip()
    if not key:
        raise ProviderError(f"{provider}: {KEY_ENV[provider]} not set")
    model = MODELS[(job, provider)]
    if transport is not None:
        return transport(provider, model, prompt)
    if provider == "gemini":
        url = (f"https://generativelanguage.googleapis.com/v1beta/models/"
               f"{model}:generateContent")
        data = _post(url, {"contents": [{"parts": [{"text": prompt}]}],
                           "generationConfig": {"responseMimeType": "application/json"}},
                     {"x-goog-api-key": key})
        return data["candidates"][0]["content"]["parts"][0]["text"]
    url = ("https://api.groq.com/openai/v1/chat/completions" if provider == "groq"
           else "https://openrouter.ai/api/v1/chat/completions")
    data = _post(url, {"model": model,
                       "messages": [{"role": "user", "content": prompt}],
                       "response_format": {"type": "json_object"}},
                 {"Authorization": f"Bearer {key}"})
    return data["choices"][0]["message"]["content"]


def generate(job, prompt, transport=None, log=print):
    """Try providers in order. Returns (provider, text) or raises ProviderError."""
    errors = []
    for provider in ORDER:
        try:
            text = call_provider(provider, job, prompt, transport=transport)
            if not text or not text.strip():
                raise ProviderError(f"{provider}: empty response")
            log(f"ai: {job} served by {provider} ({MODELS[(job, provider)]})")
            return provider, text
        except Exception as exc:  # fall through to next free provider
            errors.append(str(exc))
            log(f"ai: {provider} unavailable for {job}: {exc}")
    raise ProviderError("all AI providers unavailable: " + "; ".join(errors))
