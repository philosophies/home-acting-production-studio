"""Make a drawn character talk: mouth shapes timed to the speech sounds, on the finished art. No graphics card, no internet.

    python talk.py CHARACTER SPEECH.wav OUT.mp4 [--text "the words"]        (tts\\venv python: needs torch and Pillow)

The words are timed with the Studio's own speech recognition; the sounds inside each word come from its pronunciation.
Faces are described in cast\\family\\talk_rig.json. The art itself is never changed.
"""
import argparse,json,math,random,re,subprocess,sys,tempfile,time
from pathlib import Path
HERE=Path(__file__).resolve().parent; FPS=30; S=3; OW,OH=1080,1920
# name: half-width, opening above and below the lip line, top teeth, bottom teeth, tongue, roundness
V={'rest':(43,0,0,0,0,0,0),'MBP':(36,0,0,0,0,0,0),'FV':(35,3,5,6,0,0,0),'L':(33,5,13,4,0,9,0),'T':(37,4,6,5,3,0,0),'K':(35,5,11,4,0,3,0),
   'S':(38,4,6,5,5,0,0),'CH':(24,6,8,5,4,0,.7),'EE':(42,4,9,5,0,2,0),'EH':(38,5,17,5,0,5,0),'AH':(34,6,24,5,0,8,.1),'OH':(22,7,18,2,0,4,.9),'OO':(13,5,9,0,0,0,1),'R':(20,5,9,3,0,0,.7)}
M={**dict.fromkeys('mbp','MBP'),**dict.fromkeys('fv','FV'),**dict.fromkeys('lθð','L'),**dict.fromkeys('tdnɾ','T'),**dict.fromkeys('kɡŋhg','K'),**dict.fromkeys('sz','S'),
   **dict.fromkeys('ʃʒʧʤ','CH'),**dict.fromkeys('iɪj','EE'),**dict.fromkeys('eɛæəɚɜ','EH'),**dict.fromkeys('aɑʌɐ','AH'),**dict.fromkeys('ɔoɒ','OH'),**dict.fromkeys('uʊw','OO'),'ɹ':'R','r':'R'}
VOW=set('iɪeɛæəɚɜaɑʌɐɔoɒuʊ')

TIMER=r'''
import json,re,sys
import soundfile as sf
from pathlib import Path
from faster_whisper import WhisperModel
from kokoro_onnx.tokenizer import Tokenizer
wav,text,out,models=sys.argv[1:]
a,r=sf.read(wav,dtype='float32'); m=next(Path(models).rglob('model.bin')).parent; T=Tokenizer(); words=[]
for s in WhisperModel(str(m),device='cpu',compute_type='int8').transcribe(a,word_timestamps=True,initial_prompt=text or None)[0]:
    for w in s.words:
        t=re.sub(r"[^\w']",'',w.word)
        if t: words.append({'word':t,'start':float(w.start),'end':float(w.end),'ph':T.phonemize(t,'en-us').strip()})
Path(out).write_text(json.dumps({'len':len(a)/r,'words':words},ensure_ascii=False),encoding='utf8')
'''

def sounds(words):
    keys=[]; stress=[]; prev=-1
    for w in words:
        ph=[]; st=False
        for ch in w['ph']:
            if ch=='ː' and ph: ph[-1][1]*=1.5
            elif ch=='ˈ': st=True
            elif ch in M: ph.append([ch,(1.7*(1.35 if st else 1)) if ch in VOW else .9,st and ch in VOW]); st=st and ch not in VOW
        if not ph: continue
        if prev>=0 and w['start']-prev>.12: keys.append((prev+.03,'rest'))
        tot=sum(p[1] for p in ph); a=w['start']; span=min(w['end']-a,.17*len(ph)+.15)       # a word's time can include the silence after it
        for c,d,s in ph:
            if s: stress.append(a)
            keys.append((a,M[c])); a+=span*d/tot
        prev=a
    keys.append((prev+.05,'rest')); return sorted(keys),stress

