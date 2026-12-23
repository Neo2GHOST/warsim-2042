"""Cuts and mixes the sounds of the scenes from the CC0 sources listed in frontend/src/assets/sfx/PROVENANCE.md.
Expects them as mono 44.1 kHz WAV files in ./sfx_wav (ffmpeg -i <file> -ac 1 -ar 44100 sfx_wav/<name>.wav). Recordings of the archive
gunshot-sounds have the prefix rifle_. Usage: make_sounds.py <output folder>. Needs numpy and ffmpeg.
Every call of save() with the same name makes the next variant: battle-1.mp3, battle-2.mp3...; the game picks one of them by chance."""
import numpy as np, wave, glob, os, subprocess, sys
SR=44100; rng=np.random.default_rng(7); W='sfx_wav/'; OUT=sys.argv[1]
def rd(n):
    w=wave.open(W+n+'.wav'); x=np.frombuffer(w.readframes(w.getnframes()),np.int16)/32768.; return x/(np.abs(x).max() or 1)
def n(s): return int(s*SR)
def cut(x,a,d): y=x[n(a):n(a)+n(d)]; return np.concatenate([y,np.zeros(n(d)-len(y))])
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
LEVEL=dict(nuclear=-12,bigblast=-13,explosion=-13.5,collapse=-14.5,cannon=-15,shells=-14.5,battle=-14.5,armour=-14.5,skirmish=-16,intercept=-16,miss=-16)   # dB, others -18
count={}; jobs=[]
def save(name,x,g=.9,o=.35):
    k=count[name]=count.get(name,0)+1; x=fade(nz(x),.01,o); x=np.tanh(1.4*x)/np.tanh(1.4); r=20*np.log10(np.sqrt((x**2).mean())); x=np.clip(x*10**((LEVEL.get(name,-18)-r)/20),-.98,.98); p=f'sfx_wav/_{name}-{k}.wav'
    w=wave.open(p,'wb'); w.setnchannels(1); w.setsampwidth(2); w.setframerate(SR); w.writeframes((x*32000).astype(np.int16).tobytes()); w.close()
    jobs.append((subprocess.Popen(['ffmpeg','-v','error','-y','-i',p,'-codec:a','libmp3lame','-b:a','72k',f'{OUT}/{name}-{k}.mp3'])))
    if len(jobs)>5: assert jobs.pop(0).wait()==0
    print(f'{name+"-"+str(k):13} {len(x)/SR:4.1f}s rms {20*np.log10(np.sqrt((x**2).mean())):5.1f} dB  '+''.join(' .:-=+*#%@'[min(9,int(9*v*2.2))] for v in [np.sqrt((c**2).mean()) for c in np.array_split(x,40)]))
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

# ------------------------------------------------------------------ more variants and more kinds
from functools import lru_cache
S=lru_cache(None)(rd)
U=rng.uniform
def trim(x,g=.04): i=np.argmax(np.abs(x)>g*np.abs(x).max()); return x[max(0,i-n(.004)):]
def one(f,d=None): x=trim(S(f)); return nz(x[:n(d)] if d else x)
def far_(x,hi=700): return nz(band(np.concatenate([x,np.zeros(n(.6))]),30,hi))
def echo(x,d=.8,g=.35):   # open country: weaker, duller copies
    y=np.concatenate([x,np.zeros(n(d))]); e=band(y,60,1400)
    for t,k in((.11,1),(.23,.7),(.41,.45),(.63,.25)): y[n(t):]+=g*k*e[:len(y)-n(t)]
    return nz(y)
def loop(x,d,cross=.15):
    y=x.copy()
    while len(y)<n(d+cross): c=n(min(cross,len(x)/SR/3)); r=np.linspace(0,1,c); y=np.concatenate([y[:-c],y[-c:]*(1-r)+x[:c]*r,x[c:]])
    return y[:n(d)]
