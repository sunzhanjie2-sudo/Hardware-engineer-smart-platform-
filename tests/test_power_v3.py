"""Regression cases for power V3. All bench rows here are synthetic and temporary."""
import csv
import io
import json
import os
import tempfile
import unittest
from contextlib import redirect_stdout
from copy import deepcopy
from pathlib import Path
from zipfile import ZipFile
os.environ.setdefault('QT_QPA_PLATFORM','offscreen')

import hwflow
import power_workflow as flow
import power_qualification as qa
import power_bench as bench
import power_scope as scope
import power_research as research

def put(path,data):
    path.parent.mkdir(parents=True,exist_ok=True)
    path.write_bytes(qa.encode(data))
    return path

class QualificationTests(unittest.TestCase):
    def setUp(self):
        self.root=Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.src=self.root/'evidence'
        self.src.mkdir()
        self.path=self.root/'plan.json'
        (self.src/'board.txt').write_bytes(b'fixture board')
        (self.src/'observation.txt').write_bytes(b'offline test fixture')
        model=dict(revision='test',board_sha256=qa.file_hash(self.src/'board.txt'))
        model['reference']={'PCB':dict(path='board.txt',sha256=model['board_sha256'])}
        model['model_id']=qa.identify(model)
        self.model=model
        put(self.src/'model.json',model)
        p=self.plan=qa.new_plan()
        p.update(project='fixture',revision='test',board_sha256=model['board_sha256'],model_id=model['model_id'])
        for dom in qa.DOMAINS:
            if dom in ('bench','calibration'):continue
            self.case(dom,dom)
            p['rules'].append(dict(id='check-'+dom,cases=[dom],source='fixture',metric='v',unit='V',label=dom,
                                   policy='limit',min=0,max=10))
        p['rules'][0]['code']='RV'
        p['requirements']=[dict(code='RV',method='simulation',unit='V',minimum=0,maximum=10),
                           dict(code='VB',method='measurement',unit='V',minimum=0,maximum=10)]
        p['bench']=[dict(id=k,code='VB',condition='fixture only',point='probe',window='window',unit='V',min=0,max=10,
                        split=k,group='trace',residual_limit=.5,predict=['steady','v']) for k in ('fit','hold')]

    def case(self,key,domain,value=5,role='baseline',option=None):
        p=self.plan
        c=dict(id=key,domain=domain,title='fixture '+key,delta={},role=role,record='records/'+key+'.json')
        if option:c['option']=option
        p['cases'].append(c)
        raw=dict(case_id=key,board_sha256=p['board_sha256'],model_id=p['model_id'],delta=c['delta'],
                 inputs={'observation.txt':qa.file_hash(self.src/'observation.txt')},metrics={'v':dict(value=value,unit='V')})
        put(self.src/c['record'],raw)
        return c

    def fill(self,values=(5.1,5.2),u=.1,same_unit=False,same_data=False):
        order=list(csv.reader(io.StringIO(bench.template(self.plan).lstrip('\ufeff'))))
        for i,line in enumerate(order[1:]):
            name=f'reading-{i}.txt'
            (self.src/name).write_bytes(b'fixture '+str(0 if same_data else i).encode())
            line[10:]=[str(values[i]),str(u),str(0 if same_unit else i),'instrument','fixture bandwidth',name,
                       qa.file_hash(self.src/name),'tester','2026-01-11']
        f=self.src/'bench.csv'
        with f.open('w',encoding='utf-8-sig',newline='') as fo:csv.writer(fo).writerows(order)
        return f

    def pack(self,name='proof.zip'):
        files=[p.relative_to(self.src).as_posix() for p in self.src.rglob('*') if p.is_file()]
        h=qa.seal(self.src,self.plan,files,self.root/name)
        self.plan['package']=dict(path=name,sha256=h)
        put(self.path,self.plan)
        return self.path

    def cli(self,*args):
        with redirect_stdout(io.StringIO()) as s:
            code=hwflow.main(list(map(str,args)))
        return code,json.loads(s.getvalue())

    def test_positive_fixture_never_issues_hardware_release(self):
        self.plan['bench_file']=self.fill().name
        a=qa.qualify(self.pack())
        self.assertTrue(a['complete'],a['open'])
        self.assertFalse(a['physical_release'])
        self.assertEqual(a['bench']['calibration'][0]['state'],'原模型符合')
        self.assertEqual(self.cli('power-qualify','--input',self.path,'--require-complete')[0],0)

    def test_missing_records_are_not_zero(self):
        self.plan['cases'][3]['record']=''
        a=qa.qualify(self.pack())
        self.assertEqual(a['planned'],14)
        self.assertEqual(a['observed'],13)
        self.assertFalse(a['complete'])
        self.assertEqual(a['rules']['缺数'],1)
        code,res=self.cli('power-qualify','--input',self.path,'--require-complete')
        self.assertEqual(code,3)
        self.assertEqual(res['missing_bench'],2)

    def test_compare_preview_is_separate_and_cannot_certify(self):
        f=self.fill()
        q=qa.qualify(self.pack(),f)
        self.assertTrue(q['preview_only']['calibrated'])
        self.assertFalse(q['bench']['calibrated'])
        self.assertFalse(q['complete'])
        f.write_bytes(f.read_bytes().replace(b'fixture only',b'wrong condition'))
        with self.assertRaisesRegex(ValueError,'工况'):qa.qualify(self.path,f)

    def test_calibration_never_masks_raw_failures(self):
        f=self.fill((10.1,10.2))
        p=qa.qualify(self.pack(),f)['preview_only']
        self.assertEqual(p['conflicts'],['fit','hold'])
        self.assertEqual(p['calibration'][0]['state'],'候选待重新冻结与回归')
        self.assertLess(p['calibration'][0]['corrected_bound'],.5)
        self.assertFalse(p['calibrated'])
        self.assertEqual(p['rows'][0]['state'],'超限')

    def test_repeated_serial_or_original_cannot_be_a_holdout(self):
        self.pack()
        for option in ('same_unit','same_data'):
            with self.assertRaisesRegex(ValueError,'共用'):
                qa.qualify(self.path,self.fill(**{option:True}))
        f=self.fill()
        (self.src/'reading-1.txt').write_bytes(b'changed')
        with self.assertRaisesRegex(ValueError,'原件摘要'):qa.qualify(self.path,f)

    def test_uncertainty_and_strict_boundary(self):
        for item in self.plan['bench']:item['include_min']=False
        f=self.fill((0,.5),u=.5)
        p=qa.qualify(self.pack(),f)['preview_only']
        self.assertEqual([x['state'] for x in p['rows']],['超限','不确定度跨界'])
        self.assertEqual(qa.judge([45.,58.],dict(policy='limit',min=45,include_min=False)),('超限',0.))
        self.assertEqual(qa.judge([57,63],dict(policy='compare',min=57,max=63)),('带内',0))

    def test_scope_freeze_and_regression_diff(self):
        put(self.path,self.plan)
        lock=self.root/'scope.json'
        code,s=self.cli('power-plan','--input',self.path,'--freeze',lock)
        self.assertEqual(code,0)
        self.assertFalse(s['uncovered'])
        self.assertEqual(self.cli('power-plan','--input',self.path,'--freeze',lock)[0],2)
        p=deepcopy(self.plan)
        p['cases'][0]['record']=''
        p['actions']=[dict(domain='startup',issue='new',next='review')]
        # Newly collected results and review notes do not change the pre-run scope.
        self.assertEqual(scope.match(p,lock),s['sha256'])
        p['rules'][0]['max']=15
        put(self.path,p)
        code,result=self.cli('power-plan','--input',self.path,'--against',lock)
        self.assertEqual(code,3)
        self.assertEqual(result['changes']['rules']['changed'],['check-requirements'])
        code,_=self.cli('power-qualify','--input',self.path,'--expect-plan',lock,'--seal-source',self.src)
        self.assertEqual(code,2)
        self.assertFalse((self.root/'验证证据.zip').exists())
        self.pack()
        self.assertEqual(self.cli('power-qualify','--input',self.path,'--expect-plan',lock)[0],0)

    def test_tampered_zip_input_and_denominator(self):
        self.pack()
        p=deepcopy(self.plan)
        p['cases'].pop()
        with self.assertRaisesRegex(ValueError,'冻结计划'):qa.qualify(put(self.path,p))
        p=deepcopy(self.plan);p['rules'][0]['max']=12
        with self.assertRaisesRegex(ValueError,'冻结计划'):qa.qualify(put(self.path,p))
        put(self.path,self.plan)
        with (self.root/'proof.zip').open('ab') as stream:stream.write(b'!')
        with self.assertRaisesRegex(ValueError,'摘要'):qa.qualify(self.path)

    def test_archive_determinism_and_path_rules(self):
        self.pack()
        a=self.plan['package']['sha256']
        self.pack('second.zip')
        self.assertEqual(a,self.plan['package']['sha256'])
        for k in ('..','a/../b','x:y','/file','a\\b','a//file','name.'):
            with self.assertRaises(ValueError):qa.member(k)
        with self.assertRaises(ValueError):qa.decode(b'{"a":1,"a":2}')
        (self.src/'disallowed.raw').write_bytes(b'not allowed')
        with self.assertRaises(ValueError):self.pack('forbidden.zip')
        self.assertFalse((self.root/'forbidden.zip').exists())

    def test_changed_board_or_mixed_model(self):
        path=self.src/'records/startup.json'
        doc=qa.read(path)
        for key,val in [('model_id','b'*64),('board_sha256','f'*64),('delta',{'vin':442})]:
            with self.subTest(key=key):
                put(path,{**doc,key:val})
                with self.assertRaisesRegex(ValueError,'工况或回填'):qa.qualify(self.pack(key+'.zip'))
        put(path,doc)
        (self.src/'board.txt').write_bytes(b'different board')
        with self.assertRaisesRegex(ValueError,'冻结输入'):qa.qualify(self.pack('new-board.zip'))

    def test_observation_units_untested_and_pending(self):
        self.plan['rules'][0]['unit']='mV'
        with self.assertRaisesRegex(ValueError,'单位'):qa.qualify(self.pack())
        self.plan['rules'][0]['unit']='V'
        self.plan['rules'][1].update(policy='pending',min=None,max=None)
        a=qa.qualify(self.pack('pending.zip'))
        self.assertFalse(a['complete'])
        self.assertEqual(a['rules']['限值待定'],1)

    def test_candidates_cannot_pass_as_production_or_qualify_without_regression(self):
        p=self.plan
        for x,v in [('x',8),('y',6),('z',2)]:
            self.case(x,'thermal',v,'candidate',x)
        p['rules']+=[dict(id='hot',cases=['x','y','z'],metric='v',unit='V',min=0,max=9,
                      policy='limit',source='fixture',label='thermal'),
                     dict(id='filter',cases=['x','y','z'],metric='v',unit='V',min=4,
                      policy='compare',source='fixture',label='screen',selection_gate=True)]
        p.update(regression=['thermal'],objectives=[dict(id='cost',unit='V',direction='min')],
               alternatives=[dict(id=k,tests=dict(thermal=k),scores={'cost':[k,'v']}) for k in 'xyz'])
        result=qa.qualify(self.pack())
        self.assertEqual([x['nondominated'] for x in result['alternatives']],[False,True,False])
        self.assertEqual(result['rules']['符合'],14)
        p['regression'].append('electrical')
        self.assertFalse(any(x['eligible'] for x in qa.qualify(self.pack('partial.zip'))['alternatives']))
        p['bench'][0]['predict']=['x','v']
        with self.assertRaisesRegex(ValueError,'候选'):qa.qualify(self.pack('hidden.zip'))

    def test_cli_seals_data_only_and_refuses_overwriting_originals(self):
        put(self.path,self.plan)
        f=self.root/'blank.csv'
        command=('power-qualify','--input',self.path,'--seal-source',self.src,'--bench-template',f)
        self.assertEqual(self.cli(*command)[0],0)
        self.assertTrue(f.is_file())
        self.assertNotIn('5.0',f.read_text('utf8'))
        self.assertEqual(self.cli(*command)[0],2)
        self.assertEqual(self.cli('power-qualify','--input',self.path,'--output',self.path)[0],2)

    def test_v3_guide_and_legacy_pair(self):
        import power_report
        g=qa.read(flow.GUIDE)
        self.assertEqual(g['version'],'3.0')
        self.assertEqual(len(g['steps']),16)
        self.assertEqual(list(qa.DOMAINS),g['qualification']['required_domains'])
        self.assertEqual(power_report.guide_for_version(g,'1.2','2.0')['version'],'2.0')
        d=json.loads(flow.format_guide(g,'input'))
        self.assertEqual(d['workflow_version'],'3.0')
        gaps=[]
        self.assertIsNone(qa.for_report(d,{},gaps))
        self.assertIn('验证计划',gaps[0])
        self.assertFalse(json.loads(flow.format_guide(g,'qualification'))['cases'])
        files=flow.freeze(self.root)
        for name in (flow.QUAL,flow.MODEL,flow.METHOD):self.assertEqual(files[name],qa.file_hash(self.root/name))

    def test_model_create_preflight_and_drift(self):
        refs=self.root/'records'
        refs.mkdir()
        (refs/'board.txt').write_bytes(b'fixture board')
        (refs/'inputs.inc').write_bytes(b'external fixed conditions')
        template=self.root/'draft-model.json'
        self.assertEqual(self.cli('power-workflow','--format','model','--output',template)[0],0)
        raw=qa.read(template)
        self.assertEqual(raw['reference']['PCB']['sha256'],'')
        raw.update(revision='test',reference={'PCB':dict(path='board.txt'),'limits':dict(path='inputs.inc')})
        put(template,raw)
        p=deepcopy(self.plan)
        p['model_id']=''
        put(self.path,p)
        bound=self.root/'qualification.json'
        args=('power-model','--source',refs,'--input',self.path,'--draft',template,'--output',bound)
        code,info=self.cli(*args)
        self.assertEqual(code,0,info)
        self.assertEqual(info['model_id'],qa.identify(qa.read(refs/'model.json')))
        self.assertEqual(qa.read(bound)['model_id'],info['model_id'])
        self.assertEqual(qa.read(self.path),p)
        self.assertEqual(self.cli(*args)[0],2)
        verify=('power-model','--source',refs,'--input',bound)
        self.assertEqual(self.cli(*verify)[0],0)
        before=self.root/'unfilled.csv'
        self.assertEqual(self.cli('power-plan','--input',bound,'--bench-template',before)[0],0)
        self.assertEqual(before.read_bytes(),bench.template(qa.read(bound)).encode())
        self.assertFalse((self.root/'验证证据.zip').is_file())
        self.assertEqual(self.cli('power-plan','--input',bound,'--bench-template',before)[0],2)
        (refs/'inputs.inc').write_bytes(b'changed')
        self.assertEqual(self.cli(*verify)[0],2)

    def test_model_rejects_unrelated_board_without_writing(self):
        refs=self.root/'input'
        refs.mkdir()
        (refs/'pcb').write_bytes(b'unknown')
        template=put(self.root/'draft.json',dict(revision='test',reference={'PCB':dict(path='pcb')}))
        put(self.path,{**self.plan,'model_id':''})
        out=self.root/'qualification.json'
        cmd=('power-model','--input',self.path,'--draft',template,'--source',refs,'--output',out)
        self.assertEqual(self.cli(*cmd)[0],2)
        put(template,dict(revision='test',reference={'PCB':dict(path='../evidence/board.txt')}))
        self.assertEqual(self.cli(*cmd)[0],2)
        self.assertFalse(out.exists())
        self.assertFalse((refs/'model.json').exists())

    def test_missing_prediction_retains_original_observation(self):
        next(c for c in self.plan['cases'] if c['id']=='steady')['record']=''
        self.plan['bench_file']=self.fill().name
        result=qa.qualify(self.pack())
        self.assertFalse(result['complete'])
        self.assertTrue(any('缺同版预测' in item['issue'] for item in result['open']))
        self.assertTrue(all(row['prediction'] is None and row['actual']>0 for row in result['bench']['rows']))
        self.assertFalse(result['bench']['calibrated'])

    def test_qr92_reference_scope_and_model_contract(self):
        root=Path(__file__).resolve().parents[1]/'examples/qr92_v3/计划'
        checkpoints=[qa.read(root/(name+'复验范围.json')) for name in ('首轮','扩展','同窗')]
        self.assertEqual([len(doc['scope']['cases']) for doc in checkpoints],[196,220,222])
        for older,newer in zip(checkpoints,checkpoints[1:]):
            delta=scope.compare(older,newer)
            self.assertFalse(delta['changes']['cases']['removed'])
            self.assertFalse(delta['changes']['cases']['changed'])
        final=checkpoints[-1]
        preflight=scope.inspect({**final['scope'],'bench_file':'','actions':[]})
        self.assertEqual(preflight,final)
        self.assertEqual((final['checks'],final['bench']),(2378,34))
        self.assertTrue(not final['uncovered'] and not final['missing_domains'])
        self.assertEqual(final['scope']['requirements'],qa.read(root/'登记规格.json')['requirements'])

    def test_portable_rows_and_action_evidence(self):
        import power_report
        import power_review
        self.plan['rules'][3].update(max=5,include_max=False,label='<script> & 检查')
        self.plan['actions'].append(dict(domain='layout',issue='=input',next='重跑'))
        f=self.root/'待测.csv'
        a=self.root/'待闭环.csv'
        m=self.root/'量值.csv'
        command=('power-qualify','--input',self.pack(),'--matrix',m,'--actions',a,'--bench-template',f)
        self.assertEqual(self.cli(*command)[0],0)
        self.assertEqual(self.cli(*command)[0],2)
        for file in (a,m,f):self.assertNotIn(b'\r\r\n',file.read_bytes())
        def rows(path):
            with path.open(encoding='utf-8-sig',newline='') as src:return list(csv.DictReader(src))
        self.assertEqual(len(rows(m)),len(self.plan['rules']))
        self.assertEqual(rows(m)[3]['边界含义'],'≥ 0，< 5')
        self.assertEqual(rows(m)[3]['结论'],'超限')
        self.assertEqual([r['问题'] for r in rows(a) if r['类型']=='处置'],["'=input"])
        self.assertTrue([r for r in rows(a) if r['类型']=='超限' and r['包内记录']])
        self.assertEqual(len(rows(f)),2)
        result=qa.qualify(self.path)
        self.assertEqual(len(rows(a)),len(result['open']))
        html=power_review.chapter(self.plan,result,power_report.table,power_report.esc)
        self.assertNotIn('<script>',html)
        self.assertIn('&lt;script&gt;',html)
        self.assertIn('需处置的正式判据',html)
        self.assertIn('独立留出',html)
        self.assertEqual(html.count('id="power-qa-matrix"'),1)
        self.assertIn('<summary>全流程验证矩阵</summary><p id="power-qa-matrix">',html)

    def test_desktop_freeze_compare_export(self):
        from unittest.mock import patch
        from PySide6.QtWidgets import QApplication,QPushButton
        from product_ui import PowerWorkflowDialog
        app=QApplication.instance() or QApplication([])
        data=self.pack()
        dialog=PowerWorkflowDialog(None)
        self.addCleanup(dialog.close)
        buttons={item.text():item for item in dialog.findChildren(QPushButton)}
        frozen=self.root/'scope.json'
        with patch('product_ui.QFileDialog.getOpenFileName',return_value=(str(data),'')), \
             patch('product_ui.QFileDialog.getSaveFileName',return_value=(str(frozen),'')), \
             patch('product_ui.QMessageBox.exec',return_value=1):
            buttons['冻结范围'].click()
            self.assertIn('已冻结',dialog.notice.text())
            self.assertEqual(qa.read(frozen)['planned'],14)
        with patch('product_ui.QFileDialog.getOpenFileName',side_effect=[(str(data),''),(str(frozen),'')]), \
             patch('product_ui.QMessageBox.exec',return_value=1):
            buttons['对比范围'].click()
            self.assertIn('范围一致',dialog.notice.text())
        for n,title in enumerate(('导出工况表','导出待闭环清单','导出待测表')):
            csvfile=self.root/(str(n)+'.csv')
            with patch('product_ui.QFileDialog.getOpenFileName',return_value=(str(data),'')), \
                 patch('product_ui.QFileDialog.getSaveFileName',return_value=(str(csvfile),'')):
                buttons[title].click()
                self.assertTrue(csvfile.is_file(),dialog.notice.text())
        self.assertIsNotNone(app)

    def test_desktop_binds_model_and_seals_an_unrun_plan(self):
        from unittest.mock import patch
        from PySide6.QtWidgets import QApplication,QPushButton,QTabWidget
        from product_ui import PowerWorkflowDialog
        app=QApplication.instance() or QApplication([])
        ui=PowerWorkflowDialog(None)
        self.addCleanup(ui.close)
        tabs=ui.findChild(QTabWidget)
        self.assertEqual(tabs.count(),3)
        buttons={item.text():item for item in ui.findChildren(QPushButton)}
        root=self.root/'fresh'
        root.mkdir()
        (root/'board.txt').write_bytes(b'fixture board')
        blank={**self.plan,'model_id':''}
        for c in blank['cases']:c['record']=''
        initial=put(self.path,blank)
        bound=self.root/'bound.json'
        snap=self.root/'saved-scope.json'
        draft=put(self.root/'draft.json',dict(reference={'PCB':dict(path='board.txt')},revision='test'))
        benchfile=self.root/'prepare.csv'
        with patch('product_ui.QFileDialog.getOpenFileName',side_effect=[
             (str(f),'') for f in (initial,draft,bound,bound,bound,bound,snap)]), \
             patch('product_ui.QFileDialog.getSaveFileName',side_effect=[(str(f),'') for f in (bound,snap,benchfile)]), \
             patch('product_ui.QFileDialog.getExistingDirectory',return_value=str(root)), \
             patch('product_ui.QMessageBox.exec',return_value=1):
            for name,state in [('绑定模型原件','已绑定'),('复查模型输入','已复核'),('冻结范围','已冻结')]:
                buttons[name].click()
                self.assertIn(state,ui.notice.text())
            tabs.setCurrentIndex(1)
            buttons['导出待测表'].click()
            self.assertTrue(benchfile.exists(),ui.notice.text())
            buttons['封装验证证据'].click()
            self.assertIn('0/14',ui.notice.text())
        self.assertIsNotNone(app)
        self.assertFalse(qa.qualify(bound)['complete'])
        self.assertEqual(scope.match(qa.read(bound),snap),qa.read(snap)['sha256'])

    def test_study_register_is_checked_and_cannot_downgrade(self):
        root=self.root/research.FOLDER
        files={}
        for name in ('report','input','plan','bundle'):
            path=put(root/(name+'.json'),{'package':{'sha256':'a'*64}})
            files[name]=dict(path=path.name,sha256=qa.file_hash(path))
        card=dict(schema=research.SCHEMA,project_id=1,revision_id=9,board_sha256='b'*64,model_id='c'*64,
                  workflow_version='3.0',complete=False,files=files)
        put(root/research.MANIFEST,card)
        with self.assertRaisesRegex(ValueError,'同版验证'):research.guard_delivery(self.root,1,9,dict(workflow_version='2.0'))
        self.assertIsNone(research.guard_delivery(self.root,1,8,dict(workflow_version='2.0')))
        audit=dict(workflow_version='3.0',qualification=dict(complete=True,model_id='c'*64,package_sha256='a'*64),
                   board_sha256='b'*64)
        with self.assertRaisesRegex(ValueError,'登记'):research.guard_delivery(self.root,1,9,audit)
        card['complete']=True
        put(root/research.MANIFEST,card)
        self.assertIsNone(research.guard_delivery(self.root,1,9,audit))
        (root/'bundle.json').write_bytes(b'x')
        with self.assertRaisesRegex(ValueError,'文件变化'):research.latest(self.root,1)

    def test_power_package_rebuilds_without_registration(self):
        source=self.pack()
        kit=self.root/'portable.zip'
        g=qa.read(flow.GUIDE)
        data=json.loads(flow.format_guide(g,'input'))
        data.update(project='fixture',board_sha256=self.model['board_sha256'],revision='test',
                    qualification=dict(plan='scope',package='proof'),
                    evidence={key:dict(path=f.name,sha256=qa.file_hash(f))
                              for key,f in [('scope',source),('proof',self.root/'proof.zip')]})
        file=put(self.root/"input.json",data)
        code,built=self.cli('power-package','--input',file,'--output',kit)
        self.assertEqual(code,0,built)
        self.assertFalse(built["complete"])
        self.assertFalse(built["physical_release"])
        self.assertEqual(self.cli('power-package','--verify',kit,'--require-complete')[0],3)
        self.assertEqual(self.cli('power-package','--input',file,'--output',kit)[0],2)
        from unittest.mock import patch
        from PySide6.QtWidgets import QApplication,QPushButton
        from product_ui import PowerWorkflowDialog
        app=QApplication.instance() or QApplication([])
        ui=PowerWorkflowDialog(None)
        self.addCleanup(ui.close)
        buttons={item.text():item for item in ui.findChildren(QPushButton)}
        out=self.root/'GUI.zip'
        with patch('product_ui.QFileDialog.getOpenFileName',side_effect=[(str(file),''),(str(out),''),(str(out),'')]), \
             patch('product_ui.QFileDialog.getSaveFileName',return_value=(str(out),'')), \
             patch('product_ui.QMessageBox.exec',return_value=1):
            for cmd in ('导出离线复核包','校验复核包'):
                ui.notice.clear()
                buttons[cmd].click()
                self.assertIn('已重建一致',ui.notice.text())
                self.assertEqual(qa.file_hash(out),qa.file_hash(kit))
            out.write_bytes(b'bad')
            buttons['校验复核包'].click()
            self.assertIn('复核失败',ui.notice.text())
        self.assertIsNotNone(app)
        # The verified copy must be self-contained, even in the absence of the original.
        (self.root/'proof.zip').unlink()
        self.assertEqual(built,self.cli('power-package','--verify',kit)[1])
        with ZipFile(kit,'a') as z:z.writestr("extra.txt","extra")
        self.assertEqual(self.cli('power-package','--verify',kit)[0],2)

    def test_standalone_archive_cannot_skip_preflight(self):
        self.plan['regression']=['hot','hot']
        with self.assertRaisesRegex(ValueError,'唯一'):qa.qualify(self.pack())
        self.plan['regression']=['hot']
        self.case('trial','thermal',1,'candidate','test')
        self.plan['cases'][-1]['delta']['candidate']='other'
        with self.assertRaisesRegex(ValueError,'候选'):qa.qualify(self.pack('other.zip'))
        self.plan['cases'][-1]['delta'].clear()
        self.plan['cases'][-1]['role']='diagnostic'
        self.plan['alternatives']=[dict(id='test',tests=dict(hot='trial'),scores={})]
        with self.assertRaisesRegex(ValueError,'诊断'):qa.qualify(self.pack('diagnostic.zip'))

if __name__=='__main__':unittest.main()
