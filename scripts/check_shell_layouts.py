"""Offline synthetic evaluation. Expected boxes are never passed into detection."""
import argparse
import csv
import sys
from pathlib import Path
from time import perf_counter

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT/'src'), str(ROOT/'tests')]
from skydive_agent.windows_shell_vision import detect
from shell_fixtures import cases, challenges, generate, score


def evaluate(case):
    image,truth = generate(case)
    start = perf_counter()
    result = detect(image)
    elapsed = round((perf_counter()-start)*1000,1)
    row = dict(name=case['name'],size='%dx%d'%tuple(image.size),scale=case['scale'],
               theme=case['theme'],align=case['align'],stress=bool(case.get('stress')),
               expected=case['edge'],found=result['edge'] or 'hidden',time_ms=elapsed)
    for key in ('desktop','apps','tray'):
        metrics = score(result[key],truth[key])
        row.update({key+'_'+k:v for k,v in zip(('hit','total','extra'),metrics)})
    return row


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--csv',type=Path)
    args=parser.parse_args()
    rows=[]
    challenge_names = {case['name'] for case in challenges()}
    for case in cases() + challenges():
        row=evaluate(case)
        row['set'] = 'challenge' if case['name'] in challenge_names else 'baseline'
        rows.append(row)
        print(row['name'],row['size'],row['scale'],row['expected'],row['found'],
              *(f"{row[k+'_hit']}/{row[k+'_total']} +{row[k+'_extra']}" for k in ('desktop','apps','tray')),flush=True)
    if args.csv:
        with args.csv.open('w',encoding='utf-8-sig',newline='') as f:
            writer=csv.DictWriter(f,fieldnames=list(rows[0]));writer.writeheader();writer.writerows(rows)
    for key in ('desktop','apps','tray'):
        print(key,*(sum(row[key+'_'+k] for row in rows) for k in ('hit','total','extra')))


if __name__=='__main__':
    main()
