"""Compute on native, uncompressed time samples or native complex FRA. Store reviewable evidence."""
from __future__ import annotations
import argparse
import gc
import math
import re
import time
import numpy as np
from drive import RUNS, LOCK, sha, check, read, write, get_cases

def native(path, complex_data=False):
    with path.open('rb') as fp:
        chunk=fp.read(65536)
    enc='utf-16-le' if chunk[1]==0 else 'utf-8'
    hdr=chunk.decode(enc,errors='replace')
    end=re.search(r'^Binary:\r?\n',hdr,re.M)
    check(end,'binary LTspice format required')
    pos=len(hdr[:end.end()].encode(enc))
    head=hdr[:end.start()]
    flags=re.search(r'^Flags: (.*)',head,re.M)[1].lower()
    check('fastaccess' not in flags and ('complex' in flags)==complex_data and 'stepped' not in flags,flags)
    n=int(re.search(r'No. Points:\s*(\d+)',head)[1])
    cols=re.findall(r'^\s*\d+\s+(\S+)\s+\S+',head.lower(),re.M)
    width=int(re.search(r'No. Variables:\s*(\d+)',head)[1])
    check(width==len(cols) and len(set(cols))==width and n>1,'missing or duplicate channels')
    if complex_data:
        check(n<50000 and 16*width*n==path.stat().st_size-pos,'bad FRA')
        vals=np.fromfile(path,dtype='<c16',offset=pos).reshape(n,width)
        check(np.isfinite(vals).all(),'nonfinite FRA')
        return dict(zip(cols,vals.T))
    check('nocompression' in flags and cols[0]=='time','time series must be uncompressed')
    dt=np.dtype([('time','<f8'),('data','<f8' if 'double' in flags else '<f4',(width-1,))])
    check(n*dt.itemsize==path.stat().st_size-pos,'partial RAW')
    raw=np.memmap(path,dtype=dt,mode='r',offset=pos,shape=(n,))
    clock=np.abs(raw['time'])
    check(np.isfinite(clock).all() and np.all(np.diff(clock)>=0),'invalid time vector')
    for i in range(0,n,262144):
        check(np.isfinite(raw['data'][i:i+262144]).all(),'nonfinite transient')
    return clock,dict(zip(cols[1:],raw['data'].T))

def response(f,h):
    check(len(f)>=3 and np.all(f>0) and np.all(np.diff(f)>0),'non-monotone or short sweep')
    db=20*np.log10(np.maximum(np.abs(h),1.e-30))
    phase=np.unwrap(np.angle(h))*180/math.pi
    if phase[0]>90: phase-=360.
    def interpolate(x,q,target):
        for i in range(len(x)-1):
            a,b=x[i],x[i+1]
            if a==b or not ((a<=target<b) or (a>=target>b) or (i==len(x)-2 and b==target)):continue
            u=(target-a)/(b-a)
            yield float(f[i]*(f[i+1]/f[i])**u),float(q[i]+u*(q[i+1]-q[i])),('up' if b>a else 'down')
    crosses=[dict(fc=fr,pm=180+ph,direction=dr) for fr,ph,dr in interpolate(db,phase,0.)]
    down=[x for x in crosses if x['direction']=='down']
    gm=[]
    for k in range(math.floor((min(phase)+180)/360),math.ceil((max(phase)+180)/360)+1):
        gm.extend(dict(f=fr,gm_db=-amp) for fr,amp,_ in interpolate(phase,db,-180+360*k))
    return dict(f=f.tolist(),db=db.tolist(),phase=phase.tolist(),crossings=crosses,phase_crossings=gm,
                fc=down[0]['fc'] if down else None,pm=min((x['pm'] for x in crosses),default=None) if down else None,
                gm_db=min((x['gm_db'] for x in gm),default=None),gm_scope='仅实扫频带。未扫到相位交越时不报告增益裕量。')

