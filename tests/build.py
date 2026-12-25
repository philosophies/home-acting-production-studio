"""Rebuild hosted Academy from the unchanged offline edition."""
from pathlib import Path
import re

root = Path(__file__).resolve().parents[1]
html = (root/'setup-kit/Home Acting and Production Studio Academy.html').read_text('utf8')
js = (root/'selftape/academy.js').read_text('utf8')
start = html.index('try {\n  const raw = localStorage')
end = html.index('const el =', start)
html = html[:start] + js + '\n' + html[end:]
html = re.sub(r'<ol><li><strong>Laptop:.*?</ol>', '<p>Open Academy from the studio on either device. Export your standalone progress first, then import it here once. An import replaces shared work.</p>', html)
html = html.replace('Progress lives in this browser when storage is available.', 'All signed-in studio devices share one learner record.')
html = html.replace('<body>', '''<body>
<style>[hidden]{display:none!important}html{scroll-padding-top:9rem}.vp-academy-top{position:sticky;top:0;z-index:5;display:flex;gap:8px 12px;flex-wrap:wrap;align-items:center;padding:8px 12px;background:var(--bg)}.studio-nav{display:flex;flex-wrap:wrap;gap:0 12px;flex-basis:100%}#sync:empty{display:none}</style><div class="wrap screen-only vp-academy-top">
<nav aria-label="Studio" class="studio-nav"><a href="/#home">Home</a><a href="/projects">Projects</a><a href="/#scenes">Scenes</a><a href="/#takes">Takes</a><a href="/#make">Make</a><a href="/edit">Edit</a><a href="/#library">Library</a><a href="/academy" aria-current="page">Academy</a></nav>
<span id="sync" role="status" style="flex:1;min-width:150px">Opening progress…</span>
<button id="retry" hidden>Retry</button></div>''')
html = html.replace('<main id="main"', '<main inert id="main"')
# The Studio's book layout (studio.css): the title band is the left page, the guide the right one.
html = html.replace('<body>', '<body class="b-book">').replace('<header><div class="wrap">', '<div class="b-spread b-two"><div class="pg"><header><div class="wrap">')
html = html.replace('</div></header>\n<main ', '</div></header></div>\n<div class="pg"><main ').replace('</main>\n', '</main></div></div>\n')
html = html.replace("d.dataset.look=m?m[1]:'studio'", "d.dataset.look=m?m[1]:'prompt_book'")
html = html.replace('<script>', '<script type="module">')
html = html.replace('controls.append(hint);','controls.append(hint); attach(controls,note);')
html = html.replace('criteria.split(', 'practice(card,index);\n    criteria.split(')
html = html.replace('function updateProgress() {', 'function updateProgress() {\n  portfolio();')
html = html.replace("byId('action').textContent = saved ? 'Backup imported and saved.' : 'Backup loaded for this session.';", "byId('action').textContent = 'Backup loaded. Check the save status above.';")
html = html[:html.rindex('renderModules();')] + 'await start();\n</script><script src="/project-bar.js"></script></body></html>\n'
assert 'localStorage' not in html and 'practice(card,index);' in html
(root/'selftape/academy.html').write_text(html, encoding='utf8')
