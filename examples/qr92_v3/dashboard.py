"""Portable/offline case browser. Read a sealed study; never borrow data from a live run."""
from __future__ import annotations
import argparse,csv,io,sys,json,math,re
from pathlib import Path
from zipfile import ZipFile
from drive import PLATFORM,OUTPUT,read,check
sys.path.insert(0,str(PLATFORM))
from power_workflow import save_text
from power_qualification import qualify,compact,digest

def series(blob,columns,bins=340):
    rows=list(csv.reader(io.StringIO(blob.decode('utf-8-sig'))))
    keys=[rows[0].index(k) for k in columns]
    values=[[float(row[k]) for k in keys] for row in rows[1:] if row]
    check(all(a[0]<=b[0] for a,b in zip(values,values[1:])),'time order')
    if len(values)>2*bins:
        # Preserve per-bucket extrema including narrow transients. Samples remain at real times.
        keep={0,len(values)-1}
        start=values[0][0];span=values[-1][0]-start
        entries={}
        for i,row in enumerate(values):entries.setdefault(int((row[0]-start)*bins/span),[]).append(i)
        for part in entries.values():
            keep.update((part[0],part[-1]))
            for k in range(1,len(columns)):
                keep.update(fun(part,key=lambda i:values[i][k]) for fun in (min,max))
        values=[values[i] for i in sorted(keep)]
    return [[float('%.9g'%x) for x in row] for row in values]

