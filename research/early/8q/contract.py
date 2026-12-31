"""The 8Q risk experiment needs the first four tool results, not host status summaries."""
import json,math
from pathlib import Path
def compatible(goal,records,before):
    if not isinstance(goal,str) or not goal.strip() or len(records)<4:return False
    if not all(isinstance(item,dict) for item in records[:4]):return False
    names=set()
    for i,item in enumerate(records[:4]):
        if not (item.get('position')==i and item.get('kind')=='tool' and type(item.get('arrived')) in (int,float) and item['arrived']<=before and item.get('original') is True and isinstance(item.get('body'),str) and item.get('name') and item.get('call_id') and item['call_id'] not in names):return False
        names.add(item['call_id'])
    return True
if __name__=='__main__':
    ex=[dict(kind='tool',original=True,arrived=i,call_id=str(i),name='inspect',body='sample',position=i) for i in range(4)]
    assert compatible('probe',ex,4)
    for r in [ex[:3],[ex[1],*ex[1:]], [dict(ex[0],original=False),*ex[1:]], [('pytest',True,'test 1 mismatch')]*4]:
        assert not compatible('probe',r,4)
    assert not compatible('probe',ex,2)
    raw=json.load(open('pilot.json'))
    assert raw['stand']=='pilot' and raw['train']==1500
    m=raw['metingen']['ontwikkeling']
    assert m['budget']==m['pogingen']//5
    for k,row in m['scores'].items():
        assert math.isclose(row['recall'],row['gevonden']/m['mislukt'])
        assert math.isclose(row['precisie'],row['gevonden']/m['budget'])
    for k,row in m['verschil_pp'].items():
        assert math.isclose(row['winst_pp'],100*(m['scores']['BGE bijgetraind']['recall']-m['scores'][k]['recall']))
    pilot=all(r['winst_pp']>=5 and r['laag']>0 for r in m['verschil_pp'].values())
    assert not pilot
    print(json.dumps(dict(gpu_eligible=pilot,host_ready=False,missing=['first four ordered tool results with call IDs and arrival times','original tool text, including lengths and final 220 characters','repeat and error counts from complete raw results'],no_wait=True,tests=6)))
