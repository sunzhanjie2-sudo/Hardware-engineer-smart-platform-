"""Bound the local winding-to-cap gradient separately from the native PCB field."""
import argparse
import hashlib
import json
from pathlib import Path


def read(p):return json.loads(p.read_text(encoding='utf-8-sig'))


def main():
    p=argparse.ArgumentParser();p.add_argument('root',type=Path);p.add_argument('thermal',type=Path,nargs='+');a=p.parse_args()
    root=a.root;digest=hashlib.sha256((root/'KiCad/QR_Flyback.kicad_pcb').read_bytes()).hexdigest()
    snap=read(root/'电容与环路复算/snapshot.json');calc={c['id']:c['result']['mag']['transformer']['P_total'] for c in snap['cases']}
    # Procurement/assembly minimums. All sections of this path are in series.
    # Two electrically insulating ceramic collector shoes contact the impregnated pack.
    # 2 x (16 x 18.2 mm) nominal, >=560 mm² effective bonded area after exclusions.
    area=.000560;legs=2*.006*.018
    path=[dict(label='层间与绕组间绝缘叠层',thickness_m=.001,area_m2=area,k_W_mK=.40),
          dict(label='含漆线与灌封树脂的其余径向厚度',thickness_m=.0036,area_m2=area,k_W_mK=.60),
          dict(label='两处粘接层合计',thickness_m=.0005,area_m2=area,k_W_mK=1.),
          dict(label='两片非金属化氧化铝导热件',thickness_m=.018,area_m2=legs,k_W_mK=20.)]
    for x in path:x['resistance_K_W']=x['thickness_m']/(x['k_W_mK']*x['area_m2'])
    extra_contact=2.;inside=sum(x['resistance_K_W'] for x in path)+extra_contact
    cases=[]
    for f in a.thermal:
        r=read(f)
        direct=root/'散热直解/xy-2.6mm/results.json'
        if r['grid_mm']==2.6 and direct.is_file():
            verified=read(direct)
            if len(verified['cases'])==4:r=verified
        if r['board_sha256']!=digest or len(r['cases'])!=4:raise ValueError('Missing matching four thermal corners')
        for key,c in r['cases'].items():
            label=key.split('_')[0];peak=c['T1_cap_C']-c['ambient_C']+c['losses_W']['T1']*inside
            cases.append(dict(case=key,grid_mm=r['grid_mm'],loss_budget_W=c['losses_W']['T1'],calc_W=calc[label],cap_C=c['T1_cap_C'],hotspot_rise_K=peak,equivalent_K_W=peak/calc[label]))
    result=dict(board_sha256=digest,heat_path=path,contacts_K_W=extra_contact,internal_K_W=inside,cases=cases,
       upper_K_W=max(c['equivalent_K_W'] for c in cases),qualified_by_measurement=False,
       sources={'膜材':'https://www.dupont.com/content/dam/electronics/amer/us/en/electronics/public/documents/en/EI-10218-Kapton-MT%2BData-Sheet.pdf',
                '浸封':'https://electrolube.com/app/uploads/2019/11/Electrolube_Product_Selector_Charts_GB_V4_rbg4pm.pdf',
                '陶瓷':'https://www.ceramtec-industrial.com/en/materials/aluminum-oxide',
                '板底导热垫':'https://next.henkel-adhesives.com/in/en/products/thermal-management-materials/central-pdp.html/bergquist-gap-pad-tgp-1500/112217IB.html'})
    (root/'T1热阻预算.json').write_text(json.dumps(result,ensure_ascii=False,indent=2,allow_nan=False),encoding='utf-8')
    print(result['internal_K_W'],result['upper_K_W'],max(c['hotspot_rise_K'] for c in cases))


if __name__=='__main__':main()
