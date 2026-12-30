"""Public Boss transport DTO; no account storage, questions or raw player IDs."""
import json


def packet(shared,sid,grade):
    def visible(row):return {**{k:v for k,v in row.items()if k!='sid'},'mine':row['sid']==sid}
    common={**{key:shared['base'][key]for key in ('id','status','hp','maxHp','closesAt','playersOnline')},
            'players':[visible(p)for p in shared['players']],
            'leaderboard':[visible(p)for p in shared['boards'].get(grade,[])],
            'leaderboardGrade':grade,'gradeRank':shared['ranks'].get(sid)}
    return json.dumps({'type':'boss-common','common':common,'serverTime':shared['serverTime']},ensure_ascii=False,separators=(',',':'))
