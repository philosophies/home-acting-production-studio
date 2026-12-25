"""Read-only preview, followed by explicit creation of a new project."""
import io
import json
import os
from pathlib import Path
import re
import secrets
import tempfile
import time
import xml.etree.ElementTree as ET
import zipfile

import acting

LIMIT = 200_000
HEADER = re.compile(r'^(?:INT\.|EXT\.|INT/EXT\b|I/E\b|SCENE\b)', re.I)


def checked(text):
    if not isinstance(text, str) or not text.strip() or '\0' in text:
        raise ValueError('Choose a nonempty text script.')
    if len(text) > LIMIT:
        raise ValueError('Over 200,000 characters. Import one act at a time.')
    text.encode('utf8')
    return text.replace('\r\n','\n').replace('\r','\n').lstrip('\ufeff')


def word(raw):
    """Only the main document body. No extraction to disk or external resources."""
    try:
        with zipfile.ZipFile(io.BytesIO(raw)) as z:
            entry = z.getinfo('word/document.xml')
            if entry.file_size > 5_000_000:
                raise ValueError('Document too large. Export as plain text.')
            xml = z.read(entry)
        if '<!DOCTYPE' in xml.decode('utf-8-sig') or b'\0' in xml:
            raise ValueError('Export this document as UTF-8 text.')
        ns = '{http://schemas.openxmlformats.org/wordprocessingml/2006/main}'
        body = ET.fromstring(xml).find(ns+'body')
        if body is None:
            raise ValueError('No readable document body.')
        return checked('\n'.join(''.join((n.text or '') if n.tag == ns+'t' else
            '\n' if n.tag in (ns+'br',ns+'cr') else ' ' if n.tag == ns+'tab' else ''
            for n in p.iter()) for p in body.iter(ns+'p')))
    except (zipfile.BadZipFile, KeyError, RuntimeError, ET.ParseError, OSError, UnicodeError) as exc:
        raise ValueError('Cannot read this DOCX. Export it as UTF-8 text.') from exc


def sections(text):
    starts = [m.start() for m in re.finditer(r'(?im)^(?=[ \t]*(?:INT\.|EXT\.|INT/EXT\b|I/E\b|SCENE\b))',text)]
    starts = sorted(set([0]+starts+[len(text)]))
    return [text[a:b] for a,b in zip(starts,starts[1:]) if text[a:b].strip()]


# "SCENE START" says that it begins, not where: the place is the script's own Setting.
NO_PLACE = re.compile(r'^SCENE(?:\s+(?:STARTS?|BEGINS?|OPENS|ENDS?|\d+|[IVX]+|ONE|TWO|THREE))?\s*[:.\-\u2013]?$', re.I)
NOTE_MAX = 60


def brief(note):
    """A long direction, cut at a word: the whole one stays in the original text."""
    return note if len(note)<=NOTE_MAX else note[:NOTE_MAX-1].rsplit(' ',1)[0].rstrip(' ,;:')+'\u2026'


ACTION_MAX = 600    # what happens in a shot, as the script tells it


def did(shot, text):
    """Add what the script says happens to a shot, once."""
    if text and text not in shot['action']:
        shot['action'] = (shot['action']+' '+text).strip()[:ACTION_MAX]


LINE_MAX = 400      # the most Make takes in one line
SENTENCE = re.compile(r'(?:(?<=[.!?…])|(?<=[.!?…]["\'”’)]))(?<!\bMr\.)(?<!\bMrs\.)(?<!\bMs\.)(?<!\bDr\.)\s+')


def speech(text):
    """A long speech as several lines, cut only between sentences. A sentence too long by itself stays whole."""
    if len(text) <= LINE_MAX:
        return [text]
    out = []
    for s in SENTENCE.split(text):
        if out and len(out[-1])+1+len(s) <= LINE_MAX:
            out[-1] += ' '+s
        else:
            out.append(s)
    return out


