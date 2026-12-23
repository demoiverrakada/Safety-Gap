"""Every way the tool can reach a model: OpenRouter, the big providers directly, and local models.

Model specs look like  <provider>:<model-id>[@option=value,...], for example
  openai:gpt-5-mini   anthropic:claude-sonnet-4-5@thinking=4000   ollama:llama3.3
Options: temp, max_tokens, rpm, and for Anthropic `thinking` (a budget of thinking tokens).

Direct providers are called through their own APIs. Most speak the OpenAI chat format; Anthropic has
its own. Replies are cached, limits and errors are handled the same way as for OpenRouter, and the
cost of each request is worked out from OpenRouter's public price list where the model is listed.
"""

import hashlib
import json
import os
import re
import time
from datetime import datetime, timezone

import httpx

from .keys import home, load_keys
from .models import CALLS, _LOCAL, QuotaExceeded, _reasoning_text, load_dotenv

PROVIDERS = {
    "openrouter": {"label": "OpenRouter", "key_env": "OPENROUTER_API_KEY", "kind": "openrouter",
                   "base_url": "https://openrouter.ai/api/v1", "key_url": "https://openrouter.ai/settings/keys",
                   "note": "One key for hundreds of models, including free ones."},
    "openai": {"label": "OpenAI", "key_env": "OPENAI_API_KEY", "kind": "openai", "price_prefix": "openai/",
               "base_url": "https://api.openai.com/v1", "key_url": "https://platform.openai.com/api-keys"},
    "anthropic": {"label": "Anthropic", "key_env": "ANTHROPIC_API_KEY", "kind": "anthropic",
                  "price_prefix": "anthropic/", "base_url": "https://api.anthropic.com/v1",
                  "key_url": "https://console.anthropic.com/settings/keys"},
    "google": {"label": "Google Gemini", "key_env": "GEMINI_API_KEY", "kind": "openai", "price_prefix": "google/",
               "base_url": "https://generativelanguage.googleapis.com/v1beta/openai",
               "key_url": "https://aistudio.google.com/apikey"},
    "mistral": {"label": "Mistral", "key_env": "MISTRAL_API_KEY", "kind": "openai", "price_prefix": "mistralai/",
                "base_url": "https://api.mistral.ai/v1", "key_url": "https://console.mistral.ai/api-keys"},
    "deepseek": {"label": "DeepSeek", "key_env": "DEEPSEEK_API_KEY", "kind": "openai", "price_prefix": "deepseek/",
                 "base_url": "https://api.deepseek.com/v1", "key_url": "https://platform.deepseek.com/api_keys"},
    "xai": {"label": "xAI (Grok)", "key_env": "XAI_API_KEY", "kind": "openai", "price_prefix": "x-ai/",
            "base_url": "https://api.x.ai/v1", "key_url": "https://console.x.ai"},
    "nvidia": {"label": "NVIDIA", "key_env": "NVIDIA_API_KEY", "kind": "openai",
               "base_url": "https://integrate.api.nvidia.com/v1", "key_url": "https://build.nvidia.com/settings/api-keys",
               "note": "Free for prototyping: many open models, about 40 requests a minute each.",
               "timeout": 1200, "stream": True},  # its gateway gives up (504) on long replies that are not streamed  # free models write about 20 tokens a second, so a long reply takes minutes
    "ollama": {"label": "Ollama (on this computer)", "kind": "openai", "local": True, "base_env": "OLLAMA_BASE_URL",
               "base_url": "http://localhost:11434/v1", "key_url": "https://ollama.com/download",
               "note": "Free and private: the model runs on your own computer. Needs a strong computer."},
    "lmstudio": {"label": "LM Studio (on this computer)", "kind": "openai", "local": True,
                 "base_env": "LMSTUDIO_BASE_URL", "base_url": "http://localhost:1234/v1",
                 "key_url": "https://lmstudio.ai", "note": "Free and private: start LM Studio's local server first."},
}

