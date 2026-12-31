"""Optional Linux app-server check with WebSocket frames in memory.

Requires Codex and websockets 15.0.1. Only a synthetic backend receives tasks.
The real app-server check reads the picker and changes ephemeral settings.
"""
from pathlib import Path
import tempfile,runpy,json,os,threading
from functools import partial
from websockets.sync.client import unix_connect
from websockets.sync.server import unix_serve
src=Path(__file__).resolve().parents[1]/'cli'/'codex-codriver-8z5.py'
z=runpy.run_path(str(src))
z=z['serve_picker'].__globals__
z['ui']=z['Terminal'](plain=True, details=True)
A=z['ALIAS']
def run(real):
    with tempfile.TemporaryDirectory(prefix='native-8z-') as name:
        d=Path(name)
        env={'XDG_RUNTIME_DIR':name,'LANG':'C.UTF-8','HOME':name,'CODEX_HOME':name,'PATH':os.environ['PATH']}
        os.environ["XDG_RUNTIME_DIR"]=name
        exe=z['which']()
        args=z['argv_for'](exe,z['MODELS']['terra'],'medium',clean=True)+['app-server','--model-provider','openai','--listen','stdio://']
        if not real:env['TEST_LOG']=name+'/events';env.setdefault('Z3_FIXTURE','follow');args=[str(Path(__file__).with_name('fixture_team.py'))]
        import struct,queue
        class MemoryNetwork:
            def __init__(self):self.rx=queue.Queue();self.timeout=None
            def settimeout(self,t):self.timeout=t
            def sendall(self,b):self.peer.rx.put(b)
            def recv(self,n):
                try:return self.rx.get(timeout=self.timeout or 15)
                except queue.Empty:raise TimeoutError()
            def close(self):self.shutdown(2)
            def shutdown(self,mode):
                self.peer.rx.put(b'')
                if mode==2:self.rx.put(b'')
            def getsockopt(self,*args):return struct.pack('3i',os.getpid(),os.getuid(),0)
        a,b=MemoryNetwork(),MemoryNetwork()
        a.peer=b;b.peer=a
        handler=partial(z['serve_picker'],cmd=args,env=env,folder=name,initial=A)
        ids=[0]
        events=[]
        with unix_serve(handler,sock=a,compression=None,origins=[None],close_timeout=2,open_timeout=6,max_size=64000000,ping_interval=None) as bridge:
            th=threading.Thread(target=bridge.handler,args=(a,None),daemon=True);th.start()
            with unix_connect(sock=b,open_timeout=10,close_timeout=2,max_size=64000000) as w:
                def call(m,p):
                    print("RPC",m,flush=True)
                    ids[0]+=1
                    w.send(json.dumps(dict(id=ids[0],method=m,params=p)))
                    while True:
                        x=json.loads(w.recv(timeout=16))
                        if x.get('id')==ids[0] and 'method' not in x:
                            assert not x.get('error'),(m,x.get('error'))
                            return x['result']
                        events.append(x)
                call('initialize',{'clientInfo':{'name':'codriver_test','version':'1.0'},'capabilities':{'experimentalApi':True}})
                w.send(json.dumps({'method':'initialized','params':{}}))
                rows=call('model/list',{'limit':100})['data']
                print('Picker', [x['model'] for x in rows[:6]])
                assert rows[0]['model']==A and set(z['MODELS'].values())<={x['model'] for x in rows}
                if real:
                    cfg=call('config/read',{'includeLayers':True})['config']
                    assert cfg['model']==A
                result=call('thread/start',dict(ephemeral=True,cwd=name,model=A,config={'model_reasoning_effort':'auto'},approvalPolicy='never',sandbox='read-only'))
                print('Thread',result['model'],result['reasoningEffort'])
                assert result['model']==A
                tid=result['thread']['id']
                if real:
                    status=call('mcpServerStatus/list',dict(threadId=tid,serverName='codriver8z',detail='full'))
                    assert any('assess' in r.get('tools',{}) for r in status['data'])
                    for m,e in [('gpt-6-luna','low'),('gpt-6.2-sol','high'),(A,'auto')]:
                        call('thread/settings/update',dict(threadId=tid,model=m,effort=e))
                        read=call('thread/read',dict(threadId=tid,includeTurns=False))['thread']
                        print('Choice',read['model'],read['reasoningEffort'])
                        assert (read['model'],read['reasoningEffort'])==(m,e)
                    x=call('config/batchWrite',dict(edits=[dict(keyPath='model',value=A,mergeStrategy='replace')]))
                    assert Path(x['filePath']).parent==d and not (d/'config.toml').exists()
                else:
                    for i,p in enumerate(['Use agents to design a zero-downtime multi-tenant database migration across API and distributed workers. Deliver a data integrity contract for concurrent writes. Separately design a rollback test plan with independent acceptance checks. Do not inspect files.','Hi',z['TEAM_TEST'],'Repeat the project code.']):
                        events.clear()
                        call('turn/start',dict(threadId=tid,input=[dict(type='text',text=p)],model=A if i!=2 else 'gpt-6-luna',effort='auto' if i!=2 else 'low',**({'additionalContext':{'extra':{'kind':'untrusted','value':'hello'}}} if i==0 else {})))
                        while True:
                            v=json.loads(w.recv(timeout=7))
                            if v.get('method')=='turn/completed':break
                            events.append(v)
                        notes = [entry['text'] for x in events if x.get('method')=='hook/completed'
                                 for entry in x['params']['run']['entries']]
                        assert not any('Co-Driver ·' in x['params']['delta'] for x in events
                                       if x.get('method')=='item/agentMessage/delta')
                        assert any(x['method']=='thread/settings/updated' and x['params']['threadSettings']['model']==(A if i!=2 else 'gpt-6-luna') for x in events)
                        if i==0:assert any('cached input' in note for note in notes), notes
                    logs=[json.loads(line) for line in (d/'events').read_text().splitlines()]
                    assert len(logs)==8,logs
                    assert len(set(x['pid'] for x in logs))==4
                    assert len(set(x['thread'] for x in logs))==4
                    key=z['TEAM_KEY']
                    assert not logs[0]['ctx'] and not logs[1]['ctx']
                    assert logs[2]['context_untrusted'] and set(logs[2]['context_keys'])=={'extra',key}
                    assert logs[3]['helper'] and logs[3]['thread'] in {logs[0]['thread'],logs[1]['thread']}
                    assert logs[4]['review'] and logs[4]['parent']==logs[3]['parent'] and logs[3]['root']
                    assert logs[5]['context_keys']==['extra']
                    assert all(key not in (e['context_keys'] or {}) for e in logs[5:])
                    assert logs[6]['model']=='gpt-6-luna'
                    stats=json.loads(next(d.glob('codriver-*-stats/*.json')).read_text())
                    assert stats['reuses']==1 and stats['n']==3 and stats['turn']['totalTokens']==1401,stats
                    print('Native pooled handoff, dynamic callback, independent review, clean next turn, manual selection OK.')
            th.join(5)
            assert not th.is_alive()
        print('WebSocket frames over memory test OK', 'real CLI, no inference' if real else 'simulated completions')
if __name__ == '__main__':
    if not __debug__:
        raise SystemExit('Run with assertions enabled')
    run(True)
    run(False)
