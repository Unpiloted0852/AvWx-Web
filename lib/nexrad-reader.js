// Reads weather radar files in the page: from NOAA, Level 3 super-resolution base reflectivity
// (product N0B) and the live Level 2 stream; from the European radars, ODIM_H5 scans. Written from
// NOAA's published format documents (RDA/RPG ICD 2620002, RPG/Class 1 User ICD 2620001),
// EUMETNET's ODIM_H5 description, and the bzip2, zlib and HDF5 formats.
//
// All kinds are put on the same grid: 720 half-degree wedges by 1840 gates of 250 m, one byte
// each. 0 and 1 mean nothing measured; otherwise the echo is (value - 2) / 2 - 32 dBZ.
var nexradLibrary = () => {
    const AZIMUTHS = 720, GATES = 1840, GATE_KM = 0.25;

    // --- bzip2 ---
    // Unpacks the bzip2 stream at the start of "input"
    function bunzip2(input) {
        // The next bits wait at the top end of "hold"
        let at = 0, hold = 0, held = 0;
        const fill = () => {
            while (held <= 24) { hold |= (at < input.length ? input[at] : 0) << (24 - held); at++; held += 8; }
            if (at > input.length + 8) throw new Error('bzip2: data ends early');
        };
        const bits = n => {
            if (held < n) fill();
            const v = hold >>> (32 - n);
            hold <<= n; held -= n;
            return v;
        };
        if (bits(8) !== 66 || bits(8) !== 90 || bits(8) !== 104) throw new Error('bzip2: not a bzip2 stream');
        const blockMax = (bits(8) - 48) * 100000;
        if (!(blockMax >= 100000 && blockMax <= 900000)) throw new Error('bzip2: bad block size');
        const tt = new Uint32Array(blockMax);
        let out = new Uint8Array(Math.max(65536, input.length * 8)), size = 0;

        for (;;) {
            const magic = [bits(16), bits(16), bits(16)];
            bits(16); bits(16); // checksum
            if (magic[0] === 0x1772) break; // end of stream
            if (magic[0] !== 0x3141 || magic[1] !== 0x5926 || magic[2] !== 0x5359) throw new Error('bzip2: bad block');
            if (bits(1)) throw new Error('bzip2: randomised block');
            const origin = (bits(12) << 12) | bits(12);

            const groups = bits(16), symbols = [];
            for (let i = 0; i < 16; i++) {
                if (!(groups & (0x8000 >> i))) continue;
                const used = bits(16);
                for (let j = 0; j < 16; j++) if (used & (0x8000 >> j)) symbols.push(i * 16 + j);
            }
            const alphabet = symbols.length + 2;
            const tableCount = bits(3), selectorCount = bits(15);
            if (tableCount < 2 || tableCount > 6 || !selectorCount) throw new Error('bzip2: bad tables');
            const order = [0, 1, 2, 3, 4, 5], selectors = new Uint8Array(selectorCount);
            for (let i = 0; i < selectorCount; i++) {
                let j = 0;
                while (bits(1)) if (++j >= tableCount) throw new Error('bzip2: bad selector');
                const t = order.splice(j, 1)[0];
                order.unshift(t);
                selectors[i] = t;
            }
            const tables = [];
            for (let t = 0; t < tableCount; t++) {
                const lengths = [];
                let len = bits(5);
                for (let i = 0; i < alphabet; i++) {
                    while (bits(1)) len += bits(1) ? -1 : 1;
                    if (len < 1 || len > 20) throw new Error('bzip2: bad code length');
                    lengths.push(len);
                }
                // Canonical Huffman code: per length, the first code and where its symbols start
                const count = new Int32Array(22), first = new Int32Array(22), start = new Int32Array(22);
                lengths.forEach(l => count[l]++);
                for (let l = 1, code = 0, index = 0; l <= 20; l++) {
                    first[l] = code; start[l] = index;
                    code = (code + count[l]) << 1;
                    index += count[l];
                }
                const next = start.slice(), sorted = new Uint16Array(alphabet);
                lengths.forEach((l, i) => { sorted[next[l]++] = i; });
                // Codes of up to 10 bits are looked up in one go
                const quick = new Uint16Array(1024);
                for (let l = 1; l <= 10; l++) {
                    for (let k = 0; k < count[l]; k++) {
                        const at10 = (first[l] + k) << (10 - l);
                        quick.fill(sorted[start[l] + k] << 4 | l, at10, at10 + (1 << (10 - l)));
                    }
                }
                tables.push({ count, first, start, sorted, quick });
            }

            // Huffman, run lengths and move-to-front
            const mtf = Uint8Array.from(symbols), counts = new Int32Array(256), endOfBlock = alphabet - 1;
            let n = 0, group = 0, left = 0, table = null, run = 0, runBit = 1;
            for (;;) {
                if (!left) {
                    if (group >= selectorCount) throw new Error('bzip2: out of selectors');
                    table = tables[selectors[group++]];
                    left = 50;
                }
                left--;
                if (held < 20) fill();
                let symbol = table.quick[hold >>> 22];
                if (symbol) {
                    const len = symbol & 15;
                    symbol >>= 4;
                    hold <<= len; held -= len;
                } else {
                    let len = 10, offset;
                    do {
                        if (++len > 20) throw new Error('bzip2: bad code');
                        offset = (hold >>> (32 - len)) - table.first[len];
                    } while (offset < 0 || offset >= table.count[len]);
                    hold <<= len; held -= len;
                    symbol = table.sorted[table.start[len] + offset];
                }
                if (symbol < 2) { run += runBit << symbol; runBit <<= 1; continue; }
                if (run) {
                    if (n + run > blockMax) throw new Error('bzip2: block too long');
                    tt.fill(mtf[0], n, n + run);
                    counts[mtf[0]] += run;
                    n += run; run = 0; runBit = 1;
                }
                if (symbol === endOfBlock) break;
                const byte = mtf[symbol - 1];
                for (let i = symbol - 1; i > 0; i--) mtf[i] = mtf[i - 1];
                mtf[0] = byte;
                if (n >= blockMax) throw new Error('bzip2: block too long');
                tt[n++] = byte;
                counts[byte]++;
            }
            if (origin >= n) throw new Error('bzip2: bad origin');

            // Undo the Burrows-Wheeler transform, then the first run-length step
            for (let i = 0, sum = 0; i < 256; i++) { const c = counts[i]; counts[i] = sum; sum += c; }
            for (let i = 0; i < n; i++) tt[counts[tt[i] & 255]++] |= i << 8;
            let pos = tt[origin] >>> 8, repeat = 0, last = -1;
            for (let i = 0; i < n; i++) {
                const entry = tt[pos], byte = entry & 255;
                pos = entry >>> 8;
                if (size + 256 > out.length) { const bigger = new Uint8Array(out.length * 2); bigger.set(out); out = bigger; }
                if (repeat === 4) { out.fill(last, size, size + byte); size += byte; repeat = 0; last = -1; continue; }
                repeat = byte === last ? repeat + 1 : 1;
                last = byte;
                out[size++] = byte;
            }
        }
        return out.subarray(0, size);
    }

    const view = bytes => new DataView(bytes.buffer, bytes.byteOffset, bytes.byteLength);
    const dayTime = (day, ms) => (day - 1) * 86400000 + ms; // days are counted from 1 = 1 January 1970

    function emptyGrid() { return new Uint8Array(AZIMUTHS * GATES); }

    // Puts one radial into the grid, over every half-degree wedge whose middle it covers
    function putRadial(grid, start, width, gates) {
        const from = Math.ceil(start * 2 - 0.5 - 1e-6), to = Math.ceil((start + width) * 2 - 0.5 - 1e-6);
        for (let i = from; i < to; i++) grid.set(gates, (((i % AZIMUTHS) + AZIMUTHS) % AZIMUTHS) * GATES);
        return [from, to];
    }

    // Rounded angles can leave a single wedge without a radial: repeat its neighbour
    function fillGaps(grid, filled) {
        for (let i = 0; i < AZIMUTHS; i++) {
            const before = (i + AZIMUTHS - 1) % AZIMUTHS;
            if (!filled[i] && filled[before]) grid.copyWithin(i * GATES, before * GATES, (before + 1) * GATES);
        }
    }

    // --- Level 3, product 153 ---
    function level3(bytes) {
        const v = view(bytes);
        let at = -1;
        for (let i = 0; i < 80 && i + 120 < bytes.length; i++) {
            if (v.getInt16(i) === 153 && v.getInt16(i + 18) === -1 && v.getInt16(i + 30) === 153) { at = i; break; }
        }
        if (at < 0) throw new Error('not a super-resolution reflectivity file');
        const half = n => at + (n - 1) * 2; // the format document counts in half-words from 1
        const low = v.getInt16(half(31)) / 10, step = v.getInt16(half(32)) / 10;
        let block = bytes.subarray(at + 120);
        if (v.getInt16(half(51)) === 1) block = bunzip2(block);
        const b = view(block);
        let p = 16; // past the symbology and layer headers
        if (b.getInt16(0) !== -1 || b.getInt16(p) !== 16) throw new Error('unexpected radar data packet');
        const firstBin = b.getInt16(p + 2), bins = b.getInt16(p + 4), radials = b.getInt16(p + 12);
        p += 14;
        const same = low === -32 && step === 0.5;
        const convert = new Uint8Array(256);
        for (let i = 2; i < 256; i++) convert[i] = same ? i : Math.max(0, Math.min(255, Math.round((low + (i - 2) * step + 32) * 2) + 2));
        const grid = emptyGrid(), filled = new Uint8Array(AZIMUTHS), gates = new Uint8Array(GATES);
        for (let r = 0; r < radials; r++) {
            const length = b.getUint16(p), start = b.getInt16(p + 2) / 10, width = b.getInt16(p + 4) / 10;
            p += 6;
            gates.fill(0);
            for (let i = 0; i < bins && i < length && i + firstBin < GATES; i++) gates[i + firstBin] = convert[block[p + i]];
            const [from, to] = putRadial(grid, start, width, gates);
            for (let i = from; i < to; i++) filled[((i % AZIMUTHS) + AZIMUTHS) % AZIMUTHS] = 1;
            p += length;
        }
        fillGaps(grid, filled);
        return {
            grid, radials,
            time: dayTime(v.getUint16(half(21)), v.getUint32(half(22)) * 1000),
            elevation: v.getInt16(half(30)) / 10,
            lat: v.getInt32(half(11)) / 1000, lon: v.getInt32(half(13)) / 1000
        };
    }

    // --- Level 2, live pieces ---
    // The records of one piece of a volume, unpacked. Each has its length in front.
    function records(bytes) {
        const v = view(bytes), out = [];
        let at = bytes[0] === 65 && bytes[1] === 82 ? 24 : 0; // "AR2V...": a volume's first piece has a title
        while (at + 4 < bytes.length) {
            const length = Math.abs(v.getInt32(at));
            if (!length || at + 4 + length > bytes.length) break;
            out.push(bunzip2(bytes.subarray(at + 4, at + 4 + length)));
            at += 4 + length;
        }
        return out;
    }

    function* messages(record) {
        const v = view(record);
        let at = 0;
        while (at + 28 <= record.length) {
            const type = record[at + 15], size = v.getUint16(at + 12) * 2;
            yield { type, body: at + 28, v };
            at += type === 31 ? 12 + size : 2432;
        }
    }

    // One piece of a volume: its reflectivity radials, and the scan plan if it is the first piece
    function level2(bytes) {
        const radials = [];
        let plan = null;
        for (const record of records(bytes)) {
            for (const { type, body, v } of messages(record)) {
                if (type === 5 && !plan) {
                    const cuts = v.getUint16(body + 6);
                    if (!cuts || cuts > 40) continue;
                    plan = [];
                    for (let i = 0; i < cuts; i++) {
                        const c = body + 22 + i * 46;
                        plan.push({ elevation: v.getUint16(c) * 180 / 32768, surveillance: record[c + 3] === 1, half: !!(record[c + 4] & 1) });
                    }
                } else if (type === 31) {
                    const blocks = v.getUint16(body + 30);
                    const radial = {
                        time: dayTime(v.getUint16(body + 8), v.getUint32(body + 4)),
                        azimuth: v.getFloat32(body + 12), width: record[body + 20] === 1 ? 0.5 : 1,
                        cut: record[body + 22], elevation: v.getFloat32(body + 24), doppler: false, gates: null
                    };
                    for (let i = 0; i < blocks && i < 10; i++) {
                        const m = body + v.getUint32(body + 32 + i * 4);
                        if (m === body || m + 28 > record.length) continue;
                        const name = String.fromCharCode(record[m + 1], record[m + 2], record[m + 3]);
                        if (name === 'VEL') radial.doppler = true;
                        if (name !== 'REF' || record[m + 19] !== 8) continue;
                        const count = v.getUint16(m + 8), first = v.getUint16(m + 10) / 1000, spacing = v.getUint16(m + 12) / 1000;
                        const scale = v.getFloat32(m + 20), offset = v.getFloat32(m + 24);
                        const gates = new Uint8Array(GATES), each = Math.max(1, Math.round(spacing / GATE_KM));
                        const from = Math.round((first - spacing / 2) / GATE_KM);
                        for (let g = 0; g < count; g++) {
                            const raw = record[m + 28 + g];
                            if (raw < 2) continue;
                            const value = scale === 2 && offset === 66 ? raw : Math.max(2, Math.min(255, Math.round(((raw - offset) / scale + 32) * 2) + 2));
                            for (let k = 0; k < each; k++) { const j = from + g * each + k; if (j >= 0 && j < GATES) gates[j] = value; }
                        }
                        radial.gates = gates;
                    }
                    radials.push(radial);
                }
            }
        }
        return { radials, plan };
    }

    // Which numbered pieces of a volume hold the lowest tilt's rain picture. Piece 1 is the
    // introduction; after it every tilt takes 6 pieces at half-degree steps, else 3.
    function lowestPieces(plan) {
        const low = Math.min(...plan.map(c => c.elevation)) + 0.15, wanted = [];
        let piece = 2;
        plan.forEach(c => {
            const pieces = c.half ? 6 : 3;
            if (c.surveillance && c.elevation <= low) for (let i = 0; i < pieces; i++) wanted.push(piece + i);
            piece += pieces;
        });
        return { wanted: new Set(wanted), low, last: piece - 1 };
    }

    // --- HDF5, as far as the European radar files use it ---
    // zlib data, unpacked. "expected" is the size it should have
    const LENGTHS = [3, 4, 5, 6, 7, 8, 9, 10, 11, 13, 15, 17, 19, 23, 27, 31, 35, 43, 51, 59, 67, 83, 99, 115, 131, 163, 195, 227, 258];
    const DISTANCES = [1, 2, 3, 4, 5, 7, 9, 13, 17, 25, 33, 49, 65, 97, 129, 193, 257, 385, 513, 769, 1025, 1537, 2049, 3073, 4097, 6145, 8193, 12289, 16385, 24577];
    function inflate(input, expected) {
        const out = new Uint8Array(expected);
        let at = 2, hold = 0, held = 0, size = 0; // after the two-byte zlib title
        const bits = n => {
            while (held < n) {
                if (at >= input.length + 4) throw new Error('zlib: data ends early');
                hold |= (input[at++] || 0) << held; held += 8;
            }
            const v = hold & ((1 << n) - 1);
            hold >>>= n; held -= n;
            return v;
        };
        const codes = lengths => {
            const count = new Uint16Array(16), next = new Uint16Array(16), sorted = new Uint16Array(lengths.length);
            for (const l of lengths) count[l]++;
            count[0] = 0;
            for (let l = 1; l < 16; l++) next[l] = next[l - 1] + count[l - 1];
            lengths.forEach((l, i) => { if (l) sorted[next[l]++] = i; });
            return { count, sorted };
        };
        const symbol = table => {
            let code = 0, first = 0, index = 0;
            for (let l = 1; l < 16; l++) {
                if (!held) { if (at >= input.length + 4) throw new Error('zlib: data ends early'); hold = input[at++] || 0; held = 8; }
                code |= hold & 1; hold >>>= 1; held--;
                const n = table.count[l];
                if (code - first < n) return table.sorted[index + code - first];
                index += n; first = (first + n) << 1; code <<= 1;
            }
            throw new Error('zlib: bad code');
        };
        const need = n => { if (size + n > expected) throw new Error('zlib: more data than expected'); };
        let last;
        do {
            last = bits(1);
            const kind = bits(2);
            if (kind === 0) {
                at -= held >> 3; hold = 0; held = 0;
                const n = input[at] | input[at + 1] << 8;
                at += 4;
                need(n);
                out.set(input.subarray(at, at + n), size);
                size += n; at += n;
                continue;
            }
            let literals, distances;
            if (kind === 1) {
                literals = codes(Array.from({ length: 288 }, (_, i) => i < 144 ? 8 : i < 256 ? 9 : i < 280 ? 7 : 8));
                distances = codes(new Array(30).fill(5));
            } else if (kind === 2) {
                const nl = bits(5) + 257, nd = bits(5) + 1, nc = bits(4) + 4, short = new Array(19).fill(0), lengths = [];
                for (let i = 0; i < nc; i++) short[[16, 17, 18, 0, 8, 7, 9, 6, 10, 5, 11, 4, 12, 3, 13, 2, 14, 1, 15][i]] = bits(3);
                const table = codes(short);
                while (lengths.length < nl + nd) {
                    const s = symbol(table);
                    if (s < 16) { lengths.push(s); continue; }
                    const value = s === 16 ? lengths[lengths.length - 1] : 0;
                    for (let n = s === 16 ? 3 + bits(2) : s === 17 ? 3 + bits(3) : 11 + bits(7); n > 0; n--) lengths.push(value);
                }
                literals = codes(lengths.slice(0, nl)); distances = codes(lengths.slice(nl, nl + nd));
            } else throw new Error('zlib: bad block');
            for (;;) {
                const s = symbol(literals);
                if (s < 256) { need(1); out[size++] = s; continue; }
                if (s === 256) break;
                const n = LENGTHS[s - 257] + (s === 285 || s < 265 ? 0 : bits((s - 261) >> 2));
                const d = symbol(distances), back = DISTANCES[d] + (d < 4 ? 0 : bits((d - 2) >> 1));
                need(n);
                if (back > size) throw new Error('zlib: bad distance');
                for (let i = 0; i < n; i++, size++) out[size] = out[size - back];
            }
        } while (!last);
        return out;
    }

    // An open file: list(address) names a group's members, attributes(address) and data(address)
    // read what hangs on an object
    function hdf5(bytes) {
        const v = view(bytes), text = (at, n) => String.fromCharCode(...bytes.subarray(at, at + n)).replace(/\0[^]*$/, '');
        if (text(1, 3) !== 'HDF' || bytes[8] > 1) throw new Error('not a radar file of the expected kind');
        const O = bytes[13], L = bytes[14];
        const number = (at, n) => n === 8 ? v.getUint32(at, true) + v.getUint32(at + 4, true) * 4294967296 : n === 4 ? v.getUint32(at, true) : v.getUint16(at, true);
        const root = number(24 + (bytes[8] === 1 ? 4 : 0) + 4 * O + O, O);

        // The messages an object's header is made of, as [type, start, length]
        function header(address) {
            const out = [], parts = [], second = text(address, 4) === 'OHDR';
            let flags = 0;
            if (second) {
                flags = bytes[address + 5];
                const at = address + 6 + (flags & 32 ? 16 : 0) + (flags & 16 ? 4 : 0), n = 1 << (flags & 3);
                parts.push([at + n, n === 1 ? bytes[at] : number(at, n)]);
            } else parts.push([address + 16, number(address + 8, 4)]);
            while (parts.length && out.length < 5000) {
                let [at, left] = parts.shift();
                const title = second ? (flags & 4 ? 6 : 4) : 8;
                while (left >= title) {
                    const type = second ? bytes[at] : number(at, 2), n = number(at + (second ? 1 : 2), 2), body = at + title;
                    if (type === 16) {
                        const to = number(body, O), length = number(body + O, L);
                        parts.push(second ? [to + 4, length - 8] : [to, length]);
                    } else if (type) out.push([type, body, n]);
                    at = body + n; left -= title + n;
                }
            }
            return out;
        }

        function list(address) {
            const found = new Map();
            for (const [type, at] of header(address)) {
                if (type === 17) {
                    const names = number(number(at + O, O) + 8 + 2 * L, O);
                    const visit = node => {
                        if (text(node, 4) === 'SNOD') {
                            for (let i = 0, p = node + 8; i < number(node + 6, 2); i++, p += 2 * O + 24) found.set(text(names + number(p, O), 64), number(p + O, O));
                        } else for (let i = 0, p = node + 8 + 2 * O + L; i < number(node + 6, 2); i++, p += O + L) visit(number(p, O));
                    };
                    visit(number(at, O));
                } else if (type === 6) {
                    const flags = bytes[at + 1];
                    let p = at + 2;
                    if (flags & 8) { if (bytes[p]) continue; p++; }
                    if (flags & 4) p += 8;
                    if (flags & 16) p++;
                    const w = 1 << (flags & 3), n = w === 1 ? bytes[p] : number(p, w);
                    found.set(text(p + w, n), number(p + w + n, O));
                }
            }
            return found;
        }

        const typeOf = at => ({ kind: bytes[at] & 15, little: !(bytes[at + 1] & 1), signed: !!(bytes[at + 1] & 8), size: number(at + 4, 4) });
        function shapeOf(at) {
            const dims = [];
            for (let i = 0, p = at + (bytes[at] === 1 ? 8 : 4); i < bytes[at + 1]; i++, p += L) dims.push(number(p, L));
            return dims;
        }
        // A function that gives element i of an array of numbers of this type
        function reader(type, d) {
            const { size, little, signed } = type;
            if (type.kind === 1) return size === 8 ? i => d.getFloat64(i * 8, little) : i => d.getFloat32(i * 4, little);
            if (type.kind !== 0) return null;
            if (size === 1) return signed ? i => d.getInt8(i) : i => d.getUint8(i);
            if (size === 2) return signed ? i => d.getInt16(i * 2, little) : i => d.getUint16(i * 2, little);
            if (size === 4) return signed ? i => d.getInt32(i * 4, little) : i => d.getUint32(i * 4, little);
            return i => { const a = d.getUint32(i * 8, little), b = d.getUint32(i * 8 + 4, little); return little ? a + b * 4294967296 : b + a * 4294967296; };
        }

        function attributes(address) {
            const out = {};
            for (const [type, at] of header(address)) {
                if (type !== 12) continue;
                const version = bytes[at], pad = n => version === 1 ? (n + 7) & ~7 : n;
                const n1 = number(at + 2, 2), n2 = number(at + 4, 2), n3 = number(at + 6, 2);
                if (version > 1 && bytes[at + 1] & 3) continue;
                let p = at + 8 + (version === 3 ? 1 : 0);
                const name = text(p, n1), t = typeOf(p + pad(n1)), dims = shapeOf(p + pad(n1) + pad(n2));
                p += pad(n1) + pad(n2) + pad(n3);
                const count = dims.reduce((a, b) => a * b, 1);
                if (t.kind === 3) out[name] = text(p, t.size);
                else {
                    const read = reader(t, new DataView(bytes.buffer, bytes.byteOffset + p));
                    if (!read) continue;
                    out[name] = count === 1 ? read(0) : Array.from({ length: count }, (_, i) => read(i));
                }
            }
            return out;
        }

        // A table of numbers: its shape, and a function for its elements
        function data(address) {
            let type, dims, layout, filters = [];
            for (const [kind, at] of header(address)) {
                if (kind === 1) dims = shapeOf(at);
                if (kind === 3) type = typeOf(at);
                if (kind === 8) layout = at;
                if (kind === 11) {
                    for (let i = 0, p = at + (bytes[at] === 1 ? 8 : 2); i < bytes[at + 1]; i++) {
                        const id = number(p, 2), named = bytes[at] === 1 || id >= 256;
                        const nameLength = named ? number(p + 2, 2) : 0;
                        if (named) p += 2;
                        const values = number(p + 4, 2);
                        p += 6 + (bytes[at] === 1 ? (nameLength + 7) & ~7 : nameLength) + values * 4 + (bytes[at] === 1 && values & 1 ? 4 : 0);
                        filters.push(id);
                    }
                }
            }
            const each = type.size, whole = dims.reduce((a, b) => a * b, 1) * each;
            let raw;
            let kind, body, sizes;
            if (bytes[layout] === 3) {
                kind = bytes[layout + 1];
                body = layout + 2;
                if (kind === 2) sizes = [bytes[layout + 2], layout + 3 + O, number(layout + 3, O)];
            } else if (bytes[layout] < 3) {
                kind = bytes[layout + 2];
                body = layout + 8;
                if (kind === 2) sizes = [bytes[layout + 1], layout + 8 + O, number(layout + 8, O)];
            } else throw new Error('HDF5: unknown data layout');
            if (kind === 1) raw = bytes.slice(number(body, O), number(body, O) + whole);
            else if (kind === 0) raw = bytes.slice(body + 2, body + 2 + whole);
            else {
                raw = new Uint8Array(whole);
                const [rank, at, tree] = sizes, chunk = [];
                for (let i = 0; i < rank - 1; i++) chunk.push(number(at + i * 4, 4));
                if (dims.length !== 2 || rank !== 3) throw new Error('HDF5: unexpected table shape');
                const chunkBytes = chunk[0] * chunk[1] * each;
                const visit = node => {
                    const deep = bytes[node + 5], key = 8 + 8 * rank;
                    for (let i = 0, p = node + 8 + 2 * O; i < number(node + 6, 2); i++, p += key + O) {
                        const child = number(p + key, O);
                        if (deep) { visit(child); continue; }
                        let piece = bytes.subarray(child, child + number(p, 4));
                        const skip = number(p + 4, 4), row = number(p + 8, 8), column = number(p + 16, 8);
                        for (let f = filters.length - 1; f >= 0; f--) {
                            if (skip >> f & 1) continue;
                            if (filters[f] === 1) piece = inflate(piece, chunkBytes);
                            else if (filters[f] === 2) {
                                const plain = new Uint8Array(piece.length), n = Math.floor(piece.length / each);
                                for (let b = 0; b < each; b++) for (let j = 0; j < n; j++) plain[j * each + b] = piece[b * n + j];
                                piece = plain;
                            } else if (filters[f] === 3) piece = piece.subarray(0, piece.length - 4);
                            else throw new Error('HDF5: unknown packing');
                        }
                        const width = Math.min(chunk[1], dims[1] - column) * each;
                        for (let r = 0; r < chunk[0] && row + r < dims[0]; r++) raw.set(piece.subarray(r * chunk[1] * each, r * chunk[1] * each + width), ((row + r) * dims[1] + column) * each);
                    }
                };
                if (tree !== (O === 4 ? 4294967295 : 18446744073709551615)) visit(tree);
            }
            return { dims, read: reader(type, view(raw)) };
        }
        return { root, list, attributes, data };
    }

    // --- European stations: ODIM files ---
    // The tilt to show. Radars on flat land look over trees and hills from about 0.3 degrees up;
    // the Swiss ones stand on mountain tops and look slightly down.
    const odimTilt = id => /^ch/.test(id) ? -0.2 : 0.3;

    // Where each ray starts and how wide it is, in degrees. Radars give this in different ways,
    // or not at all: then the first ray starts at north.
    function odimRays(how, rays) {
        let pairs = null;
        if (Array.isArray(how.startazA) && how.startazA.length === rays) {
            const stops = Array.isArray(how.stopazA) && how.stopazA.length === rays ? how.stopazA : null;
            pairs = how.startazA.map((start, r) => [start, stops ? stops[r] : how.startazA[(r + 1) % rays]]);
        } else if (typeof how.azangles === 'string') {
            pairs = how.azangles.split(',').map(pair => pair.split(':').map(Number));
            if (pairs.length !== rays || pairs.some(p => !isFinite(p[0]) || !isFinite(p[1]))) pairs = null;
        }
        const even = 360 / rays;
        if (!pairs) return Array.from({ length: rays }, (_, r) => [r * even, even]);
        return pairs.map(([start, stop], r) => {
            // Up to the next ray, so that small gaps between two rays are not left empty
            let width = (((pairs[(r + 1) % rays][0] - start) % 360) + 360) % 360;
            if (!(width > 0 && width < 2 * even)) width = (((stop - start) % 360) + 360) % 360;
            return [start, width > 0 && width < 3 ? width : even];
        });
    }

    // The scan nearest to the wanted tilt with a rain picture in it
    function odim(bytes) {
        const file = hdf5(bytes), top = file.list(file.root);
        const group = (members, name) => members.has(name) ? file.attributes(members.get(name)) : {};
        const rootWhat = group(top, 'what'), place = group(top, 'where');
        const id = (/NOD:(\w+)/.exec(rootWhat.source) || [])[1] || '', off = where => Math.abs(where.elangle - odimTilt(id));
        let best = null;
        top.forEach((address, name) => {
            if (!/^dataset\d+$/.test(name)) return;
            const scan = file.list(address), where = group(scan, 'where'), scanWhat = group(scan, 'what');
            const reach = where.nbins * where.rscale;
            // Of two about as good, the one that reaches further
            if (best && (off(where) > off(best.where) + 0.06 || (off(where) > off(best.where) - 0.06 && reach <= best.where.nbins * best.where.rscale))) return;
            scan.forEach((part, partName) => {
                if (!/^data\d+$/.test(partName)) return;
                const members = file.list(part), what = Object.assign({}, scanWhat, group(members, 'what'));
                if (what.quantity === 'DBZH' && members.has('data')) best = { where, what, how: group(scan, 'how'), address: members.get('data') };
            });
        });
        if (!best) throw new Error('no reflectivity in the file');
        const { where, what, how } = best, table = file.data(best.address), [rays, bins] = table.dims;
        const level = raw => {
            const dbz = raw * what.gain + what.offset;
            // Above 95 it is not an echo but a "no data" mark that the file does not declare
            return raw === what.nodata || raw === what.undetect || !(dbz > -32 && dbz < 95) ? 0 : Math.round((dbz + 32) * 2) + 2;
        };
        // The start of the first bin is in kilometres, but some send metres
        const first = where.rstart > 50 ? where.rstart / 1000 : where.rstart || 0, step = where.rscale / 1000;
        const grid = emptyGrid(), gates = new Uint8Array(GATES), binOf = new Int32Array(GATES);
        for (let g = 0; g < GATES; g++) { const bin = Math.floor(((g + 0.5) * GATE_KM - first) / step); binOf[g] = bin >= 0 && bin < bins ? bin : -1; }
        const known = new Map(), filled = new Uint8Array(AZIMUTHS);
        odimRays(how, rays).forEach(([start, width], r) => {
            for (let g = 0; g < GATES; g++) {
                if (binOf[g] < 0) { gates[g] = 0; continue; }
                const raw = table.read(r * bins + binOf[g]);
                let value = known.get(raw);
                if (value === undefined) { value = level(raw); if (known.size < 70000) known.set(raw, value); }
                gates[g] = value;
            }
            const [from, to] = putRadial(grid, start, width, gates);
            for (let i = from; i < to; i++) filled[((i % AZIMUTHS) + AZIMUTHS) % AZIMUTHS] = 1;
        });
        fillGaps(grid, filled);
        const day = what.startdate || rootWhat.date, clock = what.starttime || rootWhat.time;
        return {
            grid, rays, bins, elevation: where.elangle, rangeKm: first + bins * step,
            time: Date.UTC(+day.slice(0, 4), +day.slice(4, 6) - 1, +day.slice(6, 8), +clock.slice(0, 2), +clock.slice(2, 4), +clock.slice(4, 6)),
            lat: place.lat, lon: place.lon
        };
    }

    const STATIONS = `
KABR|Aberdeen|45.4558|-98.4130
KABX|Albuquerque|35.1497|-106.8239
KAKQ|Norfolk|36.9839|-77.0075
KAMA|Amarillo|35.2333|-101.7093
KAMX|Miami|25.6105|-80.4130
KAPX|NCL Michigan|44.9063|-84.7195
KARX|La Crosse|43.8228|-91.1911
KATX|Seattle|48.1946|-122.4957
KBBX|Beale AFB|39.4961|-121.6316
KBGM|Binghamton|42.1997|-75.9847
KBHX|Eureka (Bunker Hill)|40.4983|-124.2922
KBIS|Bismarck|46.7708|-100.7603
KBLX|Billings|45.8538|-108.6068
KBMX|Birmingham|33.1719|-86.7697
KBOX|Boston|41.9558|-71.1369
KBRO|Brownsville|25.9155|-97.4186
KBUF|Buffalo|42.9486|-78.7369
KBYX|Key West|24.5969|-81.7033
KCAE|Columbia|33.9486|-81.1186
KCBW|Caribou|46.0392|-67.8064
KCBX|Boise|43.4902|-116.2360
KCCX|State College|40.9231|-78.0039
KCLE|Cleveland|41.4130|-81.8600
KCLX|Charleston,SC|32.6555|-81.0422
KCRP|Corpus Christi|27.7839|-97.5108
KCXX|Burlington|44.5111|-73.1664
KCYS|Cheyenne|41.1519|-104.8061
KDAX|Sacramento|38.5011|-121.6778
KDDC|Dodge City|37.7608|-99.9689
KDFX|Laughlin AFB|29.2725|-100.2803
KDGX|Jackson/Brandon,MS|32.2800|-89.9844
KDIX|Philadelphia|39.9469|-74.4107
KDLH|Duluth|46.8369|-92.2097
KDMX|Des Moines|41.7311|-93.7228
KDOX|Dover AFB|38.8255|-75.4400
KDTX|Detroit|42.7000|-83.4717
KDVN|Quad Cities|41.6117|-90.5808
KDYX|Dyess AFB|32.5383|-99.2542
KEAX|Pleasant Hill|38.8102|-94.2645
KEMX|Tucson|31.8936|-110.6303
KENX|Albany|42.5866|-74.0641
KEOX|Ft Rucker|31.4606|-85.4594
KEPZ|El Paso|31.8730|-106.6980
KESX|Las Vegas|35.7011|-114.8914
KEVX|Eglin Afb|30.5650|-85.9217
KEWX|Austin/San Antonio|29.7040|-98.0286
KEYX|Edwards AFB|35.0978|-117.5607
KFCX|Roanoke|37.0242|-80.2742
KFDR|Altus AFB|34.3622|-98.9767
KFDX|Cannon AFB|34.6342|-103.6189
KFFC|Atlanta|33.3633|-84.5658
KFSD|Sioux Falls|43.5878|-96.7289
KFSX|Flagstaff|34.5743|-111.1984
KFTG|Denver|39.7866|-104.5458
KFWS|Dallas/Ft Worth|32.5728|-97.3031
KGGW|Glasgow|48.2064|-106.6247
KGJX|Grand Junction|39.0622|-108.2138
KGLD|Goodland|39.3669|-101.7003
KGRB|Green Bay|44.4986|-88.1111
KGRK|Ft Hood|30.7217|-97.3828
KGRR|Grand Rapids|42.8939|-85.5449
KGSP|Greer|34.8833|-82.2198
KGWX|Columbus AFB|33.8969|-88.3292
KGYX|Portland,ME|43.8913|-70.2564
KHDC|Hammond|30.5196|-90.4074
KHDX|Holloman AFB|33.0770|-106.1200
KHGX|Houston|29.4719|-95.0789
KHNX|San Joaquin Valley|36.3142|-119.6321
KHPX|Ft Campbell|36.7367|-87.2850
KHTX|Northeast Alabama|34.9305|-86.0836
KICT|Wichita|37.6544|-97.4430
KICX|Cedar City|37.5910|-112.8622
KILN|Cincinnati|39.4203|-83.8217
KILX|Lincoln|40.1505|-89.3368
KIND|Indianapolis|39.7075|-86.2803
KINX|Tulsa|36.1750|-95.5641
KIWA|Phoenix|33.2892|-111.6700
KIWX|Northern Indiana|41.3586|-85.7000
KJAX|Jacksonville|30.4846|-81.7019
KJGX|Robins AFB|32.6750|-83.3511
KJKL|Jackson,KY|37.5908|-83.3131
KLBB|Lubbock|33.6541|-101.8142
KLCH|Lake Charles|30.1253|-93.2159
KLGX|Langley Hill|47.1169|-124.1066
KLNX|North Platte|41.9579|-100.5762
KLOT|Chicago|41.6044|-88.0844
KLRX|Elko|40.7397|-116.8028
KLSX|St Louis|38.6989|-90.6828
KLTX|Wilmington|33.9892|-78.4292
KLVX|Louisville|37.9753|-85.9439
KLWX|Sterling|38.9761|-77.4875
KLZK|Little Rock|34.8364|-92.2619
KMAF|Midland/Odessa|31.9435|-102.1892
KMAX|Medford|42.0811|-122.7173
KMBX|Minot AFB|48.3925|-100.8644
KMHX|Morehead City|34.7758|-76.8764
KMKX|Milwaukee|42.9678|-88.5506
KMLB|Melbourne|28.1131|-80.6544
KMOB|Mobile|30.6794|-88.2397
KMPX|Minneapolis|44.8489|-93.5655
KMQT|Marquette|46.5311|-87.5483
KMRX|Knoxville|36.1683|-83.4019
KMSX|Missoula|47.0411|-113.9861
KMTX|Salt Lake City|41.2628|-112.4478
KMUX|San Francisco|37.1552|-121.8984
KMVX|Fargo/Grand Forks|47.5281|-97.3250
KMXX|Maxwell AFB|32.5366|-85.7897
KNKX|San Diego|32.9189|-117.0419
KNQA|Memphis|35.3447|-89.8733
KOAX|Omaha|41.3203|-96.3668
KOHX|Nashville|36.2472|-86.5625
KOKX|Brookhaven|40.8655|-72.8639
KOTX|Spokane|47.6805|-117.6258
KPAH|Paducah|37.0683|-88.7719
KPBZ|Pittsburgh|40.5317|-80.2179
KPDT|Pendleton|45.6906|-118.8529
KPOE|Ft Polk|31.1553|-92.9758
KPUX|Pueblo|38.4594|-104.1814
KRAX|Raleigh/Durham|35.6653|-78.4900
KRGX|Reno|39.7540|-119.4620
KRIW|Riverton/Lander|43.0661|-108.4773
KRLX|Charleston,WV|38.3111|-81.7228
KRTX|Portland,OR|45.7150|-122.9650
KSFX|Pocatello|43.1056|-112.6861
KSGF|Springfield|37.2353|-93.4003
KSHV|Shreveport|32.4508|-93.8412
KSJT|San Angelo|31.3711|-100.4922
KSOX|Santa Ana Mts|33.8177|-117.6360
KSRX|Western Arkansas|35.2904|-94.3619
KTBW|Tampa|27.7053|-82.4019
KTFX|Great Falls|47.4597|-111.3853
KTLH|Tallahassee|30.3975|-84.3289
KTLX|Norman|35.3331|-97.2777
KTWX|Topeka|38.9969|-96.2325
KTYX|Ft Drum|43.7558|-75.6800
KUDX|Rapid City|44.1247|-102.8300
KUEX|Grand Island|40.3208|-98.4419
KVAX|Moody AFB|30.8903|-83.0018
KVBX|Vandenberg AFB|34.8385|-120.3979
KVNX|Vance AFB|36.7408|-98.1275
KVTX|Los Angeles|34.4117|-119.1786
KVWX|Evansville,IN|38.2602|-87.7245
KYUX|Yuma|32.4953|-114.6567
PABC|Bethel|60.7919|-161.8764
PACG|Sitka|56.8528|-135.5291
PAEC|Nome|64.5114|-165.2950
PAHG|Kenai|60.7259|-151.3514
PAIH|Middleton Island|59.4619|-146.3011
PAKC|King Salmon|58.6794|-156.6294
PAPD|Fairbanks Faa|65.0351|-147.5014
PGUA|Andersen AFB|13.4558|144.8111
PHKI|South Kauai|21.8939|-159.5525
PHKM|Kamuela/Kohala Apt|20.1253|-155.7778
PHMO|Molokai|21.1328|-157.1803
PHWA|South Shore|19.0950|-155.5689
RKJK|Kunsan AB|35.9242|126.6222
RKSG|Camp Humphreys|37.2076|127.2856
TJUA|San Juan|18.1157|-66.0782`.trim().split('\n').map(line => {
        const [id, name, lat, lon] = line.split('|');
        return { id, name, lat: +lat, lon: +lon, rangeKm: 460 };
    });

    // The European radars: "kind" is how the files come (PVOL: all tilts in one, SCAN: one by one)
    `
bejab|Jabbeke|51.1917|3.0642|299|PVOL
bewid|Wideumont|49.9136|5.5044|125|PVOL
chalb|Albis|47.2843|8.5120|246|SCAN
chdol|La Dole|46.4251|6.0994|246|SCAN
chlem|Monte Lema|46.0408|8.8332|246|SCAN
chppm|Plaine Morte|46.3706|7.4866|246|SCAN
chwei|Weissfluhgipfel|46.8350|9.7945|246|SCAN
czbrd|Brdy|49.6583|13.8178|260|PVOL
czska|Skalky|49.5011|16.7885|260|PVOL
deasb|Borkum|53.5641|6.7483|180|SCAN
deboo|Boostedt|54.0044|10.0469|180|SCAN
dedrs|Dresden|51.1246|13.7686|180|SCAN
deeis|Eisberg|49.5407|12.4028|180|SCAN
deess|Essen|51.4056|6.9671|180|SCAN
defbg|Feldberg|47.8736|8.0036|180|SCAN
defld|Flechtdorf|51.3112|8.8020|180|SCAN
dehnr|Hannover|52.4601|9.6945|180|SCAN
deisn|Isen|48.1747|12.1018|180|SCAN
demem|Memmingen|48.0421|10.2192|180|SCAN
deneu|Neuhaus|50.5001|11.1350|180|SCAN
denhb|Neuheilenbach|50.1097|6.5483|180|SCAN
deoft|Offenthal|49.9847|8.7129|180|SCAN
depro|Prötzel|52.6487|13.8582|180|SCAN
deros|Rostock|54.1757|12.0581|180|SCAN
detur|Türkheim|48.5854|9.7827|180|SCAN
deumd|Ummendorf|52.1601|11.1761|180|SCAN
dkbor|Bornholm|55.1127|14.8875|238|PVOL
dkrom|Rømø|55.1731|8.5520|238|PVOL
dksam|Samsø|55.8119|10.5853|238|PVOL
dksin|Sindal|57.4893|10.1365|238|PVOL
dkste|Stevns|55.3262|12.4493|238|PVOL
eehar|Harku|59.3971|24.6021|250|SCAN
eesur|Sürgavere|58.4823|25.5187|250|SCAN
esahr|Alhaurin el Grande|36.6134|-4.6593|250|PVOL
esatn|Artenara|28.0188|-15.6145|250|PVOL
esatp|Autilla Pino|41.9959|-4.6021|250|PVOL
esbnv|Buenavista del Norte|28.3109|-16.8238|250|PVOL
esccd|Cerceda|43.1690|-8.5269|250|PVOL
esclg|Castillo de las Guardas|37.6887|-6.3331|250|PVOL
esftn|Fortuna|38.2644|-1.1897|250|PVOL
esgld|Gelida|41.4082|1.8849|250|PVOL
esgrm|Guadramiro|41.0116|-6.4777|250|PVOL
esllm|Llucmajor|39.3798|2.7851|249|PVOL
esnjr|Níjar|36.8324|-2.0821|250|PVOL
espdg|Perdiguera|41.7340|-0.5459|250|PVOL
essft|Sierra de Fuentes|39.4288|-6.2853|249|PVOL
essls|Aguión|43.4625|-6.3021|250|PVOL
essse|Baquio|43.4033|-2.8419|240|PVOL
estjv|Torrejón de Velasco|40.1759|-3.7137|250|PVOL
fianj|Anjalankoski|60.9039|27.1081|250|SCAN
fikan|Kankaanpää|61.8108|22.5020|250|SCAN
fikau|Kaunispää|68.4344|27.4440|250|SCAN
fikes|Kesälahti|61.9070|29.7977|250|SCAN
fikor|Korpo|60.1285|21.6434|250|SCAN
fikuo|Kuopio|62.8626|27.3815|250|SCAN
filuo|Luosto|67.1391|26.8969|250|SCAN
finur|Nurmes|63.8379|29.4489|250|SCAN
fipet|Petäjävesi|62.3045|25.4401|250|SCAN
fiuta|Utajärvi|64.7749|26.3189|250|SCAN
fivih|Vihti|60.5562|24.4956|250|SCAN
fivim|Vimpeli|63.1048|23.8209|250|SCAN
frabb|Abbeville|50.1360|1.8347|256|SCAN
fraja|Ajaccio|41.9531|8.7005|256|SCAN
frave|Avesnes|50.1283|3.8118|256|SCAN
frbla|Blaisy-Haut|47.3552|4.7759|256|SCAN
frbol|Bollène|44.3231|4.7622|256|SCAN
frbor|Bordeaux|44.8315|-0.6919|256|SCAN
frbou|Bourges|47.0586|2.3596|256|SCAN
frcae|Falaise|48.9272|-0.1495|256|SCAN
frche|Cherves|46.6986|0.0655|256|SCAN
frcol|Collobrières|43.2166|6.3729|256|SCAN
frgre|Grèzes|45.1044|1.3697|256|SCAN
frlep|Sembadel|45.2892|3.7095|256|SCAN
frmcl|Montclar|43.9905|2.6096|256|SCAN
frmom|Momuy|43.6245|-0.6094|256|SCAN
frmtc|Montancy|47.3686|7.0190|256|SCAN
frnan|Nancy|48.7158|6.5816|256|SCAN
frnim|Nîmes|43.8061|4.5027|256|SCAN
frniz|Saint Nizier|46.0678|4.4454|256|SCAN
fropo|Opoul|42.9184|2.8650|256|SCAN
frpla|Plabennec|48.4609|-4.4298|256|SCAN
frtou|Toulouse|43.5743|1.3763|256|SCAN
frtra|Trappes|48.7746|2.0083|256|SCAN
frtre|Treillères|47.3374|-1.6563|256|SCAN
frtro|Arcis-sur-Aube|48.4621|4.3093|256|SCAN
hrbil|Bilogora|45.8835|17.2005|250|PVOL
hrdeb|Debeljak|44.0452|15.3764|250|PVOL
hrgol|Goli|45.0205|14.1223|250|PVOL
hrgra|Gradište|45.1592|18.7033|250|PVOL
hrpun|Puntijarka|45.9078|15.9684|250|PVOL
hrulj|Uljenje|42.8944|17.4783|250|PVOL
hubud|Budapest|47.4294|19.1817|240|PVOL
huhar|Hármashegy|46.1775|18.3372|240|SCAN
hunap|Napkor|47.9622|21.8867|240|PVOL
hupog|Pogányvár|46.6604|17.0624|240|PVOL
husze|Szentes|46.6397|20.4325|240|PVOL
iedub|Dublin|53.4299|-6.2443|250|SCAN
isbjo|Bjólfur|65.2659|-14.0618|240|PVOL
isska|Skagi|66.0557|-20.2680|240|PVOL
ltlau|Laukuva|55.6090|22.2395|250|SCAN
ltvil|Vilnius|54.6262|25.1068|250|SCAN
mtgud|Gudja|35.8528|14.4747|200|PVOL
nldhl|Den Helder|52.9528|4.7906|320|PVOL
nlhrw|Herwijnen|51.8369|5.1381|320|PVOL
noand|Andøya|69.2414|16.0030|240|PVOL
nober|Berlevåg|70.5107|29.0184|240|PVOL
nobml|Bømlo|59.8540|5.0900|240|PVOL
nohas|Hasvik|70.6052|22.4430|240|PVOL
nohfj|Hafjell|61.2318|10.5273|240|PVOL
nohgb|Hægebostad|58.3601|7.1648|240|PVOL
nohur|Hurum|59.6271|10.5645|240|PVOL
norsa|Rissa|63.6900|10.2040|240|PVOL
norsg|Rassegalvarri|69.2186|23.4398|240|PVOL
norst|Røst|67.5307|12.0986|240|PVOL
nosmn|Sømna|65.2199|11.9926|240|PVOL
nosta|Stad|62.1871|5.1275|240|PVOL
plbrz|Brzuchania|50.3942|20.0832|250|PVOL
plgdy|Gdynia-Szemud|54.5009|18.2718|250|PVOL
plgsa|Góra Św. Anny|50.4639|18.1532|250|PVOL
plleg|Legionowo|52.4053|20.9611|250|PVOL
plpas|Pastewnik|50.8925|16.0395|250|PVOL
plpoz|Poznań|52.4133|16.7970|250|PVOL
plram|Ramża|50.1513|18.7251|250|PVOL
plrze|Rzeszów|50.1141|22.0370|250|PVOL
plswi|Świdwin|53.7958|15.8368|250|PVOL
pluzr|Uzranki|53.8557|21.4123|250|PVOL
robar|Barnova|47.0118|27.5825|230|PVOL
robob|Bobohalma|46.3602|24.2252|230|PVOL
robuc|București|44.5127|26.0773|230|PVOL
rocra|Craiova|44.3103|23.8674|230|PVOL
romed|Medgidia|44.2434|28.2506|230|PVOL
roora|Oradea|47.0922|21.9429|230|PVOL
rotim|Timișoara|45.7717|21.2577|230|PVOL
seang|Ängelholm|56.3675|12.8517|240|SCAN
seatv|Åtvidaberg|58.1059|15.9365|240|SCAN
sebaa|Bålsta|59.6110|17.5833|240|SCAN
sehem|Hemse|57.3035|18.4001|240|SCAN
sehuv|Hudiksvall|61.5771|16.7144|240|SCAN
sekaa|Karlskrona|56.2955|15.6102|240|SCAN
sekrn|Kiruna|67.7088|20.6178|240|SCAN
selek|Leksand|60.7230|14.8776|240|SCAN
sella|Luleå|65.4309|21.8650|240|SCAN
seoer|Örnsköldsvik|63.6395|18.4019|240|SCAN
seosd|Östersund|63.2951|14.7591|240|SCAN
sevax|Vara|58.2556|12.8260|240|SCAN
skjav|Malý Javorník|48.2556|17.1524|240|PVOL
skkoj|Kojšovská hoľa|48.7827|20.9873|240|PVOL
skkub|Kubínska hoľa|49.2717|19.2493|240|PVOL
sklaz|Španí laz|48.2404|19.2573|240|PVOL`.trim().split('\n').forEach(line => {
        const [id, name, lat, lon, rangeKm, kind] = line.split('|');
        STATIONS.push({ id, name, lat: +lat, lon: +lon, rangeKm: +rangeKm, kind, country: id.slice(0, 2) });
    });

    return { AZIMUTHS, GATES, GATE_KM, STATIONS, bunzip2, emptyGrid, putRadial, level3, level2, odim, odimTilt, hdf5, lowestPieces };
};
var nexrad = nexradLibrary();