def freq(folder):
    paths=list(folder.glob('Flyback.fra_*.raw'))
    check(len(paths)==1,'missing/ambiguous FRA')
    v=native(paths[0],True)
    f=next(iter(v.values())).real
    # LTspice's native injection element reports a signed return ratio.
    loop=-v['gain_1']
    result=response(f,loop)
    save(folder/'FRA.csv',['frequency_Hz','minus_gain_real','minus_gain_imag','gain_dB','phase_deg'],
         [f,loop.real,loop.imag,result['db'],result['phase']])
    return result

def save(file,names,cols):
    np.savetxt(file,np.column_stack(cols),delimiter=',',header=','.join(names),comments='',fmt='%.14g')

def bounds(x):
    return [float(np.min(x)),float(np.max(x))]

def avg(t,x):
    check(len(t)>1 and t[-1]>t[0],'empty averaging window')
    return float(np.trapezoid(x,t)/(t[-1]-t[0]))

def bias(t,data,stop):
    if abs(t[-1]-.0032)<1e-8:t=t+stop-.0032
    check(abs(t[-1]-stop)<1e-8,'bias window cut short')
    start=np.searchsorted(t,stop-.003)
    t=t[start:]
    def col(k):return data[k][start:].astype(float)
    q=col('v(xu1:q)')
    edges=np.flatnonzero((q[:-1]<.5)&(q[1:]>=.5))+1
    periods=np.diff(t[edges])
    vgs=col('v(gate)')-col('v(source)')
    ipr=col('i(vtp)')
    check(len(periods)>40 and np.min(periods)>0,'too few powered cycles')
    intact=[int(np.max(vgs[a:b])>6 and np.ptp(ipr[a:b])>.2) for a,b in zip(edges,edges[1:])]
    return dict(cycles=len(periods),confirmed_power_cycles=sum(intact),minimum_switching_frequency_Hz=float(1/max(periods)),
              average_switching_frequency_Hz=float(1/np.mean(periods)),period_span_pct=float(np.ptp(periods)/np.median(periods)*100),
              fault_peak=float(max(col('v(xu1:fault)'))),COMP_range_V=bounds(col('v(comp)')),
              window_s=[stop-.003,stop],criterion='控制器置位周期内核实 VGS > 6 V 且初级电流摆动 > 0.2 A。')

def indices(t,signals,edges,nb):
    pts={0,len(t)-1}
    breaks=np.searchsorted(t,np.unique(np.r_[np.linspace(t[0],t[-1],nb+1),edges]))
    for lo,hi in zip(breaks,breaks[1:]):
        if hi<=lo:continue
        for sig in signals:
            pts.update((lo+int(sig[lo:hi].argmin()),lo+int(sig[lo:hi].argmax())))
    for e in edges:
        i=int(np.searchsorted(t,e))
        pts.update(i+k for k in (-1,0,1) if 0<=i+k<len(t))
    return np.array(sorted(pts))

def emission(folder,t,vds,i_in):
    # A linearly resampled, windowed spectrum of stress sources, not receiver dBuV.
    # Export paired sampling rates to expose sensitivity of the resampling.
    results=[]
    bands=[150e3,500e3,1e6,5e6,10e6,30e6]
    edges=np.geomspace(bands[0],bands[-1],111)
    for name,y,units in [('Q1.VDS',vds,'V'),('D1.I',i_in,'A')]:
        series=[]
        for rate in (100000000,200000000):
            n=int(.002*rate)
            dt=1/rate
            times=t[-1]+np.arange(-n,0)*dt
            check(times[0]>=t[0],'short FFT window')
            signal=np.interp(times,t,y); w=np.hanning(n)
            hz=np.fft.rfftfreq(n,dt)
            spectrum=abs(np.fft.rfft((signal-signal.mean())*w))*math.sqrt(2)/w.sum()
            def buckets(bins):
                pairs=list(zip(bins,bins[1:]))
                out=[]
                for lower,upper in pairs:
                    lo,hi=np.searchsorted(hz,[lower,upper])
                    j=int(lo+np.argmax(spectrum[lo:hi]))
                    out.append({'band_Hz':[float(lower),float(upper)],'max_Hz':float(hz[j]),'line_rms':float(spectrum[j])})
                return out
            if rate==200000000:
                sweep=buckets(edges)
                save(folder/(name+'-spectrum.csv'),['peak_Hz','max_bin_rms_'+units],
                     [[v['max_Hz'] for v in sweep],[v['line_rms'] for v in sweep]])
            series.append(buckets(bands))
        results.append(dict(channel=name,unit=units,bands=series[1],check_100MHz=series[0],
                     sample_period_max_s=float(np.diff(t[t>=t[-1]-.002]).max())))
    return results

