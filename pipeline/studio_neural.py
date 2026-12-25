"""Persistent development-only character generation using the isolated Ryzen worker.

Studio owns the selection, source integrity, review and accepted media. The worker
receives only a composited reference and a bounded audio excerpt.
"""
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import tempfile
import time
import uuid

JOB = re.compile(r"[a-f0-9]{24}")
IDLE_SECONDS = 30          # the worker's heartbeat between jobs
BUSY_SECONDS = 120         # its progress report during a job (slower while models load)
WAIT_SECONDS = 6 * 3600    # behind other jobs
RUN_SECONDS = 2 * 3600     # once the worker has picked it up


def digest(path):
    with Path(path).open('rb') as stream:
        return hashlib.file_digest(stream, 'sha256').hexdigest()


def read(path):
    return json.loads(Path(path).read_text(encoding='utf-8-sig'))


def write(path, data):
    path=Path(path)
    with tempfile.NamedTemporaryFile(mode='w', encoding='utf-8', dir=path.parent, delete=False) as stream:
        json.dump(data,stream); name=stream.name
    os.replace(name,path)


def folder(root, key):
    if not isinstance(key,str) or not JOB.fullmatch(key):
        raise ValueError('Invalid animation job')
    base=Path(root).resolve()/'edits'/'neural'; path=base/key
    if path.resolve()!=path:
        raise ValueError('Invalid animation path')
    return path


def queue():
    value=os.environ.get('VP_VLO_NEURAL_QUEUE')
    if not value or not os.environ.get('VP_VLO_DEV_RUNTIME'):
        return None
    path=Path(value).resolve()
    if path.name!='Vlo-Neural' or not (path/'models-verified.json').is_file():
        return None
    return path


def fresh(path, seconds):
    try:
        return time.time()-path.stat().st_mtime<seconds
    except OSError:
        return False


def online():
    """Between jobs the worker touches its heartbeat; during one it may only report that job's progress."""
    try:
        path=queue()
        return path is not None and (fresh(path/'heartbeat',IDLE_SECONDS) or any(
            fresh(job/'status.json',BUSY_SECONDS) for job in path.glob('job-*')
            if (job/'started').is_file() and not any((job/end).exists() for end in ('done.json','error','cancel'))))
    except OSError:
        return False


def expired(job, remote):
    """Waiting behind another animation is not running too long. Times are this computer's own."""
    if 'started' not in job and (remote/'started').is_file():
        job['started']=time.time()
        return False, True
    if 'started' in job:
        return time.time()-job['started']>RUN_SECONDS, False
    return time.time()-job['created']>WAIT_SECONDS, False


def reference(root, name):
    base=Path(root).resolve(); path=(base/name).resolve()
    if not path.is_relative_to(base) or path.suffix.lower()!='.png' or not path.is_file():
        raise ValueError('Reference unavailable')
    return path