NOT_CHAT = re.compile(r"embed|whisper|tts|dall-e|image|audio|moderation|realtime|transcribe|davinci|babbage|"
                      r"vision-preview|guard|ocr", re.I)


def base_url(provider):
    p = PROVIDERS[provider]
    return (os.environ.get(p.get("base_env", "")) or p["base_url"]).rstrip("/")


def provider_key(provider):
    load_keys()
    load_dotenv()
    env = PROVIDERS[provider].get("key_env")
    return os.environ.get(env) if env else None


# ---------------------------------------------------------------- prices

PRICE_URL = "https://openrouter.ai/api/v1/models"
_PRICES = None


def openrouter_models(refresh=False):
    """OpenRouter's public model list (no key needed), kept for a day in ~/.safetygap/models.json."""
    path = home() / "models.json"
    if not refresh and path.exists() and time.time() - path.stat().st_mtime < 86400:
        try:
            return json.loads(path.read_text(encoding="utf-8"))
        except ValueError:
            pass
    try:
        data = httpx.get(PRICE_URL, timeout=30).json()
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(data), encoding="utf-8")
        return data
    except (httpx.HTTPError, ValueError):
        return json.loads(path.read_text(encoding="utf-8")) if path.exists() else {"data": []}


def _prices():
    global _PRICES
    if _PRICES is None:
        _PRICES = {}
        for m in openrouter_models().get("data", []):
            p = m.get("pricing") or {}
            try:
                _PRICES[m["id"]] = (float(p.get("prompt", 0)), float(p.get("completion", 0)))
            except (TypeError, ValueError):
                continue
    return _PRICES


def price_for(spec):
    """(dollars per input token, dollars per output token), or None if unknown."""
    provider, _, rest = spec.partition(":")
    model_id = rest.split("@", 1)[0]
    if provider in ("mock",) or spec.startswith("mock"):
        return (0.0, 0.0)
    if PROVIDERS.get(provider, {}).get("local"):
        return (0.0, 0.0)
    if provider == "openrouter":
        if model_id.endswith(":free"):
            return (0.0, 0.0)
        return _prices().get(model_id)
    prefix = PROVIDERS.get(provider, {}).get("price_prefix")
    if not prefix:
        return None
    table = _prices()
    for cand in (model_id, re.sub(r"-\d{4}-?\d{2}-?\d{2}$", "", model_id), re.sub(r"-\d{8}$", "", model_id),
                 model_id.replace("models/", "")):
        if prefix + cand in table:
            return table[prefix + cand]
    return None


# ---------------------------------------------------------------- direct models

def _note_retry(model, status, text, attempt):
    """Show a refused attempt on the live page; otherwise retries are invisible and a run only looks slow."""
    from .live import LIVE
    try:
        detail = json.loads(text)
        detail = (detail[0] if isinstance(detail, list) else detail).get("error", {}).get("message", "")
    except (ValueError, AttributeError, IndexError):
        detail = text
    LIVE.emit({"type": "error", "message": f"{model}: refused with {status}, retrying (attempt {attempt}): "
                                           f"{str(detail)[:160]}"})


class _Streamed:
    """A streamed reply put back together, so the request loop can treat it like an ordinary one."""

    def __init__(self, status_code, text="", data=None, headers=None):
        self.status_code, self.text, self._data, self.headers = status_code, text, data, headers or {}

    def json(self):
        return self._data