def shotsof(f,k,d=1.1):   # single shots of a longer recording
    x=S(f); e=np.array([np.abs(c).max() for c in np.array_split(x,max(1,len(x)//n(.02)))]); out=[]; i=0
    while i<len(e) and len(out)<k:
        if e[i]>.45 and (i==0 or e[i]>1.6*e[max(0,i-3):i].mean()): out.append(nz(fade(x[max(0,int(i*len(x)/len(e))-n(.01)):][:n(d)],0,.4))); i+=int(d/.02)
        else: i+=1
    return out
rif={k:shotsof('rifle_'+k,5) for k in('cz','mosin','sks')}; allr=[s for v in rif.values() for s in v]+[one('shot_01'),one('shot_03')]; print('shots',{k:len(v) for k,v in rif.items()})
mgs=one('gun3Machinegun'); mgt=nz(fade(rate(S('gun3Machinegun'),1),0,.03)); hv=one('gun2Heavy')
any_=lambda l:l[int(rng.integers(len(l)))]
def mgun(at,k,g,r=.085,p=1.,src=None):   # burst of a machine gun
    s=mgt if src is None else src; return [(at+i*r*U(.96,1.04),g*U(.8,1),rate(s,p*U(.97,1.03))) for i in range(k)]
def singles(d,k,g): return [(U(0,d-.5),g*U(.35,1),rate(any_(allr),U(.9,1.12))) for _ in range(k)]
blasts=[one(f) for f in('bang_01','bang_06','bang_07','bang_09','cannon_01','cannon_02','explosion_1','explosion3','fw_06','explosion2')]
big=[ex,far,one('cannon_hit_ship_short',3),one('ship_destroyed_short',4.5),one('flash_bang',2),one('cannon_hit_1',3.5),one('Dynamite_with_sensor',2.5)]
rock=[one(f) for f in('bfh1_rock_breaking_01','bfh1_rock_breaking_02','bfh1_rock_falling_01','bfh1_rock_falling_03','bfh1_rock_falling_08','bfh1_falling_04','bfh1_falling_05','bfh1_falling_07')]
metal=[one(f) for f in('metal_falling_01','metal_falling_02','bfh1_metal_falling_01','bfh1_metal_falling_02','metal_sheet_03','metal_sheet_06','metal_slam_01','metal_05','metal_12')]
glass=[one(f) for f in('glass_breaking','bfh1_glass_breaking_01','bfh1_glass_breaking_03','bfh1_glass_falling_02','bfh1_glass_falling_03')]
wood=[one(f) for f in('wood_breaking_01','wood_breaking_02','bfh1_wood_breaking_02','wood_falling_03','crack01','crack05','impactwood04','impactwood11')]
rubble=lambda a,b,k,g:[(U(a,b),g*U(.3,1),rate(any_(rock+wood),U(.7,1.05))) for _ in range(k)]
yell=[one('callhelp'),one('scream1'),one('scream2'),one('scream3')]; screams=S('screams_0')
# marches: other ground, other step, sometimes gear
stone=[one(f'Fantozzi-Stone{s}{i}') for s in'LR' for i in(1,2,3)]; sand=[one(f'Fantozzi-Sand{s}{i}') for s in'LR' for i in(1,2,3)]
snow=[one(f'Corsica_S-Walking_on_snow_covered_gravel_{i:02d}') for i in range(1,17)]; boots=[one(f'metal_steps_{i:02d}') for i in range(1,24)]; gear=[one(f) for f in('keys_02','keys_05','cartriges','clink1_0')]
def column(src,step,men,d=5.2,spread=.022,extra=()):
    q=[(max(0,.1+i*step+rng.normal(0,spread)),U(.3,1),rate(any_(src),U(.82,1.12))) for i in range(int((d-.4)/step)) for _ in range(men)]
    return mix(d,*q,*extra)
save('march',column(stone,.5,8),.8); save('march',column(snow,.55,7,spread=.05),.8); save('march',column(boots,.47,6),.8)
save('march',column(sand+st,.52,7,spread=.06,extra=[(U(0,4.8),U(.05,.16),any_(gear)) for _ in range(9)]),.8)
# engines
hw=S('Car_Engine_Loop'); boat=S('steamboat_engine'); m1=S('sfx100v2_loop_machine_01'); m4=S('sfx100v2_loop_machine_04'); horn=one('Car_Horn'); start_=one('engine_start_up_01'); acc=one('Car_Acceleration'); acc2=one('Car_Acceleration_2')
def track(d,r): return mix(d,*[(i*r+U(0,.02),U(.3,1),rate(any_(metal[4:]+[one('metal_hit_02')]),U(1.1,1.7))[:n(.12)]) for i in range(int(d/r)-1)])
for f0,r,pk in((28,.15,.4),(38,.105,.55),(31,.13,.6)):
    d=5; save('tanks',(engine(d,f0,.75,30,800)+.5*nz(loop(rate(m1,.8),d))+.3*nz(track(d,r))+.4*nz(band(noise(d),25,130)))*(.3+swell(d,pk,.3)),.85)
save('trucks',(nz(loop(rate(hw,.7),4.6))+.7*engine(4.6,47,.4,50,1400))*(.25+swell(4.6,.5,.26)),.75)
save('trucks',mix(4.8,(0,.8,start_),(1.2,.9,fade(nz(loop(rate(hw,.62),3.6))*np.linspace(.4,1,n(3.6)),.4,.8)),(1.5,.35,rate(acc2,.7))),.75)
save('trucks',(nz(loop(rate(m4,.75),4.6))*.5+engine(4.6,57,.3,60,1700))*(.3+swell(4.6,.62,.25)),.75)
def convoy(k,d,horns): return mix(d,*[(i*d/(k+1),U(.6,1),(nz(loop(rate(hw,U(.58,.8)),2.6))+.8*engine(2.6,U(42,60),.4,50,1500))*swell(2.6,.5,.22)) for i in range(k)],*[(t,.3,rate(horn,p)) for t,p in horns])
save('convoy',convoy(3,5.4,[(.5,.62),(.95,.62)]),.75); save('convoy',convoy(4,5.4,[]),.75); save('convoy',convoy(3,5,[(3.1,.55)]),.75)
for r,g in((.62,1),(.75,.8),(.55,.9)): save('halftrack',(nz(loop(rate(hw,r),4.6))+g*nz(loop(rate(boat,1.3*r/.6),4.6))+.25*nz(track(4.6,.17)))*(.3+swell(4.6,.5,.28)),.8)   # armoured carriers and guns in tow
save('ship',(nz(loop(rate(S('ship2'),.9),5))+.35*nz(cut(S('sfx100v2_loop_water_01'),0,5)))*(.4+swell(5,.5,.35)),.75,.8)
save('ship',mix(5,(0,.8,fade(loop(S('ship1'),5),.4,.8)),(.6,.5,rate(S('steamwhistle_0'),.45))),.75,.8)
# aircraft
for d,pk,w,r in((3.6,.4,.12,1.),(4.4,.5,.2,.8),(4,.38,.1,1.25)):
    s=noise(d); lo,hi=nz(band(s,130*r,800*r)),nz(band(s,800*r,4600*r)); wh=np.sin(2*np.pi*np.cumsum((1900-500*np.tanh((np.linspace(0,d,n(d))-pk*d)*3))*r)/SR); e=swell(d,pk,w)
    save('jet',lo*(e+.5*swell(d,pk+.2,.22))+.8*hi*e+.10*wh*e+(.5 if r<1 else 0)*nz(band(s,25,120))*swell(d,pk+.15,.2),.85,.8)
save('plane',nz(cut(S('airplane'),0,5))*(.2+swell(5,.5,.25)),.75,.8); save('plane',nz(cut(S('paratroopersplane'),0,5))*(.2+swell(5,.45,.25)),.75,.8); save('plane',nz(cut(rate(S('airplane3'),.8),1,5))*(.2+swell(5,.55,.25)),.75,.8)
h0=S('heli_0'); h1=S('helicopter_0')
save('helicopter',nz(cut(h0,loud(h0,5),5))*(.3+swell(5,.5,.3)),.8,.8); save('helicopter',nz(cut(h1,loud(h1,5),5))*(.3+swell(5,.45,.3)),.8,.8); save('helicopter',nz(loop(rate(S('helicopter'),.85),4.6))*(.25+swell(4.6,.55,.28)),.8,.8)
for f0,det,d in((172,1.012,3.6),(96,1.04,4.4),(140,1.02,4)):   # quadcopter, piston engine, two of them
    q=np.arange(n(d))/SR; f=f0*(1-.09*np.tanh((q-d/2)*1.4)+.01*np.sin(2*np.pi*1.7*q)); ph=2*np.pi*np.cumsum(f)/SR
    save('drone',(nz(sum(np.sin(k*ph+k*k)/k**.85+.7*np.sin(k*ph*det)/k**.85 for k in range(1,16)))+.1*noise(d))*(.2+swell(d,.5,.24)),.6,.6)
# missiles
la=S('launch'); l0=max(0,loud(la,1)-.6); th=S('space_ship_0'); to=one('torpedo1')
save('launch',mix(4,(0,.7,any_(blasts)),(.05,1,cut(rate(la,1.15),l0,4)),(.3,.4,rate(th,1.2))),.85,.8)
save('launch',mix(4,(0,1,rate(to,.8)),(.2,.9,nz(band(noise(3.8),120,3800))*np.exp(-np.linspace(0,3.4,n(3.8)))),(.2,.35,cut(th,1,3.5))),.85,.8)
save('heavylaunch',mix(5.5,(0,.9,rate(far,.7)),(.1,1,cut(rate(la,.7),l0,5.4)),(0,.8,nz(band(noise(5.4),25,350))*np.exp(-np.linspace(0,2.6,n(5.4))))),.9,1.2)
save('heavylaunch',mix(5.5,(0,.8,one('flash_bang',1.2)),(.15,1,nz(cut(rum,a,5.3))*np.clip(np.linspace(0,12,n(5.3)),0,1)),(.2,.8,nz(band(noise(5.2),60,1900))*np.exp(-np.linspace(0,2.4,n(5.2))))),.9,1.2)
save('whoosh',rate(S('missile'),.8),.75); save('whoosh',mix(2.4,(0,1,nz(band(noise(2.4),500,5000))*swell(2.4,.75,.2)),(0,.5,rate(S('missile'),1.25))),.75)
w_=S('wind_woosh_loop'); save('whoosh',nz(cut(w_,0,min(2.4,len(w_)/SR)))*swell(min(2.4,len(w_)/SR),.7,.22),.75)
# guns and what they hit
save('cannon',echo(one('cannon_02')),.85); save('cannon',mix(3.2,(0,1,echo(one('GunShotGverb'))),(.9,.7,echo(rate(one('cannon_01'),.85)))),.85)
save('cannon',mix(3.4,*[(i*.55+U(0,.08),U(.7,1),echo(rate(one(f),.85),.6)) for i,f in enumerate(('bang_06','cannon_04','bang_03','cannon_02'))]),.85); save('cannon',echo(mix(2.4,(0,1,rate(one('cannon_fire_1'),1.2)),(0,.5,one('bang_10')))),.85)
save('explosion',mix(3.6,(0,1,echo(one('explosion_1'))),(0,.8,rate(far,1.1)),*rubble(.4,1.8,8,.25)),.95,.9)
save('explosion',mix(3.8,(0,1,one('cannon_hit_ship_short',3.4)),(0,.6,one('bang_06')),*rubble(.5,2.2,6,.2)),.95,.9)
save('explosion',mix(3.4,(0,1,one('flash_bang',3.2)),(.02,.8,rate(ex,.85)),(.5,.25,any_(metal))),.95,.9)
save('explosion',mix(3.6,(0,1,echo(one('ExplosionMetal'))),(0,.9,rate(far,.9)),(.7,.3,metal[0]),(1.1,.25,metal[2])),.95,.9)
save('explosion',mix(3.4,(0,1,echo(one('WaterSurfaceExplosion02'))),(0,.7,one('fw_06')),*rubble(.6,2,5,.2)),.95,.9)
save('bigblast',mix(5,(0,1,one('ship_destroyed_short',4.8)),(0,.9,rate(far,.7)),(.02,.6,ex),*rubble(1,3.6,12,.22)),.98,1.4)
save('bigblast',mix(5,(0,1,rate(one('cannon_hit_1',4),.8)),(0,.8,one('flash_bang',4)),(.35,.7,rate(ex,.75)),*rubble(1,3.6,9,.22)),.98,1.4)
save('bigblast',mix(5,(0,1,rate(ex,.62)),(.03,.8,one('mechanical_explosion')),(0,.8,nz(band(noise(4.6),25,260))*np.exp(-np.linspace(0,4.5,n(4.6)))),(.9,.3,glass[0]),*rubble(1.1,3.6,9,.22)),.98,1.4)
wp=lambda d,a_,b_:nz(np.sin(2*np.pi*np.cumsum(np.linspace(a_,b_,n(d)))/SR)*swell(d,.8,.3)+.5*band(noise(d),a_*.6,a_*1.7)*swell(d,.8,.3))   # whistle of a falling shell
for k,(whi,r) in enumerate(((1,1),(0,.85),(1,1.1))):
    q=[(U(.05,.3)+i*U(.42,.6),U(.6,1),echo(rate(any_(blasts+big[:1]),r*U(.85,1.1)),.5,.25)) for i in range(5+k)]; save('shells',mix(4.4,*q,*([(0,.18,wp(.55,2300,1300))] if whi else []),*rubble(.8,3.6,6,.15)),.85,.7)
save('miss',mix(2.6,(0,.2,wp(.5,2100,1200)),(.5,1,far_(any_(blasts))),*rubble(.7,1.8,6,.3)),.8,.7); save('miss',mix(2.4,(0,1,one('WaterSurfaceExplosion06')),*rubble(.4,1.7,7,.3)),.8,.7); save('miss',mix(2.6,(0,1,far_(one('cannon_hit_wall_1',1.4))),(.1,.5,one('cannon_miss_1'))),.8,.7)
flak=[one(f) for f in('fw_01','fw_03','fw_05','bang_02','bang_04','bang_05')]
for d,k in((2.8,5),(3,8),(2.6,3)): save('intercept',mix(d,*[(U(0,d-1.2),U(.4,.9),echo(rate(any_(flak),U(.9,1.2)),.5)) for _ in range(k)],(d-1.7,1,echo(one('explosion3')))),.8,.7)
for f,m in((ex,glass),(big[2],wood),(blasts[2],metal)): save('collapse',mix(4.4,(0,.9,f),(.25,.45,m[0]),(.6,.4,m[1]),(1,.35,m[2]),(.3,.5,nz(band(noise(3.6),60,1100))*np.exp(-np.linspace(0,4,n(3.6)))*np.clip(np.linspace(0,14,n(3.6)),0,1)),*rubble(.3,3.2,26,.6)),.9,1)
save('nuclear',mix(9,(0,.9,rate(far,.5)),(0,.9,one('flash_bang',1.5)),(.15,1.1,(nz(band(noise(8.7),18,320))*(1+.35*nz(np.convolve(noise(8.7),np.ones(n(.2))/n(.2),'same')))+.6*nz(cut(rate(rum,.7),0,8.7) if len(rum)>n(6.2) else loop(rate(rum,.7),8.7)))*np.clip(np.linspace(0,25,n(8.7)),0,1)*np.exp(-np.linspace(0,2.7,n(8.7))))),.98,2.5)
save('gas',mix(3.6,(0,.6,one('sfx100v2_air_01')),(.9,.5,rate(one('sfx100v2_air_02'),.8)),(.2,.4,nz(band(noise(3.2),2400,9000))*np.exp(-np.linspace(0,2.5,n(3.2))))),.55,.9); save('gas',mix(3.6,(0,.5,far_(one('explosion_dull'))),(.15,.8,nz(band(noise(3.4),1200,6000))*(.6+.4*np.sin(np.linspace(0,60,n(3.4))))*np.exp(-np.linspace(0,2.8,n(3.4))))),.55,.9)
# fights
def shoutfrom(at,d,p=1): return nz(rate(cut(crowd,at,d),p))
for k in range(5):
    d=5.2; m=[*mgun(U(0,.4),int(U(7,14)),.55,U(.075,.1)),*mgun(U(1.4,2),int(U(5,10)),.35,.09,.85),*mgun(U(2.8,3.6),int(U(8,14)),.55,U(.075,.1),U(.9,1.1)),*singles(d,int(U(9,16)),.6)]
    save('battle',mix(d,*m,*[(U(.3,4),U(.3,.7),any_(blasts+big[:2])) for _ in range(2+k%2)],(U(0,.5),.35,shoutfrom((c0+k*1.3)%max(.1,len(crowd)/SR-4),3.5,U(.92,1.08))),(U(2,4),.3,any_(yell)),*([(0,.5,gun)] if k%2 else [])),.9)
for k in range(4):   # tanks fight: guns, hits on steel, engines
    d=5; save('armour',mix(d,*[(.1+i*U(.7,.95),U(.7,1),echo(rate(any_([one('cannon_02'),one('cannon_01'),one('GunShot'),one('bang_10'),one('cannon_04')]),U(.8,1.05)),.5)) for i in range(5)],*[(U(.6,4),U(.3,.6),rate(any_([one('ExplosionMetal'),one('cannon_hit_cannon_1',1.6),metal[6],one('mechanical_explosion')]),U(.8,1.1))) for _ in range(3)],*mgun(U(.8,3),10,.3,.08,.8,hv),(0,.35,engine(d,30+3*k,.7,30,700))),.9)
for k in range(4): save('skirmish',mix(4,*singles(4,6+k,.9),*mgun(U(.8,2.4),int(U(4,8)),.45,.09),*([(U(1,3),.25,far)] if k%2 else [])),.8,.6)
for k in range(3):
    d=3.8; save('ambush',mix(d,(0,.9,any_([ex,big[2],one('mechanical_explosion')])),*mgun(.35,12,.6,.08),*mgun(1.6,9,.5,.085,.9),*singles(d,8,.6),(.7,.45,any_(yell)),(1.2,.4,any_(metal)),(1.8,.3,any_(glass)),(.4,.35,shoutfrom((c0+2+k)%max(.1,len(crowd)/SR-3),2.6))),.85)
click=[one('switch_01'),one('gunempty'),one('sfx100v2_lock_open_01'),one('door_open')]
for k in range(3): save('sabotage',mix(4,*[(.08+i*.34,.22,rate(any_(st),.9)) for i in range(4)],(1.35,.3,click[k]),(1.6,.18,click[3]),(2,1,echo(any_([ex,one('Dynamite_with_sensor',2),one('explosion_1')]),.7)),(2.4,.35,any_(metal+glass)),*rubble(2.3,3.4,6,.25)),.85,.7)
# people
s0=[loud(screams,1.2),1.2,2.7,4.2]
for k in range(3): save('panic',mix(4.4,(0,.8,shoutfrom((c0+1.1*k+.7)%max(.1,len(crowd)/SR-4.5),4.4,U(.95,1.1))),*[(.3+i*1.1+U(0,.3),U(.25,.45),rate(any_([*yell,nz(cut(screams,s0[(i+k)%4],1.3)),scr]),U(.92,1.12))) for i in range(3)],*([(1.2,.3,any_(glass))] if k==1 else []),*([(0,.4,far)] if k==2 else [])),.75,.8)
for k in range(2): save('crowd',mix(4.5,(0,.9,shoutfrom((c0+2.2*(k+1))%max(.1,len(crowd)/SR-5),4.6,.9+.14*k)),*[(U(.2,4),.12,any_(gear)) for _ in range(4)]),.65,.8)
tr=S('Trot'); t0=loud(tr,4.5); walk=[(U(0,4.8),U(.15,.4),rate(any_(sand+st),U(.8,1.1))) for _ in range(38)]
save('refugees',mix(5,(0,.4,shoutfrom(c0,4.9,.88)),(0,.8,nz(cut(tr,t0,4.8))),*walk),.65,.9); save('refugees',mix(5,(0,.45,shoutfrom((c0+3)%max(.1,len(crowd)/SR-5),4.9,1.05)),(.2,.4,fade(nz(loop(rate(hw,.55),4.6)),.6,.9)),(2.6,.2,rate(horn,.7)),*walk),.65,.9); save('refugees',mix(5,(0,.5,shoutfrom((c0+1.5)%max(.1,len(crowd)/SR-5),4.9,.95)),(3,.18,rate(yell[1],1.2)),*walk,*walk[:20]),.65,.9)
si=S('sickness'); cg=rd('old-man-cough_0')
save('cough',mix(4.4,(0,1,rate(cg,1.18)),(1.9,.6,rate(cg,.86))),.75); save('cough',mix(4.4,(0,.8,nz(cut(si,0,min(3,len(si)/SR)))),(2.2,.6,rate(cg,1.08))),.75); save('cough',mix(4.6,(.1,.8,rate(cg,.92)),(1.4,.4,rate(cg,1.3)),(2.7,.5,nz(cut(si,loud(si,1.6),1.6)))),.75)
pub=lambda d,skip,p:np.tanh(2.5*nz(band(rate(voice(d,skip),p),350,3300)))
ap=S('applause-clapping-church-crowd-immersive'); ap0=loud(ap,4)
save('propaganda',(lambda m_:mix(5,(.1,1,m_),(.36,.4,m_),(.6,.2,m_),(2.4,.45,nz(cut(ap,ap0,2.6)))))(pub(3,32,.86)),.7,.8); save('propaganda',(lambda m_:mix(5,(.5,1,m_),(.8,.4,m_),(0,.5,one('alarm_2',.5)),(.9,.35,shoutfrom((c0+2)%max(.1,len(crowd)/SR-4),3.8))))(pub(3.4,44,.95)),.7,.8)
save('recruitment',mix(5,(0,.8,column(st,.5,7,d=5)),(.4,.7,pub(2.6,26,.97)),(3.1,.5,shoutfrom(c0,1.8))),.7,.8); save('recruitment',mix(5,(0,.7,pub(2.4,38,.9)),(2.1,.8,nz(cut(ap,ap0+2,2.8))),(2,.4,column(stone,.48,6,d=3))),.7,.8)
for i in(1,2,3,4): x=S(f'radiomsg{i}'); save('radio',mix(4,(0,.9,cut(x,.3,3.9)),(0,.12,stc)),.55)
beep=lambda f,d=.09:fade(np.sin(2*np.pi*f*np.arange(n(d))/SR),.004,.02)
def morse(txt,f,u=.07):
    q=[];t=.2
    for ch in txt:
        if ch==' ': t+=2*u
        else: L=u if ch=='.' else 3*u; q.append((t,.7,beep(f,L))); t+=L+u
    return q
save('radio',mix(3.8,*morse('.-- .- .-. ... .. --',780),(0,.18,stc)),.55)
shut=[one('switch_02'),one('noise_01'),one('gunempty')]
for k in range(3): save('scan',mix(3.2,*[(.2+i*(.42 if k<2 else .6),.5,rate(shut[k],U(.95,1.1))) for i in range(5)],*[(.3+i*.84,.22,beep(1500-250*k,.07)) for i in range(3)],(0,.1,stc)),.5)
# disasters and accidents
save('siren',mix(4.8,(0,1,fade(rate(cut(sr,loud(sr,4.5),4.6),.82)[:n(4.7)],.1,.8))),.55,.9)
q=np.arange(n(4.8))/SR; f=480+260*np.clip(np.where(q<2,q/2,np.where(q<3,1,1-(q-3)/1.8)),0,1); save('siren',nz(sum(np.sin(k*2*np.pi*np.cumsum(f)/SR)/k**1.4 for k in range(1,8)))*np.clip(q*2,0,1),.55,1)   # hand-cranked air raid siren
save('alarm',mix(3.6,*[(i*.42,.9,rate(one('bell_03',.45),.55)) for i in range(8)]),.5); save('alarm',mix(3.4,*[(i*.55,.8,beep(620 if i%2 else 830,.5)*np.sign(np.sin(np.arange(n(.5))*.02)+1.2)) for i in range(6)]),.45); save('alarm',mix(3.6,*[(i*.8,.9,fade(rate(S('alarm_2'),1.15)[:n(.6)],.01,.05)) for i in range(4)]),.45)
tn=one('sfx100v2_thunder_01'); wn=lambda d:nz(band(noise(d),200,1500))*(.5+.5*nz(np.convolve(noise(d),np.ones(n(.5))/n(.5),'same')))
save('storm',mix(5,(0,.8,cut(rain,(r0+9)%max(.1,len(rain)/SR-5),5)),(.8,1,tn)),.8,1); save('storm',mix(5,(0,1,tn),(0,.45,wn(5)),(2.6,.7,rate(tn,.8))),.8,1); save('storm',mix(5,(0,.8,wn(5)),(0,.5,cut(rain,r0,5)),(1.6,.8,rate(tn,1.2))),.8,1)
wv=[nz(S(f'wave_{i:02d}_cc0-18363__jasinski__alkaibeach')) for i in(1,2,3,4)]; w1=S('sfx100v2_loop_water_01'); w3=S('sfx100v2_loop_water_03')
save('flood',mix(5,(0,.8,wv[0]),(1.8,.8,rate(wv[3],.8)),(0,.7,cut(w1,0,5)),*[(U(.5,4),.35,one(any_(['splash_01','splash_02','sfx100v2_stones_02']))) for _ in range(4)]),.7,1)
save('flood',mix(5,(0,1,nz(band(noise(5),60,900))*(.4+swell(5,.55,.35))),(0,.6,cut(w3,1,5)),(.4,.5,one('Splash')),(2.2,.5,rate(one('SplashGverb'),.8)),*rubble(.8,4,8,.3)),.7,1); save('flood',mix(5,(0,.9,cut(w3,3,5)),(.2,.7,rate(wv[1],.75)),(2.4,.7,rate(wv[2],.75)),(1.2,.3,any_(wood)),(3,.3,any_(wood))),.7,1)
b1,b2=S('cooking_with_cover_01'),S('cooking_without_cover_01_0')
save('poison',mix(4,(0,1,cut(b2,1,4)),(0,.3,cut(w3,2,4)),(.6,.35,one('gong_02'))),.55,.8); save('poison',mix(4,(0,.9,cut(b1,.3,4)),(0,.25,nz(band(noise(4),1800,7000))*np.exp(-np.linspace(0,2,n(4)))),(.5,.4,rate(cg,1.05))),.55,.8)
save('geiger',mix(4,*[(4*(1-U(0,1)**1.7)*.98,U(.5,1),beep(U(2400,3000),.006)) for _ in range(110)],(.1,.25,fade(rate(S('alarm_2'),.9)[:n(.7)],.01,.1)),(2.2,.25,fade(rate(S('alarm_2'),.9)[:n(.7)],.01,.1))),.5); save('geiger',mix(4,*[(U(0,3.9),U(.4,1),beep(U(2200,2800),.007)) for _ in range(75)],(0,.35,nz(band(noise(4),30,200)))),.5)
fr=S('fire'); f0_=[2,8]
for i in f0_: save('fire',mix(4.4,(0,1,nz(cut(fr,i,4.4))),(.1,.3,one('flame_0')),*[(U(.3,4),U(.1,.35),rate(any_(wood),U(.9,1.3))[:n(.5)]) for _ in range(5)],(0,.3,nz(band(noise(4.4),60,500))*(.6+.4*nz(np.convolve(noise(4.4),np.ones(n(.2))/n(.2),'same'))))),.75)
save('fire',mix(4.4,(0,.8,S('fire_sound_effect_0')),(1,.9,fade(rd('fire-1'),.2,.4)),(2.4,.7,fade(rate(rd('fire-1'),.85),.1,.3)),(1.9,.25,any_(glass))),.75)
sk=lambda d:nz(sum(np.sin(2*np.pi*np.cumsum(np.linspace(f,f*.8,n(d))+25*rng.standard_normal(n(d)))/SR) for f in(1150,1720,2330))+.6*band(noise(d),900,3000))*np.linspace(.4,1,n(d))   # tyres
for m in((metal[5],glass[0]),(metal[6],glass[1]),(one('Car_Hood_Close'),metal[1])): save('accident',mix(3.8,(0,.35,sk(.8)),(.75,1,m[0]),(.78,.9,one('cannon_hit_cannon_1',1.2)),(.85,.6,m[1]),(1.5,.3,metal[8]),(1.9,.3,rate(horn,.8)),(2.3,.3,rate(horn,.8))),.75,.7)
for j in jobs: assert j.wait()==0
print(len(count),'kinds',sum(count.values()),'files')
