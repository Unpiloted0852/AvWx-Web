"""Adds the European weather radars to the single-station radar layer that add_station_radar.py put in
the page. Needs the matching lib/nexrad-reader.js, which lists the stations and reads their files."""
import re, sys
path = sys.argv[1]
page = open(path, encoding='utf-8', newline='').read()
if 'ODIM_SCANS' in page: sys.exit('already applied')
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

sub('title="Single-station radar (US)" aria-label="Single-station radar (US)"', 'title="Single-station radar (US and Europe)" aria-label="Single-station radar (US and Europe)"')

sub("    // ── Single-station radar (US) ──────────────────────────────────────────────\n", "    // ── Single-station radar (US and Europe) ───────────────────────────────────\n")
sub("""    // (Level 2). lib/nexrad-reader.js holds the station list and reads both kinds of file.
""", """    // (Level 2). The European radars come from EUMETNET's open 24-hour store of the national
    // weather services' scans, a few minutes behind and without a live sweep.
    // lib/nexrad-reader.js holds the station list and reads all these files.
""")
sub("    const NEXRAD_RANGE_KM = 460;\n", """    const ODIM_SCANS = 'https://s3.r1.cloud.eumetsat.int/openradar-24h/';
    // Whose radars they are, for the credit each licence asks for
    const ODIM_OWNERS = {
        be: 'RMI', ch: 'MeteoSwiss', cz: 'CHMI', de: 'DWD', dk: 'DMI', ee: 'Estonian Environment Agency', es: 'AEMET',
        fi: 'FMI', fr: 'Météo-France', hr: 'DHMZ', hu: 'HungaroMet', ie: 'Met Éireann', is: 'Icelandic Met Office',
        lt: 'LHMT', mt: 'Malta International Airport', nl: 'KNMI', no: 'MET Norway', pl: 'IMGW-PIB',
        ro: 'Meteo Romania', se: 'SMHI', sk: 'SHMÚ'
    };
""")
before("    function nexradDistance(a, lat, lng)", r"""    // The newest file of a European station that has the wanted tilt in it.
    // Names: 2026/12/30/DE/deess/SCAN/deess@20261230T1215@0.5@DBZH.h5
    async function newestOdim(station) {
        const now = _nowAccurate(), since = new Date(now - NEXRAD_MAX_AGE_MIN * 60000).toISOString();
        const days = [...new Set([since.slice(0, 10), new Date(now).toISOString().slice(0, 10)])]; // two around midnight
        const from = since.slice(0, 16).replace(/[-:]/g, '');
        const lists = await Promise.all(days.map(day => {
            const folder = `${day.replace(/-/g, '/')}/${station.country.toUpperCase()}/${station.id}/${station.kind}/${station.id}@`;
            return nexradList(ODIM_SCANS, folder, folder + from);
        }));
        const files = lists.flat().map(key => {
            const [, time, tilts, contents] = key.slice(0, -3).split('@');
            const off = Math.min(...(tilts || '').split('_').map(t => Math.abs(t - nexrad.odimTilt(station.id))));
            return { key, time, off, contents: (contents || '').split('_') };
        }).filter(f => f.contents.includes('DBZH') && isFinite(f.off) &&
            // Spain and Hungary make a short-range wind scan in between
            (!/^(es|hu)$/.test(station.country) || f.contents.includes('TH')));
        const best = Math.min(...files.map(f => f.off));
        const good = files.filter(f => f.off <= best + 0.06).sort((a, b) => a.time < b.time ? -1 : a.time > b.time ? 1 : b.off - a.off);
        return good.length ? good[good.length - 1].key : null;
    }

    function radarCredit(station) {
        if (!station.country) return 'Radar: NOAA NEXRAD';
        const licence = station.country === 'fr' ? ['https://www.etalab.gouv.fr/licence-ouverte-open-licence/', 'Licence Ouverte 2.0'] : ['https://creativecommons.org/licenses/by/4.0/', 'CC BY 4.0'];
        return `Radar: ${ODIM_OWNERS[station.country]} via EUMETNET OPERA, <a href="${licence[0]}" target="_blank" rel="noopener">${licence[1]}</a>, recoloured`;
    }

""")
sub("filter(x => x.km <= NEXRAD_RANGE_KM)", "filter(x => x.km <= x.s.rangeKm)")
sub("attribution: 'Radar: NOAA NEXRAD'", "attribution: radarCredit(station)")
sub("radius: NEXRAD_RANGE_KM * 1000", "radius: station.rangeKm * 1000")
sub("""            const name = station.id.slice(1) + '_N0B_';
            const since = new Date(_nowAccurate() - NEXRAD_MAX_AGE_MIN * 60000).toISOString().slice(0, 19).replace(/[-T:]/g, '_');
            const keys = await nexradList(NEXRAD_SCANS, name, name + since);
            if (!current()) return;
            const key = keys[keys.length - 1];
""", """            let key;
            if (station.country) {
                key = await newestOdim(station);
            } else {
                const name = station.id.slice(1) + '_N0B_';
                const since = new Date(_nowAccurate() - NEXRAD_MAX_AGE_MIN * 60000).toISOString().slice(0, 19).replace(/[-T:]/g, '_');
                const keys = await nexradList(NEXRAD_SCANS, name, name + since);
                key = keys[keys.length - 1];
            }
            if (!current()) return;
""")
sub("const scan = await nexradRead('level3', await nexradFetch(NEXRAD_SCANS + key));",
    "const scan = station.country ? await nexradRead('odim', await nexradFetch(ODIM_SCANS + key)) : await nexradRead('level3', await nexradFetch(NEXRAD_SCANS + key));")
