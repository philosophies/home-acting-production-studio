"""Ryzen only. No HTTP routes. Owner requests use the existing administrative share."""
from pathlib import Path
from contextlib import closing
import hashlib
import json
import os
import sqlite3
import subprocess
import time
import threading
import uuid

ROOT = Path(__file__).resolve().parents[1]
OPS = ROOT / '_maintenance'
TEST_HASH = '743d84112f4d90e91d6c6da5bd71c3b1f7cf40be6d97e773faa8bb9e3384e605'
QUEUES = ('studio-jobs/waiting','studio-jobs/running','rog-queue/waiting','rog-queue/running',
          'render-queue/jobs','render-queue/running')


def publish(name, data):
    tmp = OPS / (name+'.tmp')
    tmp.write_text(json.dumps(data), encoding='utf8')
    os.replace(tmp, OPS/name)


def check(db):
    if db.execute('PRAGMA quick_check').fetchone()!=('ok',):
        raise ValueError('integrity')
    row = db.execute('SELECT revision FROM learner WHERE id=1').fetchone()
    if not row:
        raise ValueError('missing learner')
    return row[0]


def backup():
    src = ROOT/'data/academy.sqlite3'
    if not src.exists():
        return {'state':'No progress database yet'}
    dest = OPS/'academy'
    dest.mkdir(exist_ok=True)
    with closing(sqlite3.connect(src.as_uri()+'?mode=ro',uri=True,timeout=3)) as db:
        revision = check(db)
        day = time.strftime('%Y%m%d')
        path = dest/(day+'.sqlite3')
        if path.exists():
            with closing(sqlite3.connect(path.as_uri()+'?mode=ro',uri=True)) as old:
                if check(old)==revision:
                    return {'state':'Verified','revision':revision,'saved':path.stat().st_mtime}
        tmp = dest/(uuid.uuid4().hex+'.partial')
        with closing(sqlite3.connect(tmp)) as copy:
            db.backup(copy)
            revision = check(copy)
        os.replace(tmp,path)
        return {'state':'Verified','revision':revision,'saved':path.stat().st_mtime}


class Probe:
    """One local synthetic prompt. Only report the outcome and timing."""
    def __init__(self, rewrite):
        self.code = None
        def check_model():
            try:
                result = rewrite(dict(kind='background',text='a sunny bakery with a blue door and two clay pots'))
                self.code = 0 if result.get('text') else 1
            except Exception:
                self.code = 1
        threading.Thread(target=check_model,daemon=True).start()

    def poll(self):
        return self.code


def launch(mode, rewrite=None):
    if mode not in ('quick','full','probe'):
        raise ValueError('Unknown test')
    if any(any((ROOT/q).iterdir()) for q in QUEUES):
        raise ValueError('Queues busy')
    heartbeat = ROOT/'render-queue/worker.json'
    if time.time()-heartbeat.stat().st_mtime>60 or json.loads(heartbeat.read_text('utf-8-sig'))['state']!='idle':
        raise ValueError('Worker unavailable')
    if mode=='probe':
        if rewrite is None:
            raise ValueError('Helper unavailable')
        return Probe(rewrite)
    script = ROOT/'Test-RyzenStudio.ps1'
    if hashlib.sha256(script.read_bytes()).hexdigest()!=TEST_HASH:
        raise ValueError('Diagnostic version changed')
    shell = Path(os.environ['SystemRoot'])/'System32/WindowsPowerShell/v1.0/powershell.exe'
    args = [str(shell),'-NoProfile','-NonInteractive','-ExecutionPolicy','RemoteSigned','-File',str(script),'-SkipDisk']
    if mode=='quick':
        args.append('-Quick')
    with (OPS/'diagnostic.log').open('ab') as log:
        return subprocess.Popen(args, cwd=ROOT, stdin=subprocess.DEVNULL,stdout=log,stderr=subprocess.STDOUT,
                                creationflags=subprocess.CREATE_NO_WINDOW)


def monitor(rewrite):
    if ROOT!=Path(r'D:\HomeActingStudio') or os.environ.get('COMPUTERNAME','').upper()!='STUDIO-HOST':
        return
    OPS.mkdir(exist_ok=True)
    proc, next_backup, state = None, 0, {}
    while True:
        try:
            now = time.time()
            if proc and proc.poll() is not None:
                state['test']=('Helper responded' if proc.poll()==0 else 'Helper failed') if isinstance(proc,Probe) else {
                    0:'Finished · check summary',2:'Stopped early · check summary',3:'Errors · check summary'
                }.get(proc.poll(),'Failed · check diagnostic log')
                proc=None
            request = OPS/'diagnostic.request'
            if request.exists():
                age=now-request.stat().st_mtime
                with request.open('rb') as f:
                    mode=f.read(16).decode('ascii','replace').strip()
                request.unlink()
                if proc or not 0<=age<120:
                    state['request']='Busy or expired'
                else:
                    try:
                        proc=launch(mode,rewrite)
                        state.update(test=mode+' running',request='Accepted',started=now)
                    except (OSError,ValueError) as exc:
                        state['request']='Rejected: '+(str(exc)[:60] if isinstance(exc,ValueError) else type(exc).__name__)
            if now>=next_backup or (OPS/'verify.request').exists():
                (OPS/'verify.request').unlink(missing_ok=True)
                try:
                    state['database']=backup()
                except (OSError,sqlite3.Error,ValueError) as exc:
                    state['database']={'state':'Check failed: '+type(exc).__name__}
                state['checked']=now
                next_backup=now+3600
            publish('status.json',state | {'time':now})
        except (OSError,ValueError):
            pass
        time.sleep(10)
