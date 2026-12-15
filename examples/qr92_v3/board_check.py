"""Read the exact r10 files into a working copy for all-severity KiCad regression."""
from drive import INPUT,OUTPUT,BOARD,LOCK,read,write,sha,check,os,shutil,Path,subprocess

def main():
    src=INPUT/'KiCad';dst=OUTPUT/'KiCad';e=OUTPUT/'核查'
    e.mkdir(exist_ok=True,parents=True)
    cad=Path(os.environ['KICAD_CLI'])
    inputs={}
    for p in src.rglob('*'):
        if not p.is_file() or p.suffix in ('.kicad_prl','.lck') or p.name.startswith('~'):continue
        rel=p.relative_to(src)
        new=dst/rel
        check(new.resolve().is_relative_to(dst.resolve()) and p.resolve().is_relative_to(src.resolve()),rel)
        inputs[rel.as_posix()]=sha(p)
        new.parent.mkdir(parents=True,exist_ok=True)
        if not new.exists():shutil.copyfile(p,new)
        check(sha(new)==sha(p),'working tree changed '+str(rel))
    lock=read(LOCK)
    pcb=dst/'QR_Flyback.kicad_pcb';sch=pcb.with_suffix('.kicad_sch')
    check(sha(pcb)==BOARD and sha(sch)==lock['reference']['SCH']['sha256'],'cad identity')
    audit=dict(model_id=lock['model_id'],board_sha256=BOARD,inputs=inputs,tool_sha256=sha(cad),checks={})
    for mark,cmd,source in [('ERC',['sch','erc'],sch),('DRC',['pcb','drc','--schematic-parity','--refill-zones'],pcb)]:
        outfile=e/(mark+'.json')
        args=[*cmd,'--format','json','--severity-all','--exit-code-violations','-o',str(outfile),str(source)]
        done=subprocess.run([str(cad),*args],cwd=dst,stdout=subprocess.PIPE,stderr=subprocess.STDOUT,timeout=300,creationflags=getattr(subprocess,'CREATE_NO_WINDOW',0))
        (e/(mark+'.log')).write_bytes(done.stdout)
        check(done.returncode in (0,5),done.stdout.decode(errors='replace')[-600:])
        doc=read(outfile)
        check(set(doc['included_severities'])=={'error','warning','exclusion'},mark+' severity')
        groups=dict(erc=sum(len(t['violations']) for t in doc['sheets'])) if mark=='ERC' else dict(
            drc=len(doc['violations']),unconnected=len(doc['unconnected_items']),parity=len(doc['schematic_parity']))
        audit['checks'][mark]=dict(command=args[:-2],output=outfile.name,source=source.name,code=done.returncode,
            sha256=sha(outfile),version=doc['kicad_version'],groups=groups,ignored=doc.get('ignored_checks',[]))
        print(mark,doc['kicad_version'],groups,'ignored',doc.get('ignored_checks',[]),flush=True)
    check(all(sha(dst/name)==value and sha(src/name)==value for name,value in inputs.items()),'CAD changed during review')
    write(e/'同版图板复核.json',audit)
if __name__=='__main__':main()
