"""A stand-in GitHub on 127.0.0.1 for tools/launcher_update_drill.py (the launcher's own test hook
OPENRECOMP_RELEASES_TEST; never OPENRECOMP_RELEASES_TEST_KEY: the files are really signed release files, so the
launcher's built-in key must accept them). Same answers as tests/release_fixtures.py FakeGitHub, files from disk.

usage: fake_github.py SPEC.json PORTFILE     (runs until killed; writes its base URL to PORTFILE)
SPEC: {"<owner/repo>": [{"tag": "v0.1.8", "prerelease": true, "body": "...", "files": {"<name>": "<path>"}}, ...]}
      releases oldest first.

It binds 127.0.0.1 only and answers only GET for the listed releases and files; it reads nothing else."""
import hashlib
import http.server
import json
import shutil
import sys
import urllib.parse
from pathlib import Path

# The public repository ids GitHub's storage redirect carries (the launcher only accepts its own repository's).
IDS = {"TheWishin/T5DROnline": "1423117739", "TheWishin/Tekken4Recomp": "1435747302",
       "TheWishin/OpenRecomp-FGC": "1439720330"}
files, releases = {}, {repo: [] for repo in IDS}


def sha256(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for block in iter(lambda: f.read(1 << 20), b""):
            h.update(block)
    return h.hexdigest()


class Handler(http.server.BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.0"

    def log_message(self, *args):
        pass

    def do_GET(self):
        path = urllib.parse.urlsplit(self.path).path
        print("GET", path, flush=True)
        for repo, listed in releases.items():
            if path == f"/repos/{repo}/releases/latest":
                stable = [r for r in listed if not r["draft"] and not r["prerelease"]]
                return self._json(stable[-1]) if stable else self._send(404, b"{}")
            if path == f"/repos/{repo}/releases":
                return self._json(list(reversed(listed)))
        if path in files:                                    # like github.com: a redirect to the storage host
            repo = "/".join(path.split("/")[1:3])
            tag, name = path.split("/")[-2:]
            self.send_response(302)
            self.send_header("Location", f"/storage/{IDS[repo]}/{tag}/{name}?k=1")
            self.end_headers()
            return None
        if path.startswith("/storage/") and path.count("/") == 4:
            _, _, rid, tag, name = path.split("/")
            repo = next((r for r, v in IDS.items() if v == rid), "")
            source = files.get(f"/{repo}/releases/download/{tag}/{name}")
            if source:
                self.send_response(200)
                self.send_header("Content-Type", "application/octet-stream")
                self.send_header("Content-Length", str(Path(source).stat().st_size))
                self.end_headers()
                try:
                    with open(source, "rb") as f:
                        shutil.copyfileobj(f, self.wfile, 1 << 20)
                except (ConnectionError, OSError):
                    pass                                     # the drill killed the downloading launcher on purpose
                return None
        return self._send(404, b"not found")

    def _json(self, data):
        self._send(200, json.dumps(data).encode("utf-8"), "application/json")

    def _send(self, code, body, kind="application/octet-stream"):
        self.send_response(code)
        self.send_header("Content-Type", kind)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)


def main(spec_path, port_path):
    spec = json.loads(Path(spec_path).read_text(encoding="utf-8"))
    server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    base = f"http://127.0.0.1:{server.server_address[1]}"
    for repo, listed in spec.items():
        if repo not in IDS:
            raise SystemExit("unknown repository in the spec: " + repo)
        for rel in listed:
            assets = []
            for name, source in rel["files"].items():
                path = f"/{repo}/releases/download/{rel['tag']}/{name}"
                files[path] = source
                assets.append(dict(name=name, size=Path(source).stat().st_size, state="uploaded",
                                   digest="sha256:" + sha256(source), browser_download_url=base + path))
            releases[repo].append(dict(tag_name=rel["tag"], name=rel["tag"], draft=False,
                                       prerelease=bool(rel.get("prerelease")), body=rel.get("body", ""),
                                       published_at="2026-11-12T12:00:00Z", assets=assets))
    Path(port_path).write_text(base, encoding="ascii")
    print("serving", base, {r: [x["tag_name"] for x in v] for r, v in releases.items() if v}, flush=True)
    server.serve_forever()


if __name__ == "__main__":
    if len(sys.argv) != 3:
        raise SystemExit(__doc__)
    main(sys.argv[1], sys.argv[2])
