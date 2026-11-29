"""Historical attribution fixtures for migration/retirement regression tests only."""
from backend.platform_api import connect, stamp

def historical_referral(path, inviter, invitee):
    with connect(path, True) as db:
        invite = db.execute('SELECT invite_code FROM accounts WHERE id=?', (inviter,)).fetchone()[0]
        return db.execute('INSERT INTO account_referrals(inviter_account_id,invitee_account_id,invite_code,registered_at) VALUES (?,?,?,?)',
                          (inviter, invitee, invite, stamp())).lastrowid

def release_bot(client):
    claim = client.call('game-claim')['claim']
    assert claim and claim['playMode'] == 'bot', claim
    return client.call('game-claim', {'action':'release','claimId':claim['claimId'],'reason':'finish'})
