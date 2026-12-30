// Reads the ordinary zip archive appended to Setup.exe (MIT): deflate (RFC 1951) and the zip directory, nothing
// else. Our own small code with no library behind it; tests/test_installer_zip.py runs it against zlib with real,
// random, cut off and damaged data. Every read and every write is bounded: damaged input gives false, never more.
//
// Accepted is only what tools/make_installer.py writes: one disk, no zip64, no encryption, stored or deflated
// files, one after the other without gaps, the directory behind them. What follows the archive is ignored (a
// signature of the program would be placed there).
#pragma once
#include <cstdint>
#include <cstring>
#include <string>
#include <vector>

namespace zip {

// ------------------------------------------------------------------------------------------------ deflate
struct Huffman {
    enum { FAST = 10 };
    uint16_t fast[1 << FAST];       // symbol << 4 | length, by the next FAST bits; 0: longer code or none
    uint16_t count[16];             // codes per length
    uint16_t symbol[288];           // symbols in code order

    // false: not a usable set of code lengths. An incomplete set is allowed for a single code only (as in zlib).
    bool build(const uint8_t *lengths, int n) {
        memset(fast, 0, sizeof fast);
        memset(count, 0, sizeof count);
        for (int i = 0; i < n; i++) count[lengths[i]]++;
        int left = 1, used = n - count[0];
        for (int len = 1; len < 16; len++) {
            left = (left << 1) - count[len];
            if (left < 0) return false;
        }
        if (left > 0 && !(used == 0 || (used == 1 && count[1] == 1))) return false;
        uint16_t offset[16], code[16];
        offset[1] = 0;
        code[0] = 0;
        count[0] = 0;
        unsigned next = 0;
        for (int len = 1; len < 16; len++) {
            next = (next + count[len - 1]) << 1;
            code[len] = (uint16_t)next;
            if (len < 15) offset[len + 1] = (uint16_t)(offset[len] + count[len]);
        }
        for (int i = 0; i < n; i++) {
            int len = lengths[i];
            if (!len) continue;
            symbol[offset[len]++] = (uint16_t)i;
            unsigned c = code[len]++;
            if (len > FAST) continue;
            unsigned reversed = 0;
            for (int b = 0; b < len; b++) reversed |= ((c >> b) & 1u) << (len - 1 - b);
            for (unsigned at = reversed; at < (1u << FAST); at += 1u << len) fast[at] = (uint16_t)(i << 4 | len);
        }
        return true;
    }
};

struct Bits {
    const uint8_t *in, *end;
    uint64_t hold = 0;
    unsigned have = 0;              // valid bits in hold; the bits above them are 0

