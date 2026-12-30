"""Pure validation for existing unranked BOT checkpoints, without account SQL."""
import json,math
from copy import deepcopy
from .api_errors import APIError

def packed(value):return json.dumps(value,ensure_ascii=False,separators=(',',':'))

BOT_STATE=frozenset(('index','hp','opponentHp','answer','resolved','correct','feedback','review','readyAt','deadline','botAt','botAnswered','defenseUntil','attacking','damage','draftAnswer','nextAt','roundOutcome','roundReason','lastAttack','botForcedCorrect','forcedReason'))

def checkpoint_payload(payload,body,clock):
    payload=deepcopy(payload);state=body.get('state')
    if state is not None:
        if not isinstance(state,dict) or len(packed(state))>100000:raise APIError('Bản lưu BOT không hợp lệ.')
        if type(body.get('expectedRevision')) is not int or body['expectedRevision']!=payload['checkpointRevision']:raise APIError('Bản lưu BOT đã được cập nhật ở phiên khác.',409)
        clean={k:deepcopy(v) for k,v in state.items() if k in BOT_STATE}
        for name in ('readyAt','deadline','botAt','defenseUntil','nextAt'):
            value=clean.get(name)
            if value is not None and (type(value) not in (int,float) or not math.isfinite(value) or not 0<=value<=clock+172800000):raise APIError('Thời gian bản lưu BOT không hợp lệ.')
        for name in ('resolved','botAnswered','attacking','botForcedCorrect'):
            if name in clean and type(clean[name]) is not bool:raise APIError('Trạng thái bản lưu BOT không hợp lệ.')
        for name in ('feedback','draftAnswer','roundOutcome','roundReason','forcedReason'):
            value=clean.get(name)
            if value is not None and (not isinstance(value,str) or len(value)>(2000 if name=='feedback' else 500)):raise APIError('Nội dung bản lưu BOT không hợp lệ.')
        if clean.get('answer') is not None and (not isinstance(clean['answer'],str) or len(clean['answer'])>500):raise APIError('Đáp án bản lưu BOT không hợp lệ.')
        if clean.get('damage') is not None and (type(clean['damage']) is not int or not 0<=clean['damage']<=20):raise APIError('Sát thương bản lưu BOT không hợp lệ.')
        attack=clean.get('lastAttack')
        if attack is not None:
            if not isinstance(attack,dict) or set(attack)-{'id','spell','index','attacker','damage','defended'}:raise APIError('Hiệu ứng bản lưu BOT không hợp lệ.')
            if any(name in attack and (not isinstance(attack[name],str) or len(attack[name])>120) for name in ('id','spell','attacker')):raise APIError('Hiệu ứng bản lưu BOT không hợp lệ.')
            if 'attacker' in attack and attack['attacker'] not in ('me','opponent'):raise APIError('Người tấn công bản lưu BOT không hợp lệ.')
            if 'index' in attack and (type(attack['index']) is not int or not 0<=attack['index']<20):raise APIError('Câu hiệu ứng BOT không hợp lệ.')
            if 'damage' in attack and (type(attack['damage']) is not int or not 0<=attack['damage']<=20):raise APIError('Sát thương hiệu ứng BOT không hợp lệ.')
            if 'defended' in attack and type(attack['defended']) is not bool:raise APIError('Phòng thủ hiệu ứng BOT không hợp lệ.')
        if 'review' in clean:
            if not isinstance(clean['review'],list) or len(clean['review'])>20:raise APIError('Lời giải bản lưu BOT không hợp lệ.')
            from .answers import question_correct
            reviews=[]
            for n,item in enumerate(clean['review']):
                if not isinstance(item,dict) or item.get('myAnswer') is not None and (not isinstance(item['myAnswer'],str) or len(item['myAnswer'])>500):raise APIError('Đáp án xem lại BOT không hợp lệ.')
                question=deepcopy(payload['initial']['questions'][n]);answer=item.get('myAnswer');reviews.append({**question,'myAnswer':answer,'correct':question_correct(question,answer)})
            clean['review']=reviews
        index=clean.get('index',payload.get('state',{}).get('index',0));previous=payload.get('state',{}).get('index',0)
        if type(index) is not int or not 0<=index<len(payload['initial']['questions']) or index<previous:raise APIError('Bản lưu BOT cũ không thể ghi đè tiến độ mới.',409)
        for k in ('hp','opponentHp','correct'):
            limit=len(payload['initial']['questions']) if k=='correct' else 100
            if k in clean and (type(clean[k]) is not int or not 0<=clean[k]<=limit):raise APIError('Thông số bản lưu BOT không hợp lệ.')
        previous_state=payload.get('state',{})
        if any(k in clean and k in previous_state and clean[k]>previous_state[k] for k in ('hp','opponentHp')) or ('correct' in clean and clean['correct']<previous_state.get('correct',0)):
            raise APIError('Bản lưu BOT cũ không thể khôi phục máu hoặc ghi lùi kết quả.',409)
        if index==previous and previous_state.get('resolved') is True and clean.get('resolved') is False:raise APIError('Câu BOT đã chốt không thể mở lại.',409)
        payload['state']={**payload.get('state',{}),**clean};payload['checkpointRevision']+=1
    expires=min(clock+payload['idleGraceMs'],payload['hardExpiresAt'])
    return payload,expires