def plan(api, data):
    source = checked(data.get('text'))
    parts = sections(source)
    if len(parts)>1000:
        raise ValueError('Too many scene headings. Import one act at a time.')
    selection = data.get('section',-1)
    if type(selection) is not int or not -1 <= selection < len(parts):
        raise ValueError('Choose a section again.')
    front = api.script_front(source)
    captions = []
    for i,part in enumerate(parts):
        first = part.strip().split('\n',1)[0].strip()
        captions.append(first[:100] if HEADER.match(first) else 'Opening')
    chosen = list(range(len(parts))) if selection<0 else [selection]
    names, shots, skipped = [], [], []
    for i in chosen:
        parsed = api.parse_script(parts[i])
        lines, last = parsed['lines'], parsed.get('action','')
        if data.get('cartoon'):         # a scene keeps its speeches whole; Make needs shorter lines
            lines = [line | {'spoken':s,'direction':line['direction'] if not k else ''}
                     | ({} if not k else {'action':''}) for line in lines for k,s in enumerate(speech(line['spoken']))]
        place = front['setting'][:900] if captions[i]=='Opening' or NO_PLACE.match(captions[i]) else captions[i]
        if not lines and not (captions[i]=='Opening' and front['header']) and not NO_PLACE.match(captions[i]):
            if data.get('silent') and last:
                shots.append(dict(heading=captions[i],place=place,who=[],lines=[],action=last[:ACTION_MAX]))
            else:
                skipped.append(captions[i])
        shot = None
        for line in lines:
            who = line['who']
            if who not in names:
                names.append(who)
            if shot is None or len(shot['lines'])>=6 or (who not in shot['who'] and len(shot['who'])>=4):
                shot = dict(heading=captions[i],place=place,who=[],lines=[],action='')
                shots.append(shot)
            did(shot,line.get('action'))
            if who not in shot['who']:
                shot['who'].append(who)
            shot['lines'].append(dict(who=who,text=line['spoken'],note=brief(line['direction']) if data.get('cartoon') else line['direction']))
        if lines:
            did(shot,last)
    for shot in shots:                  # a quiet shot has whoever its action names
        if not shot['lines']:
            shot['who'] = [n for n in names if re.search(rf'\b{re.escape(n)}\b',shot['action'],re.I)][:4]
    if data.get('cartoon'):             # a face and a gesture for each line, for her to change
        said = [line for shot in shots for line in shot['lines']]
        for line,choice in zip(said,acting.quick(api,[line | {'shot':n} for n,shot in enumerate(shots) for line in shot['lines']])):
            line.update(choice)
    issue = ''
    bad = next(((n,l) for n,sh in enumerate(shots,1) for l in sh['lines'] if len(l['text'])>LINE_MAX), None)
    if any(len(part.strip().splitlines()[0])>100 and HEADER.match(part.strip()) for part in (parts[i] for i in chosen)):
        issue='Shorten scene headings to 100 characters for Make.'
    elif len(shots)>60:
        issue='More than 60 shots. Choose one scene or shorten this part.'
    elif bad:
        n, l = bad
        where = f'Shot {n}, {l["who"]}, "{l["text"][:40].strip()}…": '
        issue = where+'this sentence is over 400 characters. Break it into shorter sentences.'
    return dict(sections=captions, characters=names, shots=shots, skipped=skipped, issue=issue,
                acting=bool(data.get('cartoon') and api.scene_mod() and api.scene_mod().cast(api.PIPE)),
                helper=os.path.exists(api.LLM_EXE) and os.path.exists(api.LLM_MODEL),
                title=front['title'][:60], header=front['header'], about=front['cast'],
                selected=parts[selection] if selection>=0 else source)


def fits(api, shots, mapping):
    """A gesture chosen before the parts were cast, for somebody without a drawing of it: the nearest one they have."""
    scene = api.scene_mod()
    people, pairs = (scene.cast(api.PIPE), scene.pairs()) if scene else ({}, {})
    for shot in shots:
        before, chosen = {}, {}
        for line in shot['lines']:
            if line.get('pose'):
                chosen.setdefault(line['who'],set()).add(line['pose'])
        for line in shot['lines']:
            p, pose, done = people.get(mapping[line['who']]), line.get('pose'), before.setdefault(line['who'],[])
            # what they hold in some drawings (a mug) must not come and go: with one free-handed gesture in a shot, all are
            can = p['poses'] if p else []
            if p and 'ready' in can and not chosen.get(line['who'],set()) <= set(p['holding']):
                can = [g for g in can if g not in p['holding']]
            if p and pose and pose not in can:
                feel = scene.feels(line['text'],line.get('feel'))
                line['pose'] = scene.pick([g for g in pairs.get(feel[0][1] if feel else '',['talk','explain']) if g in can],done) or ''
            done.append(line.get('pose') or None)


