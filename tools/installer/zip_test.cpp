// Test program for zip.h (tests/test_installer_zip.py compiles and runs it; never part of a release).
//   zip_test raw <cases> <results>   cases: u32 stored, u32 size, bytes ...; results: per case 0/1 and the bytes
//   zip_test zip <file> <results>    results: per file "name size" lines, then the bytes; exit 1 when refused
#include "zip.h"
#include <cstdio>
#include <chrono>

static std::vector<uint8_t> load(const char *path) {
    std::vector<uint8_t> data;
    FILE *f = nullptr;
    if (fopen_s(&f, path, "rb") || !f) return data;
    uint8_t part[65536];
    for (size_t n; (n = fread(part, 1, sizeof part, f)) != 0;) data.insert(data.end(), part, part + n);
    fclose(f);
    return data;
}

int main(int argc, char **argv) {
    if (argc != 4) return 2;
    std::vector<uint8_t> in = load(argv[2]);
    FILE *out = nullptr;
    if (fopen_s(&out, argv[3], "wb") || !out) return 2;
    int code = 0;
    if (argv[1][0] == 'r') {
        for (size_t at = 0; at + 8 <= in.size();) {
            zip::File f;
            f.method = 8;
            f.stored = zip::get(&in[at], 4);
            f.size = zip::get(&in[at + 4], 4);
            // A copy of its own on the heap: reading past its end is found by the address checker.
            std::vector<uint8_t> own(in.begin() + at + 8, in.begin() + at + 8 + (size_t)f.stored), bytes;
            f.data = own.data();
            at += 8 + (size_t)f.stored;
            bool ok = zip::unpack(f, bytes);
            fputc(ok ? 1 : 0, out);
            if (ok && !bytes.empty()) fwrite(bytes.data(), 1, bytes.size(), out);
        }
    } else {
        std::vector<zip::File> files;
        if (!zip::list(in.data(), in.size(), files)) code = 1;
        auto start = std::chrono::steady_clock::now();
        for (auto &f : files) {
            if (code) break;
            std::vector<uint8_t> bytes;
            if (!zip::unpack(f, bytes)) { code = 1; break; }
            fprintf(out, "%s %llu\n", f.name.c_str(), (unsigned long long)f.size);
            if (!bytes.empty()) fwrite(bytes.data(), 1, bytes.size(), out);
        }
        printf("%zu files, %.2f s\n", files.size(), std::chrono::duration<double>(std::chrono::steady_clock::now() - start).count());
    }
    fclose(out);
    return code;
}
