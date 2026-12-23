"""Cuts and mixes the sounds of the scenes from the CC0 sources listed in frontend/src/assets/sfx/PROVENANCE.md.
Expects them as mono 44.1 kHz WAV files in ./sfx_wav (ffmpeg -i <file> -ac 1 -ar 44100 sfx_wav/<name>.wav). Usage: make_sounds.py <output folder>. Needs numpy and ffmpeg."""
import numpy as np, wave, glob, os, subprocess, sys
SR=44100; rng=np.random.default_rng(7); W='sfx_wav/'; OUT=sys.argv[1]
def rd(n):
    w=wave.open(W+n+'.wav'); x=np.frombuffer(w.readframes(w.getnframes()),np.int16)/32768.; return x/(np.abs(x).max() or 1)
def n(s): return int(s*SR)
def cut(x,a,d): return x[n(a):n(a+d)].copy()
def fade(x,i=.02,o=.3):
    x=x.copy(); i=min(n(i),len(x)); o=min(n(o),len(x))
    if i: x[:i]*=np.linspace(0,1,i)
    if o: x[-o:]*=np.linspace(1,0,o)**1.5
    return x
def mix(d,*parts):
    y=np.zeros(n(d))
    for at,g,x in parts:
        i=n(at); k=min(len(x),len(y)-i)
        if k>0: y[i:i+k]+=g*x[:k]
    return y
def band(x,lo,hi):
    f=np.fft.rfft(x); q=np.fft.rfftfreq(len(x),1/SR); h=1/(1+(lo/np.maximum(q,1e-3))**6)/(1+(q/hi)**6); return np.fft.irfft(f*h,len(x))
def nz(x): return x/(np.abs(x).max() or 1)
def noise(d): return rng.standard_normal(n(d))
def rate(x,r): return np.interp(np.arange(0,len(x)-1,r),np.arange(len(x)),x)
def loud(x,d,skip=0):   # start of the loudest window
    e=np.convolve(x**2,np.ones(n(.05)),'same')[::n(.05)]; k=int(d/.05); c=np.convolve(e,np.ones(k),'valid'); return (np.argmax(c[int(skip/.05):])+int(skip/.05))*.05
def engine(d,f0,rough,lo,hi):   # diesel: a row of firing strokes, slightly uneven
    y=np.zeros(n(d)); t=0
    while t<d-.1:
        L=n(.09); s=np.exp(-np.arange(L)/n(.013))*(np.sin(2*np.pi*f0*2.2*np.arange(L)/SR)+rough*rng.standard_normal(L)); i=n(t); y[i:i+L]+=s[:len(y)-i]*rng.uniform(.75,1); t+=1/f0*rng.uniform(.96,1.04)
    return nz(band(y,lo,hi))
def swell(d,peak=.45,w=.25): t=np.linspace(0,1,n(d)); return np.exp(-((t-peak)/w)**2)
def save(name,x,g=.9,o=.35):
    x=fade(nz(x),.01,o); x=np.tanh(1.4*x)/np.tanh(1.4); r=20*np.log10(np.sqrt((x**2).mean())); t=dict(nuclear=-12,explosion=-13.5,cannon=-15,shells=-14.5,battle=-14.5).get(name,-18); x=np.clip(x*10**((t-r)/20),-.98,.98); p=f'sfx_wav/_{name}.wav'
    w=wave.open(p,'wb'); w.setnchannels(1); w.setsampwidth(2); w.setframerate(SR); w.writeframes((x*32000).astype(np.int16).tobytes()); w.close()
    subprocess.run(['ffmpeg','-v','error','-y','-i',p,'-codec:a','libmp3lame','-b:a','80k',f'{OUT}/{name}.mp3'],check=True)
    print(f'{name:11} {len(x)/SR:4.1f}s rms {20*np.log10(np.sqrt((x**2).mean())):5.1f} dB  '+''.join(' .:-=+*#%@'[min(9,int(9*v*2.2))] for v in [np.sqrt((c**2).mean()) for c in np.array_split(x,40)]))
st=[nz(rd(f)) for f in ['01-footstep_0','02-footstep','03-footstep','04-footstep','05-footstep','06-footstep']]
p=[]
for i in range(11):
    for s in range(9): p.append((max(0,.12+i*.48+rng.normal(0,.022)),rng.uniform(.3,1),rate(st[rng.integers(6)],rng.uniform(.8,1.15))))