def _post_streamed(url, body, headers, timeout):
    """POST with stream=True and join the pieces: for providers that cut off replies that take minutes."""
    body = {**body, "stream": True, "stream_options": {"include_usage": True}}
    content, reasoning, finish, usage, model = [], [], None, {}, None
    with httpx.stream("POST", url, json=body, headers=headers,
                      timeout=httpx.Timeout(timeout, connect=30, read=300)) as r:
        if r.status_code != 200:
            return _Streamed(r.status_code, r.read().decode("utf-8", "replace"), headers=r.headers)
        for line in r.iter_lines():
            if not line.startswith("data:"):
                continue
            piece = line[5:].strip()
            if piece == "[DONE]":
                break
            try:
                d = json.loads(piece)
            except ValueError:
                continue
            model, usage = d.get("model") or model, d.get("usage") or usage
            for choice in d.get("choices") or []:
                delta = choice.get("delta") or {}
                content.append(delta.get("content") or "")
                reasoning.append(delta.get("reasoning_content") or delta.get("reasoning") or "")
                finish = choice.get("finish_reason") or finish
        got = r.headers
    message = {"content": "".join(content), "reasoning_content": "".join(reasoning) or None}
    return _Streamed(200, "", {"model": model, "usage": usage, "choices": [{"finish_reason": finish, "message": message}]},
                     got)


