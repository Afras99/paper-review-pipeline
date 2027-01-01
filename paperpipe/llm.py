"""Model backends. `claude` calls the Claude Code CLI, API backends use stdlib urllib, `manual` writes prompts to files."""
import hashlib, json, math, os, re, subprocess, tempfile, time, urllib.error, urllib.request
from pathlib import Path


class LLMError(RuntimeError):
    pass


class LimitError(LLMError):
    """The plan's usage limit or HTTP rate limit. Finished stages are saved, so the same command continues later."""


def _decode_first_dict(text):
    dec = json.JSONDecoder()
    for m in re.finditer(r"\{", text):
        try:
            obj, _ = dec.raw_decode(text[m.start():])
        except ValueError:
            continue
        if isinstance(obj, dict):
            return obj
    return None


def extract_json(text):
    """Return the first complete JSON object in a reply, preferring fenced JSON blocks."""
    for m in re.finditer(r"```(?:json)?\s*\n(.*?)```", text, re.S | re.I):
        obj = _decode_first_dict(m.group(1))
        if obj is not None:
            return obj
    obj = _decode_first_dict(text)
    if obj is not None:
        return obj
    raise ValueError("no JSON object in the reply")


def _check_value(val, want, where):
    if isinstance(want, tuple):
        return [] if val in want else [f"{where} must be one of {want}, got {val!r}"]
    if isinstance(want, list):
        if not isinstance(val, list):
            return [f"{where} must be a list"]
        if not want:
            return []
        errs = []
        for i, item in enumerate(val):
            errs += _check_value(item, want[0], f"{where}[{i}]")
        return errs
    if isinstance(want, dict):
        if isinstance(val, dict):
            return check_shape(val, want, where + ".")
        return [f"{where} must be an object"]
    if want is float:
        if isinstance(val, bool) or not isinstance(val, (int, float)) or not math.isfinite(val):
            return [f"{where} must be a finite number"]
        return []
    if want is int:
        if isinstance(val, bool) or not isinstance(val, int):
            return [f"{where} must be an integer"]
        return []
    if not isinstance(val, want):
        return [f"{where} must be {want.__name__}"]
    return []


def check_shape(obj, shape, path=""):
    """Small validator. shape: {key: type | [item_shape] | {..} | ("a","b") for enums}."""
    errs = []
    for key, want in shape.items():
        where = f"{path}{key}"
        if key not in obj:
            errs.append(f"missing {where}")
            continue
        errs += _check_value(obj[key], want, where)
    return errs


def atomic_write(path, text):
    path = Path(path)
    fd, tmp = tempfile.mkstemp(dir=path.parent, prefix=f".{path.name}.", suffix=".tmp")
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as h:
            h.write(text)
        os.replace(tmp, path)
    except Exception:
        try:
            os.unlink(tmp)
        except OSError:
            pass
        raise


_LIMIT_RE = re.compile(
    r"rate[\s_-]?limit|too many requests|usage limit|spending limit|monthly limit|"
    r"daily limit|hourly limit|plan limit|session limit|weekly limit|limit reached|"
    r"hit your (?:(?:daily|weekly|monthly|hourly|usage|plan|session|rate|spending|5-hour)\s+)?limit\b|"
    r"out of (?:extra )?usage|quota exceeded|insufficient_quota|resource_exhausted|"
    r"overloaded_error|"
    r"resets\s+(?:(?:at|in)\s+\d|\d{1,2}(?::\d{2})?\s*(?:am|pm)\b|(?:jan|feb|mar|apr|may|jun|jul|aug|sep|oct|nov|dec)[a-z]*\s+\d{1,2}\b)",
    re.I,
)


def _is_limit_error(msg, status=None):
    """True only for genuine HTTP rate/overload or usage/quota limit errors."""
    if status in (429, 529):
        return True
    if status in (400, 401, 403, 404, 422):
        return False
    return bool(_LIMIT_RE.search(str(msg or "")))


def _post_json(url, payload, headers, stage, timeout):
    req = urllib.request.Request(
        url,
        data=json.dumps(payload).encode("utf-8"),
        headers={"Content-Type": "application/json", **headers},
        method="POST",
    )
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            return json.loads(r.read().decode("utf-8", "replace"))
    except urllib.error.HTTPError as e:
        body = e.read().decode("utf-8", "replace")[-500:]
        if _is_limit_error(body, e.code):
            raise LimitError(f"{stage}: HTTP {e.code}: {body}")
        raise LLMError(f"{stage}: HTTP {e.code}: {body}")
    except (OSError, ValueError) as e:
        raise LLMError(f"{stage}: request failed: {e}")


