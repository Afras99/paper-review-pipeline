"""Build a benchmark set from a short list: {paper_id, title, decision, as_of, zip, file}.
Reads single files out of large public zips by byte range, so nothing big is downloaded.
Usage: python3 -m paperpipe.fetch_set LIST.json OUT_SET.json PDF_DIR"""
import io, json, sys, time, urllib.request, zipfile
from pathlib import Path


class Remote(io.RawIOBase):
    def __init__(self, url):
        self.url, self.pos = url, 0
        with self.get("0-0") as r:
            self.size = int(r.headers["Content-Range"].split("/")[1])

    def get(self, span):
        for wait in (5, 20, 60, 120, 0):
            try:
                return urllib.request.urlopen(urllib.request.Request(self.url, headers={"Range": f"bytes={span}"}), timeout=120)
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


def main(list_file, out, pdfs):
    pdfs, zips, done = Path(pdfs), {}, []
    pdfs.mkdir(parents=True, exist_ok=True)
    for p in json.loads(Path(list_file).read_text()):
        z = zips.get(p["zip"]) or zipfile.ZipFile(io.BufferedReader(Remote(p["zip"]), 1 << 20))
        zips[p["zip"]] = z
        note = json.loads(z.read(p["file"][:-4] + ".json"))
        assert note["forum"] == p["paper_id"], p["paper_id"]
        pdf = pdfs / f"{p['paper_id']}.pdf"
        if not pdf.exists():
            pdf.write_bytes(z.read(p["file"]))
        reviews = [{k: x["review"].get(k, "") for k in ("strengths", "weaknesses", "questions", "rating")} for x in note["peer_discussion"] if x["review"].get("rating")]
        scores = [x["rating"] for x in reviews]
        done.append({**{k: v for k, v in p.items() if k not in ("zip", "file")}, "scores": scores, "avg_score": sum(scores) / len(scores), "human_reviews": reviews})
        print(p["paper_id"], pdf.stat().st_size, scores, flush=True)
    Path(out).write_text(json.dumps(done, indent=1, ensure_ascii=False))


if __name__ == "__main__":
    main(*sys.argv[1:4])
