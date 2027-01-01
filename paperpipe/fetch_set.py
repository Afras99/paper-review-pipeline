"""Build a benchmark set from public review-time PDFs and real human reviews.

Legacy list mode:
  python3 -m paperpipe.fetch_set LIST.json OUT_SET.json PDF_DIR

Stratified ML mode (ICLR 2026 review-time PDFs across RL, MLLM, and 3D joined with decisions):
  python3 -m paperpipe.fetch_set --build-iclr2026 --out SET.json --pdfs PDF_DIR --count 40 --test-frac 0.3
"""
import argparse, io, json, random, re, sys, time, urllib.request, zipfile
from pathlib import Path

from .llm import atomic_write

ICLR2026_DECISIONS_URL = "https://media.githubusercontent.com/media/papercopilot/paperlists/main/iclr/iclr2026.json"
ICLR2026_ZIPS = (
    ("rl", "https://huggingface.co/datasets/simon123905/iclr2026/resolve/main/rl.zip"),
    ("mllm", "https://huggingface.co/datasets/simon123905/iclr2026/resolve/main/mllm.zip"),
    ("3d", "https://huggingface.co/datasets/simon123905/iclr2026/resolve/main/3d.zip"),
)
ACCEPTED_STATUSES = ("Poster", "Spotlight", "Oral")


class Remote(io.RawIOBase):
    def __init__(self, url):
        self.url, self.pos = url, 0
        with self.get("0-0") as r:
            self.size = int(r.headers["Content-Range"].split("/")[1])

    def get(self, span):
        for wait in (5, 20, 60, 120, 0):
            try:
                return urllib.request.urlopen(urllib.request.Request(self.url, headers={"Range": f"bytes={span}", "User-Agent": "paperpipe/1.0"}), timeout=120)
            except OSError:
                if not wait:
                    raise
                time.sleep(wait)

    def seekable(self):
        return True

    def readable(self):
        return True

    def tell(self):
        return self.pos

    def seek(self, off, whence=0):
        self.pos = (0, self.pos, self.size)[whence] + off
        return self.pos

    def readinto(self, buf):
        if self.pos >= self.size:
            return 0
        with self.get(f"{self.pos}-{min(self.pos + len(buf), self.size) - 1}") as r:
            data = r.read()
        buf[:len(data)] = data
        self.pos += len(data)
        return len(data)


def norm_title(s):
    return " ".join(re.findall(r"[a-z0-9]+", str(s or "").lower()))


def extract_reviews(note):
    reviews = []
    for x in note.get("peer_discussion") or []:
        rev = x.get("review") if isinstance(x, dict) else None
        if not isinstance(rev, dict) or not rev.get("rating"):
            continue
        reviews.append({k: rev.get(k, "") for k in ("strengths", "weaknesses", "questions", "rating")})
    return reviews


def normalize_decision(status):
    s = str(status or "").strip()
    if s in ACCEPTED_STATUSES:
        return f"Accept ({s})"
    if s == "Reject":
        return "Reject"
    return None


def assign_splits(items, test_frac=0.3, seed=42):
    """Stratified deterministic dev/test assignment keeping Accept/Reject balance."""
    rng = random.Random(seed)
    acc = [x for x in items if str(x["decision"]).startswith("Accept")]
    rej = [x for x in items if not str(x["decision"]).startswith("Accept")]
    rng.shuffle(acc)
    rng.shuffle(rej)
    out = []
    for grp in (acc, rej):
        n_test = int(round(len(grp) * test_frac))
        if test_frac > 0 and len(grp) >= 2 and n_test == 0:
            n_test = 1
        for i, item in enumerate(grp):
            out.append({**item, "split": "test" if i < n_test else "dev"})
    return out


def main(list_file, out, pdfs):
    pdfs, zips, done = Path(pdfs), {}, []
    pdfs.mkdir(parents=True, exist_ok=True)
    for p in json.loads(Path(list_file).read_text()):
        z = zips.get(p["zip"]) or zipfile.ZipFile(io.BufferedReader(Remote(p["zip"]), 1 << 20))
        zips[p["zip"]] = z
        note = json.loads(z.read(p["file"][:-4] + ".json"))
        assert note["forum"] == p["paper_id"], p["paper_id"]
        reviews = extract_reviews(note)
        if not reviews:
            print(p["paper_id"], "skipped (no rated reviews)", flush=True)
            continue
        pdf = pdfs / f"{p['paper_id']}.pdf"
        if not pdf.exists():
            pdf.write_bytes(z.read(p["file"]))
        scores = [x["rating"] for x in reviews]
        done.append({**{k: v for k, v in p.items() if k not in ("zip", "file")}, "scores": scores, "avg_score": sum(scores) / len(scores), "human_reviews": reviews})
        print(p["paper_id"], pdf.stat().st_size, scores, flush=True)
    atomic_write(out, json.dumps(done, indent=1, ensure_ascii=False))


