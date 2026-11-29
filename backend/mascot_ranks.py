"""Ten garden ranks with three steps; experience and rewards are unchanged."""
from bisect import bisect_right

RANKS=(
    ('Hạt Mầm',(0,35,70)),('Mầm Xanh',(100,135,170)),
    ('Chồi Non',(200,285,370)),('Cây Non',(450,585,720)),
    ('Tán Lá',(850,1050,1250)),('Nụ Hoa',(1450,1750,2050)),
    ('Hoa Nở',(2350,2750,3150)),('Kết Trái',(3550,4080,4610)),
    ('Cổ Thụ',(5150,5885,6620)),('Thần Mộc',(7350,8150,8950)),
)
STEPS=tuple((threshold,name,sub) for name,thresholds in RANKS
            for sub,threshold in enumerate(thresholds))
THRESHOLDS=tuple(step[0] for step in STEPS)

def rank_level(xp):
    return max(1,bisect_right(THRESHOLDS,max(0,int(xp or 0))))

def rank_name(xp):
    _,name,sub=STEPS[rank_level(xp)-1]
    return name+' '+('I','II','III')[sub]
