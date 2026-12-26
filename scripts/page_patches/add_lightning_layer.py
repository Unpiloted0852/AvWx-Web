"""Adds the lightning map layer (LTNG button): every flash seen by the GOES-East and GOES-West
lightning mappers, fading as it ages, and EUMETSAT's Meteosat Third Generation lightning map
for Europe and Africa. Works on any copy of the page. The page also needs the HDF5 reader
lib/jsfive-0.4.2-hdf5.js next to it."""
import re, sys
path = sys.argv[1]
page = open(path, encoding='utf-8').read()
if 'L.LightningLayer' in page: sys.exit('already applied')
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
before("  /* ── Surface wind estimated from METARs ── */\n", """  /* ── Lightning from the GOES and Meteosat lightning mappers ── */
  html .layer-btn.lightning-active { background-color: #d97706 !important; border-color: #b45309 !important; color: #fff !important; box-shadow: 0 2px 10px rgba(217,119,6,.4) !important; }
  #lightningInfo {
    position: absolute; top: 7rem; left: 1rem; z-index: 1100; display: none;
    padding: 0.2rem 0.6rem; border-radius: 8px; white-space: nowrap; pointer-events: none;
    font: 700 0.65rem 'IBM Plex Mono', monospace; color: #b45309;
    background: rgba(255,255,255,.88); border: 1px solid rgba(0,0,0,.08); -webkit-backdrop-filter: blur(8px); backdrop-filter: blur(8px);
  }
  html.dark #lightningInfo { background: rgba(15,25,41,.9); border-color: rgba(255,255,255,.08); color: #fcd34d; }
  #lightningInfo .ltng-key { display: flex; align-items: center; gap: 5px; margin-top: 2px; font-size: 0.56rem; font-weight: 600; opacity: .85; }
  #lightningInfo .ltng-key i { display: inline-block; width: 56px; height: 7px; border-radius: 3px; border: 1px solid rgba(127,127,127,.45); }
""")

# --- Time badge, under the satellite one ---
after('<div id="satelliteInfo"></div>\n', '                <div id="lightningInfo"></div>\n')

# --- Layer button, after the satellite buttons ---
before('        <div class="chart-btn-row">\n', """        <button id="lightningBtn" onclick="toggleLightning()" class="layer-btn bg-white dark:bg-gray-800 text-gray-700 dark:text-gray-200 hover:bg-gray-100 dark:hover:bg-gray-700 flex items-center justify-center">
            <span class="font-black tracking-tighter leading-none" style="font-size:0.6rem">LTNG</span>
        </button>

""")

# --- Layer state, remembered between visits (off unless switched on) ---
after("    const hasWind = !!windLayer;\n", "    const hasLightning = !!lightningLayer;\n")
sub("hasWafs || hasWind || hasPirep", "hasWafs || hasWind || hasLightning || hasPirep")
after("        wind: !!windLayer,\n", "        lightning: !!lightningLayer,\n")
after("            wind: false,\n", "            lightning: false,\n")
after("    if (!!settings.wind !== !!windLayer) toggleWind();\n", """
    // Apply Lightning
    if (!!settings.lightning !== !!lightningLayer) toggleLightning();
""")

# --- The badge takes its place among the others in the top-left corner ---
sub("const badges = ['radarTimeDisplay', 'satelliteInfo']", "const badges = ['radarTimeDisplay', 'satelliteInfo', 'lightningInfo']")
sub("['radarTimeDisplay', 'satelliteInfo', 'fullscreenControls', 'mapView'].forEach",
    "['radarTimeDisplay', 'satelliteInfo', 'lightningInfo', 'fullscreenControls', 'mapView'].forEach")

