"""Reproduce the QR92 r10 study in a new directory. No publishing, instrument access or DB updates."""
from __future__ import annotations
import argparse
import concurrent.futures
import os
from pathlib import Path
import shutil
import subprocess
import sys

HERE=Path(__file__).resolve().parent
SEEDS=HERE/'计划'
HISTORY=('首轮复验范围','扩展复验范围','同窗复验范围')
SCOPE='8af986a4c61f88204a41bcc36584680495a96aabf1441cf4ba9f2d2552265cfc'
STEPS=('board','circuit','long','probes','joint','thermal','finish')
ROUNDS=(3,9,28,36,44)

def load(args):
    if args.out:os.environ['QR92_STUDY']=str(args.out.resolve())
    if args.project:os.environ['QR92_ROOT']=str(args.project.resolve())
    import drive
    import assemble
    from power_scope import compare,inspect
    root=drive.OUTPUT
    if args.mode not in ('status','verify'):
        # Never turn an existing hardware revision or current handover into a scratch area.
        permitted=(drive.BASE/'研发验证').resolve()
        sandbox=(drive.PLATFORM/'.build/v3-qr92').resolve()
        drive.check(__debug__ and (root.parent==permitted or root.parent==sandbox and root.name.startswith('replay-')),
                    '需要新的项目/研发验证/研究名 子目录')
        drive.check(not root.is_relative_to(drive.INPUT.resolve()) and not root.is_relative_to((drive.BASE/'当前版').resolve()),
                    '不能改动改版或当前版')
        card=permitted/'在研版本.json'
        if card.is_file():
            drive.check(not any((permitted/item['path']).resolve().is_relative_to(root) for item in drive.read(card)['files'].values()),
                        '已登记研究不能覆盖。请另取 --out。')
        drive.check(not (root/'报告输入.json').exists(),'已有报告输入。请改用 verify 或另建研究目录。')
        if root.is_dir() and any(root.iterdir()):
            drive.check(drive.LOCK.is_file() and (root/'冻结/同窗复验范围.json').is_file(),'目标非空且不属于同一研究')
        work=sandbox/'runs'/drive.digest(str(root))[:16]
        os.environ['QR92_THERMAL_DIR']=str(work/'thermal')
        os.environ['QR92_PROOF_DIR']=str(work/'proof')
    # Compare semantic content rather than platform line endings.
    req=drive.read(SEEDS/'登记规格.json')
    docs=[drive.read(SEEDS/(name+'.json')) for name in HISTORY]
    snapshot=docs[-1]
    drive.check(snapshot['sha256']==SCOPE and req['board_sha256']==drive.BOARD==snapshot['scope']['board_sha256']
                and all(req[k]==snapshot['scope'][k] for k in ('requirements','project','revision','schema','coverage')),
                '规格或范围快照变化')
    for doc,count in zip(docs,(196,220,222)):
        drive.check(doc['planned']==len(doc['scope']['cases'])==count and doc['sha256']==drive.digest(doc['scope']),'快照损坏')
    for a,b in zip(docs,docs[1:]):
        delta=compare(a,b)['changes']['cases']
        drive.check(not delta['removed'] and not delta['changed'],'复验历史有删项或替换')
    body={**snapshot['scope'],'actions':[],'bench_file':''}
    drive.check(inspect(body)==snapshot,'复验计划与预检不符')
    specs={k:drive.get_cases(k) for k in assemble.GROUPS}
    items=[]
    for group,cases in specs.items():
        for s in cases:
            key=s['key']
            domain,role=assemble.case_domain(group,key,s)
            row=dict(id=key,domain=domain,role=role,title=assemble.label(key,s),delta={k:v for k,v in s.items() if k!='key'})
            if s.get('candidate'):row['option']=s['candidate']
            items.append(row)
    drive.check(len(items)==196 and snapshot['scope']['cases'][:len(items)]==items,'工况脚本与范围锁不一致')
    return drive,assemble,specs,snapshot

def status(d,a,specs,snapshot):
    print('研究目录',d.OUTPUT)
    print('冻结范围',snapshot['planned'],'组，',snapshot['checks'],'条工况判据，',snapshot['bench'],'条样机计划')
    groups={}
    for group,cases in specs.items():
        paths=[d.RUNS/c['key'] for c in cases]
        count=lambda key:sum((p/key).is_file() for p in paths)
        groups[group]=count('result.json')
        print(f'{group:11} 计划 {len(paths):2}　网表 {count("case.json"):2}　已求解 {count("solve.json"):2}　有记录 {groups[group]:2}')
    print('板级记录',sum(groups.values()),'/ 196　仅统计文件，完整性另用 verify 检查')
    for n,gl in [('VCC 复测','核查/辅助接管/*/电荷核对.json'),('边沿复测','核查/边沿分解/*/核对.json'),
                 ('通用模型','模型对照/*/result.json'),('局部加密','核查/T1内部热点/局部加密-local*.json')]:
        print(n,len(list(d.OUTPUT.glob(gl))))
    print('当前独立 RAW',len(list(d.OUTPUT.rglob('*.raw'))))
    if (d.OUTPUT/'资格核查.json').is_file():
        q=d.read(d.OUTPUT/'资格核查.json')
        print(f"已归档 {q['observed']}/{q['planned']} 组，待闭环 {len(q['open'])} 项，待实测 {len(q['bench']['missing'])} 条。")

