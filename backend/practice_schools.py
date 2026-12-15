"""One learner export policy, independent of archived source catalogues."""
from . import platform_api as api

SCHOOLS=(
 ('ARC_NC','archimedes','archimedes','Archimedes'),
 ('CG','cau-giay','cau-giay','Cầu Giấy'),
 ('CNN','ngoai-ngu','ngoai-ngu','Chuyên Ngoại Ngữ'),
 ('LTV','luong-the-vinh','luong-the-vinh','Lương Thế Vinh'),
 ('MC','marie-curie','marie-curie','Marie Curie'),
 ('NTL','nam-tu-liem','nam-tu-liem','Nam Từ Liêm'),
 ('NSHN','ngoi-sao','ngoi-sao','Ngôi Sao'),
 ('NTT','ntt','nguyen-tat-thanh','Nguyễn Tất Thành'),
 ('TX','thanh-xuan','thanh-xuan','Thanh Xuân'),
)

def find(value):
    return next((s for s in SCHOOLS if value in s[:3]),None)

def require(value):
    item=find(value)
    if item is None:raise api.APIError('Trường này hiện không nằm trong danh sách luyện đề.',403)
    return item

def project(rows,*,bank=False):
    """Exactly nine stable options; stock and dates come only from real sources."""
    result=[]
    for code,official,training,name in SCHOOLS:
        matches=[r for r in rows if find(r['id'])and find(r['id'])[0]==code]
        value={'years':[],'availability':{},'simulationAvailable':False}
        for row in matches:
            years=set(value['years'])|set(row.get('years',[]));availability={**value['availability'],**row.get('availability',{})};simulation=value['simulationAvailable']or row.get('simulationAvailable',False)
            value.update(row);value.update(years=sorted(years,reverse=True),availability=availability,simulationAvailable=simulation)
        value.update(id=training if bank else official,bankId=training,code=code,name=name)
        if bank:value.setdefault('ready',False)
        result.append(value)
    return result