def start(root, plan, edit_id, revision, index, source, image, background):
    worker=queue()
    if worker is None or not online():
        raise ValueError('Isolated Ryzen animation worker is offline')
    clip=plan['clips'][index]
    if clip['source'].startswith('edits/neural/'):
        raise ValueError('Choose an original speech clip for animation')
    length=clip['end']-clip['start']; frames=round(length*30)
    if not 3<=frames<=120:
        raise ValueError('Choose a speech clip between 0.1 and 4 seconds')
    source_hash=digest(source); ref_hash=digest(image); bg_hash=digest(background) if background else None
    selection={'edit':edit_id,'revision':revision,'index':index,'source':clip['source'],'sourceHash':source_hash,
               'start':clip['start'],'end':clip['end'],'imageHash':ref_hash,'backgroundHash':bg_hash,'projectId':plan.get('projectId'),'frames':frames}
    base=Path(root).resolve()/'edits'/'neural';base.mkdir(parents=True,exist_ok=True)
    for path in base.glob('*/job.json'):
        try:
            job=read(path)
            if job['selection']==selection and job['state'] in ('queued','review','accepted'):
                return job
        except (OSError,ValueError,KeyError):
            continue
    key=uuid.uuid4().hex[:24]; job_folder=folder(root,key);job_folder.mkdir()
    args=['ffmpeg','-v','error','-nostdin','-y','-filter_complex_threads','1']
    if background:
        args+=['-i',str(background)];base_filter='[0:v]scale=480:832,format=rgba[base]'
    else:
        args+=['-f','lavfi','-i','color=c=0x182238:s=480x832'];base_filter='[0:v]format=rgba[base]'
    args+=['-i',str(image),'-filter_complex',base_filter+';[1:v]format=rgba,scale=410:740:force_original_aspect_ratio=decrease[art];[base][art]overlay=(W-w)/2:(H-h)/2,format=rgb24[out]', '-map','[out]','-frames:v','1','-threads','1',str(job_folder/'scene.png')]
    subprocess.run(args,check=True,timeout=60)
    subprocess.run(['ffmpeg','-v','error','-nostdin','-y','-ss',str(clip['start']),'-i',str(source),'-map','0:a:0','-ac','1','-ar','16000','-af','apad','-t',str(frames/30),str(job_folder/'audio.wav')],check=True,timeout=60)
    if digest(source)!=source_hash or digest(image)!=ref_hash or (background and digest(background)!=bg_hash):
        raise ValueError('A selected source changed while preparing the animation')
    inputs={name:digest(job_folder/name) for name in ('scene.png','audio.wav')}
    job={'id':key,'selection':selection,'inputs':inputs,'state':'queued','created':time.time()};write(job_folder/'job.json',job)
    destination=worker/('job-'+key)
    try:
        destination.mkdir()
        for name,h in inputs.items():
            shutil.copyfile(job_folder/name,destination/name)
            if digest(destination/name)!=h:raise ValueError('Animation transfer hash mismatch')
        write(destination/'ready.json',{'frames':frames,'hashes':inputs})
    except (OSError,ValueError):
        job['state']='failed';write(job_folder/'job.json',job);raise
    return job


def status(root, key):
    local=folder(root,key); job=read(local/'job.json')
    if job['state']!='queued':return job
    worker=queue()
    if worker is None:return job | {'message':'Isolated worker unavailable'}
    remote=worker/('job-'+key)
    if not (remote/'done.json').is_file():
        late,changed=expired(job,remote)
        if late and remote.is_dir(): (remote/'cancel').touch(exist_ok=True)
        if late or (remote/'error').is_file() or (remote/'cancel').is_file():
            job['state']='failed';write(local/'job.json',job);return job
        if changed: write(local/'job.json',job)
        if 'started' not in job: return job | {'message':'Waiting for the animation worker.'}
        try:return job | {'message':read(remote/'status.json')['label']}
        except (OSError,ValueError,KeyError):return job
    receipt=read(remote/'done.json'); selected=job['selection']
    if receipt['host'].casefold()!='studio-host' or receipt['inputs']!=job['inputs'] or receipt['frames']!=selected['frames']:
        raise ValueError('Worker receipt mismatch')
    pending=local/'pending.mp4'; shutil.copyfile(remote/'out.mp4',pending)
    if digest(pending)!=receipt['output']:
        raise ValueError('Animation result hash mismatch')
    streams=json.loads(subprocess.check_output(['ffprobe','-v','error','-show_streams','-of','json',str(pending)],timeout=20))['streams']
    if not any(s.get('codec_name')=='h264' and int(s.get('nb_frames',0))==selected['frames'] and s.get('width')==1080 and s.get('height')==1920 for s in streams) or not any(s.get('codec_name')=='aac' and abs(float(s.get('duration',0))-selected['frames']/30)<.04 for s in streams):
        raise ValueError('Animation format or duration mismatch')
    os.replace(pending,local/'result.mp4');job['receipt']=receipt;job['state']='review';write(local/'job.json',job);return job


def cancel(root,key):
    local=folder(root,key);job=read(local/'job.json');worker=queue()
    if job['state']=='queued' and worker:
        remote=worker/('job-'+key)
        if remote.is_dir(): (remote/'cancel').touch(exist_ok=True)
        job['state']='cancelled';write(local/'job.json',job)
    return job


def result(root,key,accepted=False):
    local=folder(root,key);job=read(local/'job.json'); path=local/'result.mp4'
    if job['state'] not in ({'accepted'} if accepted else {'review','accepted'}) or not path.is_file() or digest(path)!=job['receipt']['output']:
        raise ValueError('Animation result unavailable')
    return path,job


def accept(root,key):
    path,job=result(root,key);job['state']='accepted';write(path.parent/'job.json',job);return job
