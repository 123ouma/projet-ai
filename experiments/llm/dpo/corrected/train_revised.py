"""Run revised candidate with original verified trainer; original code stays untouched."""
import argparse, pathlib, sys, json
p=argparse.ArgumentParser()
p.add_argument('--repo',required=True,type=pathlib.Path)
p.add_argument('--output',required=True,type=pathlib.Path)
p.add_argument('--smoke',action='store_true')
p.add_argument('--rpo',action='store_true',help='Optional DPO+SFT loss; use only as a separate experiment')
a=p.parse_args()
data=pathlib.Path(__file__).resolve().parent
source=a.repo/'experiments/llm/dpo/tools/train_dpo_smartcampus.py'
code=source.read_text(encoding='utf-8-sig')
old="{'train': 210, 'validation': 30}[split]"
assert code.count(old)==1, 'Unexpected trainer version; do not run'
code=code.replace(old,"{'train': 228, 'validation': 30}[split]")
if a.rpo:
    old='beta=0.1,learning_rate=5e-6,'
    assert code.count(old)==1, 'Unexpected DPOConfig; do not run'
    code=code.replace(old,old+'rpo_alpha=1.0,')
sys.argv=[str(source),'--data-dir',str(data),'--output',str(a.output)]+(['--smoke'] if a.smoke else [])
exec(compile(code,str(source),'exec'),{'__name__':'__main__','__file__':str(source)})