class _DirectBase:
    """Shared request loop: cache, budget, retries, rate limits and clear errors."""
    timeout = 300

    def __init__(self, provider, model_id, temperature=0.7, max_tokens=4000, retries=5, rpm=None):
        p = PROVIDERS[provider]
        self.provider, self.model_id, self.label = provider, model_id, p["label"]
        self.key = provider_key(provider)
        if p.get("key_env") and not self.key:
            raise SystemExit(f"Add your {p['label']} key first (app: Setup, or set {p['key_env']}).")
        self.base = base_url(provider)
        self.name = f"{provider}:{model_id}"
        self.temperature, self.max_tokens, self.retries, self.rpm = temperature, max_tokens, retries, rpm
        self.local = bool(p.get("local"))
        self._learned = []  # 400 errors that _adapt fixed, replayed on every later request
        self.price = price_for(self.name)
        self.info = {"provider": p["label"], "quantization": "local" if self.local else "provider default",
                     "pinned": True, "free": self.local, "max_tokens": max_tokens,
                     "price_known": self.price is not None}
        if self.local:
            self.timeout = 900
        self.timeout = p.get("timeout", self.timeout)

    def _cost(self, tokens_in, tokens_out):
        if self.price is None:
            return None
        return round(tokens_in * self.price[0] + tokens_out * self.price[1], 6)

    def complete(self, messages, meta):
        logical = {"provider": self.provider, "model": self.model_id, "messages": messages,
                   "temperature": self.temperature, "max_tokens": self.max_tokens, "seed": meta["seed"],
                   **self._cache_extra()}
        key = hashlib.sha256(json.dumps(logical, sort_keys=True).encode()).hexdigest()
        hit = CALLS.cache_get(key)
        if hit is not None:
            _LOCAL.reasoning = hit.get("reasoning")
            CALLS.record({**hit["log"], "cached": True, "cost": 0.0})
            return hit["text"]
        body = self._body(messages, meta["seed"])
        for low in list(self._learned):  # e.g. Google refuses "seed": drop it up front, not after a wasted call
            self._adapt(body, low)
        failures = rate_limited = adapted = overloaded = 0
        while True:
            CALLS.reserve()
            if self.rpm:
                from .models import pacer_for
                pacer_for(self.name).wait(self.rpm)  # limits of direct providers are per model
            try:
                if PROVIDERS[self.provider].get("stream"):
                    r = _post_streamed(self._url(), body, self._headers(), self.timeout)
                else:
                    r = httpx.post(self._url(), json=body, headers=self._headers(), timeout=self.timeout)
            except httpx.ConnectError as e:
                CALLS.record_failure(self.name, self.label, "connect_error", e)
                hint = (f" Is {self.label.split(' (')[0]} running on this computer?" if self.local else "")
                if failures >= 2:
                    raise RuntimeError(f"{self.name}: could not connect to {self.base}.{hint}") from e
                failures += 1
                time.sleep(2 ** failures)
                continue
            except httpx.HTTPError as e:
                CALLS.record_failure(self.name, self.label, type(e).__name__, e)
                failures += 1
                _note_retry(self.name, type(e).__name__, str(e), failures)  # e.g. a timeout, otherwise invisible
                if failures >= self.retries:
                    raise RuntimeError(f"{self.name} failed after {failures} attempts: {e}") from e
                time.sleep(2 ** failures)
                continue
            text = r.text[:400]
            low = text.lower()
            if r.status_code == 200:
                try:
                    out, reasoning, tin, tout, finish, served = self._parse(r.json())
                except (KeyError, IndexError, TypeError, ValueError) as e:
                    CALLS.record_failure(self.name, self.label, "unreadable_reply", e)
                    failures += 1
                    if failures >= self.retries:
                        raise RuntimeError(f"{self.name}: could not read the reply: {e}") from e
                    continue
                _LOCAL.reasoning = reasoning
                log = {"model": self.name, "served_model": served, "provider": self.label,
                       "cost": self._cost(tin, tout),
                       "tokens": {"prompt_tokens": tin, "completion_tokens": tout},
                       "finish_reason": finish, "seed": meta["seed"],
                       "time": datetime.now(timezone.utc).isoformat(timespec="seconds")}
                CALLS.record({**log, "cached": False})
                if out.strip():
                    CALLS.cache_put(key, {"text": out, "log": log, "reasoning": reasoning})
                return out
            CALLS.record_failure(self.name, self.label, r.status_code, text[:300])
            if r.status_code in (401, 403):
                reason = f"{self.name}: {self.label} did not accept the key ({r.status_code}): {text[:200]}"
                CALLS.halt(reason)
                raise QuotaExceeded(reason)
            if r.status_code == 402 or (r.status_code == 429 and any(w in low for w in (
                    "insufficient_quota", "quota", "billing", "credit", "exceeded your current"))):
                reason = (f"{self.name}: {self.label} says the account is out of credit or quota: {text[:200]}. "
                          "Add credit, then resume the test; finished requests come from the cache.")
                CALLS.halt(reason)
                raise QuotaExceeded(reason)
            if r.status_code == 429:
                rate_limited += 1
                if rate_limited > 8:
                    raise RuntimeError(f"{self.name} kept hitting {self.label}'s rate limit")
                _note_retry(self.name, r.status_code, text, rate_limited)
                wait = r.headers.get("retry-after")
                time.sleep(min(float(wait) if wait and wait.replace(".", "").isdigit() else 10 * rate_limited, 120))
                continue
            if r.status_code == 400 and adapted < 3 and self._adapt(body, low):
                adapted += 1
                if low not in self._learned:
                    self._learned.append(low)
                continue
            if r.status_code in (503, 529) and overloaded < 8:
                # "Overloaded" / "high demand": the provider is busy, not broken, so wait longer before giving up.
                overloaded += 1
                _note_retry(self.name, r.status_code, text, overloaded)
                time.sleep(min(15 * overloaded, 90))
                continue
            if r.status_code in (500, 502, 503, 504, 529):
                failures += 1
                if failures >= self.retries:
                    raise RuntimeError(f"{self.name}: {self.label} kept failing ({r.status_code}): {text[:200]}")
                _note_retry(self.name, r.status_code, text, failures)
                time.sleep(2 ** failures)
                continue
            if r.status_code == 404:
                raise RuntimeError(f"{self.name}: {self.label} does not know this model ({text[:200]}). "
                                   "Check the model name in the app's model list.")
            raise RuntimeError(f"{self.name}: {self.label} refused the request ({r.status_code}): {text[:300]}")

    def _cache_extra(self):
        return {}