sub("if (!state.live || !state.station) return;", "if (!state.live || !state.station || state.station.country) return;")
sub("else if (!station) { text = 'No US radar covers the middle of the map'; problem = true; }", "else if (!station) { text = 'No station radar covers the middle of the map'; problem = true; }")
sub("            text = `${station.id} ${station.name} · `;\n", "            text = `${station.id.toUpperCase()} ${station.name} · `;\n")
sub("                if (state.live && state.liveTime >= state.time && seconds < 600)", "                const live = state.live && !station.country;\n                if (live && state.liveTime >= state.time && seconds < 600)")
sub("if (state.live && state.liveProblem) text +=", "if (live && state.liveProblem) text +=")
sub("else if (state.live && !state.liveTime) text +=", "else if (live && !state.liveTime) text +=")
sub("text += ` (${state.nearest.id} is not reporting)`", "text += ` (${state.nearest.id.toUpperCase()} is not reporting)`")
after("        lock.setAttribute('aria-pressed', String(!!state.locked));\n", "        info.querySelector('.srad-live').style.display = station && station.country ? 'none' : ''; // no live sweep in Europe\n")
sub("title: `${s.id} ${s.name} radar`, alt: `${s.id} ${s.name} radar`,", "title: `${s.id.toUpperCase()} ${s.name} radar`, alt: `${s.id.toUpperCase()} ${s.name} radar`,")
sub("html: `<span>${s.id}</span>`, iconSize: [40, 28]", "html: `<span>${s.id.toUpperCase()}</span>`, iconSize: [s.country ? 44 : 40, 28]")
sub("""        state.sites = L.layerGroup(nexrad.STATIONS.map(s => {""", """        const markers = nexrad.STATIONS.map(s => {""")
sub("""            state.markers.set(s.id, marker);
            return marker;
        }));
        const showSites = () => { // names would cover each other further out
            const show = mapInstance.getZoom() >= 5;
            if (show !== mapInstance.hasLayer(state.sites)) show ? state.sites.addTo(mapInstance) : mapInstance.removeLayer(state.sites);
        };
""", """            state.markers.set(s.id, marker);
            return marker;
        });
        // Further out the names would cover each other. The European radars stand closer together.
        state.sites = L.layerGroup();
        const american = markers.filter((m, i) => !nexrad.STATIONS[i].country), european = markers.filter((m, i) => nexrad.STATIONS[i].country);
        state.sites.addTo(mapInstance);
        const showSites = () => {
            const zoom = mapInstance.getZoom();
            [[american, 5], [european, 6]].forEach(([group, from]) => {
                if ((zoom >= from) === state.sites.hasLayer(group[0])) return;
                group.forEach(marker => zoom >= from ? state.sites.addLayer(marker) : state.sites.removeLayer(marker));
            });
        };
""")
open(path, 'w', encoding='utf-8', newline='').write(page)