def render(c,wav,words,part,parts,out,artdir):
    import numpy as np,soundfile as sf,torch,torch.nn.functional as F
    from PIL import Image,ImageDraw,ImageFilter
    torch.set_num_threads(3)
    N=max(1,int(words['len']*FPS)); A,B=N*part//parts,N*(part+1)//parts; keys,stress=sounds(words['words'])
    snd,r=sf.read(wav); n=r//FPS
    loud=np.array([np.sqrt((snd[i*n:(i+1)*n]**2).mean()) if (i+1)*n<=len(snd) else 0 for i in range(N)]); loud=np.clip(loud/max(1e-6,np.percentile(loud,95)),0,1)
    env=np.convolve(loud,np.hanning(13)/np.hanning(13).sum(),'same')[:N]
    def mouth(i):
        t=i/FPS+.05; k=max([j for j,x in enumerate(keys) if x[0]<=t],default=-1); now=keys[k][1] if k>=0 else 'rest'; cur=np.array(V[now],float)   # the mouth leads the sound a little
        if k+1<len(keys) and (left:=keys[k+1][0]-t)<.045: u=1-left/.045; u=u*u*(3-2*u)*.6; cur=cur*(1-u)+np.array(V[keys[k+1][1]],float)*u
        if now not in('rest','MBP'): cur[2]*=.75+.4*loud[i]
        return cur
    P=[mouth(i) for i in range(N)]
    for i in range(1,N): e=.15 if P[i][2]<1.5 else .3; P[i]=P[i]*(1-e)+P[i-1]*e                    # soft, except lips closing, which must land
    rnd=random.Random(5); blink=np.zeros(N); b=20
    while b<N-6:
        blink[b:b+5]=(.5,1,1,.6,.2); b+=rnd.randint(55,110)
    beats=np.zeros(N); look=np.zeros(N); cur=0; nx=40
    for s in stress[::2]:
        for i in range(max(0,int(s*FPS)-6),min(N,int(s*FPS)+10)): beats[i]=max(beats[i],math.exp(-((i-int(s*FPS))/4)**2))
    for i in range(N):
        if i==nx: cur=rnd.choice([-5,0,0,4]); nx+=rnd.randint(35,80)
        look[i]=cur*c.get('look',1)
    K,cx,top=c['frame']; art=Image.open(artdir/'cutout.png').convert('RGBA'); art=art.crop((0,0,art.width,min(art.height,int((OH-top)/K)+12))); W,H=art.size
    x0,y0,x1,y1=c['roi']; s_=lambda *p:[v*S for v in p]
    px=np.asarray(art).astype(float).copy(); m=Image.new('L',art.size); ImageDraw.Draw(m).polygon([tuple(p) for p in c['erase']],fill=255); m=np.asarray(m)>0
    for y in np.where(m.any(1))[0]:                              # paint the drawn mouth out with the skin either side of it
        xs=np.where(m[y])[0]; a,b=xs[0]-3,xs[-1]+3; l=px[y,a-3:a+1].mean(0); q=px[y,b:b+4].mean(0)
        if 'fill' in c: px[y,xs[0]:xs[-1]+1,:3]=c['fill']
        else: u=np.linspace(0,1,b-a+1)[:,None]; px[y,a:b+1]=l*(1-u)+q*u
    lid=tuple(c['lid']) if 'lid' in c else tuple(int(v) for v in np.asarray(art)[c['lid_at'][1],c['lid_at'][0],:3])
    big=Image.fromarray(px.round().clip(0,255).astype('uint8'),'RGBA').resize((W*S,H*S),Image.LANCZOS); face0=big.crop(s_(x0,y0,x1,y1))
    tens=lambda im:torch.from_numpy(np.asarray(im.convert('RGBa')).copy()).permute(2,0,1).float()
    base=tens(big); smooth=lambda a,b,x:(lambda u:u*u*(3-2*u))(((x-a)/(b-a)).clamp(0,1))
    rw,rh=face0.size; gy,gx=torch.meshgrid(torch.arange(rh).float()/S+y0,torch.arange(rw).float()/S+x0,indexing='ij')
    jx,jw,ja,jb,jc,jd,js=c['jaw']; jaw=torch.exp(-((gx-jx)/jw)**4)*smooth(ja,jb,gy)*(1-smooth(jc,jd,gy)); bx,by,bw,bh=c['brow']; brow=torch.exp(-(((gx-bx)/bw)**4+((gy-by)/bh)**4))
    oy,ox=torch.meshgrid(torch.arange(OH).float(),torch.arange(OW).float(),indexing='ij'); X=(ox-OW/2)/K+cx; Y=(oy-top)/K
    hw=1-smooth(*c['fade'],Y)
    if 'neck' in c: nx_,na,nb,ny=c['neck']; hw=hw*(1-smooth(na,nb,(X-nx_).abs())*smooth(ny-8,ny+8,Y))   # props beside the neck stay still
    fx,fy,fw,fh=c['face']; fc=torch.exp(-(((X-fx)/fw)**2+((Y-fy)/fh)**2)**2); RX,RY=X-c['pivot'][0],Y-c['pivot'][1]
    bg=Image.new('RGB',(OW,OH),(233,226,207)); q=ImageDraw.Draw(bg); q.rectangle([0,1350,OW,OH],fill=(196,178,148)); q.rectangle([0,1335,OW,1352],fill=(160,140,112))
    q.rounded_rectangle([90,250,470,720],18,fill=(150,190,205),outline=(120,98,72),width=16); q.line([(280,250),(280,720)],fill=(120,98,72),width=12)
    BG=torch.from_numpy(np.asarray(bg.filter(ImageFilter.GaussianBlur(3))).copy()).permute(2,0,1).float()
    ink=tuple(c['ink'])+(255,); lash=tuple(c.get('lash',c['ink']))+(255,); up=c.get('lash_height',0); lw=c['line']; mx,my,ws,hs=c['mouth']; sm=c['smile']
    def lips(im,p):
        d=ImageDraw.Draw(im); w,u,l,tt,tb,tg,rd=p; w*=ws; u*=hs; l*=hs; at=lambda x,y:((x-x0)*S,(y-y0)*S)
        if u+l<2.2*hs:
            w=max(w,20*ws); q=sm*(1 if p[0]>40 else .7); pts=[at(mx+x,my+q*(1-(x/w)**2)) for x in np.linspace(-w,w,48)]; d.line(pts,fill=ink,width=round(lw*S),joint='curve')
            for a,b in (pts[0],pts[-1]): d.ellipse([a-lw*S/2,b-lw*S/2,a+lw*S/2,b+lw*S/2],fill=ink)
            return
        pw=.55 if rd>.5 else .75; th=np.linspace(0,math.pi,48); bend=(1-rd)*(3.2 if sm<5 else sm*.5)
        topl=[(mx+w*math.cos(a),my-u*math.sin(a)**pw*(.45 if rd<.5 else 1)-bend*math.cos(a)**2+bend*.6) for a in th]; bot=[(mx-w*math.cos(a),my+l*math.sin(a)**pw-bend*math.cos(a)**2+bend*.6) for a in th]
        poly=[at(*v) for v in topl+bot]; mask=Image.new('L',im.size); ImageDraw.Draw(mask).polygon(poly,fill=255); lay=Image.new('RGBA',im.size,(46,12,14,255)); q=ImageDraw.Draw(lay)
        band=lambda e,h:q.polygon([at(*v) for v in e]+[at(x,y+h) for x,y in e[::-1]],fill=(250,248,240,255))
        if tg>.8: q.ellipse([*at(mx-w*.62,my+l-tg*hs),*at(mx+w*.62,my+l+tg*hs*1.3)],fill=(214,104,104,255))
        if tt>.8: band(topl,tt*hs)
        if tb>.8: band(bot,-tb*hs); q.line([at(mx-w*.9,my+.5),at(mx+w*.9,my+.5)],fill=(176,160,150,255),width=S)
        im.paste(lay,(0,0),mask); d.line(poly+poly[:2],fill=ink,width=round(min(lw,4)*.85*S),joint='curve')
    ff=subprocess.Popen(['ffmpeg','-v','error','-y','-f','rawvideo','-pix_fmt','rgb24','-s',f'{OW}x{OH}','-r',str(FPS),'-i','-','-c:v','libx264','-crf','15','-pix_fmt','yuv420p',str(out)],stdin=subprocess.PIPE)
    for i in range(A,B):
        p=P[i]; im=face0.copy(); d=ImageDraw.Draw(im); el=lambda x,y,rx,ry:[(x-rx-x0)*S,(y-ry-y0)*S,(x+rx-x0)*S,(y+ry-y0)*S]
        for ex,ey,erx,ery,ix,iy,ir in c['eyes']:
            d.ellipse(el(ix,iy,ir+2.6,ir+2.6),fill=(252,252,250,255)); d.ellipse(el(ix+look[i],iy,ir,ir),fill=tuple(c['iris'])+(255,))
            if 'glint' in c: gx_,gy_,gr=c['glint']; d.ellipse(el(ix+look[i]+gx_,iy+gy_,gr,gr),fill=(255,255,255,255))
            if blink[i]>0:
                m=Image.new('L',im.size); q=ImageDraw.Draw(m); q.ellipse(el(ex,ey-up/2,erx+(1.5 if up else .5),ery+.5+up/2),fill=255); low=ey-ery+blink[i]*2*ery; q.rectangle([0,(low-y0)*S,rw,rh],fill=0) if blink[i]<1 else None
                im.paste(lid+(255,),(0,0),m)
                h=erx*math.sqrt(max(0,1-((low-ey)/ery)**2))
                if blink[i]==1: d.arc(el(ex,ey-ery*.05,erx*.95,ery*.8),15,165,fill=lash,width=round(max(2.4,up*.8)*S))
                else: d.line([((ex-h-x0)*S,(low-y0)*S),((ex+h-x0)*S,(low-y0)*S)],fill=lash,width=round(max(2,up*.7)*S))
        dy=jaw*max(0,p[2]*hs-4)*js-brow*(5*beats[i]+3*env[i]); a=F.grid_sample(tens(im)[None],torch.stack(((gx-x0)*S/(rw-1)*2-1,(gy-dy-y0)*S/(rh-1)*2-1),-1)[None],align_corners=True,padding_mode='border')[0]
        im=Image.fromarray(a.permute(1,2,0).round().clamp(0,255).byte().numpy(),'RGBa').convert('RGBA'); lips(im,p); a=base.clone(); a[:,y0*S:y1*S,x0*S:x1*S]=tens(im)
        t=i/FPS; rot=(1.5*math.sin(t*1.5)+.8*math.sin(t*3.7+1))*(.35+.8*env[i])*math.pi/180; nod=4.5*beats[i]+3*env[i]; turn=5*math.sin(t*.95+.5)*(.5+.6*env[i]); br=1.6*math.sin(t*1.7)
        sx=X+hw*RY*rot-fc*turn-hw*turn*.35; sy=Y-hw*(RX*rot+nod)-(1-hw)*br*.6-hw*br
        o=F.grid_sample(a[None],torch.stack((sx*S/(W*S-1)*2-1,sy*S/(H*S-1)*2-1),-1)[None],align_corners=True)[0]
        ff.stdin.write((o[:3]+BG*(1-o[3:]/255)).clamp(0,255).byte().permute(1,2,0).contiguous().numpy().tobytes())
    ff.stdin.close(); sys.exit(ff.wait())