class ClaudeCLI:
    LIGHT = {"1-refs": "haiku"}  # copying text needs no large model

    def __init__(self, model="opus", timeout=1500, block=(), fast_model=None):
        self.model, self.timeout, self.block = model, timeout, block
        self.light = {"1-refs": fast_model or self.LIGHT["1-refs"]}

    def __call__(self, stage, system, prompt, web=False):
        tools = "WebSearch,WebFetch" if web else ""
        cmd = ["claude", "-p", "--output-format", "json", "--model", self.light.get(stage, self.model),
               "--no-session-persistence", "--strict-mcp-config", "--system-prompt", system, "--tools", tools]
        if web:
            cmd += ["--allowedTools", tools]
            if self.block:
                cmd += ["--disallowedTools", ",".join(f"WebFetch(domain:{d})" for d in self.block)]
        try:
            r = subprocess.run(cmd, input=prompt, capture_output=True, text=True, timeout=self.timeout)
        except FileNotFoundError:
            raise LLMError("the `claude` command was not found; install Claude Code and sign in")
        except subprocess.TimeoutExpired:
            raise LLMError(f"{stage}: no answer after {self.timeout}s")
        try:
            out = json.loads(r.stdout)
        except ValueError:
            tail = (r.stderr or r.stdout)[-500:]
            kind = LimitError if _is_limit_error(tail) else LLMError
            raise kind(f"{stage}: claude failed: {tail}")
        if out.get("is_error"):
            msg = str(out.get("result"))
            kind = LimitError if _is_limit_error(msg) else LLMError
            raise kind(f"{stage}: {msg}")
        return out.get("result", "")


class GeminiAPI:
    """Zero-dependency Gemini REST backend (reads GEMINI_API_KEY). Not tested live."""

    LIGHT = {"1-refs": "gemini-3.8-flash"}

    def __init__(self, model="gemini-4-carbon", fast_model=None, api_key=None, timeout=300, block=()):
        if block:
            raise LLMError(
                "GeminiAPI cannot enforce blocked domains (e.g. openreview.net) on Google Search grounding; "
                "refusing blinded benchmark run. Use --backend claude, anthropic, or manual."
            )
        self.model = model
        self.light = {"1-refs": fast_model or self.LIGHT["1-refs"]}
        self.api_key = api_key if api_key is not None else os.environ.get("GEMINI_API_KEY", "")
        self.timeout = timeout
        self.block = block

    def __call__(self, stage, system, prompt, web=False):
        if not self.api_key:
            raise LLMError("GEMINI_API_KEY is not set")
        model = self.light.get(stage, self.model)
        payload = {
            "system_instruction": {"parts": [{"text": system}]},
            "contents": [{"role": "user", "parts": [{"text": prompt}]}],
        }
        if web:
            payload["tools"] = [{"google_search": {}}]
        else:
            payload["generationConfig"] = {"responseMimeType": "application/json"}
        url = f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent"
        out = _post_json(url, payload, {"x-goog-api-key": self.api_key}, stage, self.timeout)
        cands = out.get("candidates") or []
        parts = (cands[0].get("content") or {}).get("parts") or [] if cands else []
        text = "".join(p.get("text", "") for p in parts if isinstance(p, dict))
        if not text:
            raise LLMError(f"{stage}: empty Gemini response")
        return text