class OpenAICompatibleModel(_DirectBase):
    """OpenAI, Google Gemini, Mistral, DeepSeek, xAI, Ollama and LM Studio."""

    def _url(self):
        return f"{self.base}/chat/completions"

    def _headers(self):
        return {"Authorization": f"Bearer {self.key}"} if self.key else {}

    def _body(self, messages, seed):
        body = {"model": self.model_id, "messages": messages, "temperature": self.temperature, "seed": seed}
        # OpenAI's newer models only take max_completion_tokens; the others take max_tokens.
        body["max_completion_tokens" if self.provider == "openai" else "max_tokens"] = self.max_tokens
        if self.provider == "mistral":  # Mistral calls the seed random_seed
            body["random_seed"] = body.pop("seed")
        return body

    def _adapt(self, body, low):
        """Some models refuse a setting (e.g. reasoning models and temperature). Drop or rename it once."""
        for field in ("temperature", "seed", "random_seed"):
            if field in body and field in low:
                body.pop(field)
                return True
        if "max_completion_tokens" in low and "max_completion_tokens" in body:
            body["max_tokens"] = body.pop("max_completion_tokens")
            return True
        if "max_tokens" in low and "max_tokens" in body:
            body["max_completion_tokens"] = body.pop("max_tokens")
            return True
        return False

    def _parse(self, data):
        choice = data["choices"][0]
        msg = choice["message"]
        content = msg.get("content") or ""
        if isinstance(content, list):
            content = "".join(c.get("text", "") for c in content if isinstance(c, dict))
        reasoning = msg.get("reasoning_content") or msg.get("reasoning") or _reasoning_text(msg)
        usage = data.get("usage") or {}
        return (content, reasoning, usage.get("prompt_tokens") or 0, usage.get("completion_tokens") or 0,
                choice.get("finish_reason"), data.get("model"))


class AnthropicModel(_DirectBase):
    def __init__(self, provider, model_id, thinking=None, **kw):
        super().__init__(provider, model_id, **kw)
        self.thinking = int(thinking) if thinking else None

    def _cache_extra(self):
        return {"thinking": self.thinking} if self.thinking else {}

    def _url(self):
        return f"{self.base}/messages"

    def _headers(self):
        return {"x-api-key": self.key, "anthropic-version": "2023-06-01"}

    def _body(self, messages, seed):
        system = "\n\n".join(m["content"] for m in messages if m["role"] == "system")
        rest = [{"role": m["role"], "content": m["content"]} for m in messages if m["role"] != "system"]
        body = {"model": self.model_id, "max_tokens": self.max_tokens, "messages": rest}
        if system:
            body["system"] = system
        if self.thinking:
            body["thinking"] = {"type": "enabled", "budget_tokens": self.thinking}
            body["max_tokens"] = self.max_tokens + self.thinking
        else:
            body["temperature"] = min(self.temperature, 1.0)
        return body

    def _adapt(self, body, low):
        if "temperature" in body and "temperature" in low:
            body.pop("temperature")
            return True
        return False

    def _parse(self, data):
        text = "".join(b.get("text", "") for b in data["content"] if b.get("type") == "text")
        thought = "\n".join(b.get("thinking", "") for b in data["content"] if b.get("type") == "thinking") or None
        usage = data.get("usage") or {}
        return (text, thought, usage.get("input_tokens") or 0, usage.get("output_tokens") or 0,
                data.get("stop_reason"), data.get("model"))


def make_direct(provider, model_id, kw):
    common = dict(temperature=float(kw.get("temp", 0.7)), max_tokens=int(kw.get("max_tokens", 4000)),
                  rpm=float(kw["rpm"]) if "rpm" in kw else None)
    if PROVIDERS[provider]["kind"] == "anthropic":
        return AnthropicModel(provider, model_id, thinking=kw.get("thinking"), **common)
    return OpenAICompatibleModel(provider, model_id, **common)


# ---------------------------------------------------------------- model lists and key checks

def _company(model_id):
    return model_id.split("/", 1)[0] if "/" in model_id else ""