def create(api, data, preview, cast):
    title = data.get('title')
    if not isinstance(title,str) or not 1<=len(title.strip())<=60:
        raise ValueError('Enter a cartoon title up to 60 characters.')
    if preview['issue'] or not preview['shots']:
        raise ValueError(preview['issue'] or 'No dialogue found.')
    mapping = data.get('mapping')
    if not isinstance(mapping,dict) or set(mapping)!=set(preview['characters']) or any(
            not isinstance(v,str) or v not in cast for v in mapping.values()):
        raise ValueError('Choose a Library character or your own recorded part for each speaker.')
    if len(set(mapping.values()))!=len(mapping):
        raise ValueError('Choose a different character for each speaker.')
    said = [line for shot in preview['shots'] for line in shot['lines']]
    chosen = data.get('acting')
    if isinstance(chosen,list) and len(chosen)==len(said) and all(isinstance(c,dict) for c in chosen):
        for line,c in zip(said,chosen):
            line.update(feel=c.get('feel'),pose=c.get('pose'))
    fits(api,preview['shots'],mapping)
    shots = []
    for shot in preview['shots']:
        place = shot['place']
        shots.append(dict(who=[mapping[n] for n in shot['who']], where='draw' if place else '', draw=place, action=shot['action'],
            lines=[line | {'who':mapping[line['who']]} for line in shot['lines']]))
    root = Path(api.ANIM)
    root.mkdir(parents=True,exist_ok=True)
    name = 'story_'+secrets.token_hex(8)
    with tempfile.TemporaryDirectory(prefix='_draft_',dir=root) as tmp:
        path = Path(tmp)
        for folder in ('art','voices','lines','shots','work'):
            (path/folder).mkdir()
        (path/'script.txt').write_text(api.BOARD_HEAD,'utf8')
        api.jwrite(str(path/'make.json'),dict(title=title.strip(),owner='performer',imported=True,roles=mapping,front=preview['header'][:4000],created=time.strftime('%Y-%m-%dT%H:%M:%S')))
        api.make_board(name,{'shots':shots},draft=tmp)
        (path/'work'/'source.txt').write_text(preview['selected'],'utf8')
        os.rename(tmp,root/name)
    return {'id':name}


def handle(api, h):
    try:
        size=int(h.headers.get('Content-Length','0'))
        if not 0<size<=8_000_000 or h.headers.get('X-Studio-Script')!='1':
            raise ValueError('Choose a script up to 8 MB.')
        raw=h.body(8_000_000)
        if h.path=='/api/scripts/word':
            return h.send(200,{'text':word(raw)})
        data=json.loads(raw)
        if not isinstance(data,dict):
            raise ValueError('Invalid script.')
        if h.path=='/api/scripts/acting':
            said=data.get('lines')
            return h.send(200,{'lines':acting.quick(api,said) if data.get('quick') else acting.helped(api,said,data.get('about'))})
        preview=plan(api,data)
        cast={'performer':'Me · record my own lines'}
        if data.get('cartoon') and api.ascript() is None:
            raise ValueError('Cartoon tools are unavailable on this studio.')
        if data.get('cartoon'):
            for c in api.library()['characters']:
                if c['key']!='performer' and (c.get('state')=='ready' or c.get('ready')):
                    cast[c['key']]=c['name']+('' if c.get('speaks') else ' · needs recording')+('' if c.get('can_act') or not preview['acting'] else ' · picture only')
        if h.path=='/api/scripts/cartoon':
            with api.MAKE_LOCK:
                return h.send(200,create(api,data,preview,cast))
        return h.send(200,preview | {'cast':cast})
    except (ValueError,RecursionError) as exc:
        return h.send(400,{'error':str(exc)})
    except OSError:
        return h.send(503,{'error':'Could not store this draft. Check studio storage.'})
