"""tools/installer/zip.h, the zip reader inside Setup.exe, against Python's zlib and zipfile.

Compiles tools/installer/zip_test.cpp with the MSVC address checker: set OPENRECOMP_SETUP_BUILD_TEST=1.
"""
import io
import os
from pathlib import Path
import random
import shutil
import struct
import subprocess
import sys
import tempfile
import unittest
import zipfile
import zlib

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "tools"))
import make_installer as mi  # noqa: E402


def deflate(data, level=9, strategy=zlib.Z_DEFAULT_STRATEGY, flush_every=0):
    z = zlib.compressobj(level, zlib.DEFLATED, -15, 9, strategy)
    if not flush_every:
        return z.compress(data) + z.flush()
    out = b""
    for at in range(0, len(data), flush_every):
        out += z.compress(data[at:at + flush_every]) + z.flush(zlib.Z_FULL_FLUSH)
    return out + z.flush()


def reference(raw, size):
    """What zlib says: the bytes when raw is one whole stream of exactly size bytes, else None."""
    z = zlib.decompressobj(-15)
    try:
        out = z.decompress(raw, size + 1)
        if not z.eof and len(out) <= size:
            out += z.decompress(z.unconsumed_tail, 1)
    except zlib.error:
        return None
    return out if z.eof and not z.unused_data and len(out) == size else None


@unittest.skipUnless(os.environ.get("OPENRECOMP_SETUP_BUILD_TEST") == "1", "set OPENRECOMP_SETUP_BUILD_TEST=1")
class ZipTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        temp = tempfile.TemporaryDirectory()
        cls.addClassCleanup(temp.cleanup)
        cls.work = Path(temp.name)
        cls.program = cls.work / "zip_test.exe"
        source = ROOT / "tools" / "installer" / "zip_test.cpp"
        built = subprocess.run(f'call "{mi.vcvars()}" >nul && cl.exe /nologo /O2 /MT /W4 /WX /EHsc /std:c++17 /utf-8 '
                               f'/wd5072 /fsanitize=address "{source}" /Fo"{cls.work / "z.obj"}" /Fe"{cls.program}"',
                               shell=True, capture_output=True, text=True, errors="replace")
        for dll in (mi.vcvars().parents[2] / "Tools" / "MSVC").glob("*/bin/Hostx64/x64/clang_rt.asan_dynamic-x86_64.dll"):
            shutil.copy2(dll, cls.work)
        if not cls.program.is_file():
            raise AssertionError(built.stdout + built.stderr)

    def raw(self, cases):
        """[bytes or None] of zip.h for [(raw deflate data, size)]."""
        (self.work / "in").write_bytes(b"".join(struct.pack("<II", len(raw), size) + raw for raw, size in cases))
        run = subprocess.run([str(self.program), "raw", str(self.work / "in"), str(self.work / "out")],
                             capture_output=True, text=True, errors="replace", timeout=300)
        self.assertEqual(run.returncode, 0, run.stderr[:2000])
        out, at, results = (self.work / "out").read_bytes(), 0, []
        for _raw, size in cases:
            ok = out[at]
            results.append(out[at + 1:at + 1 + size] if ok else None)
            at += 1 + (size if ok else 0)
        self.assertEqual(at, len(out))
        return results

    def samples(self):
        rng = random.Random(12)
        text = (ROOT / "tools" / "installer" / "setup.cpp").read_bytes()
        return [b"", b"a", b"a" * 70_000, text, rng.randbytes(150_000), bytes(rng.choices(b"abcd", k=60_000)),
                bytes(rng.choices(range(256), weights=[2.0 ** -(i / 9) for i in range(256)], k=80_000)),
                Path(sys.executable).read_bytes()[:400_000], text[:33_000] + rng.randbytes(32_000) + text[:33_000]]

    def test_whole_streams(self):
        cases, want = [], []
        for data in self.samples():
            for level in (0, 1, 6, 9):
                cases.append((deflate(data, level), len(data)))
            for strategy in (zlib.Z_FIXED, zlib.Z_HUFFMAN_ONLY, zlib.Z_RLE):
                cases.append((deflate(data, 9, strategy), len(data)))
            cases.append((deflate(data, 9, flush_every=5000), len(data)))
            want += [data] * 8
        got = self.raw(cases)
        self.assertEqual([i for i, (a, b) in enumerate(zip(got, want)) if a != b], [])

    def test_wrong_size_cut_off_or_longer(self):
        cases = []
        for data in self.samples()[1:7]:
            raw = deflate(data)
            cases += [(raw, len(data) + 1), (raw, len(data) - 1), (raw[:-1], len(data)), (raw[:len(raw) // 2], len(data)),
                      (raw + b"\0", len(data)), (b"", len(data)), (raw, 0)]
        self.assertEqual([i for i, r in enumerate(self.raw(cases)) if r is not None], [])

    def test_random_damage_is_judged_like_zlib(self):
        rng = random.Random(34)
        cases = []
        small = [s[:rng.randrange(1, 3000)] for s in self.samples()[1:] for _ in range(12)]
        for data in small:
            for strategy in (zlib.Z_DEFAULT_STRATEGY, zlib.Z_FIXED):
                raw = deflate(data, 9, strategy)
                for _ in range(120):
                    bad = bytearray(raw)
                    for _ in range(rng.choice((1, 1, 2, 5))):
                        # mostly near the start: the code tables are there
                        at = rng.randrange(min(len(bad), 90)) if rng.random() < 0.7 else rng.randrange(len(bad))
                        bad[at] ^= 1 << rng.randrange(8)
                    cases.append((bytes(bad), len(data)))
        for _ in range(4000):
            cases.append((rng.randbytes(rng.randrange(1, 120)), rng.randrange(0, 300)))
        want = [reference(raw, size) for raw, size in cases]
        got = self.raw(cases)
        self.assertGreater(sum(w is not None for w in want), 50)         # some damage still is a valid stream
        self.assertEqual([i for i, (a, b) in enumerate(zip(got, want)) if a != b][:10], [])

    def test_archives(self):
        files = [("a.txt", b"hello " * 500), ("d/ä.bin", os.urandom(3000)), ("e", b"")]
        data = io.BytesIO(b"")
        data.write(b"MZ" + os.urandom(777))
        with zipfile.ZipFile(data, "w", zipfile.ZIP_DEFLATED) as z:
            for name, content in files:
                z.writestr(name, content)
        good = data.getvalue()

        def run(blob):
            (self.work / "z").write_bytes(blob)
            code = subprocess.run([str(self.program), "zip", str(self.work / "z"), str(self.work / "out")],
                                  capture_output=True, timeout=120).returncode
            return code, (self.work / "out").read_bytes()
        want = b"".join(f"{n} {len(d)}\n".encode() + d for n, d in files)
        self.assertEqual(run(good), (0, want))
        self.assertEqual(run(good + os.urandom(9000)), (0, want))         # a signature behind the archive
        for bad in (b"", good[:-1], good[:-22], good[:400], good[1:], b"x" + good):
            self.assertEqual(run(bad)[0], 1)
        with zipfile.ZipFile(io.BytesIO(good)) as z:
            directory = z.start_dir
        rng = random.Random(56)
        for _ in range(60):                 # damage in the directory: refused or still inside the file, never a crash
            bad = bytearray(good)
            bad[rng.randrange(directory, len(bad))] = rng.randrange(256)
            self.assertIn(run(bytes(bad))[0], (0, 1))


if __name__ == "__main__":
    unittest.main()