save('march',mix(5.4,*p),.8)
rum=rd('deep_rumble'); a=loud(rum,5)
d=5; sq=sum(np.sin(2*np.pi*(f+40*np.sin(2*np.pi*3.1*np.arange(n(d))/SR))*np.arange(n(d))/SR) for f in(1450,2210))*np.maximum(0,np.sin(2*np.pi*4.2*np.arange(n(d))/SR))**8
clank=mix(d,*[(i*.12+rng.uniform(0,.03),rng.uniform(.3,1),band(noise(.05),900,4000)*np.exp(-np.arange(n(.05))/n(.008))) for i in range(40)])
save('tanks',(engine(d,33,.7,35,900)+.5*nz(band(cut(rum,a,d),25,300))+.05*sq+.22*nz(clank))*(.35+swell(d,.5,.35)),.85)
save('trucks',(engine(4.5,52,.35,60,1500)+.6*engine(4.5,61,.3,60,1500)+.08*band(noise(4.5),500,4000))*(.3+swell(4.5,.5,.3)),.75)
d=4; s=noise(d); lo,hi=band(s,150,900),band(s,900,5200); t=np.linspace(0,1,n(d)); e=swell(d,.45,.16)
save('jet',(nz(lo)*(e+.4*swell(d,.65,.25))+.8*nz(hi)*e*(t<.6)+.8*nz(hi)*e*np.clip((.75-t)/.15,0,1)*(t>=.6)),.85,.8)
d=4; tt=np.arange(n(d))/SR; f=128-14*np.tanh((tt-2)*1.5); ph=2*np.pi*np.cumsum(f)/SR; b=sum(np.sin(k*ph+k)/k**.8 for k in range(1,14))+.7*sum(np.sin(k*ph*1.027)/k**.8 for k in range(1,14))
save('drone',(nz(b)+.12*noise(d))*(.2+swell(d,.5,.24)),.6,.6)
save('launch',cut(rd('launch'),max(0,loud(rd('launch'),1)-.6),4.5),.85,.8)
save('whoosh',rd('missile'),.75)
save('cannon',rd('cannon_fire_0'),.85)
ex=rd('explosion1_0'); hit=rd('cannon_hit_1'); wall=rd('cannon_hit_wall_no_splash'); far=rd('NenadSimic_-_Muffled_Distant_Explosion')
save('explosion',mix(4,(0,1,ex),(0,.7,far),(.05,.4,wall)),.95,.9)
save('shells',mix(4.2,(0,.9,wall),(.55,.7,rate(wall,.9)),(.95,1,rate(ex,1.1)),(1.7,.8,rate(wall,1.1)),(2.2,.7,far)),.85,.7)
d=9; a=loud(rum,8); roar=nz(band(cut(rum,a,d),20,400)); nn=nz(band(noise(d),25,500)); t=np.linspace(0,d,n(d)); env=np.clip(t/.25,0,1)*np.exp(-t/3.2)
save('nuclear',mix(d,(0,1,rate(far,.6)),(0,.8,rate(ex,.55)))+1.1*(nn+roar)*env,.98,2.5)
gun=nz(rd('gunfire_sfx')); mag=rd('22_Magnum'); m0=loud(mag,.2); sh=nz(cut(mag,max(0,m0-.02),.5)); un=rd('Unkown'); u0=loud(un,.3); sh2=nz(cut(un,max(0,u0-.02),.9))
crowd=rd('crowd_shouting_0'); c0=loud(crowd,5); shout=nz(cut(crowd,c0,5))
burst=lambda at,k,g,r:[(at+i*r,g*rng.uniform(.8,1),fade(rate(sh,rng.uniform(1.1,1.3)),0,.2)) for i in range(k)]
save('battle',mix(5.2,(0,.6,gun),(2.4,.5,gun),*burst(.2,7,.55,.095),*burst(1.5,5,.35,.1),*burst(2.7,9,.6,.09),(1.2,.6,sh2),(3.9,.5,sh2),(.8,.5,far),(3.2,.6,rate(wall,.95)),(.1,.55,shout)),.9)
save('ambush',mix(3.6,*burst(0,8,.7,.09),(.9,.8,wall),*burst(1.3,6,.45,.1),(.6,.5,shout),(1.9,.4,ex)),.85)
scr=rd('female_scream_1')
save('panic',mix(4.4,(0,.8,shout),(.5,.45,scr),(2.2,.3,rate(scr,1.18))),.75,.8)
save('crowd',cut(crowd,c0,4.5),.65,.8)
save('cough',mix(4.6,(0,1,rd('old-man-cough_0')),(2.4,.5,cut(rd('sickness'),loud(rd('sickness'),2),2.2))),.75)
rain=rd('rain-thunder'); r0=loud(rain,4.5)
save('storm',cut(rain,r0,5),.8,1)
d=5; wob=nz(np.convolve(noise(d),np.ones(n(.12))/n(.12),'same')); bub=mix(d,*[(rng.uniform(0,4.6),rng.uniform(.2,.8),rate(rd('pop'),rng.uniform(.35,.8))) for _ in range(45)])
save('flood',nz(band(noise(d),120,1700))*(.65+.35*wob)*(.4+swell(d,.5,.4))+.35*bub,.7,1)
save('fire',np.concatenate([fade(rd('fire-1'),.05,.2),fade(rd('fire-1'),.05,.2)])[:n(4.2)],.75)
sr=rd('siren_0'); save('siren',cut(sr,loud(sr,4.5),4.6),.55,.9)
v=rd('rts_commands_0'); stc=nz(band(np.repeat(nz(rd('radio_noise_loop'))[:n(6)],1),300,3400))
def voice(d,skip): a=loud(v,d,skip); return nz(cut(v,a,d))
r=np.tanh(3*nz(band(voice(3.2,5),450,2800)))
save('radio',mix(3.8,(.2,.8,r),(0,.22,stc)),.55)
m=np.tanh(2.5*nz(band(rate(voice(3.6,20),.92),350,3300))); pa=mix(5,(.1,1,m),(.33,.45,m),(.56,.22,m),(0,.35,shout))
save('propaganda',pa,.7,.8)
d=3.6; save('gas',nz(band(noise(d),1800,8000))*np.exp(-np.linspace(0,3,n(d)))*np.clip(np.linspace(0,30,n(d)),0,1)+.3*mix(d,*[(rng.uniform(.3,3.2),rng.uniform(.3,1),rate(rd('pop'),rng.uniform(.3,.6))) for _ in range(22)]),.55,.9)
