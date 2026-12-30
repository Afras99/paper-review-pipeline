"""Model backends. `claude` calls the Claude Code CLI, so it uses your existing sign-in."""
import json, re, subprocess, time
from pathlib import Path


class LLMError(RuntimeError):
    pass


class LimitError(LLMError):
    """The plan's usage limit. Finished stages are saved, so the same command continues later."""


def extract_json(text):
    """Return the first complete JSON object in a reply, with or without a code fence."""
    dec = json.JSONDecoder()
    for m in re.finditer(r"\{", text):
        try:
            obj, _ = dec.raw_decode(text[m.start():])
        except ValueError:
            continue
        if isinstance(obj, dict):
            return obj
    raise ValueError("no JSON object in the reply")


def check_shape(obj, shape, path=""):
    """Small validator. shape: {key: type | [item_shape] | {..} | ("a","b") for enums}."""
    errs = []
    for key, want in shape.items():
        where = f"{path}{key}"
        if key not in obj:
            errs.append(f"missing {where}")
            continue
        val = obj[key]
        if isinstance(want, tuple):
            if val not in want:
                errs.append(f"{where} must be one of {want}, got {val!r}")
        elif isinstance(want, list):
            if not isinstance(val, list):
                errs.append(f"{where} must be a list")
            elif want and isinstance(want[0], dict):
                for i, item in enumerate(val):
                    if isinstance(item, dict):
                        errs += check_shape(item, want[0], f"{where}[{i}].")
                    else:
                        errs.append(f"{where}[{i}] must be an object")
        elif isinstance(want, dict):
            if isinstance(val, dict):
                errs += check_shape(val, want, where + ".")
            else:
                errs.append(f"{where} must be an object")
        elif want is float:
            if isinstance(val, bool) or not isinstance(val, (int, float)):
                errs.append(f"{where} must be a number")
        elif not isinstance(val, want):
            errs.append(f"{where} must be {want.__name__}")
    return errs


class ClaudeCLI:
    LIGHT = {"1-refs": "haiku"}  # copying text needs no large model

    def __init__(self, model="opus", timeout=1500, block=()):
        self.model, self.timeout, self.block = model, timeout, block

    def __call__(self, stage, system, prompt, web=False):
        tools = "WebSearch,WebFetch" if web else ""
        cmd = ["claude", "-p", "--output-format", "json", "--model", self.LIGHT.get(stage, self.model),
               "--no-session-persistence", "--system-prompt", system, "--tools", tools]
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
            raise LLMError(f"{stage}: claude failed: {(r.stderr or r.stdout)[-500:]}")
        if out.get("is_error"):
            kind = LimitError if re.search(r"limit|resets", str(out.get("result")), re.I) else LLMError
            raise kind(f"{stage}: {out.get('result')}")
        return out.get("result", "")


class Manual:
    """Writes each prompt to a file and reads the answer from a file beside it.
    Use it with any chat model: run, answer the prompts, run again."""

    def __init__(self, folder):
        self.dir = Path(folder)
        self.dir.mkdir(parents=True, exist_ok=True)

    def __call__(self, stage, system, prompt, web=False):
        ans = self.dir / f"{stage}.answer.txt"
        if ans.exists():
            return ans.read_text()
        (self.dir / f"{stage}.prompt.txt").write_text(f"{system}\n\n{prompt}")
        raise LLMError(f"answer needed: read {stage}.prompt.txt in {self.dir}, save the reply as {ans.name}, run again")


class Runner:
    """Runs a stage, validates its JSON, retries with the errors, and caches by stage name."""

    def __init__(self, backend, cache_dir, fingerprint, log=print):
        self.backend, self.log = backend, log
        self.dir = Path(cache_dir)
        self.dir.mkdir(parents=True, exist_ok=True)
        self.fingerprint = fingerprint

    def json(self, stage, system, prompt, shape, web=False, tries=3):
        import hashlib
        key = hashlib.sha256(f"{self.fingerprint}|{system}|{prompt}|{web}".encode()).hexdigest()
        f = self.dir / f"{stage}.json"
        if f.exists():
            saved = json.loads(f.read_text())
            if saved.get("key") == key:
                self.log(f"  {stage}: reused")
                return saved["data"]
        ask, errs = prompt, []
        for n in range(tries):
            t = time.time()
            text = self.backend(stage, system, ask, web=web)
            try:
                data = extract_json(text)
                errs = check_shape(data, shape)
            except ValueError as e:
                errs = [str(e)]
            if not errs:
                f.write_text(json.dumps({"key": key, "data": data}, indent=1, ensure_ascii=False))
                self.log(f"  {stage}: done in {time.time() - t:.0f}s")
                return data
            self.log(f"  {stage}: bad reply ({errs[0]}), asking again")
            ask = prompt + "\n\nYour last reply was rejected: " + "; ".join(errs[:8]) + ". Send the whole JSON object again."
        raise LLMError(f"{stage}: no valid reply after {tries} tries: {errs[:3]}")
