"""Adds the single-station radar layer (NEXRAD button): full-resolution reflectivity from one US
weather radar at a time, the nearest or one that was tapped, with an optional live sweep. Works on
any copy of the page. The page also needs lib/nexrad-reader.js next to it."""
import re, sys
path = sys.argv[1]
page = open(path, encoding='utf-8', newline='').read()
if 'L.StationRadarLayer' in page: sys.exit('already applied')
def sub(old, new):
    # Indentation is ignored, as the Android app's copy of the page is laid out differently
    global page
    parts = [re.escape(l.strip()) for l in old.rstrip('\n').split('\n')]
    pattern = r'[ \t]*\r?\n[ \t]*'.join(parts)
    if old[0] in ' \t': pattern = r'[ \t]*' + pattern
    if old.endswith('\n'): pattern += r'[ \t]*\r?\n'
    found = list(re.finditer(pattern, page))
    if len(found) != 1: sys.exit(f'{len(found)} matches for {old[:70]!r}')
    page = page[:found[0].start()] + new + page[found[0].end():]
def before(anchor, new): sub(anchor, new + anchor)
def after(anchor, new): sub(anchor, anchor + new)

# --- Styles ---
before("  /* ── Lightning from the GOES and Meteosat lightning mappers ── */\n", """  /* ── Single-station weather radar ── */
  html .layer-btn.station-radar-active { background-color: #0f766e !important; border-color: #115e59 !important; color: #fff !important; }
  #stationRadarInfo {
    position: absolute; top: 3.5rem; left: 1rem; z-index: 1100; display: none; max-width: 70%;
    padding: 0.25rem 0.6rem; border-radius: 8px;
    font: 700 0.65rem 'IBM Plex Mono', monospace; color: #0f766e;
    background: rgba(255,255,255,.92); border: 1px solid rgba(0,0,0,.08);
  }
  html.dark #stationRadarInfo { background: rgba(15,25,41,.94); border-color: rgba(255,255,255,.08); color: #5eead4; }
  #stationRadarInfo.srad-problem .srad-text { color: #b91c1c; }
  html.dark #stationRadarInfo.srad-problem .srad-text { color: #fca5a5; }
  #stationRadarInfo .srad-key { display: flex; align-items: center; gap: 5px; margin-top: 3px; font-size: 0.56rem; font-weight: 600; }
  #stationRadarInfo .srad-key i { display: inline-block; width: 90px; height: 7px; border-radius: 3px; border: 1px solid rgba(127,127,127,.45); }
  #stationRadarInfo .srad-buttons { display: flex; gap: 6px; margin-top: 4px; }
  #stationRadarInfo button {
    font: 700 0.62rem 'IBM Plex Mono', monospace; padding: 5px 9px; border-radius: 6px; cursor: pointer;
    color: inherit; background: transparent; border: 1px solid currentColor;
  }
  #stationRadarInfo button[aria-pressed="true"] { background: #0f766e; border-color: #0f766e; color: #fff; }
  .srad-site { display: flex; align-items: center; justify-content: center; }
  .srad-site span {
    padding: 2px 4px; border-radius: 4px; font: 700 9px 'IBM Plex Mono', monospace;
    color: #e2e8f0; background: rgba(15,25,41,.8); border: 1px solid rgba(148,163,184,.7);
  }
  .srad-site.srad-shown span { background: #0f766e; border-color: #5eead4; color: #fff; }
""")

# --- Badge and button ---
after('<div id="radarTimeDisplay">Radar Valid: --:--z</div>\n', '                <div id="stationRadarInfo"></div>\n')
before("""        <button id="satelliteBtn" onclick="toggleSatellite('geocolor')\"""", """        <button id="stationRadarBtn" onclick="toggleStationRadar()" title="Single-station radar (US)" aria-label="Single-station radar (US)" class="layer-btn bg-white dark:bg-gray-800 text-gray-700 dark:text-gray-200 hover:bg-gray-100 dark:hover:bg-gray-700 flex items-center justify-center">
            <span class="font-black tracking-tighter leading-none" style="font-size:0.6rem">NEX<br>RAD</span>
        </button>

""")

