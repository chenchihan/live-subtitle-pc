"""手動執行：收音靈敏度（真人韓文，各種音量、音效、背景音樂）"""
import sys,re,difflib,random,time,glob,numpy as np
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parent.parent))
import sherpa_onnx as so
from app.asr import Leveler, KANA, TAG
n=lambda t:"".join(c for c in t if c.isalnum())
M="/tmp/sherpa-onnx-sense-voice-zh-en-ja-ko-yue-int8-2024-07-17/"
rec=so.OfflineRecognizer.from_sense_voice(model=M+"model.int8.onnx",tokens=M+"tokens.txt",num_threads=4,use_itn=False,language="ko")
rng=np.random.default_rng(1); random.seed(1)
def music(k):
    t=np.arange(k)/16000; y=np.zeros(k)
    for b in range(0,k,8000):
        e=min(k,b+8000); tt=t[b:e]-t[b]
        for f in rng.choice([110,131,165,196,220,262,330,392,440,523],4): y[b:e]+=np.sin(2*np.pi*f*tt)*np.exp(-3*tt)+.4*np.sin(4*np.pi*f*tt)*np.exp(-4*tt)
        y[b:e]+=rng.normal(0,1,e-b)*np.exp(-30*tt)
    return (y/np.abs(y).max()*.5).astype(np.float32)
def boom(k): t=np.arange(k)/16000; return (np.clip(rng.normal(0,.5,k),-1,1)*np.exp(-4*t)).astype(np.float32)
import json,io,subprocess,urllib.request,pyarrow.parquet as pq,soundfile as sf
Z=[]
for l in json.load(urllib.request.urlopen("https://huggingface.co/api/datasets/kresnik/zeroth_korean/parquet/default/test")):
    subprocess.run(["curl","-fsSL","-o","/tmp/z.parquet",l],check=True)
    Z+=[(r["text"],r["audio"]["bytes"],r["speaker_id"]) for r in pq.read_table("/tmp/z.parquet").to_pylist()]
Z=random.sample(Z,60)
def trim(x):
    i=np.where(np.abs(x)>np.abs(x).max()*.03)[0]; return x[max(0,i[0]-400):i[-1]+400]
L=[(t,trim(sf.read(io.BytesIO(b),dtype="float32")[0])) for t,b,_ in Z]
def scene(kind):
    p=[]
    for i,(t,x) in enumerate(L):
        x=x/np.abs(x).max()*.5
        g={"正常":1,"小聲1/10":.1,"很小聲1/40":.025,"大小聲交錯":1 if i%2 else .06,"大小聲緊接":1 if i%2 else .1}.get(kind,1)
        if kind=="音效後馬上講話": p.append(boom(4800)*.9); g=.12
        if kind=="小聲又隔很久": g=.05; p.append(np.zeros(32000,np.float32))
        p+=[x*g,np.zeros(int(16000*(.12 if "緊接" in kind else .35+rng.random()*.6)),np.float32)]
    y=np.concatenate(p)
    if kind=="背景音樂": y=y*.5+music(len(y))*.12
    if kind=="背景音樂較大": y=y*.4+music(len(y))*.3
    if kind=="雜音": y=y*.3+rng.normal(0,.01,len(y)).astype(np.float32)
    if kind=="只有音樂": y=music(16000*90)*.4
    if kind=="只有雜音": y=rng.normal(0,.003,16000*90).astype(np.float32)
    return np.concatenate([y,np.zeros(16000,np.float32)]).astype(np.float32)
K=["正常","小聲1/10","很小聲1/40","大小聲交錯","音效後馬上講話","小聲又隔很久","背景音樂","背景音樂較大","雜音","大小聲緊接","只有音樂","只有雜音"]
S={k:scene(k) for k in K}
def pipe(y,thr=.35,sil=.25,lev=Leveler,pre=0.,post=0.,minsp=.12,nrm=False):
    c=so.VadModelConfig(); v=c.silero_vad; v.model='assets/silero_vad.onnx'; v.threshold=thr; v.min_silence_duration=sil; v.min_speech_duration=minsp; v.max_speech_duration=6.; v.window_size=512; c.sample_rate=16000
    d=so.VoiceActivityDetector(c,buffer_size_in_seconds=60); l=lev(); z=np.concatenate([l(y[i:i+1600]) for i in range(0,len(y),1600)]); segs=[]; last=0
    for i in range(0,len(z)-511,512):
        d.accept_waveform(z[i:i+512])
        while not d.empty(): f=d.front; segs.append((f.start,len(f.samples))); d.pop()
    d.flush()
    while not d.empty(): f=d.front; segs.append((f.start,len(f.samples))); d.pop()
    out=[]
    for a,k in segs:
        b=max(last,a-int(pre*16000)); e=a+k; last=e; x=z[b:e+int(post*16000)]; x=x if not nrm else x*min(8,.08/(np.sqrt((x*x).mean())+1e-6))
        s=rec.create_stream(); s.accept_waveform(16000,x); rec.decode_stream(s); t=TAG.sub("",s.result.text).strip()
        if any(c.isalnum() for c in t) and not KANA.search(t): out.append(t)
    return out
ref=n("".join(t for t,_ in L))
def sc(o):
    h=n("".join(o)); m=sum(b.size for b in difflib.SequenceMatcher(None,ref,h,autojunk=False).get_matching_blocks()); return 100*m/len(ref), 100*(len(h)-m)/len(ref)
def mk(att,rel,tg,mx):
    class V(Leveler):
        def __call__(self,x):
            r=float(np.sqrt(np.mean(x*x))) if len(x) else 0.
            self.lv+=(r-self.lv)*att if r>self.lv else (max(r,.002)-self.lv)*rel
            g=min(mx,max(1.,tg/max(self.lv,1e-4))); g0,self.g=self.g,g
            return np.clip(x*np.linspace(g0,g,len(x)),-1,1).astype(np.float32)
    return V
def show(name,**k):
    t=time.time(); r=[]
    for q in K:
        o=pipe(S[q],**k); r.append(f"{len(o)}句" if q.startswith("只有") else "%.0f/%.0f"%sc(o))
    print('SE',name,"|"," ".join(r),"| %.0fs"%(time.time()-t),flush=True)

print("SE 句",len(L),"秒",len(S["正常"])//16000,K)
whole=[]
for t,x in L:
    q=rec.create_stream(); q.accept_waveform(16000,x); rec.decode_stream(q); whole.append(TAG.sub("",q.result.text))
print("SE 不斷句直接辨識（上限）",sc(whole))
show("現在"); show("門檻.28",thr=.28); show("門檻.45",thr=.45)
show("前補.15",pre=.15); show("前.2後.1",pre=.2,post=.1); show("前.3後.2",pre=.3,post=.2)
show("等停頓.4",sil=.4,pre=.2,post=.1)
show("單句音量",pre=.2,post=.1,nrm=True)
for a in ((.8,.35,.06,10),(.8,.35,.08,20),(.5,.2,.08,20),(.8,.5,.06,20)): show("音量%s"%(a,),pre=.2,post=.1,lev=mk(*a))