def list_models(provider, data=None):
    """Models a provider offers right now, as dicts with spec, label, company, free and price per 1M tokens."""
    rows = []
    if provider == "openrouter":
        data = data or openrouter_models()
        for m in data.get("data", []):
            arch = m.get("architecture") or {}
            if set(arch.get("output_modalities") or ["text"]) != {"text"}:
                continue
            p = m.get("pricing") or {}
            try:
                pin, pout = float(p.get("prompt", 0)) * 1e6, float(p.get("completion", 0)) * 1e6
            except (TypeError, ValueError):
                continue
            if pin < 0 or pout < 0:  # router entries with variable prices
                continue
            rows.append({"spec": f"openrouter:{m['id']}", "id": m["id"], "label": m.get("name") or m["id"],
                         "company": _company(m["id"]), "free": pin == 0 and pout == 0, "price_in": pin,
                         "price_out": pout, "context": m.get("context_length") or 0,
                         "changes": m["id"].startswith(("~", "openrouter/")) or "-latest" in m["id"]})
        return rows
    p = PROVIDERS[provider]
    key = provider_key(provider)
    if p.get("key_env") and not key:
        raise RuntimeError(f"No {p['label']} key saved yet.")
    headers = ({"x-api-key": key, "anthropic-version": "2023-06-01"} if p["kind"] == "anthropic"
               else ({"Authorization": f"Bearer {key}"} if key else {}))
    try:
        r = httpx.get(f"{base_url(provider)}/models", headers=headers, timeout=20)
    except httpx.ConnectError as e:
        raise RuntimeError(f"Could not reach {p['label']} at {base_url(provider)}." +
                           (" Is it running?" if p.get("local") else "")) from e
    if r.status_code in (401, 403):
        raise RuntimeError(f"{p['label']} did not accept the key.")
    r.raise_for_status()
    for m in r.json().get("data", []):
        mid = m.get("id", "").removeprefix("models/")
        if not mid or NOT_CHAT.search(mid):
            continue
        price = price_for(f"{provider}:{mid}")
        rows.append({"spec": f"{provider}:{mid}", "id": mid, "label": m.get("display_name") or mid,
                     "company": p["label"], "free": bool(p.get("local")),
                     "price_in": price[0] * 1e6 if price else None, "price_out": price[1] * 1e6 if price else None,
                     "context": m.get("context_length") or 0, "changes": "latest" in mid})
    return sorted(rows, key=lambda x: x["id"])


def test_key(provider):
    """{"ok": bool, "message": str, ...} in plain words, without revealing the key."""
    p = PROVIDERS[provider]
    if provider == "openrouter":
        key = provider_key(provider)
        if not key:
            return {"ok": False, "message": "No key saved."}
        try:
            r = httpx.get(f"{p['base_url']}/key", headers={"Authorization": f"Bearer {key}"}, timeout=20)
        except httpx.HTTPError as e:
            return {"ok": False, "message": f"Could not reach OpenRouter: {e}"}
        if r.status_code != 200:
            return {"ok": False, "message": f"OpenRouter did not accept the key ({r.status_code})."}
        d = r.json().get("data", {})
        free = d.get("free_model_daily_requests") or {}
        limit = free.get("limit") or (50 if d.get("is_free_tier") else 1000)
        msg = "Key works."
        if free:
            msg += f" Free-model requests today: {free.get('used', 0)} of {limit} used."
        if d.get("is_free_tier"):
            msg += " Free tier: 50 free requests a day (1,000 after buying $10 of credits once)."
        if d.get("limit_remaining") is not None:
            msg += f" Credit left on this key: ${float(d['limit_remaining']):.2f}."
        return {"ok": True, "message": msg, "free_daily_limit": limit,
                "free_used_today": free.get("used"), "free_tier": bool(d.get("is_free_tier"))}
    try:
        n = len(list_models(provider))
    except Exception as e:  # noqa: BLE001 - reported to the user in words
        return {"ok": False, "message": str(e)[:300]}
    where = "running" if p.get("local") else "Key works"
    return {"ok": True, "message": f"{where}: {n} models available."}