def prepare(d,specs,snapshot):
    lock=d.freeze()
    d.check(lock['model_id']==snapshot['scope']['model_id'],'模型变化，请新建范围')
    for name in ('登记规格',*HISTORY):
        src=SEEDS/(name+'.json')
        dst=d.LOCK.parent/src.name
        if dst.exists():d.check(d.read(dst)==d.read(src),'本版快照与种子不符 '+name)
        else:shutil.copyfile(src,dst)
    for group in specs.values():
        for case in group:d.prepare(case,lock)
    print('PCB、BOM、三端口、寄生和 196 组板级网表已核对。模型',lock['model_id'],flush=True)
    return lock

def run_script(name,*args):
    subprocess.run([sys.executable,'-B','-X','utf8',str(HERE/(name+'.py')),*map(str,args)],
                   cwd=HERE.parents[1],check=True)

def circuit(d,specs,lock,jobs,only):
    from measure import reduce_case
    exe=Path(os.getenv('LTSPICE_EXE') or shutil.which('LTspice.exe') or 'LTspice.exe').resolve()
    d.check(exe.is_file(),'找不到 LTSPICE_EXE')
    deck=[c for k,li in specs.items() if k!='follow' for c in li if not only or c['key'] in only]
    if only:d.check(set(only)=={s['key'] for s in deck},'--only 含未登记或须另用 long 的工况')
    # Bound peak disk and memory. Never launch another batch until the previous data were reduced.
    with concurrent.futures.ThreadPoolExecutor(max_workers=jobs) as pool:
        for i in range(0,len(deck),jobs):
            batch=deck[i:i+jobs]
            work={pool.submit(d.execute,c,lock,exe):c['key'] for c in batch}
            for res in concurrent.futures.as_completed(work):
                res.result()
                folder=d.RUNS/work[res]
                reduce_case(folder,clean=True)

def verify(d,snapshot):
    from power_scope import match
    from power_qualification import qualify
    from power_report import render,verify_html
    from power_workflow import GUIDE
    root=d.OUTPUT
    plan=root/'qualification.json'
    d.check(match(d.read(plan),SEEDS/'同窗复验范围.json')==SCOPE,'范围不符')
    qa=qualify(plan)
    d.check(qa==d.read(root/'资格核查.json') and qa['observed']==qa['planned']==snapshot['planned']
            and len(qa['results'])==snapshot['checks'],'原始判据、记录或归档结果不一致')
    report=root/'报告输入.json'
    guide=d.read(GUIDE)
    page,audit=render(guide,d.read(report),root)
    file=root/'全流程报告/92 W QR 反激电源（r10）工程验证报告.html'
    raw=file.read_text('utf-8-sig')
    d.check(raw==page and verify_html(raw,guide,d.BOARD,'r10')==audit==d.read(root/'报告核查.json'),'报告无法从原件重建')
    d.check(not list(root.rglob('*.raw')),'存在待归约的 RAW')
    print(f"重建一致　{qa['observed']}/{qa['planned']} 组　{len(qa['results'])} 条　{audit['status']}　待闭环 {len(qa['open'])} 项。")
    print('未改变登记、当前交付和实物签发状态。')

def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('mode',choices=('status','prepare','run','finish','verify'),default='status',nargs='?')
    p.add_argument('--project',type=Path,help='92W-QR反激 项目根目录')
    p.add_argument('--out',type=Path,help='项目的 研发验证 下的新子目录')
    p.add_argument('--stage',choices=STEPS,help='run 只运行指定环节，默认按顺序完成所有环节')
    p.add_argument('--only',nargs='+',help='仅 --stage circuit，按登记号选择电路工况')
    p.add_argument('--jobs',type=int,default=2,choices=range(1,5))
    args=p.parse_args()
    if (args.stage or args.only) and args.mode!='run':p.error('分步仅适用 run')
    if args.only and args.stage!='circuit':p.error('--only 要求 --stage circuit')
    if args.mode in ('prepare','run') and not (args.out or os.getenv('QR92_STUDY')):p.error('请用 --out 选择新研究目录')
    d,a,specs,snapshot=load(args)
    if args.mode=='status':return status(d,a,specs,snapshot)
    if args.mode=='verify':return verify(d,snapshot)
    lock=prepare(d,specs,snapshot)
    if args.mode=='prepare':return
    stages=['finish'] if args.mode=='finish' else ([args.stage] if args.stage else STEPS)
    for name in stages:
        print('开始',name,flush=True)
        if name=='board':run_script('board_check')
        elif name=='circuit':circuit(d,specs,lock,args.jobs,args.only)
        elif name=='long':run_script('long_window','--clean','--jobs',min(args.jobs,2))
        elif name=='probes':run_script('charge','--jobs',min(args.jobs,2))
        elif name=='joint':
            run_script('alignment','--jobs',args.jobs)
            run_script('edge_audit')
            run_script('joint_report')
        elif name=='thermal':
            run_script('thermal','all')
            run_script('process')
            for r in ROUNDS:run_script('refine',r)
            run_script('field_sections')
        elif name=='finish':
            for group in specs.values():
                for c in group:d.check((d.RUNS/c['key']/'result.json').is_file(),'请先完成 '+c['key'])
            for m in ('assemble','dashboard','report'):run_script(m)
            verify(d,snapshot)

if __name__=='__main__':
    try:main()
    except (KeyError,ValueError,OSError,subprocess.CalledProcessError,RuntimeError) as exc:
        sys.exit('研究已停止　'+str(exc))