# --- Layer state, remembered between visits (off unless switched on) ---
after("    const hasLightning = !!lightningLayer;\n", "    const hasStationRadar = !!stationRadar;\n")
sub("hasWind || hasLightning || hasPirep", "hasWind || hasLightning || hasStationRadar || hasPirep")
after("        lightning: !!lightningLayer,\n", "        stationRadar: stationRadar ? (stationRadar.locked || 'auto') : '',\n")
after("            lightning: false,\n", "            stationRadar: '',\n")
after("    if (!!settings.lightning !== !!lightningLayer) toggleLightning();\n", """
    // Apply the single-station radar ("auto", or the station it was fixed on)
    if (!!settings.stationRadar !== !!stationRadar) toggleStationRadar(settings.stationRadar);
""")
after("        if (radarRefreshInterval) updateRadarLayer();\n", "        if (stationRadar) refreshStationRadar();\n")

# --- The two radar pictures take turns ---
after("            // --- TURN ON ---\n            btn.classList.add('radar-active');\n",
      "            if (stationRadar) toggleStationRadar();\n")

# The mosaic must not appear if it was turned off while its list of pictures was on the way
before("            const frame = frames[frames.length - 1]; // most recent\n", "            if (!radarRefreshInterval) return;\n")

# --- The badge takes its place among the others in the top-left corner ---
sub("const badges = ['radarTimeDisplay', 'satelliteInfo', 'lightningInfo']", "const badges = ['radarTimeDisplay', 'stationRadarInfo', 'satelliteInfo', 'lightningInfo']")
sub("['radarTimeDisplay', 'satelliteInfo', 'lightningInfo', 'fullscreenControls', 'mapView'].forEach",
    "['radarTimeDisplay', 'stationRadarInfo', 'satelliteInfo', 'lightningInfo', 'fullscreenControls', 'mapView'].forEach")