class AnthropicAPI:
    """Zero-dependency Anthropic Messages REST backend (reads ANTHROPIC_API_KEY). Not tested live."""

    LIGHT = {"1-refs": "claude-haiku-5-5"}

    def __init__(self, model="claude-opus-5-6", fast_model=None, api_key=None, timeout=300, block=(), max_tokens=16384):
        self.model = model
        self.light = {"1-refs": fast_model or self.LIGHT["1-refs"]}
        self.api_key = api_key if api_key is not None else os.environ.get("ANTHROPIC_API_KEY", "")
        self.timeout = timeout
        self.block = block
        self.max_tokens = max_tokens

    def __call__(self, stage, system, prompt, web=False):
        if not self.api_key:
            raise LLMError("ANTHROPIC_API_KEY is not set")
        model = self.light.get(stage, self.model)
        messages = [{"role": "user", "content": prompt}]
        payload = {
            "model": model,
            "max_tokens": self.max_tokens,
            "system": system,
            "messages": messages,
        }
        if web:
            tool = {"type": "web_search_20250305", "name": "web_search", "max_uses": 8}
            if self.block:
                tool["blocked_domains"] = list(self.block)
            payload["tools"] = [tool]
        headers = {"x-api-key": self.api_key, "anthropic-version": "2023-06-01"}
        text_parts = []
        for _ in range(5):  # initial call + up to 4 pause_turn continuations
            out = _post_json("https://api.anthropic.com/v1/messages", payload, headers, stage, self.timeout)
            blocks = out.get("content") or []
            text_parts.extend(b.get("text", "") for b in blocks if isinstance(b, dict) and b.get("type") == "text")
            stop_reason = out.get("stop_reason")
            if stop_reason == "pause_turn":
                messages.append({"role": "assistant", "content": blocks})
                if isinstance(out.get("container"), dict) and out["container"].get("id"):
                    payload["container"] = out["container"]["id"]
                continue
            if stop_reason == "max_tokens":
                raise LLMError(f"{stage}: Anthropic response truncated at max_tokens ({self.max_tokens})")
            if stop_reason in ("refusal", "model_context_window_exceeded"):
                raise LLMError(f"{stage}: Anthropic stopped with {stop_reason}")
            text = "".join(text_parts)
            if not text:
                raise LLMError(f"{stage}: empty Anthropic response")
            return text
        raise LLMError(f"{stage}: Anthropic still returned pause_turn after 4 continuations")


class OpenAIAPI:
    """Zero-dependency OpenAI-compatible Chat Completions REST backend (reads OPENAI_API_KEY). Not tested live."""

    LIGHT = {"1-refs": "gpt-6-luna"}

    def __init__(self, model="gpt-6.2-sol", fast_model=None, api_key=None, base_url=None, timeout=300, block=()):
        self.model = model
        self.light = {"1-refs": fast_model or self.LIGHT["1-refs"]}
        self.api_key = api_key if api_key is not None else os.environ.get("OPENAI_API_KEY", "")
        self.base_url = (base_url or os.environ.get("OPENAI_BASE_URL") or "https://api.openai.com/v1").rstrip("/")
        self.timeout = timeout
        self.block = block

    def __call__(self, stage, system, prompt, web=False):
        if web:
            raise LLMError(
                f"{stage}: --backend openai does not support web search; "
                "refusing to answer from memory (use claude, anthropic, gemini, or manual)"
            )
        if not self.api_key:
            raise LLMError("OPENAI_API_KEY is not set")
        model = self.light.get(stage, self.model)
        payload = {
            "model": model,
            "messages": [{"role": "system", "content": system}, {"role": "user", "content": prompt}],
        }
        headers = {"Authorization": f"Bearer {self.api_key}"}
        out = _post_json(f"{self.base_url}/chat/completions", payload, headers, stage, self.timeout)
        choices = out.get("choices") or []
        msg = (choices[0].get("message") or {}) if choices else {}
        text = msg.get("content") or ""
        if not text:
            raise LLMError(f"{stage}: empty OpenAI response")
        return text


class Manual:
    """Writes each prompt (and its SHA-256 hash) to files and reads the matching answer beside them.
    Use it with any chat model: run, answer the prompts, run again."""

    def __init__(self, folder):
        self.dir = Path(folder)
        self.dir.mkdir(parents=True, exist_ok=True)

    def pending(self):
        return sorted(
            p.name for p in self.dir.glob("*.prompt.txt")
            if not (self.dir / p.name.replace(".prompt.txt", ".answer.txt")).exists()
        )

    def __call__(self, stage, system, prompt, web=False):
        body = f"{system}\n\n{prompt}"
        h = hashlib.sha256(body.encode("utf-8")).hexdigest()[:16]
        prompt_file = self.dir / f"{stage}.prompt.txt"
        hash_file = self.dir / f"{stage}.prompt.sha256"
        ans = self.dir / f"{stage}.answer.txt"
        if ans.exists():
            saved_hash = hash_file.read_text().strip() if hash_file.exists() else None
            if saved_hash == h:
                return ans.read_text()
            stale = self.dir / f"{stage}.answer.stale.txt"
            os.replace(ans, stale)
            atomic_write(prompt_file, body)
            atomic_write(hash_file, h)
            raise LLMError(
                f"{stage}: stale answer moved to {stale.name} because prompt changed; "
                f"read {prompt_file.name} in {self.dir}, save a new {ans.name}, and run again"
            )
        atomic_write(prompt_file, body)
        atomic_write(hash_file, h)
        waiting = ", ".join(self.pending())
        raise LLMError(f"answer needed: read {stage}.prompt.txt in {self.dir}, save the reply as {ans.name}, run again (awaiting: {waiting})")

    def reject(self, stage, system, base_prompt, retry_prompt, reason):
        base_hash = hashlib.sha256(f"{system}\n\n{base_prompt}".encode("utf-8")).hexdigest()[:16]
        prompt_file = self.dir / f"{stage}.prompt.txt"
        hash_file = self.dir / f"{stage}.prompt.sha256"
        ans = self.dir / f"{stage}.answer.txt"
        stale = self.dir / f"{stage}.answer.stale.txt"
        if ans.exists():
            os.replace(ans, stale)
        atomic_write(prompt_file, f"{system}\n\n{retry_prompt}")
        atomic_write(hash_file, base_hash)
        raise LLMError(
            f"{stage}: rejected ({reason}); moved bad reply to {stale.name}. "
            f"Read {prompt_file.name}, save a fixed {ans.name}, and run again"
        )


