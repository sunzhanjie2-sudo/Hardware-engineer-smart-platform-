"""Produce an assembly BOM for the frozen board, retaining evidenced part selections."""
import argparse
import csv
import hashlib
from pathlib import Path


def main():
    p=argparse.ArgumentParser();p.add_argument('candidate',type=Path);root=p.parse_args().candidate
    pdf='https://search.murata.co.jp/Ceramy/image/img/A01X/G101/'
    picks=[
        ('D2','US3M-13','3 A，1 kV，SMC','https://www.diodes.com/part/view/US3M'),
        ('D7','BZT52C12-7-F','12 V，SOD123','https://www.diodes.com/_files/datasheets/ds18004.pdf'),
        ('D9','BZT52H-C16,115','16 V，SOD123F','https://www.nexperia.com/chemical-content/BZT52H-C16.html'),
        ('C11 C14','GRM21BR71H104KA01L','100 nF，50 V，0805，X7R',pdf+'JPN/GRM21BR71H104KA01-01.pdf'),
        ('C12','GRM1885C1H391JA01D','390 pF，50 V，0603，C0G',pdf+'ENG/GRM1885C1H391JA01-01A.pdf'),
        ('C13','GRM1885C1H102JA01D','1 nF，50 V，0603，C0G',pdf+'ENG/GRM1885C1H102JA01-01A.pdf'),
        ('C15','GCM21B5C1H223JA16L','22 nF，50 V，0805，C0G',pdf+'ENG/GCM21B5C1H223JA16-01.pdf'),
        ('C16','GRM2165C1H331JA01D','330 pF，50 V，0805，C0G',pdf+'ENG/GRM2165C1H331JA01-01A.pdf'),
        ('R9 R10 R11','CRCW25122K00FKEG','2.00 kΩ，1 W，1%，2512','https://www.vishay.com/docs/20035/dcrcwe3.pdf'),
        ('R12','ERJ6ENF1301V','1.30 kΩ，0.125 W，0805','https://industrial.panasonic.com/sa/products/pt/general-purpose-chip-resistors/models/ERJ6ENF1301V')]
    indexed={ref:(mpn,cond,url) for refs,mpn,cond,url in picks for ref in refs.split()}
    with (root/'KiCad/BOM.csv').open(encoding='utf-8-sig',newline='') as f:rows=list(csv.DictReader(f))
    board=hashlib.sha256((root/'KiCad/QR_Flyback.kicad_pcb').read_bytes()).hexdigest()
    for row in rows:
        ref=row['ref'];status='图板已登记';note='';url=''
        if ref in indexed:
            if row['MPN']:raise ValueError('已有料号 '+ref)
            row['MPN'],note,url=indexed[ref];status='工程选型'
        elif ref.startswith('TP'):status='测试焊盘'
        elif not row['MPN']:status='待确认';note={'T1':'定制磁件，骨架引脚、浸渍、导热结构和绝缘需厂家确认','R13':'58.2 kΩ，采购确认精确阻值及封装'}[ref]
        row.update(状态=status,选型条件=note,厂家资料=url,board_sha256=board)
    target=root/'装配BOM.csv'
    with target.open('w',encoding='utf-8-sig',newline='') as f:
        writer=csv.DictWriter(f,fieldnames=rows[0].keys());writer.writeheader();writer.writerows(rows)
    print(sum(bool(r['MPN']) for r in rows),sum(not r['ref'].startswith('TP') for r in rows),target)


if __name__=='__main__':main()