def main():
    p=argparse.ArgumentParser(); p.add_argument('character'); p.add_argument('wav',type=Path); p.add_argument('out',type=Path); p.add_argument('--text',default='')
    p.add_argument('--cast',type=Path,default=HERE/'cast/family',help='folder with NAME/cutout.png'); p.add_argument('--speech',type=Path,default=HERE.parent/'selftape',help='Studio folder with venv and models')
    p.add_argument('--part',type=int); p.add_argument('--parts',type=int,default=4); p.add_argument('--words',type=Path); a=p.parse_args()
    rigs=json.loads((HERE/'cast/family/talk_rig.json').read_text(encoding='utf8')); who=a.character.lower()
    if who not in rigs or who[0]=='_': sys.exit('Set up so far: '+', '.join(k for k in rigs if k[0]!='_'))
    if a.part is not None: return render(rigs[who],a.wav,json.loads(a.words.read_text(encoding='utf8')),a.part,a.parts,a.out,a.cast/who)
    t=time.time(); tmp=Path(tempfile.mkdtemp(prefix='talk-')); wav=tmp/'say.wav'
    subprocess.run(['ffmpeg','-v','error','-y','-i',str(a.wav),'-ac','1','-ar','16000',str(wav)],check=True); (tmp/'timer.py').write_text(TIMER,encoding='utf8')
    subprocess.run([str(a.speech/'venv/Scripts/python.exe'),str(tmp/'timer.py'),str(wav),a.text,str(tmp/'words.json'),str(a.speech/'models/whisper')],check=True)
    print(who,'heard:',' '.join(w['word'] for w in json.loads((tmp/'words.json').read_text(encoding='utf8'))['words']).encode('ascii','replace').decode())
    ps=[subprocess.Popen([sys.executable,__file__,who,str(wav),str(tmp/f'{k}.mp4'),'--part',str(k),'--parts',str(a.parts),'--words',str(tmp/'words.json'),'--cast',str(a.cast)]) for k in range(a.parts)]
    if any([x.wait() for x in ps]): sys.exit('A part failed; see above')
    (tmp/'list.txt').write_text(''.join(f"file '{k}.mp4'\n" for k in range(a.parts)))
    subprocess.run(['ffmpeg','-v','error','-y','-f','concat','-safe','0','-i',str(tmp/'list.txt'),'-i',str(a.wav),'-c:v','copy','-c:a','aac','-b:a','160k','-shortest','-movflags','+faststart',str(a.out)],check=True)
    print(who,'done in',round(time.time()-t),'s')
if __name__=='__main__': main()