def transient(folder,item):
    t,ch=native(folder/'Flyback.raw')
    text=(folder/'analysis.inc').read_text('ascii')
    stop=float(re.search(r'(?m)^\.tran 0 (\S+)',text)[1])
    p=item['params']
    spec=item['case']
    name=spec['key'];src=spec.get('source',name)
    if src.startswith('FRA工作点'):return bias(t,ch,stop)
    check(abs(t[-1]-stop)<1e-8 and t[0]<1e-7,'transient window cut short')
    event=spec.get('edge',p['TSTEP'] if src.endswith(('up','down')) else 0.)
    restore=spec.get('restore',None)
    ix=int(np.searchsorted(t,event))
    imask=slice(ix,None)
    left=np.searchsorted(t,stop-min(stop*.45,.005))
    late=slice(left,None)
    tt=t[late]
    def trace(key,sl=slice(None)):return ch[key][sl].astype(float)
    def v(key,sl=slice(None)):return trace('v('+key+')',sl)
    def i(key,sl=slice(None)):return trace('i('+key+')',sl)
    def mean(y):return avg(tt,y)
    def rms(y):return float(np.sqrt(mean(y**2)))
    out=v('out60')-v('sgnd');ds=v('drain_in')-v('source')
    gs=v('gate')-v('source');vcc=v('vcc')
    clamp=v('clamp')-v('hv_local')
    pri=i('vtp')
    rect=v('v60_pre')-v('rect_main')
    iq=i('vq',late)
    id3=i('vs_d3',late)
    sn=spec.get('snubber_scale',1.)
    resistance=39000*p['RTOL']*sn
    vals=dict(window_s=[0.,stop],command_s=event,points=len(t),output_V=bounds(out[imask]),output_last5_V=bounds(out[late]),
              average_window_s=[float(tt[0]),float(tt[-1])],
              VDS_peak_V=float(ds.max()),VDS_window_V=float(ds[imask].max()),VDS_at_s=float(t[ds.argmax()]),
              VDS_event_at_s=float(t[ix+ds[imask].argmax()]),VCC_window_V=bounds(vcc[imask]),VCC_last5_V=bounds(vcc[late]),
              D3_reverse_V=float(rect.max()),D3_window_V=float(rect[imask].max()),D3_peak_A=float(i('vs_d3',imask).max()),
              D3_last_peak_A=float(id3.max()),gate_V=bounds(gs[imask]),VGS_all_V=bounds(gs),
              clamp_peak_V=float(clamp.max()),clamp_mean_V=mean(clamp[late]),clamp_pp_V=float(np.ptp(clamp[late])),
              R1_avg_W=mean(i('r1',late)**2*resistance),C22_rms_A=rms(i('c22',late)),
              Ipri_peak_A=float(np.abs(pri).max()),Ipri_window_A=float(np.abs(pri[imask]).max()),Ipri_rms_A=rms(pri[late]),
              Q1_positive_avg_W=mean(np.maximum(ds[late]*iq,0)),Q1_signed_W=mean(ds[late]*iq),
              R5_loss_W=mean(i('r5',late)**2*p['RCS']),
              D1_loss_W=mean((v('start_d1',late)-v('hv_bus',late))*i('vs_d1',late)),
              D3_loss_W=mean((v('start_d3',late)-v('v60_pre',late))*id3),
              D5_loss_W=mean((v('start_d5',late)-v('out60',late))*i('vs_d5',late)),
              D2_loss_W=mean((v('start_d2',late)-v('clamp',late))*i('vs_d2',late)),
              D4_loss_W=mean((v('start_d4',late)-v('aux_rect',late))*i('vs_d4',late)),
              # VS_D7 is a 0 V sensor. Its bias12 and start_d7 terminals are equipotential.
              D7_loss_W=mean((v('bias12',late)-v('sgnd',late))*i('vs_d7',late)),
              Iled_avg_mA=1.e3*mean(i('vs_led',late)),Iled_mA=bounds(1.e3*i('vs_led',late)),
              Vcomp_V=bounds(v('comp',late)),Iaux_rms_A=rms(i('vta',late)),D3_rms_A=rms(id3),
              C22_V=float((v('hv_local')-v('c22esl')).max()),D1_V=float((v('hv_bus')-v('start_d1')).max()),
              D2_V=float((v('clamp')-v('start_d2')).max()),D4_V=float((v('aux_rect')-v('start_d4')).max()),
              D5_V=float((out-v('start_d5')).max()),D9_V=float(v('start_d9').max()),CS_V=float(v('cs').max()),
              either_resistor_peak_worst_mismatch_bound_V=.525*float(clamp.max()),
              fault_peak=float(v('xu1:fault',imask).max()),VCC_event_min_V=float(vcc[imask].min()))
    if spec.get('idle'):
        active=ch['v(active)']>.5
        changes=np.flatnonzero(active[1:]!=active[:-1])+1
        vals['uvlo_edges']=[dict(time_s=float(t[k]),active=bool(active[k]),VCC_V=float(vcc[k])) for k in changes[:150]]
        vals['uvlo_edge_count']=len(changes)
        filt=v('v60_pre')-v('sgnd')
        vals['filter_V']=bounds(filt)
        vals['filter_last5_V']=bounds(filt[late])
        pts=indices(t,[vcc,out,filt],[],1800)
        sel=np.unique(np.r_[pts,changes])
        save(folder/'idle.csv',['time_s','port_V','filter_V','VCC_V','gate_V','active','feedback_V'],
             [t[sel],out[sel],filt[sel],vcc[sel],gs[sel],active[sel].astype(int),v('comp',sel)])
    if spec.get('tap'):
        vals['Isec_rms_A']=rms(i('vts',late))
        vals['D9_loss_W']=mean(v('start_d9',late)*i('vs_d9',late))
        for name,res in {'R23':22.,'R6':10.,'R12':1300.,'R13':58200.,'R14':2490.,'R15':20000.,
                         'C4':.034,'C5':.034}.items():
            amps=rms(i(name.lower(),late))
            vals[name+'_rms_A']=amps
            vals[name+'_loss_W']=amps**2*spec.get(name.lower(),res)
    # The rectifier's cathode voltage, at the device pin and external port, are both retained.
    vals['D3_pin_reverse_V']=float((v('v60_pre')-v('start_d3')).max())
    vals['D3_reverse_V']=vals['D3_pin_reverse_V']
    off=(id3>.3)&(gs[late]<2)
    vr=v('drain',late)-v('p_dot_s',late)
    ok=off[:-1]&off[1:]
    if ok.any():
        total=np.diff(tt)[ok]
        vv=(vr[1:]+vr[:-1])[ok]/2
        order=np.argsort(vv);q=np.cumsum(total[order])
        reflected=float(vv[order[np.searchsorted(q,q[-1]/2)]])
        if reflected>0: vals.update(reflected_plateau_V=reflected,Kc=vals['clamp_mean_V']/reflected)
    q=v('xu1:q')
    rise=np.flatnonzero((q[1:]>.5)&(q[:-1]<=.5))+1
    late_rise=rise[rise>=left]
    vals['switches_last']=len(late_rise)
    if len(late_rise)>2:
        periods=np.diff(t[late_rise])
        vals.update(switching_kHz=float(.001/np.mean(periods)),max_idle_us=float(periods.max()*1.e6))
    if restore is not None:
        recovered=np.searchsorted(t,restore)
        vals['restore_s']=restore
        vals['post_restore_V']=bounds(out[recovered:])
        vals['switches_post_restore']=int(np.sum(rise>=recovered))
    if event>0:
        pre=slice(np.searchsorted(t,event-.001),ix)
        vals['pre_event_V']=bounds(out[pre])
        vals['output_pre_mean_V']=avg(t[pre],out[pre])
        bad=np.flatnonzero((out[ix:]<57)|(out[ix:]>63))+ix
        vals['back_in_5pct_ms']=None if len(bad) and bad[-1]==len(t)-1 else (float((t[bad[-1]+1]-event)*1.e3) if len(bad) else 0.)
    edge=event if event>0 else p['TSTEP']
    breaks=[event, min(stop,edge+1.e-6), stop]
    if restore:breaks.append(restore)
    # Avoid dropping the first switching pulse, and retain peak times for each major observable.
    sel=indices(t,[out,ds,vcc,pri],breaks,1400 if 'source' not in spec else 390)
    load_a=spec.get('load',p.get('LOAD_A',1.))
    load=100*(load_a+(p['LOAD_B']-load_a)*np.clip((t[sel]-p['TSTEP'])/1e-6,0.,1.))
    if 'load' in spec:load[:]=100*spec['load']
    if spec.get('fault')=='F06':
        load+=35*np.clip((t[sel]-event)/1e-6,0.,1.)-35*np.clip((t[sel]-restore)/1e-6,0.,1.)
    if 'i(bfault)' in ch:
        vals['fault_branch_A']=bounds(i('bfault'))
    if 'i(vext)' in ch:
        vals['external_A']=bounds(-i('vext'))
    if spec.get('fault'):
        vals.update(last_gate_s=float(t[rise[-1]]) if len(rise) else None,
                    uvlo_after_event=bool(event and vcc[ix:].min()<p['UVOFF']),
                    drive_edges_after_event=int(np.sum(rise>=ix)))
    vbus=v('hv_input')
    save(folder/'wave.csv',['time_s','input_V','output_V','VDS_V','VCC_V','load_pct','VGS_V','Ipri_A','fault'],
         [t[sel],vbus[sel],out[sel],ds[sel],vcc[sel],load,gs[sel],pri[sel],v('xu1:fault',sel)])
    if src.startswith('cold') or spec.get('startup'):
        pulse=np.flatnonzero(gs>3)
        first=float(t[pulse[0]]) if len(pulse) else None
        vals['first_gate_s']=first
        ls=indices(t,[out,vcc,gs],breaks,max(500,round(stop*1000)))
        save(folder/'startup.csv',['time_s','input_V','output_V','VCC_V','VGS_V'],
             [t[ls],vbus[ls],out[ls],vcc[ls],gs[ls]])
        # Directly measure half-wave rectifier current over 5ms, no capacitor-charge proxy.
        aux=i('vs_d4')
        pickup=None
        if first is not None:
            ic=i('vs_ic')
            vals['aux_current_mA']=1e3*mean(aux[late])
            vals['controller_current_mA']=1e3*mean(ic[late])
            # Compare against the real IC supply, including driver draw, less the startup-string input.
            need=ic-(v('hv_bus')-vcc)/328000+25e-6
            for s in np.arange(first,stop-.005,.0005):
                a,b=np.searchsorted(t,[s,s+.005])
                cut=slice(a,b)
                if b>a+1 and vcc[cut].min()>p['UVOFF'] and avg(t[cut],aux[cut])>=avg(t[cut],need[cut])>0 and np.sum((rise>=a)&(rise<b))>=5:
                    pickup=float(t[b-1]);break
        vals['takeover_s']=pickup
        write(folder/'启动事件.json',dict(first_gate_s=first,takeover_s=pickup,observed_s=stop,
          method='VGS 首次超过 3 V。辅助接管判据为连续 5 ms 内 D4 平均电流 ≥ 控制器含驱动平均电流减启动串补给加 25 μA 漏电，VCC 高于关断阈值且至少 5 次控制置位。窗口每次平移 0.5 ms。'))
    if spec['key'] in ('full252','full442') or spec.get('spectrum'):
        cut=slice(np.searchsorted(t,stop-80e-6),None)
        save(folder/'switching-last80us.csv',['time_s','VGS_V','VDS_V','Ipri_A','Id3_A','J2_V','Ic22_A'],
             [t[cut],gs[cut],ds[cut],pri[cut],i('vs_d3',cut),out[cut],i('c22',cut)])
        vals['spectra']=emission(folder,tt,ds[late],i('vs_d1',late))
    return vals