# --- The layer ---
before("    // --- SURFACE WIND ---\n", r"""    // --- LIGHTNING ---
    // Two lightning mappers in orbit, each shown where it sees best, as with the imagery:
    //  - GOES-West and GOES-East (GLM): every flash from NOAA's 20-second files, read straight
    //    from NOAA's open data on AWS. A file is usually there well under a minute after its
    //    last flash. Each flash is a dot that fades from yellow to red over LIGHTNING_WINDOW_MIN.
    //  - Meteosat Third Generation (LI), Europe and Africa: EUMETSAT's Accumulated Flash Area,
    //    the area flashes covered in each 5 minutes, yellow for few flashes and red for many.
    //    EUMETSAT only offers this as a map, a few minutes behind.
    // The mappers see flashes inside cloud as well as those that reach the ground, and place
    // them to within a few km.
    const LIGHTNING_WINDOW_MIN = 10;
    const LIGHTNING_POLL_MS = 20000;            // GLM writes a new file every 20 seconds
    const LIGHTNING_MTG_CHECK_MS = 2.5 * 60000; // EUMETSAT adds a map every 5 minutes
    const LIGHTNING_READER = 'lib/jsfive-0.4.2-hdf5.js'; // reads the GLM files (HDF5)
    const LIGHTNING_STOPS = [   // age in minutes, red, green, blue, opacity
        [0, 255, 250, 190, 1], [1, 253, 224, 71, 1], [3, 245, 158, 11, 0.95], [6, 234, 88, 12, 0.8], [10, 185, 28, 28, 0.55]
    ];
    // Each satellite keeps only the flashes in its own share of the map, so a flash that both
    // see is shown once. "sectors" are those shares as [west, east] longitudes.
    const GLM_SOURCES = [
        { name: 'GOES-West', bucket: 'noaa-goes18', sat: 'G18', sectors: [[-180, -106], [150, 180]] },
        { name: 'GOES-East', bucket: 'noaa-goes19', sat: 'G19', sectors: [[-106, -37.5]] }
    ];
    const LIGHTNING_MTG = { name: 'MTG', west: -37.5, east: 80, wms: 'mtg_fd:li_afa' };

    let lightningLayer = null;
    let lightningReader = null;

    function lightningColour(age) {
        let s = 0;
        while (s < LIGHTNING_STOPS.length - 2 && age > LIGHTNING_STOPS[s + 1][0]) s++;
        const a = LIGHTNING_STOPS[s], b = LIGHTNING_STOPS[s + 1];
        const t = Math.max(0, Math.min(1, (age - a[0]) / (b[0] - a[0])));
        const v = i => a[i] + (b[i] - a[i]) * t;
        return { fill: `rgb(${Math.round(v(1))},${Math.round(v(2))},${Math.round(v(3))})`, alpha: v(4) };
    }

    // The parts of the world in view, as [west, east] longitudes between -180 and 180
    function lightningViewRanges() {
        const b = mapInstance.getBounds();
        const span = b.getEast() - b.getWest();
        if (span >= 360) return [[-180, 180]];
        const west = ((((b.getWest() + 180) % 360) + 360) % 360) - 180;
        const east = west + span;
        return east <= 180 ? [[west, east]] : [[west, 180], [-180, east - 360]];
    }

    function lightningSectorsInView(sectors) {
        return lightningViewRanges().some(([w, e]) => sectors.some(([sw, se]) => w < se && e > sw));
    }

    function glmInView(source) { return lightningSectorsInView(source.sectors); }
    function mtgLightningInView() { return lightningSectorsInView([[LIGHTNING_MTG.west, LIGHTNING_MTG.east]]); }

    function glmKeeps(source, lng) {
        return source.sectors.some(([w, e]) => lng >= w && lng < e);
    }

    // GLM file times are written as year, day of the year, hours, minutes, seconds and tenths
    function glmTime(stamp) {
        return Date.UTC(+stamp.slice(0, 4), 0, +stamp.slice(4, 7), +stamp.slice(7, 9), +stamp.slice(9, 11), +stamp.slice(11, 13)) + (+stamp[13] || 0) * 100;
    }

    function glmStamp(ms) {
        const d = new Date(ms);
        const day = Math.floor((ms - Date.UTC(d.getUTCFullYear(), 0, 1)) / 86400000) + 1;
        const two = n => String(n).padStart(2, '0');
        return { prefix: `GLM-L2-LCFA/${d.getUTCFullYear()}/${String(day).padStart(3, '0')}/${two(d.getUTCHours())}/`,
                 stamp: `${d.getUTCFullYear()}${String(day).padStart(3, '0')}${two(d.getUTCHours())}${two(d.getUTCMinutes())}${two(d.getUTCSeconds())}` };
    }

    function loadLightningReader() {
        if (window.hdf5 && window.hdf5.File) return Promise.resolve(window.hdf5);
        if (!lightningReader) {
            lightningReader = new Promise((resolve, reject) => {
                const script = document.createElement('script');
                script.src = LIGHTNING_READER;
                script.onload = () => (window.hdf5 && window.hdf5.File) ? resolve(window.hdf5) : reject(new Error('reader missing'));
                script.onerror = () => { lightningReader = null; script.remove(); reject(new Error('reader not loaded')); };
                document.head.appendChild(script);
            });
        }
        return lightningReader;
    }

    // Runs task on every item, at most "limit" at a time
    async function lightningEach(items, limit, task) {
        let next = 0;
        const worker = async () => { while (next < items.length) await task(items[next++]); };
        await Promise.all(Array.from({ length: Math.min(limit, items.length) }, worker));
    }

    if (typeof L.LightningLayer === 'undefined') {
        L.LightningLayer = L.Layer.extend({
            options: { attribution: 'Lightning: NOAA GOES GLM' },

            onAdd: function(map) {
                this._map = map;
                const addPane = (name, zIndex) => {
                    const pane = map.getPane(name) || map.createPane(name);
                    pane.style.zIndex = zIndex;
                    pane.style.pointerEvents = 'none';
                    return pane;
                };
                // Above the radar and the hazard areas, below the airport dots
                addPane('lightningMapPane', 408);
                this._canvas = L.DomUtil.create('canvas', '', addPane('lightningPane', 410));
                this._canvas.style.cssText = 'position:absolute;top:0;left:0;pointer-events:none';
                this._ratio = Math.min(window.devicePixelRatio || 1, 2);
                this._files = new Map();    // file name -> { time, lat, lng }
                this._state = new Map(GLM_SOURCES.map(s => [s, { lastKey: null, retry: [], failed: false, listed: false }]));
                this._mtgTime = null;
                this._mtgLabel = null;
                this._mtgCheckedAt = 0;

                this._mtg = new L.SatelliteWMS(`${EUMETSAT_URL}/wms`, {
                    pane: 'lightningMapPane', source: LIGHTNING_MTG, maxNativeZoom: 8, maxZoom: 20, detectRetina: true,
                    layers: LIGHTNING_MTG.wms, styles: '', format: 'image/png', transparent: true, version: '1.3.0', opacity: 0.9,
                    attribution: `Lightning &copy; EUMETSAT ${new Date().getUTCFullYear()} (MTG LI)`
                });
                this._mtg.on('tileerror', retrySatelliteTile);
                this._mtg.addTo(map);

                this._stopFollowingZoom = followMapZoom(this, map, [this._canvas]);
                map.on('zoomstart', this._zoomStarted, this);
                map.on('moveend', this._moved, this);
                map.on('resize', this._redraw, this);
                this._onVisible = () => { if (document.visibilityState === 'visible') this._schedule(0); };
                document.addEventListener('visibilitychange', this._onVisible);
                // Ages change even when no new flash arrives
                this._ageTimer = setInterval(() => this._redraw(), 30000);
                this._redraw();
                this._schedule(0);
            },

            onRemove: function(map) {
                clearTimeout(this._timer);
                clearInterval(this._ageTimer);
                this._stopFollowingZoom();
                map.off('zoomstart', this._zoomStarted, this);
                map.off('moveend', this._moved, this);
                map.off('resize', this._redraw, this);
                document.removeEventListener('visibilitychange', this._onVisible);
                map.removeLayer(this._mtg);
                this._canvas.remove();
                this._files = null;
                this._map = null;
            },

            _zoomStarted: function() { this._zooming = true; },

            _moved: function() {
                this._zooming = false;
                this._redraw();
                updateLightningInfo();
                // A satellite that has just come into view gets its flashes straight away
                if (GLM_SOURCES.some(s => glmInView(s) && !this._state.get(s).listed)) this._schedule(250);
            },

            _schedule: function(delay) {
                clearTimeout(this._timer);
                if (this._map) this._timer = setTimeout(() => this._poll(), delay);
            },

            _poll: async function() {
                if (!this._map) return;
                if (this._polling) { this._again = true; return; }
                // Nothing to fetch while the map is hidden or the screen is off
                if (document.visibilityState === 'hidden' || !this._map._container.offsetWidth) { this._schedule(LIGHTNING_POLL_MS); return; }
                this._polling = true;
                const now = _nowAccurate();
                try {
                    const work = GLM_SOURCES.filter(glmInView).map(source => this._pollGlm(source, now).catch(() => {
                        if (this._state) this._state.get(source).failed = true;
                    }));
                    if (now - this._mtgCheckedAt >= LIGHTNING_MTG_CHECK_MS) {
                        this._mtgCheckedAt = now;
                        work.push(this._refreshMtg());
                    }
                    await Promise.all(work);
                } finally {
                    this._polling = false;
                }
                if (!this._map) return;
                this._dropOld();
                this._redraw();
                updateLightningInfo();
                const again = this._again;
                this._again = false;
                this._schedule(again ? 0 : LIGHTNING_POLL_MS);
            },

            // Fetches the files of one satellite that are new since the last look
            _pollGlm: async function(source, now) {
                const state = this._state.get(source);
                const from = now - LIGHTNING_WINDOW_MIN * 60000;
                const wanted = state.retry.filter(key => !this._files.has(key));
                state.retry = [];
                // Files are filed by hour; the window can reach back into the previous one
                for (let hour = Math.floor((from - 20000) / 3600000); hour <= Math.floor(now / 3600000); hour++) {
                    const first = glmStamp(Math.max(from - 20000, hour * 3600000));
                    const prefix = first.prefix;
                    const after = state.lastKey && state.lastKey.startsWith(prefix)
                        ? state.lastKey : `${prefix}OR_GLM-L2-LCFA_${source.sat}_s${first.stamp}`;
                    const res = await fetch(`https://${source.bucket}.s3.amazonaws.com/?list-type=2&prefix=${encodeURIComponent(prefix)}` +
                        `&start-after=${encodeURIComponent(after)}`, { cache: 'no-store' });
                    if (!res.ok) throw new Error('list ' + res.status);
                    const text = await res.text();
                    for (const match of text.matchAll(/<Key>([^<]+)<\/Key>/g)) {
                        const key = match[1];
                        const end = /_e(\d{14})_/.exec(key);
                        if (!end || glmTime(end[1]) < from || this._files.has(key) || wanted.includes(key)) continue;
                        wanted.push(key);
                        if (!state.lastKey || key > state.lastKey) state.lastKey = key;
                    }
                }
                state.listed = true;
                if (!wanted.length) { state.failed = false; return; }
                const reader = await loadLightningReader();
                wanted.sort().reverse(); // newest first, so the latest flashes show soonest
                let failures = 0;
                await lightningEach(wanted, 4, async key => {
                    try {
                        const res = await fetch(`https://${source.bucket}.s3.amazonaws.com/${key}`);
                        if (!res.ok) throw new Error('file ' + res.status);
                        const file = new reader.File(await res.arrayBuffer(), key);
                        const lats = file.get('flash_lat').value, lngs = file.get('flash_lon').value;
                        const lat = [], lng = [];
                        for (let i = 0; i < lats.length; i++) {
                            if (!(Math.abs(lats[i]) <= 90 && Math.abs(lngs[i]) <= 180) || !glmKeeps(source, lngs[i])) continue;
                            lat.push(lats[i]);
                            lng.push(lngs[i]);
                        }
                        if (!this._files) return;
                        // Flashes are dated by the end of their 20-second file
                        this._files.set(key, { source: source, time: glmTime(/_e(\d{14})_/.exec(key)[1]),
                            lat: Float32Array.from(lat), lng: Float32Array.from(lng) });
                        this._queueRedraw();
                    } catch (e) {
                        failures++;
                        if (this._state) state.retry.push(key);
                    }
                });
                state.failed = failures === wanted.length;
            },

            _refreshMtg: async function() {
                const time = await latestSatelliteTime(LIGHTNING_MTG);
                if (!this._map) return;
                if (!time) {
                    // Time unknown: the service's newest map is shown, so just reload it
                    this._mtgLabel = 'latest';
                    this._mtg.setParams({ refreshed: Date.now() });
                } else if (time !== this._mtgTime) {
                    this._mtgTime = time;
                    this._mtgLabel = time.slice(11, 16) + 'Z';
                    this._mtg.setParams({ time: time });
                }
            },

            _dropOld: function() {
                const oldest = _nowAccurate() - LIGHTNING_WINDOW_MIN * 60000;
                for (const [key, file] of this._files) if (file.time < oldest) this._files.delete(key);
            },

            _queueRedraw: function() {
                if (this._redrawQueued) return;
                this._redrawQueued = true;
                requestAnimationFrame(() => { this._redrawQueued = false; this._redraw(); });
            },

            _redraw: function() {
                const map = this._map;
                if (!map || !this._files || this._zooming) return;
                const size = map.getSize(), ratio = this._ratio, canvas = this._canvas;
                if (canvas.width !== Math.round(size.x * ratio) || canvas.height !== Math.round(size.y * ratio)) {
                    canvas.width = Math.round(size.x * ratio);
                    canvas.height = Math.round(size.y * ratio);
                    canvas.style.width = size.x + 'px';
                    canvas.style.height = size.y + 'px';
                }
                L.DomUtil.setPosition(canvas, map.containerPointToLayerPoint([0, 0]));
                markDrawnView(this, map);
                const ctx = canvas.getContext('2d');
                ctx.setTransform(ratio, 0, 0, ratio, 0, 0);
                ctx.clearRect(0, 0, size.x, size.y);

                // Copies of the world in view, when zoomed out or across the date line
                const bounds = map.getBounds(), shifts = [];
                for (let k = Math.floor((bounds.getWest() + 180) / 360); k <= Math.floor((bounds.getEast() + 180) / 360); k++) shifts.push(k * 360);
                const zoom = map.getZoom();
                const radius = zoom < 4 ? 2 : zoom < 7 ? 2.6 : 3.4;
                const now = _nowAccurate();
                const files = [...this._files.values()].sort((a, b) => a.time - b.time); // newest drawn on top
                ctx.lineWidth = 0.8;
                for (const file of files) {
                    const age = Math.max(0, (now - file.time) / 60000);
                    if (age > LIGHTNING_WINDOW_MIN || !file.lat.length) continue;
                    const colour = lightningColour(age);
                    const r = age < 1 ? radius + 0.8 : radius;
                    ctx.beginPath();
                    for (let i = 0; i < file.lat.length; i++) {
                        for (const shift of shifts) {
                            const p = map.latLngToContainerPoint([file.lat[i], file.lng[i] + shift]);
                            if (p.x < -r || p.y < -r || p.x > size.x + r || p.y > size.y + r) continue;
                            ctx.moveTo(p.x + r, p.y);
                            ctx.arc(p.x, p.y, r, 0, Math.PI * 2);
                        }
                    }
                    ctx.globalAlpha = colour.alpha;
                    ctx.fillStyle = colour.fill;
                    ctx.fill();
                    // A thin dark edge keeps the dots visible on the light map and on cloud
                    ctx.strokeStyle = age < 1 ? 'rgba(255,255,255,.9)' : 'rgba(0,0,0,.5)';
                    ctx.stroke();
                }
                ctx.globalAlpha = 1;
            },

            // The newest GLM time among the satellites in view, or what is holding it up
            _glmLabel: function() {
                const inView = GLM_SOURCES.filter(glmInView);
                let newest = 0;
                for (const file of this._files.values()) if (inView.includes(file.source) && file.time > newest) newest = file.time;
                if (newest) return new Date(newest).toISOString().slice(11, 19) + 'Z';
                if (inView.every(s => this._state.get(s).failed)) return 'unavailable';
                return inView.every(s => this._state.get(s).listed) ? 'no flashes' : 'loading…';
            }
        });
    }

    // Shows how current each lightning source in view is, with a key to its colours
    function updateLightningInfo() {
        const info = document.getElementById('lightningInfo');
        if (!info) return;
        if (!lightningLayer || !mapInstance) {
            info.style.display = 'none';
            positionMapBadges();
            return;
        }
        const glm = GLM_SOURCES.some(glmInView), mtg = mtgLightningInView();
        const parts = [];
        if (glm) parts.push('GLM ' + lightningLayer._glmLabel());
        if (mtg) parts.push('MTG ' + (lightningLayer._mtgLabel ? lightningLayer._mtgLabel + ' (5 min)' : 'loading…'));
        let html = 'Lightning: ' + (parts.length ? parts.join(' · ') : 'no satellite coverage here');
        if (glm) {
            const stops = LIGHTNING_STOPS.map(s => `rgba(${s[1]},${s[2]},${s[3]},${s[4]}) ${(s[0] / LIGHTNING_WINDOW_MIN * 100).toFixed(0)}%`).join(', ');
            html += `<div class="ltng-key"><span>GLM flash age: now</span><i style="background:linear-gradient(to right, ${stops})"></i><span>${LIGHTNING_WINDOW_MIN} min</span></div>`;
        }
        if (mtg) {
            html += '<div class="ltng-key"><span>MTG flashes in 5 min: few</span><i style="background:linear-gradient(to right, #ffff00, #ff9900, #ff0000)"></i><span>many</span></div>';
        }
        if (info.innerHTML !== html) info.innerHTML = html;
        info.style.display = 'block';
        positionMapBadges();
    }

    function toggleLightning() {
        if (!mapInstance) return;
        const btn = document.getElementById('lightningBtn');
        if (lightningLayer) {
            mapInstance.removeLayer(lightningLayer);
            lightningLayer = null;
            btn.classList.remove('lightning-active');
        } else {
            lightningLayer = new L.LightningLayer();
            mapInstance.addLayer(lightningLayer);
            btn.classList.add('lightning-active');
        }
        updateLightningInfo();
        updateLayerActiveState();
    }

""")
open(path, 'w', encoding='utf-8').write(page)