def load_decisions(decisions_path=None):
    if decisions_path and Path(decisions_path).exists():
        data = json.loads(Path(decisions_path).read_text())
    else:
        req = urllib.request.Request(ICLR2026_DECISIONS_URL, headers={"User-Agent": "paperpipe/1.0"})
        with urllib.request.urlopen(req, timeout=180) as r:
            data = json.loads(r.read().decode("utf-8"))
    by_id, by_title = {}, {}
    for x in data:
        if x.get("track") != "main":
            continue
        dec = normalize_decision(x.get("status"))
        if not dec:
            continue
        rec = {"id": x["id"], "title": x["title"], "decision": dec, "area": x.get("primary_area", "")}
        by_id[x["id"]] = rec
        nt = norm_title(x["title"])
        if nt:
            by_title[nt] = rec
    return by_id, by_title


def build_iclr2026(out, pdfs, count=60, test_frac=0.3, seed=42, decisions_path=None, as_of="2025-09-24"):
    """Build a balanced Accept/Reject ICLR 2026 ML benchmark set across RL, MLLM, and 3D."""
    pdfs = Path(pdfs)
    pdfs.mkdir(parents=True, exist_ok=True)
    by_id, by_title = load_decisions(decisions_path)
    rng = random.Random(seed)
    per_track = max(1, (count // 2 + len(ICLR2026_ZIPS) - 1) // len(ICLR2026_ZIPS))
    want_acc, want_rej = count // 2, count - count // 2
    collected_acc, collected_rej, seen_ids = [], [], set()

    for track, zurl in ICLR2026_ZIPS:
        if len(collected_acc) >= want_acc and len(collected_rej) >= want_rej:
            break
        print(f"opening {track} zip...", flush=True)
        z = zipfile.ZipFile(io.BufferedReader(Remote(zurl), 1 << 20))
        names = set(z.namelist())
        acc_cands, rej_cands = [], []
        for n in names:
            if not (n.endswith(".json") and (n[:-5] + ".pdf") in names):
                continue
            stem = Path(n).stem
            rec = by_title.get(norm_title(stem))
            if not rec or rec["id"] in seen_ids:
                continue
            (acc_cands if rec["decision"].startswith("Accept") else rej_cands).append((n, rec))
        rng.shuffle(acc_cands)
        rng.shuffle(rej_cands)

        for label, cands, bucket, cap in (
            ("Accept", acc_cands, collected_acc, min(want_acc, len(collected_acc) + per_track)),
            ("Reject", rej_cands, collected_rej, min(want_rej, len(collected_rej) + per_track)),
        ):
            for jname, rec in cands:
                if len(bucket) >= cap:
                    break
                if rec["id"] in seen_ids:
                    continue
                try:
                    note = json.loads(z.read(jname))
                except Exception:
                    continue
                pid = note.get("forum")
                if not pid or pid not in by_id or pid in seen_ids:
                    continue
                real_rec = by_id[pid]
                if real_rec["decision"].startswith("Accept") != (label == "Accept"):
                    continue
                reviews = extract_reviews(note)
                if not reviews:
                    continue
                pdf_path = pdfs / f"{pid}.pdf"
                try:
                    if not pdf_path.exists():
                        pdf_path.write_bytes(z.read(jname[:-5] + ".pdf"))
                except Exception:
                    continue
                scores = [x["rating"] for x in reviews]
                seen_ids.add(pid)
                bucket.append({
                    "paper_id": pid,
                    "title": real_rec["title"],
                    "decision": real_rec["decision"],
                    "track": track,
                    "as_of": as_of,
                    "scores": scores,
                    "avg_score": round(sum(scores) / len(scores), 3),
                    "human_reviews": reviews,
                })
                print(f"  [{track} {label} {len(bucket)}/{cap}] {pid} scores={scores} ({pdf_path.stat().st_size // 1024}KB)", flush=True)

    done = assign_splits(collected_acc + collected_rej, test_frac=test_frac, seed=seed)
    atomic_write(out, json.dumps(done, indent=1, ensure_ascii=False))
    n_dev = sum(x["split"] == "dev" for x in done)
    n_test = sum(x["split"] == "test" for x in done)
    print(f"saved {len(done)} papers ({len(collected_acc)} accept, {len(collected_rej)} reject; {n_dev} dev, {n_test} test) to {out}", flush=True)
    return done


def cli(argv=None):
    argv = list(sys.argv[1:] if argv is None else argv)
    if argv and not argv[0].startswith("-"):
        main(*argv[:3])
        return
    p = argparse.ArgumentParser(prog="paperpipe.fetch_set", description="Build benchmark sets from public review-time PDFs.")
    p.add_argument("--build-iclr2026", action="store_true", help="build a stratified ICLR 2026 ML set (RL/MLLM/3D)")
    p.add_argument("--out", type=Path, required=True)
    p.add_argument("--pdfs", type=Path, required=True)
    p.add_argument("--count", type=int, default=60)
    p.add_argument("--test-frac", type=float, default=0.3)
    p.add_argument("--seed", type=int, default=42)
    p.add_argument("--decisions", type=Path, default=None, help="optional local copy of papercopilot iclr2026.json")
    p.add_argument("--as-of", default="2025-09-24")
    a = p.parse_args(argv)
    if not a.build_iclr2026:
        raise SystemExit("pass either LIST.json OUT_SET.json PDF_DIR or --build-iclr2026")
    build_iclr2026(a.out, a.pdfs, count=a.count, test_frac=a.test_frac, seed=a.seed, decisions_path=a.decisions, as_of=a.as_of)


if __name__ == "__main__":
    cli()
