"""Makes the GOES colour satellite picture (SAT button) appear sooner: NASA's much smaller map
tiles are shown first, underneath, and each map square is covered by CIRA's sharper picture as
soon as that has arrived. The badge says "quick preview" with NASA's own image time while that is
what the middle of the map shows. Works on any copy of the page."""
import re, sys
path = sys.argv[1]
page = open(path, encoding='utf-8', newline='').read()
if 'addSatellitePreview' in page: sys.exit('already applied')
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

# --- Remember which squares got their whole CIRA picture ---
after("            await Promise.all([...needed].map(async ([key, promise]) => images.set(key, await promise)));\n",
      "            canvas._complete = [...images.values()].every(Boolean); // false: some of it could not be loaded\n")

# --- The preview layer ---
before("    // Moves every sector on to its newest image, creating or swapping its layer as needed.\n", """    // CIRA's pictures are large and can take a while. Where NASA has the same look (GOES colour),
    // its much smaller tiles are shown underneath meanwhile; each square of CIRA's picture covers
    // them as it arrives. NASA runs further behind, so the preview has its own image time.
    async function addSatellitePreview(source, layer) {
        if (!source.gibs || source.fallbackName) return; // no NASA picture with the same look
        const STEP = 10 * 60 * 1000;
        const newest = Math.floor(_nowAccurate() / STEP) * STEP - 2 * STEP;
        // All at once rather than one after another, as this is here to save time
        const stamps = await Promise.all(Array.from({ length: 9 }, async (_, i) => {
            const stamp = new Date(newest - i * STEP).toISOString().slice(0, 19) + 'Z';
            try {
                const res = await fetch(`${GIBS_URL}/${source.gibs}/default/${stamp}/${source.matrix}/0/0/0.png`, { method: 'HEAD', cache: 'no-store' });
                return res.ok ? stamp : null;
            } catch (e) { return null; }
        }));
        const found = stamps.filter(Boolean), stamp = found[0];
        if (!stamp || !satelliteLayers || satelliteLayers.get(source) !== layer) return; // none, or turned off meanwhile
        const shown = layer._previewTimes && layer._previewTimes[0];
        layer._previewTimes = found;
        if (shown === stamp) return;
        const url = satelliteTileUrl({ gibs: source.gibs, matrix: source.matrix, time: stamp });
        if (layer._preview) {
            layer._preview.setUrl(url);
        } else {
            layer._preview = new L.SatelliteTiles(url, {
                pane: 'satellitePane', source: source, maxNativeZoom: source.maxNativeZoom, maxZoom: 20,
                zIndex: 0, keepBuffer: 1, updateWhenZooming: false, attribution: 'Imagery: NASA GIBS (NOAA, JMA)'
            });
            // NASA publishes an image piece by piece, so the newest one can have holes in it:
            // a missing piece is taken from the image before it instead
            layer._preview.on('tileerror', event => {
                const tile = event.tile;
                if (!tile || tile.tagName !== 'IMG') return;
                tile._older = (tile._older || 0) + 1;
                const older = layer._previewTimes[tile._older];
                if (older) tile.src = tile.src.replace(/\\/default\\/[^/]+\\//, `/default/${older}/`);
            });
            layer._preview.on('tileload', updateSatelliteInfo);
            layer._preview.addTo(mapInstance);
        }
        updateSatelliteInfo();
    }

    function removeSatelliteLayer(layer) {
        if (layer._preview) mapInstance.removeLayer(layer._preview);
        mapInstance.removeLayer(layer);
    }

    // The tile of a layer that covers the middle of the map, once it has loaded
    function loadedCentreTile(layer) {
        if (!layer || !layer._map || layer._tileZoom === undefined) return null;
        const at = mapInstance.project(mapInstance.getCenter(), layer._tileZoom).unscaleBy(layer.getTileSize()).floor();
        const tile = (layer._tiles || {})[`${at.x}:${at.y}:${layer._tileZoom}`];
        return tile && tile.loaded ? tile.el : null;
    }

    // The image time of the preview, if that is what the middle of the map is showing rather
    // than CIRA's picture; otherwise null
    function shownPreviewTime(layer) {
        if (!layer || !layer._preview) return null;
        const sharp = loadedCentreTile(layer);
        if (sharp && sharp._complete) return null;
        const tile = loadedCentreTile(layer._preview);
        const time = tile && tile.naturalWidth ? /\\/default\\/([^/]+)\\//.exec(tile.src) : null;
        return time ? time[1] : null;
    }

""")
sub("                if (layer) mapInstance.removeLayer(layer);\n                source.time = null;\n",
    "                if (layer) removeSatelliteLayer(layer);\n                source.time = null;\n")
sub("            satelliteLayers.forEach(layer => mapInstance.removeLayer(layer));\n",
    "            satelliteLayers.forEach(removeSatelliteLayer);\n")
after("""            keepBuffer: 1, updateWhenZooming: false,
                attribution: 'Imagery: CIRA SLIDER (NOAA, JMA, EUMETSAT)'
            });
""", "            layer.on('tileload', updateSatelliteInfo); // the badge may change from the preview\n")
after("                source.shownName = source.name + (satelliteLook === 'ir' ? ' infrared' : '');\n                if (layer._drawnTime !== times[0]) {\n                    layer._drawnTime = times[0];\n                    layer.redraw(); // a newer image has arrived\n                }\n",
      "                addSatellitePreview(source, layer); // not waited for\n")

# --- The badge names the picture being looked at ---
sub("        info.textContent = source && source.timeLabel ? `Satellite: ${source.timeLabel} · ${source.shownName}` : 'Satellite: loading…';\n",
    """        let text = source && source.timeLabel ? `Satellite: ${source.timeLabel} · ${source.shownName}` : 'Satellite: loading…';
        const layer = source && satelliteLayers.get(source);
        const previewTime = shownPreviewTime(layer);
        if (previewTime) {
            text = `Satellite: ${previewTime.slice(11, 16)}Z · ${source.name} quick preview`;
        } else if (layer && layer._usesSlider && !loadedCentreTile(layer)) {
            text = 'Satellite: loading…'; // nothing is drawn there yet
        }
        if (info.textContent !== text) info.textContent = text;
""")
open(path, 'w', encoding='utf-8', newline='').write(page)
