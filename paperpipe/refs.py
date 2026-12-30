"""Look up every reference in Crossref, OpenAlex and arXiv. No model is needed for this part."""
import difflib, json, re, time, unicodedata, urllib.parse, urllib.request
from concurrent.futures import ThreadPoolExecutor

UA = {"User-Agent": "paperpipe-reference-check"}


def plain(s):
    s = re.sub(r"\\[a-zA-Z]+|[{}$\\]", "", s or "")
    s = unicodedata.normalize("NFKD", s).encode("ascii", "ignore").decode()
    return " ".join(re.findall(r"[a-z0-9]+", s.lower()))


def same_title(a, b):
    a, b = plain(a), plain(b)
    if not a or not b:
        return False
    short, long = sorted((a, b), key=len)
    # a subtitle may be left out, but only when what remains is long enough to be specific
    return difflib.SequenceMatcher(None, a, b).ratio() >= 0.92 or (len(short.split()) >= 4 and long.startswith(short + " "))


def parse_bib(bib, cited=None):
    """[{key, title, author, year}] from a .bib file. author is the first author's family name."""
    out = []
    for m in re.finditer(r"@(?!comment|string|preamble)\w+\s*\{\s*([^,\s]+)\s*,(.*?)(?=\n\s*@|\Z)", bib, re.S | re.I):
        key, body = m.groups()
        if cited is not None and key not in cited and "*" not in cited:
            continue

        def field(name):
            g = re.search(rf"\b{name}\s*=\s*(\{{(?:[^{{}}]|\{{(?:[^{{}}]|\{{[^{{}}]*\}})*\}})*\}}|\"[^\"]*\"|\d+)", body, re.I)
            return " ".join(g.group(1).strip('{}"').split()) if g else ""
        first = field("author").split(" and ")[0]
        family = first.split(",")[0] if "," in first else (first.split() or [""])[-1]
        out.append({"key": key, "title": field("title"), "author": plain(family), "year": field("year")[:4]})
    return out


def reference_section(text):
    """The reference list of a paper read from a PDF."""
    m = None
    for m in re.finditer(r"^\s*(?:\d+\.?\s+)?(?:R\s?EFERENCES|References|Bibliography)\s*$", text, re.M):
        pass
    if not m:
        return ""
    rest = text[m.end():]
    end = re.search(r"^\s*(?:A(?:\s+|\.)\s*A?[A-Z][A-Za-z ]{3,60}|A\s*\n\s*[A-Z][A-Z0-9 ,:-]{4,}|A\s?PPENDIX.*|Appendix.*|Supplementary.*)$", rest[1500:], re.M)
    return rest[:1500 + end.start()] if end else rest[:60000]


def fetch(url, timeout=20):
    with urllib.request.urlopen(urllib.request.Request(url, headers=UA), timeout=timeout) as r:
        return r.read().decode("utf-8", "replace")


def crossref(title, author):
    q = urllib.parse.urlencode({"query.bibliographic": f"{title} {author}", "rows": 4, "select": "title,author,issued,DOI"})
    for x in json.loads(fetch(f"https://api.crossref.org/works?{q}"))["message"]["items"]:
        yield {"title": (x.get("title") or [""])[0], "authors": [a.get("family", "") for a in x.get("author", [])],
               "year": ((x.get("issued") or {}).get("date-parts") or [[None]])[0][0], "url": f"https://doi.org/{x.get('DOI')}"}


def openalex(title, author):
    q = urllib.parse.urlencode({"search": plain(title), "per-page": 4, "select": "id,title,authorships,publication_year,doi"})
    for x in json.loads(fetch(f"https://api.openalex.org/works?{q}"))["results"]:
        yield {"title": x.get("title") or "", "authors": [(a.get("author") or {}).get("display_name", "") for a in x.get("authorships", [])],
               "year": x.get("publication_year"), "url": x.get("doi") or x.get("id")}


def arxiv(title, author):
    q = urllib.parse.urlencode({"search_query": f'ti:"{plain(title)}"', "max_results": 3})
    for e in re.findall(r"<entry>(.*?)</entry>", fetch(f"https://export.arxiv.org/api/query?{q}"), re.S):
        yield {"title": " ".join(re.search(r"<title>(.*?)</title>", e, re.S).group(1).split()), "authors": re.findall(r"<name>(.*?)</name>", e),
               "year": int(re.search(r"<published>(\d{4})", e).group(1)), "url": re.search(r"<id>(.*?)</id>", e).group(1)}


def judge(ref, hits):
    """Best of the hits: ok, mismatch (title found, author or year off) or None."""
    best = None
    for h in hits:
        if not same_title(ref["title"], h["title"]):
            continue
        names = plain(" ".join(h["authors"])).split()
        author_ok = not ref["author"] or not names or plain(ref["author"]).split()[-1:] == [] or plain(ref["author"]).split()[-1] in names
        year = int(ref["year"]) if str(ref["year"]).isdigit() else None
        year_ok = not year or not h["year"] or abs(year - h["year"]) <= 2
        if author_ok and year_ok:
            return {"status": "ok", "url": h["url"], "note": ""}
        why = "; ".join(x for x in ("" if author_ok else f"first author '{ref['author']}' is not on it", "" if year_ok else f"year is {h['year']}") if x)
        best = best or {"status": "mismatch", "url": h["url"], "note": why}
    return best


def look_up(ref, sources=(crossref, openalex, arxiv), pause=3):
    if not plain(ref["title"]):
        return {**ref, "status": "not_checked", "url": "", "note": "no title could be read"}
    best, failed = None, 0
    for src in sources:
        for again in (True, False):
            try:
                hit = judge(ref, list(src(ref["title"], ref["author"])))
                break
            except Exception:
                hit = None
                if again:
                    time.sleep(pause)
        else:
            failed += 1
            continue
        if hit and hit["status"] == "ok":
            return {**ref, **hit}
        best = best or hit
    if best:
        return {**ref, **best}
    if failed:
        return {**ref, "status": "not_checked", "url": "", "note": f"{failed} of {len(sources)} indexes did not answer"}
    return {**ref, "status": "not_found", "url": "", "note": "not in Crossref, OpenAlex or arXiv under this title"}


def look_up_all(refs, workers=4, sources=(crossref, openalex, arxiv), log=print):
    t = time.time()
    with ThreadPoolExecutor(workers) as ex:
        out = list(ex.map(lambda r: look_up(r, sources), refs))
    n = {s: sum(x["status"] == s for x in out) for s in ("ok", "mismatch", "not_found", "not_checked")}
    log(f"  references: {len(out)} looked up in {time.time() - t:.0f}s, {n}")
    return out
