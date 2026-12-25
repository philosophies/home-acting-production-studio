"""Opt-in Vlo development runtime. Serve only authenticated, pinned local assets."""
import hashlib
import os
from pathlib import Path

ENTRY = "index-BaXEAiXc.js"
STYLE = "index-DQHbh7Nv.css"
ASSETS = {
    '__vite-browser-external-BIHI7g3E.js': '82507b0bb9ac4affaeb17c40968d830cbd6d14a2ffa04d8994faf1a78e58e1b5',
    'AssetService-B8q_HO27.js': 'a8f9fa95e7cb2289b8edca9e3fb339e7b56a82def697f2390c3cfc000ddcd5f2',
    'browserAll-Dl70WtW5.js': '476bf4f660d60c3466e9e7fd5bb62d377d2a4891ae49c926005938dcf6e0a62c',
    'brushBufferRegistry-ChEltGPn.js': '7bb9b1c0e42793390e41e7e520d9096bbc1061e2deddc45ee8187addac357ea2',
    'compositeRasterDimensions-DVlbUKx2.js': '8c58869c2a1578976b970065c8226178103a65bb1691c4ae8802108cec44036f',
    'decoder.worker-4U6jnV_T.js': '0de3a4488b13e620849f5353eeb18c641d87af8f04e529b0e72163b035ec6d05',
    'index-BaXEAiXc.js': 'edaa7abd7adbb8c873194efb83cdd15dbd042090381ec8b6a7d67bface03edc8',
    'index-DQHbh7Nv.css': '2bd48c4df3f3b0ba919f0aed8be191c2722176f9ef6c21337c44aa6a01683648',
    'mediabunny-aac-encoder-BdhJHuzW.js': 'bfed487f01f7ce88b510fb8fbc17c18e5602dc78015de94f6c5b0d8d414adbb8',
    'mp4-YBRi_559.wasm': '2ae3801e3e1d0c283f957e80b7766a7fe2edcdb99c678b1d9fda54a2abf61f59',
    'renderSelectionToVideoFile-_NDJD3CF.js': '0f3676b21423ed851b89b65bacb47ba117d17a1d518170488fb01b7f0b426303',
    'vendor-editor-CtdBEN2k.js': '9ff1de8c7b68927cdf8453c59e136d3de6608816bc13bd6c5c196fd730b375eb',
    'vendor-editor-Umzr9A3A.css': '15c73a6260c5c709bccc6e48d751ae380b42c29075a8d55134746dbd016651c7',
    'vendor-mui-C8rlBIMS.js': 'b23e2bead1fd6dae426a3b5a40097189196e87f08e1b48b7d022ec0d6943b2cf',
    'vendor-pixi-uB8C6lNz.js': '7de17648a56a481d5bf8de79bc9cd9993e2e6d737a68140a17516a1a02b67e97',
    'vendor-react-DbMtM6p-.js': '8bbba549c1686ffbc1e8abef025e0213e9b7d293cc1a6a55ff3e207cd28cd37f',
    'vlo-DwZ6cftN.svg': '575b5b9dd78aaa2862ec723f011a2edc4568793cd50673d432564e6f08939b2e',
    'webworkerAll-CA0VsI_v.js': 'bdac65aac18fea309895561f6274a901ea9c7954acfbb7af0aeb337579cc29d8',
}
TYPES = {".js": "text/javascript", ".css": "text/css", ".wasm": "application/wasm", ".svg": "image/svg+xml"}


def runtime():
    setting = os.environ.get("VP_VLO_DEV_RUNTIME")
    if not setting:
        return None
    folder = Path(setting).resolve() / "assets"
    for name in (ENTRY, STYLE):
        if checked_asset(folder, name) is None:
            return None
    return folder


def checked_asset(folder, name):
    if name not in ASSETS:
        return None
    file = folder / name
    if file.resolve().parent != folder or not file.is_file():
        return None
    try:
        content = file.read_bytes()
    except OSError:
        return None
    return content if hashlib.sha256(content).hexdigest() == ASSETS[name] else None


def source_archive():
    value=os.environ.get("VP_VLO_DEV_SOURCE_ARCHIVE")
    if not value:
        return None
    path=Path(value).resolve()
    return path if path.name=="Vlo-Corresponding-Source.zip" and path.is_file() else None


def handle(handler, here):
    path = handler.path.split("?", 1)[0]
    folder = runtime()
    if path == "/vlo/status":
        return handler.send(200, {"enabled": folder is not None,"sourceAvailable":source_archive() is not None})
    if folder is None:
        return handler.send(404, {"error": "Vlo development runtime unavailable"})
    if path == "/vlo/source.zip":
        archive=source_archive()
        if archive is not None:
            return handler.send(200,archive.read_bytes(),"application/zip",[("Content-Disposition",'attachment; filename="Vlo-Corresponding-Source.zip"')])
        return handler.send(404,{"error":"Vlo source archive unavailable"})
    if path == "/vlo/index.html":
        # Vlo's own app sets border-box sizing (its track header is exactly as wide as the ruler's offset) and
        # white icons on its dark timeline. This page mounts only the timeline, so it sets them itself.
        # A finger drag would otherwise scroll the page and cancel the trim or move; unselected clips still scroll.
        # vlo_bridge.js sets the handle width between drags: Vlo misreads the drag distance if the handle resizes along with its clip.
        html = f'''<!doctype html><html lang="en"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>Vlo timeline</title><link rel="stylesheet" href="/vlo/assets/{STYLE}">
<style>*,*::before,*::after{{box-sizing:border-box}}[data-testid="timeline-track-header"] .MuiIconButton-root{{color:#fff}}[data-testid^="timeline-clip-resize-handle"],[data-testid="timeline-clip"][data-selected="true"],[data-testid="timeline-ruler"] canvas{{touch-action:none}}@media(pointer:coarse){{[data-testid="timeline-toolbar"]{{height:48px!important;padding-bottom:0!important;flex-shrink:0}}[data-testid="timeline-toolbar"] button{{width:42px;height:42px}}[data-testid^="timeline-clip-resize-handle"]{{width:var(--trim-grip,18px)!important}}[data-testid^="timeline-clip-resize-handle"]::after{{width:8px!important}}[data-testid="timeline-clip-resize-handle-right"]::after{{left:auto!important;right:0!important}}[data-testid="timeline-clip-resize-handle-left"]::after{{right:auto!important;left:0!important}}}}html,body,#root{{height:100%;margin:0;overflow:hidden}}#root{{display:flex;flex-direction:column}}@media(pointer:coarse){{[data-testid="timeline-add-marker"]{{display:none!important}}}}[data-testid="timeline-detect-beats"],[data-testid="timeline-toolbar-add-adjustment"]{{display:none!important}}</style>
<script type="module" src="/vlo/assets/{ENTRY}"></script></head><body><div id="root"></div></body></html>'''
        return handler.send(200, html.encode(), "text/html; charset=utf-8")
    if path == "/vlo/lab.js":
        return handler.send(200, (Path(here) / "vlo_bridge.js").read_bytes(), "text/javascript; charset=utf-8")
    name = path.removeprefix("/vlo/assets/")
    if path.startswith("/vlo/assets/"):
        if checked_asset(folder, name) is not None:
            # The name changes whenever the file does, so a device keeps its copy instead of fetching 4 MB per visit.
            if hasattr(handler, "send_page"):
                return handler.send_page(name, TYPES[Path(name).suffix], "private, max-age=31536000, immutable", folder)
            return handler.send(200, (folder / name).read_bytes(), TYPES[Path(name).suffix])
    return handler.send(404, {"error": "Vlo asset unavailable"})
