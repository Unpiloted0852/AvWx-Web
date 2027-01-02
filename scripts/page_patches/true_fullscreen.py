"""Makes the map's full-screen button fill the whole screen, like F11: the browser's own full screen
on the website, hidden system bars in the Android app (MainActivity's setFullscreen)."""
import re, sys
path = sys.argv[1]
page = open(path, encoding='utf-8', newline='').read()
if 'fillScreen' in page: sys.exit('already applied')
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

before("    // --- FULLSCREEN TOGGLE LOGIC ---\n", """    // Hides everything around the page, as F11 does. Where that is not possible (iPhone) the map
    // still fills the page. The whole page goes full screen, not just the map, because the clock
    // and the pop-up windows are outside the map.
    async function fillScreen(on) {
        if (window.Android && window.Android.setFullscreen) { window.Android.setFullscreen(on); return; }
        try {
            if (on && !document.fullscreenElement && document.documentElement.requestFullscreen) {
                await document.documentElement.requestFullscreen({ navigationUI: 'hide' });
                // The map may have been closed again in the meantime
                if (!document.getElementById('mapView').classList.contains('fullscreen-active')) await document.exitFullscreen();
            } else if (!on && document.fullscreenElement) {
                await document.exitFullscreen();
            }
        } catch (e) { /* refused by the browser: the map fills the page */ }
    }
    // Leaving with Esc or a swipe closes the full-screen map too
    document.addEventListener('fullscreenchange', () => {
        if (!document.fullscreenElement && document.getElementById('mapView').classList.contains('fullscreen-active')) toggleMapFullscreen();
    });

""")
before("        if (isFullscreen) {\n            // Entered Fullscreen\n", "        fillScreen(isFullscreen);\n")
sub("""<button id="btnEnterFullscreen" onclick="toggleMapFullscreen()\"""", """<button id="btnEnterFullscreen" onclick="toggleMapFullscreen()" title="Full screen" aria-label="Full screen\"""")
open(path, 'w', encoding='utf-8', newline='').write(page)