    void fill() {                   // at least 56 bits, or everything that is left
        while (have <= 56 && in < end) {
            hold |= (uint64_t)*in++ << have;
            have += 8;
        }
    }
    bool take(unsigned n, unsigned &value) {        // n <= 16
        if (have < n) fill();
        if (have < n) return false;
        value = (unsigned)(hold & ((1u << n) - 1));
        hold >>= n;
        have -= n;
        return true;
    }
    int decode(const Huffman &h) {                  // -1: no such code, or the data ends
        if (have < 15) fill();
        unsigned entry = h.fast[hold & ((1u << Huffman::FAST) - 1)];
        if (entry) {
            unsigned len = entry & 15;
            if (len > have) return -1;
            hold >>= len;
            have -= len;
            return (int)(entry >> 4);
        }
        int code = 0, first = 0, index = 0;
        for (unsigned len = 1; len < 16 && len <= have; len++) {
            code |= (int)((hold >> (len - 1)) & 1);
            int n = h.count[len];
            if (code - n < first) {
                hold >>= len;
                have -= len;
                return h.symbol[index + (code - first)];
            }
            index += n;
            first = (first + n) << 1;
            code <<= 1;
        }
        return -1;
    }
};

// true only when the data is one whole deflate stream of exactly out_size bytes that uses up all of in.
inline bool inflate(const uint8_t *in, size_t in_size, uint8_t *out, size_t out_size) {
    static const uint16_t LENGTH[29] = {3, 4, 5, 6, 7, 8, 9, 10, 11, 13, 15, 17, 19, 23, 27, 31, 35, 43, 51, 59, 67,
                                        83, 99, 115, 131, 163, 195, 227, 258};
    static const uint8_t LENGTH_BITS[29] = {0, 0, 0, 0, 0, 0, 0, 0, 1, 1, 1, 1, 2, 2, 2, 2, 3, 3, 3, 3, 4, 4, 4, 4,
                                            5, 5, 5, 5, 0};
    static const uint16_t DISTANCE[30] = {1, 2, 3, 4, 5, 7, 9, 13, 17, 25, 33, 49, 65, 97, 129, 193, 257, 385, 513,
                                          769, 1025, 1537, 2049, 3073, 4097, 6145, 8193, 12289, 16385, 24577};
    static const uint8_t DISTANCE_BITS[30] = {0, 0, 0, 0, 1, 1, 2, 2, 3, 3, 4, 4, 5, 5, 6, 6, 7, 7, 8, 8, 9, 9, 10,
                                              10, 11, 11, 12, 12, 13, 13};
    static const uint8_t ORDER[19] = {16, 17, 18, 0, 8, 7, 9, 6, 10, 5, 11, 4, 12, 3, 13, 2, 14, 1, 15};
    Bits bits;
    bits.in = in;
    bits.end = in + in_size;
    size_t at = 0;
    std::vector<Huffman> tables(2);
    Huffman &literals = tables[0], &distances = tables[1];
    for (unsigned last = 0; !last;) {
        unsigned type = 0;
        if (!bits.take(1, last) || !bits.take(2, type)) return false;
        if (type == 0) {
            unsigned pad = 0, size = 0, check = 0;
            if (!bits.take(bits.have & 7, pad) || !bits.take(16, size) || !bits.take(16, check)) return false;
            if (size != (~check & 0xFFFFu)) return false;
            bits.in -= bits.have / 8;               // whole bytes not used yet go back
            bits.hold = 0;
            bits.have = 0;
            if ((size_t)(bits.end - bits.in) < size || out_size - at < size) return false;
            if (size) memcpy(out + at, bits.in, size);
            bits.in += size;
            at += size;
            continue;
        }
        if (type == 3) return false;
        uint8_t lengths[320] = {};
        if (type == 1) {
            for (int i = 0; i < 288; i++) lengths[i] = (uint8_t)(i < 144 ? 8 : i < 256 ? 9 : i < 280 ? 7 : 8);
            if (!literals.build(lengths, 288)) return false;
            memset(lengths, 5, 32);                 // 30 and 31 complete the code; they are refused below
            if (!distances.build(lengths, 32)) return false;
        } else {
            unsigned nlit = 0, ndist = 0, ncode = 0;
            if (!bits.take(5, nlit) || !bits.take(5, ndist) || !bits.take(4, ncode)) return false;
            nlit += 257;
            ndist += 1;
            ncode += 4;
            if (nlit > 286 || ndist > 30) return false;
            for (unsigned i = 0; i < ncode; i++) {
                unsigned v = 0;
                if (!bits.take(3, v)) return false;
                lengths[ORDER[i]] = (uint8_t)v;
            }
            if (!literals.build(lengths, 19)) return false;
            memset(lengths, 0, sizeof lengths);
            for (unsigned i = 0; i < nlit + ndist;) {
                int s = bits.decode(literals);
                if (s < 0) return false;
                if (s < 16) { lengths[i++] = (uint8_t)s; continue; }
                unsigned n = 0;
                uint8_t v = 0;
                if (s == 16) {
                    if (i == 0 || !bits.take(2, n)) return false;
                    v = lengths[i - 1];
                    n += 3;
                } else if (s == 17) {
                    if (!bits.take(3, n)) return false;
                    n += 3;
                } else {
                    if (!bits.take(7, n)) return false;
                    n += 11;
                }
                if (i + n > nlit + ndist) return false;
                while (n--) lengths[i++] = v;
            }
            if (lengths[256] == 0) return false;    // a block that could never end
            if (!literals.build(lengths, (int)nlit) || !distances.build(lengths + nlit, (int)ndist)) return false;
        }
        for (;;) {
            int s = bits.decode(literals);
            if (s < 0) return false;
            if (s < 256) {
                if (at == out_size) return false;
                out[at++] = (uint8_t)s;
                continue;
            }
            if (s == 256) break;
            s -= 257;
            unsigned extra = 0;
            if (s >= 29 || !bits.take(LENGTH_BITS[s], extra)) return false;
            size_t length = LENGTH[s] + extra;
            int d = bits.decode(distances);
            if (d < 0 || d >= 30 || !bits.take(DISTANCE_BITS[d], extra)) return false;
            size_t distance = DISTANCE[d] + (size_t)extra;
            if (distance > at || out_size - at < length) return false;
            if (distance >= length) {
                memcpy(out + at, out + at - distance, length);
            } else {
                for (size_t i = 0; i < length; i++) out[at + i] = out[at + i - distance];
            }
            at += length;
        }
    }
    return at == out_size && bits.in - bits.have / 8 == bits.end;
}

// ------------------------------------------------------------------------------------------------ the archive
struct File {
    std::string name;               // as in the archive: UTF-8, '/' separated
    uint64_t size = 0, stored = 0;
    uint16_t method = 0;            // 0 stored, 8 deflated
    const uint8_t *data = nullptr;
};

inline uint32_t get(const uint8_t *p, int n) {
    uint32_t v = 0;
    for (int i = n; i--;) v = v << 8 | p[i];
    return v;
}

// The files of the archive at the end of file[0..size). false: none there, damaged, or not one of ours.
inline bool list(const uint8_t *file, uint64_t size, std::vector<File> &files) {
    const uint32_t LOCAL = 0x04034b50, CENTRAL = 0x02014b50, END = 0x06054b50;
    const uint64_t SEARCH = 256 * 1024;             // room for a signature behind the archive
    files.clear();
    if (size < 22) return false;
    for (uint64_t at = size - 22, low = size > SEARCH ? size - SEARCH : 0;; at--) {
        const uint8_t *e = file + at;
        if (get(e, 4) == END && get(e + 4, 4) == 0 && get(e + 20, 2) == 0) {
            uint32_t count = get(e + 8, 2), length = get(e + 12, 4), start = get(e + 16, 4);
            if (count && count == get(e + 10, 2) && count < 0xFFFF && (uint64_t)start + length == at) {
                uint64_t pos = start, before = 0;
                for (uint32_t i = 0; i < count; i++) {
                    if (at - pos < 46) return false;
                    const uint8_t *c = file + pos;
                    uint32_t flags = get(c + 8, 2), name = get(c + 28, 2), more = get(c + 30, 2) + get(c + 32, 2);
                    File f;
                    f.method = (uint16_t)get(c + 10, 2);
                    f.stored = get(c + 20, 4);
                    f.size = get(c + 24, 4);
                    uint64_t local = get(c + 42, 4);
                    if (get(c, 4) != CENTRAL || at - pos - 46 < (uint64_t)name + more || (flags & ~0x0806u)
                        || (f.method != 0 && f.method != 8) || (f.method == 0 && f.stored != f.size)
                        || f.size == 0xFFFFFFFFu || f.stored == 0xFFFFFFFFu || !name) return false;
                    f.name.assign((const char *)c + 46, name);
                    pos += 46 + (uint64_t)name + more;
                    if ((i && local != before) || local > start || start - local < 30 + (uint64_t)name) return false;
                    const uint8_t *l = file + local;
                    uint64_t skip = 30 + (uint64_t)name + get(l + 28, 2);
                    if (get(l, 4) != LOCAL || get(l + 6, 2) != flags || get(l + 8, 2) != f.method
                        || get(l + 18, 4) != f.stored || get(l + 22, 4) != f.size || get(l + 26, 2) != name
                        || memcmp(l + 30, c + 46, name) != 0 || start - local < skip
                        || start - local - skip < f.stored) return false;
                    f.data = l + skip;
                    before = local + skip + f.stored;
                    files.push_back(f);
                }
                return pos == at && before == start;
            }
        }
        if (at == low) return false;
    }
}

inline bool unpack(const File &f, std::vector<uint8_t> &out) {
    if (f.method == 0) {
        out.assign(f.data, f.data + f.size);
        return true;
    }
    if (f.size / 1100 > f.stored) return false;     // more than deflate can do: never reserve memory for it
    out.resize((size_t)f.size);
    uint8_t none = 0;
    return inflate(f.data, (size_t)f.stored, out.empty() ? &none : out.data(), out.size());
}

}  // namespace zip