# --- The layer ---
before("    function toggleRadar() {\n", r"""    // ── Single-station radar (US) ──────────────────────────────────────────────
    // The lowest tilt of one NEXRAD weather radar at its full 250 m detail, straight from NOAA's
    // public files: each finished scan (Level 3), or with "Live" the sweep itself as it is made
    // (Level 2). lib/nexrad-reader.js holds the station list and reads both kinds of file.
    const NEXRAD_READER = 'lib/nexrad-reader.js';
    const NEXRAD_SCANS = 'https://unidata-nexrad-level3.s3.amazonaws.com/';
    const NEXRAD_LIVE = 'https://unidata-nexrad-level2-chunks.s3.amazonaws.com/';
    const NEXRAD_RANGE_KM = 460;
    const NEXRAD_MAX_AGE_MIN = 30; // an older picture is taken off the map: it would mislead
    // dBZ, then red, green, blue, opacity. Colours blend from one step to the next.
    const NEXRAD_COLOURS = [
        [5, 110, 165, 190, 0.5], [15, 50, 175, 215, 0.8], [20, 80, 225, 110, 0.95], [30, 20, 160, 45, 1],
        [35, 245, 230, 50, 0.95], [45, 240, 140, 20, 1], [50, 225, 30, 30, 1], [60, 140, 0, 30, 1],
        [65, 220, 50, 220, 1], [75, 245, 230, 255, 1]
    ];
    let stationRadar = null; // everything about the layer, while it is on
    let nexradReaderLoading = null;

    function loadNexradReader() {
        if (typeof nexradRead === 'function') return Promise.resolve();
        if (!nexradReaderLoading) {
            nexradReaderLoading = new Promise((resolve, reject) => {
                const script = document.createElement('script');
                script.src = NEXRAD_READER;
                script.onload = () => typeof nexradRead === 'function' ? resolve() : reject(new Error('reader missing'));
                script.onerror = () => { nexradReaderLoading = null; script.remove(); reject(new Error('reader not loaded')); };
                document.head.appendChild(script);
            });
        }
        return nexradReaderLoading;
    }

    // The colour of each data value, as one 32-bit number the way a canvas stores it
    const nexradPalette = (() => {
        const bytes = new Uint8ClampedArray(256 * 4);
        for (let i = 2; i < 256; i++) {
            const dbz = (i - 2) / 2 - 32;
            if (dbz < NEXRAD_COLOURS[0][0]) continue;
            let k = 0;
            while (k < NEXRAD_COLOURS.length - 2 && dbz >= NEXRAD_COLOURS[k + 1][0]) k++;
            const a = NEXRAD_COLOURS[k], b = NEXRAD_COLOURS[k + 1], f = Math.min(1, (dbz - a[0]) / (b[0] - a[0]));
            for (let c = 0; c < 4; c++) bytes[i * 4 + c] = (a[c + 1] + (b[c + 1] - a[c + 1]) * f) * (c === 3 ? 255 : 1);
        }
        return new Uint32Array(bytes.buffer);
    })();

    if (typeof L.StationRadarLayer === 'undefined') {
        // Map tiles coloured from a station's grid. Each tile works out once which gate every one
        // of its pixels falls in, so that new data only has to be coloured in.
        L.StationRadarLayer = L.GridLayer.extend({
            createTile: function(coords) {
                const size = this.getTileSize(), scale = Math.min(2, window.devicePixelRatio || 1);
                const canvas = document.createElement('canvas');
                canvas.width = Math.round(size.x * scale);
                canvas.height = Math.round(size.y * scale);
                canvas._gates = this._gatesOf(coords, canvas.width, canvas.height);
                this._colour(canvas);
                return canvas;
            },

            // For every pixel its place in the grid, or -1 out of range. null: none is in range
            _gatesOf: function(coords, width, height) {
                const site = this.options.station, count = Math.pow(2, coords.z), RAD = Math.PI / 180;
                const sin0 = Math.sin(site.lat * RAD), cos0 = Math.cos(site.lat * RAD);
                const sinLon = new Float64Array(width), cosLon = new Float64Array(width);
                for (let x = 0; x < width; x++) {
                    const d = ((coords.x + (x + 0.5) / width) / count * 360 - 180 - site.lon) * RAD;
                    sinLon[x] = Math.sin(d); cosLon[x] = Math.cos(d);
                }
                const out = new Int32Array(width * height);
                let any = false;
                for (let y = 0, i = 0; y < height; y++) {
                    const lat = Math.atan(Math.sinh(Math.PI * (1 - 2 * (coords.y + (y + 0.5) / height) / count)));
                    const sin = Math.sin(lat), cos = Math.cos(lat);
                    for (let x = 0; x < width; x++, i++) {
                        const near = sin0 * sin + cos0 * cos * cosLon[x];
                        const gate = Math.floor(Math.acos(Math.min(1, near)) * 6371 / nexrad.GATE_KM);
                        if (gate >= nexrad.GATES) { out[i] = -1; continue; }
                        let azimuth = Math.atan2(sinLon[x] * cos, cos0 * sin - sin0 * cos * cosLon[x]) / RAD;
                        if (azimuth < 0) azimuth += 360;
                        out[i] = (Math.floor(azimuth * 2) % nexrad.AZIMUTHS) * nexrad.GATES + gate;
                        any = true;
                    }
                }
                return any ? out : null;
            },

            _colour: function(canvas) {
                if (!canvas._gates) return;
                const ctx = canvas.getContext('2d');
                if (!this._grid) { ctx.clearRect(0, 0, canvas.width, canvas.height); return; }
                const image = ctx.createImageData(canvas.width, canvas.height), pixels = new Uint32Array(image.data.buffer);
                const gates = canvas._gates, grid = this._grid;
                for (let i = 0; i < gates.length; i++) if (gates[i] >= 0) pixels[i] = nexradPalette[grid[gates[i]]];
                ctx.putImageData(image, 0, 0);
            },

            setGrid: function(grid) {
                this._grid = grid;
                Object.values(this._tiles || {}).forEach(tile => this._colour(tile.el));
            }
        });
    }

    async function nexradFetch(url) {
        const stop = new AbortController(), timer = setTimeout(() => stop.abort(), 20000);
        try {
            const res = await fetch(url, { cache: 'no-store', signal: stop.signal });
            if (!res.ok) throw new Error('HTTP ' + res.status);
            return new Uint8Array(await res.arrayBuffer()); // inside the time limit too
        } finally { clearTimeout(timer); }
    }

    // The file names in a bucket that start with "prefix", after the name "from", oldest first
    async function nexradList(bucket, prefix, from, most) {
        const text = new TextDecoder().decode(await nexradFetch(`${bucket}?list-type=2&prefix=${encodeURIComponent(prefix)}` +
            (from ? `&start-after=${encodeURIComponent(from)}` : '') + (most ? `&max-keys=${most}` : '')));
        return [...text.matchAll(/<Key>([^<]+)<\/Key>/g)].map(m => m[1]);
    }

    function nexradDistance(a, lat, lng) { return mapInstance.distance([a.lat, a.lon], [lat, lng]) / 1000; }

    // The station to show: the one tapped, else the nearest to the middle of the map that is working
    function chooseStation(state) {
        if (state.locked) return nexrad.STATIONS.find(s => s.id === state.locked) || null;
        const centre = mapInstance.getCenter().wrap(), now = Date.now();
        const near = nexrad.STATIONS.map(s => ({ s, km: nexradDistance(s, centre.lat, centre.lng) }))
            .filter(x => x.km <= NEXRAD_RANGE_KM).sort((a, b) => a.km - b.km);
        state.nearest = near.length ? near[0].s : null;
        const working = near.filter(x => !(state.silent.get(x.s.id) > now));
        if (!working.length) return near.length ? near[0].s : null;
        // Stay with the present station until another is clearly nearer, so that it does not flicker
        const present = working.find(x => x.s === state.station);
        return present && present.km < working[0].km * 1.2 ? present.s : working[0].s;
    }

    function selectStation() {
        const state = stationRadar;
        if (!state || !state.ready) return;
        const station = chooseStation(state);
        if (station !== state.station) {
            state.station = station;
            state.time = 0; state.grid = null; state.key = null; state.problem = null; state.liveTime = 0;
            if (state.layer) { mapInstance.removeLayer(state.layer); state.layer = null; }
            if (state.ring) { mapInstance.removeLayer(state.ring); state.ring = null; }
            if (station) {
                state.layer = new L.StationRadarLayer({ pane: 'radarPane', station, opacity: 0.85, maxNativeZoom: 12, maxZoom: 20, keepBuffer: 1, updateWhenZooming: false, attribution: 'Radar: NOAA NEXRAD' }).addTo(mapInstance);
                // How far this radar reaches: outside it, an empty map says nothing about the weather
                state.ring = L.circle([station.lat, station.lon], { pane: 'radarPane', radius: NEXRAD_RANGE_KM * 1000, fill: false, color: '#5eead4', weight: 1, opacity: 0.7, dashArray: '4 6', interactive: false }).addTo(mapInstance);
                refreshStationRadar();
            }
            startLiveSweep();
        }
        state.markers.forEach((marker, id) => {
            const el = marker.getElement();
            if (el) el.classList.toggle('srad-shown', !!station && id === station.id);
        });
        updateStationRadarInfo();
    }

    function radarAgeMinutes(time) { return (_nowAccurate() - time) / 60000; }

    // Looks for a newer finished scan and shows it
    async function refreshStationRadar() {
        const state = stationRadar, station = state && state.station;
        if (!station || state.fetching === station) return;
        state.fetching = station;
        const current = () => stationRadar === state && state.station === station;
        try {
            const name = station.id.slice(1) + '_N0B_';
            const since = new Date(_nowAccurate() - NEXRAD_MAX_AGE_MIN * 60000).toISOString().slice(0, 19).replace(/[-T:]/g, '_');
            const keys = await nexradList(NEXRAD_SCANS, name, name + since);
            if (!current()) return;
            const key = keys[keys.length - 1];
            if (!key) {
                state.problem = 'silent';
                state.silent.set(station.id, Date.now() + 10 * 60000);
            } else if (key !== state.key) {
                const scan = await nexradRead('level3', await nexradFetch(NEXRAD_SCANS + key));
                if (!current()) return;
                state.key = key;
                state.problem = null;
                state.silent.delete(station.id);
                if (scan.time > state.liveTime) { // the live sweep may be ahead of it already
                    state.grid = scan.grid;
                    state.time = scan.time;
                    state.layer.setGrid(state.grid);
                }
            } else {
                state.problem = null;
            }
        } catch (e) {
            if (current()) state.problem = 'offline';
        } finally {
            if (state.fetching === station) state.fetching = null;
        }
        if (!current()) return;
        dropOldRadar(state);
        updateStationRadarInfo();
        if (state.problem === 'silent' && !state.locked) selectStation(); // try the next nearest
    }

    function dropOldRadar(state) {
        const time = Math.max(state.time, state.liveTime);
        if (!state.grid || radarAgeMinutes(time) <= NEXRAD_MAX_AGE_MIN) return;
        state.grid = null; state.time = 0; state.liveTime = 0; state.key = null;
        if (state.layer) state.layer.setGrid(null);
    }

    // --- Live sweep ---
    // A radar sends each volume in numbered pieces, in numbered folders (1 to 999, then 1 again).

    // The folder being filled now. The folders' times rise with their numbers apart from one
    // drop, where the count last started over; the newest is just before that drop.
    async function newestVolume(id) {
        const text = new TextDecoder().decode(await nexradFetch(`${NEXRAD_LIVE}?list-type=2&delimiter=/&prefix=${id}/`));
        const numbers = [...text.matchAll(/<Prefix>[A-Z]{4}\/(\d+)\/<\/Prefix>/g)].map(m => +m[1]).sort((a, b) => a - b);
        if (!numbers.length) return null;
        const timeOf = async i => ((await nexradList(NEXRAD_LIVE, `${id}/${numbers[i]}/`, null, 1))[0] || '').split('/')[2] || '';
        const first = await timeOf(0);
        let low = 0, high = numbers.length; // the newest is at or after low, and before high
        while (high - low > 1) {
            const step = Math.max(1, Math.ceil((high - low) / 8)), tries = [];
            for (let i = low + step; i < high; i += step) tries.push(i);
            const times = await Promise.all(tries.map(timeOf));
            const drop = times.findIndex(t => t < first);
            const end = drop < 0 ? high : tries[drop];
            low = drop < 0 ? tries[tries.length - 1] : (drop ? tries[drop - 1] : low);
            high = end;
        }
        return numbers[low];
    }

    function startLiveSweep() {
        const state = stationRadar;
        if (!state) return;
        state.liveRun = null; // ends the one before
        if (!state.live || !state.station) return;
        const run = state.liveRun = {};
        followLiveSweep(state, state.station, run);
    }

    async function followLiveSweep(state, station, run) {
        const going = () => stationRadar === state && state.liveRun === run;
        const pause = ms => new Promise(resolve => setTimeout(resolve, ms));
        let volume = null, stamp = '', last = '', plan = null, takeAll = false, joining = true, movedAt = 0;
        const pieceOf = key => +key.split('-')[2];
        const open = (number, key) => { volume = number; stamp = key.split('/')[2].slice(0, 15); last = ''; plan = null; takeAll = false; movedAt = Date.now(); };

        while (going()) {
            if (document.hidden) { await pause(1000); continue; }
            try {
                if (volume === null || Date.now() - movedAt > 15 * 60000) { // starting, or back after a long pause
                    const number = await newestVolume(station.id);
                    const key = number && (await nexradList(NEXRAD_LIVE, `${station.id}/${number}/`, null, 1))[0];
                    if (!going()) return;
                    if (!key) { state.liveProblem = true; updateStationRadarInfo(); await pause(30000); continue; }
                    joining = true;
                    open(number, key);
                }
                const folder = `${station.id}/${volume}/`;
                const keys = (await nexradList(NEXRAD_LIVE, folder, last || folder + stamp)).filter(k => k.startsWith(folder + stamp));
                if (!going()) return;
                if (keys.length) { last = keys[keys.length - 1]; movedAt = Date.now(); }
                const intro = keys.find(k => pieceOf(k) === 1);
                if (intro) {
                    const read = await nexradRead('level2', await nexradFetch(NEXRAD_LIVE + intro));
                    if (read.plan) plan = nexrad.lowestPieces(read.plan);
                }
                let wanted = keys.filter(k => pieceOf(k) > 1 && (takeAll || !plan || plan.wanted.has(pieceOf(k))));
                if (joining) { wanted = wanted.slice(-6); joining = false; } // just the latest sweep
                const pieces = await Promise.all(wanted.map(async k => nexradRead('level2', await nexradFetch(NEXRAD_LIVE + k))));
                if (!going()) return;
                pieces.forEach(piece => {
                    const low = piece.radials.filter(r => r.gates && !r.doppler && r.elevation <= (plan ? plan.low + 0.1 : 0.7));
                    // The radar is not keeping to its plan: look at everything until the next volume
                    if (plan && !low.length) takeAll = true;
                    if (!low.length) return;
                    if (!state.grid) state.grid = nexrad.emptyGrid();
                    low.forEach(r => {
                        nexrad.putRadial(state.grid, r.azimuth - r.width / 2, r.width, r.gates);
                        state.liveTime = Math.max(state.liveTime, r.time);
                    });
                });
                if (pieces.length) {
                    state.liveProblem = false;
                    state.layer.setGrid(state.grid);
                    updateStationRadarInfo();
                }
                // On to the next volume when this one has ended, or seems to have been broken off
                if (/-E$/.test(last) || Date.now() - movedAt > 20000) {
                    const next = volume % 999 + 1;
                    // The folder may still hold a volume from the last time round
                    const key = (await nexradList(NEXRAD_LIVE, `${station.id}/${next}/`, `${station.id}/${next}/${stamp}~`, 1))[0];
                    if (!going()) return;
                    if (key) { open(next, key); continue; }
                }
                await pause(2500);
            } catch (e) {
                if (!going()) return;
                state.liveProblem = true;
                updateStationRadarInfo();
                await pause(8000);
            }
        }
    }

    // --- The badge ---
    function updateStationRadarInfo() {
        const info = document.getElementById('stationRadarInfo'), state = stationRadar;
        if (!info) return;
        if (!state) {
            info.style.display = 'none';
            positionMapBadges();
            return;
        }
        if (!info.firstChild) { // built once, so that a tap is never lost to a redraw
            const stops = NEXRAD_COLOURS.map(c => `rgba(${c[1]},${c[2]},${c[3]},${c[4]}) ${((c[0] - 5) / 70 * 100).toFixed(0)}%`).join(', ');
            info.innerHTML = '<div class="srad-text"></div>' +
                `<div class="srad-key"><span>5</span><i style="background:linear-gradient(to right, ${stops})"></i><span>75 dBZ</span></div>` +
                '<div class="srad-buttons"><button type="button" class="srad-live">Live</button><button type="button" class="srad-lock"></button></div>';
            info.querySelector('.srad-live').addEventListener('click', () => {
                if (!stationRadar) return;
                stationRadar.live = !stationRadar.live;
                stationRadar.liveProblem = false;
                startLiveSweep();
                updateStationRadarInfo();
            });
            info.querySelector('.srad-lock').addEventListener('click', () => {
                if (!stationRadar || !stationRadar.station) return;
                stationRadar.locked = stationRadar.locked ? null : stationRadar.station.id;
                selectStation();
                updateLayerActiveState();
            });
        }
        const station = state.station, clock = ms => new Date(ms).toISOString().slice(11, 16) + 'Z';
        const time = Math.max(state.time, state.liveTime);
        let text, problem = false;
        if (state.failed) { text = 'Radar could not be loaded'; problem = true; }
        else if (!state.ready) text = 'Radar: loading…';
        else if (!station) { text = 'No US radar covers the middle of the map'; problem = true; }
        else {
            text = `${station.id} ${station.name} · `;
            if (!time) {
                problem = !!state.problem;
                text += state.problem === 'silent' ? `NO DATA in the last ${NEXRAD_MAX_AGE_MIN} min` : state.problem ? 'NO DATA: connection problem' : 'loading…';
            } else {
                const seconds = Math.max(0, Math.round((_nowAccurate() - time) / 1000));
                const age = seconds < 90 ? `${seconds} s ago` : `${Math.round(seconds / 60)} min ago`;
                if (state.live && state.liveTime >= state.time && seconds < 600) text += seconds < 20 ? 'live · sweeping now' : `live · last sweep ${age}`;
                else text += `${clock(time)} · ${age}`;
                if (state.live && state.liveProblem) text += ' · live feed not available';
                else if (state.live && !state.liveTime) text += ' · joining live…';
                if (state.problem === 'offline') text += ' · connection problem';
                problem = seconds > 900;
            }
            if (!state.locked && state.nearest && state.nearest !== station && state.silent.has(state.nearest.id)) text += ` (${state.nearest.id} is not reporting)`;
        }
        const line = info.querySelector('.srad-text');
        if (line.textContent !== text) line.textContent = text;
        info.classList.toggle('srad-problem', problem);
        info.querySelector('.srad-live').setAttribute('aria-pressed', String(!!state.live));
        const lock = info.querySelector('.srad-lock'), label = state.locked ? 'Station fixed' : 'Nearest station';
        if (lock.textContent !== label) lock.textContent = label;
        lock.setAttribute('aria-pressed', String(!!state.locked));
        info.querySelector('.srad-buttons').style.display = station ? '' : 'none';
        info.style.display = 'block';
        positionMapBadges();
    }

    // "saved": the station it was fixed on at the last visit, or "auto"
    async function toggleStationRadar(saved) {
        if (!mapInstance) return;
        const btn = document.getElementById('stationRadarBtn');
        if (stationRadar) {
            const state = stationRadar;
            stationRadar = null;
            clearInterval(state.poll);
            clearInterval(state.tick);
            mapInstance.off('moveend', selectStation);
            [state.layer, state.ring, state.sites].forEach(layer => { if (layer) mapInstance.removeLayer(layer); });
            btn.classList.remove('station-radar-active');
            updateStationRadarInfo();
            updateLayerActiveState();
            return;
        }
        if (radarRefreshInterval) toggleRadar(); // the two radar pictures take turns
        const state = stationRadar = {
            locked: saved && saved !== 'auto' ? saved : null, station: null, nearest: null, live: false, liveTime: 0,
            time: 0, grid: null, silent: new Map(), markers: new Map(), ready: false
        };
        btn.classList.add('station-radar-active');
        updateStationRadarInfo();
        updateLayerActiveState();
        try {
            await loadNexradReader();
        } catch (e) {
            state.failed = true;
            if (stationRadar === state) updateStationRadarInfo();
            return;
        }
        if (stationRadar !== state) return; // turned off in the meantime
        state.ready = true;
        const pane = mapInstance.getPane('stationRadarPane') || mapInstance.createPane('stationRadarPane');
        pane.style.zIndex = 610;
        state.sites = L.layerGroup(nexrad.STATIONS.map(s => {
            const marker = L.marker([s.lat, s.lon], {
                pane: 'stationRadarPane', title: `${s.id} ${s.name} radar`, alt: `${s.id} ${s.name} radar`,
                icon: L.divIcon({ className: 'srad-site', html: `<span>${s.id}</span>`, iconSize: [40, 28] })
            });
            marker.on('click', () => {
                if (stationRadar !== state) return;
                state.locked = state.locked === s.id ? null : s.id; // a second tap goes back to the nearest
                selectStation();
                updateLayerActiveState();
            });
            state.markers.set(s.id, marker);
            return marker;
        }));
        const showSites = () => { // names would cover each other further out
            const show = mapInstance.getZoom() >= 5;
            if (show !== mapInstance.hasLayer(state.sites)) show ? state.sites.addTo(mapInstance) : mapInstance.removeLayer(state.sites);
        };
        state.sitesShown = showSites;
        showSites();
        mapInstance.on('moveend', selectStation);
        state.poll = setInterval(() => { if (!document.hidden) refreshStationRadar(); }, 20000);
        state.tick = setInterval(() => { dropOldRadar(state); updateStationRadarInfo(); }, 1000);
        selectStation();
    }

""")
sub("        if (!state || !state.ready) return;\n        const station = chooseStation(state);\n",
    "        if (!state || !state.ready) return;\n        state.sitesShown();\n        const station = chooseStation(state);\n")
open(path, 'w', encoding='utf-8', newline='').write(page)
