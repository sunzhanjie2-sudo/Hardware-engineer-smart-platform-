"""Non-destructive sensitivity of process conductivity and contact conductance.
Do not replace the r10 process requirement with the best calculated point."""
import sys
from thermal import SCRIPTS, OUT, OUTPUT, BOARD, LOCK, read, write, sha, check
sys.path.insert(0,str(SCRIPTS))
import internal_fem as fem

def main():
    thermal=read(OUT/'热源与模型.json')
    check(thermal['model_id']==read(LOCK)['model_id'],'heat source binding')
    variants={'as-built-spec':('adverse',{}),
              'impregnation-018':('p018',{'interlayer':.18}),
              'impregnation-020':('p020',{'interlayer':.20}),
              'impregnation-025':('p025',{'interlayer':.25}),
              'contact-0750':('contact',{'top_H':750.}),
              'combined-020':('both',{'top_H':750.,'interlayer':.20})}
    result={}
    for name,(variant,values) in variants.items():
        spec=fem.MATERIALS[variant]=dict(fem.MATERIALS['adverse'],**values)
        records={};hashes={}
        for mesh in ('coarse','fine'):
            file=OUT/(mesh+'-'+variant+'.json')
            if not file.is_file():fem.solve(mesh,variant)
            stats=read(file)
            check(stats['mesh_sha256']==thermal['meshes'][mesh]['input_sha256'] and stats['material']==spec,variant)
            hashes[mesh]=sha(file)
            records[mesh]=stats['cases']
        probe='all_windings'
        rises={mesh:{k:v['measurements'][probe]['rise_K'] for k,v in record.items()} for mesh,record in records.items()}
        delta=max(abs(v-rises['coarse'][k]) for k,v in rises['fine'].items())
        hot=max(rises['fine'],key=rises['fine'].get)
        value=rises['fine'][hot]
        item=dict(material=spec,variant=variant,hashes=hashes,temperature_rises_K=rises,case=hot,worst_K=value,
                  margin_K=40-value,mesh_change_K=delta,screening_margin_K=40-value-delta)
        result[name]=item
        print(name,hot,'peak',round(value,3),'after mesh screen',round(40-value-delta,3),flush=True)
        write(OUTPUT/'核查/热工艺候选.json',dict(board_sha256=BOARD,model_id=thermal['model_id'],
            boundary_sha256=sha(OUT/'裸板边界.json'),cases=result,
            scope='同一不利损耗、固定裸板界面温度。工艺候选未采用。以粗细网格最大绝对差作敏感性扣减，非误差上界，不替代试片、实物热阻与热点验证。'))
if __name__=='__main__':main()
