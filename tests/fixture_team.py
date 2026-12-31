#!/usr/bin/env python3
"""Synthetic stdio Codex app-server for 8Z.3 QA; never contacts a provider."""
import json,re
import os
import sys
import time
import uuid

MODE = os.environ.get('Z3_FIXTURE', '')
MODELS = ('gpt-6-luna', 'gpt-6.1-terra', 'gpt-6.2-sol')
thread_id = str(uuid.uuid4())
model, effort = MODELS[0], 'low'
count = 0
dynamic_tools = []
followed = False
pending = None
total = {'inputTokens': 0, 'cachedInputTokens': 0, 'outputTokens': 0,
         'reasoningOutputTokens': 0, 'totalTokens': 0}


def send(**message):
    print(json.dumps(message), flush=True)


def event(method, **params):
    send(method=method, params={'threadId': thread_id, **params})


def thread():
    return {'id': thread_id, 'model': model, 'reasoningEffort': effort,
            'modelProvider': 'openai', 'turns': []}


def item(turn_id, item_id, phase, text):
    event('item/agentMessage/delta', turnId=turn_id, itemId=item_id, delta=text)
    event('item/completed', turnId=turn_id, item={
        'id': item_id, 'type': 'agentMessage', 'phase': phase, 'text': text})


for line in sys.stdin:
    request = json.loads(line)
    params = request.get('params') or {}
    method = request.get('method')
    request_id = request.get('id')
    if method is None and pending and request_id == pending['id']:
        if request.get('result',{}).get('success'):
            pending['answer']+=' '+' '.join(re.findall('CDW-[0-9A-F]{8}',json.dumps(request)))
        item(pending['turn_id'], 'final-' + pending['turn_id'], 'finalAnswer', pending['answer'])
        event('thread/tokenUsage/updated', turnId=pending['turn_id'], tokenUsage=pending['usage'])
        event('turn/completed', turn=pending['turn'])
        pending = None
        continue
    if request_id is None:
        continue
    if method == 'initialize':
        result = {}
    elif method == 'model/list':
        result = {'data': [{'id': name, 'model': name, 'displayName': name,
                            'description': 'Fixture model', 'hidden': False,
                            'isDefault': name == MODELS[0], 'defaultReasoningEffort': 'low',
                            'supportedReasoningEfforts': [
                                {'reasoningEffort': level, 'description': level}
                                for level in ('low', 'medium', 'high')]} for name in MODELS],
                  'nextCursor': None}
    elif method == 'thread/start':
        count = 0 # fresh thread, even if parent process is shared
        total = {k:0 for k in total}
        thread_id = str(uuid.uuid4())
        dynamic_tools = params.get('dynamicTools') or []
        model = params.get('model') or model
        effort = params.get('effort') or params.get('reasoningEffort') or effort
        result = {'thread': thread(), 'model': model, 'reasoningEffort': effort,
                  'sandbox': {'type': 'readOnly', 'networkAccess': False},
                  'approvalPolicy': 'never', 'modelProvider': 'openai'}
    elif method == 'thread/read':
        result = {'thread': thread()}
    elif method in ('turn/interrupt', 'thread/unsubscribe'):
        result = {}
    elif method == 'turn/start':
        count += 1
        turn_id = str(uuid.uuid4())
        model = params.get('model') or model
        effort = params.get('effort') or effort
        text=params['input'][0]['text']
        ctx=params.get('additionalContext')
        assert params.get('sandboxPolicy')=={'type':'readOnly','networkAccess':False} and params.get('approvalPolicy')=='never'
        assert params.get('serviceTierForTurn')=='default'
        assert model in MODELS and effort in ('low','medium','high')
        helper=text.startswith("You are a read-only ")
        review=text.startswith("You are an independent final reviewer")
        proof=' '.join(re.findall('CDW-[0-9A-F]{8}',text+json.dumps(ctx)))
        if MODE=='noproof' and not helper:proof=''
        answer='Fixture received model='+model+' effort='+effort+'. '+proof
        if MODE=='deeper' and effort=='low':answer='NEEDS_DEEPER'
        if review:
            answer = 'ISSUE: Check the migration.' if MODE == 'reviewfail' else 'PASS: No material issues.'
        reported_model = 'fixture-wrong-model' if MODE == 'mismatch' else model
        event('thread/settings/updated', threadSettings={'model': reported_model,
                                                          'modelProvider': 'openai',
                                                          'effort': effort})
        turn = {'id': turn_id, 'status': 'inProgress', 'items': []}
        send(id=request_id, result={'turn': turn})
        event('turn/started', turn=turn)
        if MODE == 'reroute':
            event('model/rerouted', turnId=turn_id, fromModel=model,
                  toModel='fixture-rerouted-model', reason='highRiskCyberActivity')
        decision = {'version': 'fixture', 'task': 'QA', 'interpretation': 'advice',
                    'source': 'fixture', 'saved_8y_label': None, 'reply': 'advice',
                    'first': 'advice', 'decision': 'advice',
                    'reason': 'Fixture decision.', 'can_write': False}
        event('item/completed', turnId=turn_id, item={
            'id': 'assess-' + turn_id, 'type': 'mcpToolCall', 'server': 'codriver8z',
            'tool': 'assess', 'status': 'completed' if MODE!='missing' else 'failed',
            'result': {'content': [{'type': 'text', 'text': json.dumps(decision)}],
                       'structuredContent': decision, 'isError': False}})
        last = {'inputTokens': 720 + count * 137, 'cachedInputTokens': 100,
                'outputTokens': 85 + count * 12, 'reasoningOutputTokens': 0}
        last['totalTokens'] = last['inputTokens'] + last['outputTokens']
        for key in total:
            total[key] += last[key]
        usage = {'last': last, 'total': dict(total), 'modelContextWindow': None}
        failed = MODE == 'failed' or (MODE == 'fail_low' and effort == 'low')
        turn = {'id': turn_id, 'status': 'failed' if failed else 'completed', 'items': []}
        if failed:
            turn['error'] = {'message': 'Fixture failure for QA.', 'codexErrorInfo': None,
                             'additionalDetails': None}
        if os.environ.get('TEST_LOG'):
            # Keep only synthetic proof markers from context; never log raw prompts.
            safe_ctx = ' '.join(re.findall('CDW-[0-9A-F]{8}', json.dumps(ctx))) if ctx is not None else None
            with open(os.environ['TEST_LOG'], 'a') as log:
                print(json.dumps(dict(thread=thread_id, pid=os.getpid(), model=model,
                                      effort=effort, ctx=safe_ctx, helper=helper,review=review,
                                      context_keys=list(ctx or {}),context_untrusted=bool(ctx and ctx.get('co_driver_readonly_team',{}).get('kind')=='untrusted'),
                                      parent=params.get('parentTurnId'),root=params.get('rootTurnId'),
                                      cached=last['cachedInputTokens'], total=total['totalTokens'],
                                      cachedInputTokens=total['cachedInputTokens'],
                                      totalTokens=total['totalTokens'])), file=log)
        if MODE=='slow':time.sleep(3)
        has_consult = any(t.get('name') == 'codriver_consult' for t in dynamic_tools if isinstance(t, dict))
        if MODE == 'follow' and not followed and not helper and not review and has_consult:
            followed = True
            call_id = 'fixture-consult-' + turn_id
            pending = {'id': call_id, 'turn_id': turn_id, 'answer': answer,
                       'usage': usage, 'turn': turn}
            send(id=call_id, method='item/tool/call', params={
                'threadId': thread_id, 'turnId': turn_id, 'callId': call_id,
                'tool': 'codriver_consult',
                'arguments': {'role': 'Data', 'question': 'Please clarify the data migration considerations.'}})
        else:
            item(turn_id, 'final-' + turn_id, 'finalAnswer', answer)
            event('thread/tokenUsage/updated', turnId=turn_id, tokenUsage=usage)
            event('turn/completed', turn=turn)
        continue
    else:
        send(id=request_id, error={'code': -32601,
                                   'message': 'Unsupported fixture method: ' + str(method)})
        continue
    send(id=request_id, result=result)
