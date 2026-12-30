"""Keep immutable banks out of replay/ACK copies; Main retains full history."""
from copy import deepcopy
from .arena import Arena
from .answers import question_correct


def compact_ack(receipt):
    return {**{k:v for k,v in receipt.items() if k!='roomViews'},'results':{sid:{key:value for key,value in result.items() if key!='review'}
                                for sid,result in receipt.get('results',{}).items()}}


def pack_command(response):
    value={**response,'room':dict(response['room']),'_roomDuelReceipt':1}
    if isinstance(value['room'].get('battle'),dict):
        battle=dict(value['room']['battle']);battle.pop('questions',None)
        value['room']['battle']=battle
    if isinstance(value['room'].get('result'),dict):
        result=dict(value['room']['result'])
        if 'review' in result:result['review']=[{'myAnswer':item.get('myAnswer')}for item in result['review']]
        value['room']['result']=result
    return value


def unpack_command(value,state):
    value.pop('_roomDuelReceipt',None)
    bank=state['room']['questions']
    if isinstance(value['room'].get('battle'),dict):
        battle=value['room']['battle'];battle['questions']=Arena.public_questions(bank,battle['index'])
    if isinstance(value['room'].get('result'),dict) and 'review' in value['room']['result']:
        result=value['room']['result']
        result['review']=[{**deepcopy(bank[n]),'myAnswer':item['myAnswer'],'correct':question_correct(bank[n],item['myAnswer'])}for n,item in enumerate(result['review'])]
    return value
