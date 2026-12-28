"""核对两个本地 D05 水泵 ZIP。外域数据只用于复核和外测，不参与拟合或选择阈值。"""
import os, sys, zipfile, io, wave, hashlib, base64, json, argparse, csv, re
from collections import Counter
from pathlib import Path
from datetime import datetime, timezone
root=Path(__file__).resolve().parents[1]
os.chdir(root)
sys.path.insert(0,str(root))
for key in ('OMP_NUM_THREADS','MKL_NUM_THREADS','OPENBLAS_NUM_THREADS'):
    os.environ[key]='1'
os.environ['ROLE']='audio-service'
def sha(data):
    return hashlib.sha256(data).hexdigest()
def archive_sha(p):
    h=hashlib.sha256()
    with p.open('rb') as f:
        for buf in iter(lambda:f.read(2**20),b''):
            h.update(buf)
    return h.hexdigest()
def summarize(rows,key):
    tp,tn,fp,fn=[sum(int(r['label']==a and int(r[key]>=r['threshold'])==b) for r in rows)
                 for a,b in ((1,1),(0,0),(0,1),(1,0))]
    a=[r[key] for r in rows if r['label']]
    b=[r[key] for r in rows if not r['label']]
    return dict(n=len(rows),TP=tp,TN=tn,FP=fp,FN=fn,recall=tp/len(a),F1=2*tp/(2*tp+fp+fn),
        AUROC=sum((x>y)+0.5*(x==y) for x in a for y in b)/(len(a)*len(b)))
if __name__=='__main__':
    ap=argparse.ArgumentParser(description=__doc__)
    ap.add_argument('--data',type=Path,default=Path('D:/工单练习/音频数据'))
    ap.add_argument('--out',type=Path,default=Path('runtime/d05'))
    ap.add_argument('--prepare',action='store_true',help='从本机原包生成扩展指纹清单')
    args=ap.parse_args()
    out=args.out
    out.mkdir(parents=True,exist_ok=True)
    test=set(Path('models/d05.sha256').read_text().splitlines())
    train=set()
    files=[]
    provenance={}
    index=Path('models/d05_training.sha256')
    if not args.prepare:
        from services.server import infer
    for filename in ('dev_data_pump.zip','eval_data_pump_train.zip'):
        p=args.data/filename
        count=Counter()
        with zipfile.ZipFile(p) as z:
            for name in sorted(n for n in z.namelist() if n.endswith('.wav')):
                raw=z.read(name)
                with wave.open(io.BytesIO(raw)) as w:
                    assert (w.getnchannels(),w.getsampwidth(),w.getframerate(),w.getnframes())==(1,2,16000,160000), name
                    pcm=w.readframes(w.getnframes())
                    assert len(pcm)==320000
                digest=sha(pcm)
                stem=Path(name).name
                is_test='_test_' in stem
                if is_test:
                    assert digest in test and filename.startswith('dev')
                    domain='source' if '_source_' in stem else 'target'
                    label=int('_anomaly_' in stem)
                    assert label or '_normal_' in stem
                    count[domain+('_NG' if label else '_OK')]+=1
                else:
                    assert '_train_normal_' in stem, name
                    train.add(digest)
                    count['train']+=1
                if args.prepare or not is_test and count['train']>2:
                    continue
                v=infer({'inspection_id':'D05-'+digest[:12],'audio':base64.b64encode(raw).decode()})
                assert 'D05 外域复核' in v['reasons'] and v['confidence'] is None
                if is_test:
                    files.append(dict(member=name,pcm_sha256=digest,domain=domain,label=label,
                        uncorrected=v.get('base_score',v['score']),score=v['score'],threshold=v['threshold'],
                        review=True))
        print(filename,dict(count),flush=True)
        provenance[filename]=dict(sha256=archive_sha(p),counts=dict(count))
    assert len(test)==1200 and len(train)==6018 and not test.intersection(train), (len(test),len(train))
    if args.prepare:
        index.write_bytes(('\n'.join(sorted(train))+'\n').encode('ascii'))
        sys.exit(0)
    assert set(index.read_text().splitlines())==train and len(set(r['pcm_sha256'] for r in files))==1200
    with (out/'external_pump.csv').open('w',encoding='utf8',newline='') as f:
        writer=csv.DictWriter(f,fieldnames=list(files[0]))
        writer.writeheader()
        writer.writerows(files)
    result=dict(utc=datetime.now(timezone.utc).isoformat(),version=v['version'],archives=provenance,
        review_test=1200,review_train_spotchecks=4,unique_train=len(train),overlap=0,
        evaluation_only=True,sha256_csv=sha((out/'external_pump.csv').read_bytes()),
        results={k:{score:summarize([r for r in files if k=='all' or r['domain']==k],score)
                    for score in ('uncorrected','score')} for k in ('all','source','target')})
    (out/'external_pump.json').write_text(json.dumps(result,indent=2,ensure_ascii=False),'utf8')
    print(result['results']['all'])
