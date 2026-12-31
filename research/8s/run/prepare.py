from pathlib import Path
import json, hashlib,base64,zlib
from tokenizers import Tokenizer
X=Path(__file__).resolve().parents[1]
s=X.parent/'phase8s'; e=X.parent/'phase8r_en'
tok=Tokenizer.from_file(str(e/'bge/tokenizer.json'));tok.no_truncation();tok.no_padding()
t=[json.loads((e/'train_8r.json').read_text())]
for key in 'abc':
 t.append([line.split('|')[1:] for line in (s/f'sources/train-{key}.txt').read_text().splitlines()])
t.append(json.loads((e/'dev_8r.json').read_text()))
assert list(map(len,t))==[180,64,64,64,60]
data=[];lens=[]
for part in t:
 for lang,g,l,c,_,_ in part:
    assert lang=='en'
    for text in [l,c]:
        pair=tok.encode(g,text)
        assert 0<len(pair.ids)<=192 and pair.ids.count(102)==2 and pair.ids[0]==101
        data.append(pair.ids);lens.append(len(pair.ids))
raw=json.dumps(data,separators=(',',':')).encode()
out=base64.b64encode(zlib.compress(raw,9)).decode()
(X/'tmp/transfer.txt').write_text(out)
(X/'tmp/tokens.json').write_bytes(raw)
p={'groups':list(map(len,t)),'sha':hashlib.sha256(raw).hexdigest(),'max_length':max(lens),'truncated':0,'transfer_chars':len(out),'strings':len(data)}
(X/'run/inputs.json').write_text(json.dumps(p,indent=2))
print(p)