def payload(root):
    file=root/'qualification.json'
    audit=qualify(file)
    check(audit==read(root/'资格核查.json'),'stale review')
    plan=read(file)
    data={'audit':compact(audit),'bench':audit['bench'],'cases':plan['cases'],'programs':plan['experiments'],
          'checks':audit['results'],'rules':plan['rules'],'open':audit['open'],'envelopes':audit['envelopes'],
          'visit':plan['bench'],'actions':plan['actions'],'choices':audit['alternatives'],'signals':{},'curves':{},
          'bridge':{},'sources':plan['requirements'],'local':[],'charge':{}}
    with ZipFile(root/plan['package']['path']) as pack:
        def readz(name):return json.loads(pack.read(name))
        model=readz('model.json')
        data['history']=readz('冻结/范围变更.json') if '冻结/范围变更.json' in pack.namelist() else None
        data['model']={k:model[k] for k in ('L_H','K','Lshort_H','ports','pcb_SI','margin_factor','scope')}
        data['accuracy']=readz('设计计算/通用电路核对.json')['accuracy']
        data['edge']={}
        for vin in ('252','442'):
            location='核查/边沿分解/'+vin+'/'
            if location+'核对.json' in pack.namelist():
                data['edge'][vin]=readz(location+'核对.json')
                for obj,cols in [('Q1',('edge_ns','Q1_A','LP_A','Coss_A','sn_C_A')),('LS1',('edge_ns','LS1_A','C_O1C_A','LS2_A'))]:
                    data['curves']['edge-'+vin+'-'+obj]=series(pack.read(location+obj+'-edge.csv'),cols,bins=500)
        data['process']=readz('复核/核查/热工艺候选.json')['cases']
        data['thermal']=readz('复核/核查/T1内部热点/内部热点核查.json')['results']
        section='复核/核查/T1内部热点/同面温场/截面数据.json'
        if section in pack.namelist():data['sections']=readz(section)
        data['power']={k:{n:x['rise_K'] for n,x in y['ratings'].items() if x['rise_K'] is not None}
                       for k,y in readz('复核/核查/Elmer热核查.json')['cases'].items()}
        for p in sorted(pack.namelist()):
            if p.startswith('核查/辅助接管/') and p.endswith('/电荷核对.json'):
                x=readz(p)
                data['charge'][x['case']]=x
            if p.startswith('复核/核查/T1内部热点/局部加密-local') and p.endswith('.json'):
                data['local'].append(readz(p))
        for c in plan['cases']:
            key=c['id']
            if not c.get('record'):continue
            doc=readz(c['record'])
            native=doc.get('ltspice')
            if key.startswith('Bridge-'):
                data['bridge'][key[7:]]={n:x['value'] for n,x in doc['metrics'].items()}
            if not native:continue
            record=readz(native)
            vals=record['values']
            wanted=('output_V','VCC_last5_V','uvlo_edges','first_gate_s','window_s','restore_s','command_s',
                'output_last5_V','VDS_window_V','VDS_peak_V','D3_reverse_V','D3_last_peak_A','switches_post_restore',
                'post_restore_V','fault_peak','fault_branch_A','takeover_s','switches_last','last_gate_s',
                'fc','pm','gm_db','crossings','phase_crossings','Kc','Isec_rms_A','spectra','clamp_pp_V',
                'VCC_event_min_V','Iled_avg_mA','period_span_pct','confirmed_power_cycles','cycles','back_in_5pct_ms',
                'R23_rms_A','R23_loss_W','D9_loss_W','controller_current_mA','aux_current_mA')
            data['signals'][key]={k:vals[k] for k in wanted if k in vals}
            origin=native.rsplit('/',1)[0]+'/'
            if key in ('Idle-restart','Ramp-68','cold252','cold442') or key.startswith('Hys-') or key.endswith('-rated'):
                start=vals['first_gate_s']
                points=series(pack.read(origin+'startup.csv'),('time_s','output_V'),bins=6000)
                pts=[[(t-start)*1000,v] for t,v in points if -0.0001<=t-start<=.20]
                check(len(pts)>45,'startup detail '+key)
                data['curves']['zoom-'+key]=pts
            if key=='F12-442':
                # Read the true commanded voltage, not a line through a handful of retained samples.
                line=re.search(r'(?mi)^VIN HV_INPUT 0 PWL\(([^)]+)\)',pack.read(origin+'Flyback.cir').decode('ascii'))
                check(line,'missing brown-out source')
                v=line[1].split()
                pwm=[[float(t[:-1]) if t.endswith('m') else float(t)*1000,float(volts)] for t,volts in zip(v[::2],v[1::2])]
                check(len(pwm)==9 and math.isclose(pwm[1][0],1000*vals['command_s']) and
                        math.isclose(pwm[-2][0],1000*vals['restore_s']),'F12 command window')
                data['curves']['brownout-source']=pwm+[[1000*vals['window_s'][1],pwm[-1][1]]]
                entry='wave.csv';cols=('time_s','output_V','VCC_V')
            elif key in ('Idle-restart','Idle-uvlo','Ramp-68','R68-442-idle','R68-252-idle','R68-uv-442','R68-uv-252','F08-recovery') or '-uv-' in key or key.startswith(('Hys-','Long-')):
                entry='idle.csv';cols=('time_s','port_V','VCC_V','active')
            elif key.endswith(('up','down')) and 'wave.csv' in record['derived']:
                entry='wave.csv';cols=('time_s','output_V','load_pct')
            elif 'FRA.csv' in record['derived']:
                entry='FRA.csv';cols=('frequency_Hz','gain_dB','phase_deg')
            else:continue
            data['curves'][key]=series(pack.read(origin+entry),cols)
    return data

def render(root,preview=False):
    data=payload(root)
    if not preview:check(data['audit']['planned']==data['audit']['observed'],'study incomplete')
    data['preview']=preview
    markup=Path(__file__).with_suffix('.html').read_text('utf-8')
    body=json.dumps(data,ensure_ascii=False,allow_nan=False,separators=(',',':')).replace('<','\\u003c').replace('&','\\u0026')
    check(markup.count('@@DATA@@')==1,'data anchor')
    html=markup.replace('@@DATA@@',body)
    dest=root/'验证明细.html'
    save_text(dest,html)
    print(dest, dest.stat().st_size, 'curves',len(data['curves']),'signals',len(data['signals']),'items',len(data['checks']))

if __name__=='__main__':
    cli=argparse.ArgumentParser()
    cli.add_argument('--preview',action='store_true')
    args=cli.parse_args()
    render(PLATFORM/'.build/v3-qr92/check' if args.preview else OUTPUT,args.preview)
