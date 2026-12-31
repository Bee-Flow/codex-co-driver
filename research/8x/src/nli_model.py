"""Reproduce the NLI classifier on CPU or CUDA. This is diagnostic only."""
import json,torch,numpy as np,sys
from pathlib import Path
def run(ntok,nmod,path):
    path=Path(path)
    config=nmod.config
    labels={int(k):v.lower() for k,v in config.id2label.items()}
    keys=['contradiction','entailment','neutral']
    if all(k in labels.values() for k in keys):order=[list(labels.keys())[list(labels.values()).index(k)] for k in keys]
    else:
        assert all(labels[j] in ('label_'+str(j),keys[j]) for j in range(3)),labels
        order=[0,1,2]
    items=json.loads((path/'probes.json').read_text())
    scores=[]
    with torch.inference_mode():
        for i in range(0,len(items),48):
            xs=items[i:i+48]
            batch=ntok([a for a,b in xs],[b for a,b in xs],padding=True,truncation=True,max_length=384,return_tensors='pt').to(nmod.device)
            scores.append(nmod(**batch).logits.float().softmax(-1)[:,order].cpu().numpy())
    z=np.concatenate(scores)
    assert np.isfinite(z).all() and len(z)==len(items)
    (path/'nli.bin').write_bytes(np.rint(z*255).astype('u1').tobytes())
    return dict(records=len(items),labels=labels,revision=getattr(config,'_commit_hash',None),device=str(nmod.device))
if __name__=='__main__':
    from transformers import AutoTokenizer,AutoModelForSequenceClassification
    model='cross-encoder/nli-deberta-v3-small'
    kw=dict(revision=sys.argv[2]) if len(sys.argv)>2 else {}
    print(run(AutoTokenizer.from_pretrained(model,**kw),AutoModelForSequenceClassification.from_pretrained(model,**kw,use_safetensors=True).to('cuda' if torch.cuda.is_available() else 'cpu').eval(),sys.argv[1]))