// Runs level3, level2 or odim on a file, in the background where the browser allows it so that the
// map does not stutter, otherwise right here
var nexradRead = (() => {
    let worker = null, tried = false, proven = false, count = 0;
    const waiting = new Map();
    function start() {
        tried = true;
        try {
            const code = `const nexrad = (${nexradLibrary})();
                onmessage = e => {
                    const { id, kind, bytes } = e.data;
                    try { postMessage({ id, result: nexrad[kind](bytes) }); }
                    catch (error) { postMessage({ id, error: String(error && error.message || error) }); }
                };`;
            const made = new Worker(URL.createObjectURL(new Blob([code], { type: 'text/javascript' })));
            made.onmessage = e => {
                proven = true;
                const job = waiting.get(e.data.id);
                waiting.delete(e.data.id);
                if (!job) return;
                if (e.data.error) job.reject(new Error(e.data.error)); else job.resolve(e.data.result);
            };
            // Not allowed here, or no answer: do the waiting jobs, and later ones, on the page
            const giveUp = made.onerror = () => {
                if (worker !== made) return;
                made.terminate();
                worker = null;
                waiting.forEach(job => job.here());
                waiting.clear();
            };
            worker = made;
            setTimeout(() => { if (!proven) giveUp(); }, 5000);
        } catch (e) { worker = null; }
    }
    return (kind, bytes) => new Promise((resolve, reject) => {
        const here = () => { try { resolve(nexrad[kind](bytes)); } catch (e) { reject(e); } };
        if (!tried) start();
        if (!worker) return here();
        const id = ++count;
        waiting.set(id, { resolve, reject, here });
        worker.postMessage({ id, kind, bytes });
    });
})();
if (typeof module !== 'undefined') module.exports = nexrad;