class Runner:
    """Runs a stage, validates its JSON, retries with the errors, saves telemetry, and caches by stage name."""

    def __init__(self, backend, cache_dir, fingerprint, log=print):
        self.backend, self.log = backend, log
        self.dir = Path(cache_dir)
        self.dir.mkdir(parents=True, exist_ok=True)
        self.fingerprint = fingerprint
        self.stats = {}
        self._load_telemetry()

    def _load_telemetry(self):
        tf = self.dir / "telemetry.json"
        if tf.exists():
            try:
                data = json.loads(tf.read_text())
                if isinstance(data, dict):
                    self.stats = data
            except (ValueError, OSError):
                pass

    def _record(self, stage, entry):
        self.stats[stage] = entry
        try:
            atomic_write(self.dir / "telemetry.json", json.dumps(self.stats, indent=1, sort_keys=True))
        except OSError:
            pass

    def json(self, stage, system, prompt, shape, web=False, tries=3):
        key = hashlib.sha256(f"{self.fingerprint}|{system}|{prompt}|{web}".encode()).hexdigest()
        prev = self.stats.get(stage) if isinstance(self.stats.get(stage), dict) else {}
        rejected = int(prev.get("rejected", 0))
        f = self.dir / f"{stage}.json"
        if f.exists():
            try:
                saved = json.loads(f.read_text())
                if isinstance(saved, dict) and saved.get("key") == key and "data" in saved and not check_shape(saved["data"], shape):
                    self.log(f"  {stage}: reused")
                    self._record(stage, {"elapsed_s": 0.0, "tries": 0, "rejected": rejected, "reused": True,
                                         "prompt_chars": len(system) + len(prompt), "reply_chars": len(json.dumps(saved["data"]))})
                    return saved["data"]
            except (ValueError, OSError):
                self.log(f"  {stage}: ignoring corrupt cache file")
        ask, errs = prompt, []
        total_t = 0.0
        for attempt in range(1, tries + 1):
            t = time.time()
            text = self.backend(stage, system, ask, web=web)
            total_t += time.time() - t
            try:
                data = extract_json(text)
                errs = check_shape(data, shape)
            except ValueError as e:
                errs = [str(e)]
            if not errs:
                atomic_write(f, json.dumps({"key": key, "data": data}, indent=1, ensure_ascii=False))
                self._record(stage, {"elapsed_s": round(total_t, 2), "tries": attempt, "rejected": rejected, "reused": False,
                                     "prompt_chars": len(system) + len(ask), "reply_chars": len(text)})
                self.log(f"  {stage}: done in {total_t:.0f}s")
                return data
            rejected += 1
            self._record(stage, {"elapsed_s": round(total_t, 2), "tries": attempt, "rejected": rejected, "reused": False,
                                 "last_error": errs[0], "prompt_chars": len(system) + len(ask), "reply_chars": len(text)})
            self.log(f"  {stage}: bad reply ({errs[0]}), asking again")
            ask = prompt + "\n\nYour last reply was rejected: " + "; ".join(errs[:8]) + ". Send the whole JSON object again."
            if hasattr(self.backend, "reject"):
                self.backend.reject(stage, system, prompt, ask, errs[0])
        raise LLMError(f"{stage}: no valid reply after {tries} tries: {errs[:3]}")