def reduce_case(folder,clean=False,rebuild=False):
    done=read(folder/'solve.json')
    key=folder.name
    lock=read(LOCK)
    check(done['model_id']==lock['model_id'] and done['board_sha256']==lock['board_sha256'],key+' model binding')
    check(sha(folder/'Flyback.log')==done['log_sha256'] and all(sha(folder/k)==v for k,v in done['inputs'].items()),key+' changed')
    target=folder/'result.json'
    if not target.is_file() or rebuild:
        raws={k:sha(folder/k) for k in done['raw_sizes']}
        text=(folder/'analysis.inc').read_text('ascii')
        val=freq(folder) if '.fra ' in text else transient(folder,done)
        out={f.name:sha(f) for f in folder.iterdir() if f.suffix=='.csv' or f.name=='启动事件.json'}
        write(target,{**done,'derived':out,'raw_sha256':raws,'reducer_sha256':sha(__file__),'values':val})
        print('reduced',key, len(out), {k:round(val[k],4) if val[k] is not None else None for k in
                 ('VDS_window_V','fc','pm','Iled_avg_mA','period_span_pct') if k in val},flush=True)
    record=read(target)
    check(all(record[k]==v for k,v in done.items()) and all(sha(folder/k)==v for k,v in record['derived'].items()),key+' result changed')
    if clean:
        gc.collect()
        for k,h in record['raw_sha256'].items():
            f=folder/k
            check(folder.parent==RUNS and f.parent==folder and f.suffix.lower()=='.raw' and f.name.startswith('Flyback') and not f.is_symlink(),'unexpected transient path')
            if f.exists():
                check(sha(f)==h,'RAW digest mismatch')
                f.unlink()

def main():
    ap=argparse.ArgumentParser()
    ap.add_argument('group',nargs='?',default='nominal')
    ap.add_argument('--watch-min',type=int,default=0)
    ap.add_argument('--clean',action='store_true',help='release temporary native files only after matching the reduced result')
    ap.add_argument('--only',nargs='+')
    ap.add_argument('--rebuild',action='store_true',help='recompute from the retained RAW')
    args=ap.parse_args()
    waiting=set(args.only or [x['key'] for x in get_cases(args.group)])
    limit=time.monotonic()+60*args.watch_min
    failed=[]
    while waiting:
        for name in sorted(waiting):
            folder=RUNS/name
            check(folder.resolve().parent==RUNS.resolve(),'invalid path')
            if not (folder/'solve.json').is_file(): continue
            try:reduce_case(folder,args.clean,args.rebuild)
            except Exception:
                import traceback
                traceback.print_exc()
                failed.append(name)
            waiting.remove(name)
        if not waiting or time.monotonic()>=limit:break
        time.sleep(8)
    if waiting:print('waiting',sorted(waiting))
    check(not failed,repr(failed))

if __name__=='__main__':main()
