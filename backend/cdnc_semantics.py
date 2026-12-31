"""Versioned editorial topic semantics; source namespaces are never rewritten."""
from .schema_capabilities import schema_probe
import re,unicodedata

REVISION='school-semantics-20261213-v1'
GROUP_SKILLS={
 'CD01':('clc-sc','clc-ch'),'CD02':('clc-bt','clc-tx','clc-ds','clc-ps'),
 'CD03':('clc-th','clc-tb','clc-tu','clc-tt'),'CD04':('clc-gt','clc-kt','clc-ng','clc-lg'),
 'CD05':('clc-pt',),'CD06':('clc-ns','clc-tl'),'CD07':('clc-cd','clc-dd'),
 'CD08':('clc-hp',),'CD09':('clc-ht',),'CD10':('clc-hk',),
 'CD11':('clc-dt','clc-dc'),'CD12':('clc-lg','clc-bb'),'CD13':('clc-tk','clc-dd')}
PRIMARY={
 'CD01_01':'clc-sc','CD01_02':'clc-ch','CD01_03':'clc-ch','CD01_04':'clc-ch','CD01_05':'clc-sc',
 'CD02_00':'clc-sc','CD02_01':'clc-bt','CD02_02':'clc-ds','CD02_03':'clc-ds','CD02_04':'clc-cs','CD02_05':'clc-bt','CD02_06':'clc-ps',
 'CD03_01':'clc-th','CD03_02':'clc-tt','CD03_03':'clc-th','CD03_04':'clc-th','CD03_05':'clc-th',
 'CD04_01':'clc-gt','CD04_02':'clc-kt','CD04_03':'clc-ng','CD04_04':'clc-kt',
 'CD05_01':'clc-pt','CD05_02':'clc-pt','CD05_03':'clc-pt','CD05_04':'clc-pt',
 'CD06_01':'clc-ns','CD06_02':'clc-ns','CD06_03':'clc-ns',
 'CD07_01':'clc-cd','CD07_02':'clc-cd','CD07_03':'clc-cd','CD07_04':'clc-cd','CD07_05':'clc-cd','CD07_06':'clc-dd',
 **{f'CD08_{n:02d}':'clc-hp'for n in range(7)},**{f'CD09_{n:02d}':'clc-ht'for n in range(1,4)},
 **{f'CD10_{n:02d}':'clc-hk'for n in range(1,4)},'CD11_01':'clc-dt','CD11_02':'clc-dt','CD11_03':'clc-dc',
 'CD12_01':'clc-lg','CD12_02':'clc-bb','CD12_03':'clc-hp','CD12_04':'clc-lg',
 'CD13_01':'clc-tk','CD13_02':'clc-tk','CD13_03':'clc-tk','CD13_04':'clc-dd'}
FEATURES={
 'triangle':r'tam giác|tam giac|s_[a-z]{3}\b|s\s*[_({]\s*[a-z]{3}',
 'trapezoid':r'hình thang|hinh thang', 'quadrilateral':r'bình hành|hình thoi|binh hanh|hinh thoi',
 'circle':r'hình tròn|đường tròn|nửa tròn|bán kính|cung tròn|hinh tron|duong tron',
 'motion':r'vận tốc|quãng đường|chuyển động|đuổi kịp|van toc|quang duong|km/h|km/giờ|m/phút|m/giây',
 'age':r'\btuổi\b', 'rounding':r'làm tròn', 'number_line':r'trục số|tia số',
 'calendar':r'năm nhuận|lịch (?:năm|tháng)|(?:ngày|sinh nhật).{0,75}thứ (?:hai|ba|tư|năm|sáu|bảy)|thứ (?:hai|ba|tư|năm|sáu|bảy).{0,35}(?:tuần|ngày)',
 'leap_calendar':r'năm nhuận|sinh nhật.{0,60}(?:năm|\d{4})|\d{1,2}/\d{1,2}/\d{4}',
 'spatial_view':r'nhìn từ (?:phía|bên)|kính cửa sổ|thứ tự che khuất|đảo thứ tự che khuất',
 'net':r'khai triển|gấp.{0,25}(?:hộp|khối|lập phương)',
 'units':r'đổi.{0,20}(?:đơn vị|độ dài|khối lượng|diện tích|thể tích|thời gian)',
 'percentage':r'phần trăm|\%', 'probability':r'xác suất|xúc xắc|đồng xu',
 'chart':r'biểu đồ|thống kê', 'work':r'năng suất|công việc|làm chung|vòi nước|chảy vào|chảy ra',
 'surface_area':r'diện tích (?:xung quanh|toàn phần)|tổng diện tích.{0,25}mặt',
 'volume':r'thể tích|dung tích|mực nước|nước dâng',
 'map_scale':r'bản đồ|bản thiết kế|tỉ lệ bản vẽ',
 'find_x':r'tìm [xyzab]\b|tìm số chưa biết|thành phần chưa biết',
 'area_ratio':r'tỉ số diện tích|tỉ lệ diện tích|chung chiều cao|chung đáy',
 'telescoping':r'khử liên tiếp|triệt tiêu|tổng phân số có quy luật',
 'river_motion':r'dòng nước|ca nô|xuôi dòng|ngược dòng|xuôi sông|ngược sông',
 'train_motion':r'đoàn tàu|tàu hỏa|chiều dài tàu',
 'compound_percentage':r'phần trăm liên tiếp|tăng.{0,65}giảm|giảm.{0,65}tăng',
 'geometry':r'hình (?:vuông|chữ nhật|thang|thoi|bình hành|tròn|hộp|lập phương)|tam giác|diện tích|chu vi|thể tích'}

def text_features(text):
 text=unicodedata.normalize('NFC',str(text)).lower()
 result={k for k,p in FEATURES.items()if re.search(p,text,re.S)}
 if result&{'triangle','trapezoid','quadrilateral','circle','net','spatial_view'}:result.add('geometry')
 return result

def native(topic,text=''):
 features=text_features(text)
 if topic.startswith(('CD08_','CD09_','CD10_')):features.add('geometry')
 if topic=='CD08_01':features.update({'triangle','area_ratio'})
 if topic=='CD08_02':features.add('trapezoid')
 if topic.startswith('CD09_'):features.add('circle')
 if topic.startswith('CD07_')and topic!='CD07_06':features.add('motion')
 if topic.startswith('CD05_'):features.add('percentage')
 if topic.startswith('CD06_'):features.add('work')
 if topic.startswith('CD13_')and topic!='CD13_04':features.add('chart'if topic!='CD13_03'else'probability')
 if topic=='CD13_04':features.add('units')
 if topic=='CD02_05':features.add('telescoping')
 if topic=='CD07_02':features.add('river_motion')
 if topic=='CD07_03':features.add('train_motion')
 primary=PRIMARY.get(topic,'');skills={primary}if primary else set()
 if 'age'in features:skills.add('clc-tu')
 if 'triangle'in features:skills.add('clc-hp')
 return {'topic':topic,'major':topic[:4],'features':features,'skills':skills,'primarySkill':primary}

SKILL_TOPICS={
 'clc-hp':['CD08_00','CD08_01','CD08_02','CD08_03','CD08_04','CD08_05','CD08_06'],
 'clc-hk':['CD10_01','CD10_02','CD10_03'],'clc-ht':['CD09_01','CD09_02','CD09_03'],
 'clc-pt':['CD05_01','CD05_02','CD05_03','CD05_04'],'clc-cd':['CD07_01','CD07_02','CD07_03','CD07_04','CD07_05'],
 'clc-bt':['CD02_01','CD02_05'],'clc-tx':['CD02_01'],'clc-th':['CD03_01','CD03_03','CD03_04','CD03_05'],
 'clc-dd':['CD13_04','CD07_06'],'clc-ps':['CD02_06','CD02_01','CD02_05'],
 'clc-ch':['CD01_02','CD01_03','CD01_04','CD02_03'],'clc-sc':['CD01_01','CD02_00','CD01_05'],
 'clc-ds':['CD02_02','CD02_03'],'clc-tu':['CD03_01','CD03_03','CD03_04'],
 'clc-ns':['CD06_01','CD06_02','CD06_03'],'clc-dt':['CD11_01','CD11_02'],'clc-cs':['CD02_04','CD01_01'],
 'clc-tk':['CD13_01','CD13_02','CD13_03'],'clc-tb':['CD03_01'],'clc-dc':['CD11_03'],
 'clc-gt':['CD04_01'],'clc-kt':['CD04_02','CD04_04'],'clc-tl':['CD06_01','CD03_05','CD13_04'],
 'clc-lg':['CD12_01','CD12_04'],'clc-bb':['CD12_02','CD12_03'],'clc-ng':['CD04_03'],'clc-tt':['CD03_02']}

def source(question,skills=()):
 """Conservative source-to-bank scope; explicit unsupported skills remain empty."""
 text=str(question.get('problem',question.get('stem_markdown','')))+' '+str(question.get('method',''))
 features=text_features(text);topics=[];required=set();label='';lower=text.lower()
 if 'clc-cd'in skills:features.add('motion')
 if set(skills)&{'clc-hp','clc-hk','clc-ht'}:features.add('geometry')
 if 'number_line'in features:topics=['CD02_06'];required={'number_line'};label='Đọc số trên trục số'
 elif 'spatial_view'in features:topics=['CD08_06','CD10_03'];required={'spatial_view'};label='Đổi hướng nhìn và thứ tự che khuất'
 elif 'leap_calendar'in features:topics=['CD02_03','CD07_06'];required={'leap_calendar'};label='Lịch và năm nhuận'
 elif 'calendar'in features:topics=['CD02_03','CD07_06'];required={'calendar'};label='Lịch và chu kỳ tuần'
 elif 'age'in features:topics=SKILL_TOPICS['clc-tu'];required={'age'};label='Bài toán tuổi'
 elif 'rounding'in features:topics=['CD02_00'];required={'rounding'};label='Làm tròn số'
 elif 'map_scale'in features:topics=['CD13_04'];required={'map_scale'};label='Tỉ lệ bản đồ'
 elif 'clc-ns'in skills:topics=SKILL_TOPICS['clc-ns'];required={'work'};label='Công việc và năng suất'
 elif 'clc-pt'in skills:
  topics=['CD05_03']if re.search(r'muối|hạt|dung dịch|phơi|sấy',lower)else['CD05_04']if re.search(r'lãi suất|vat|thuế|chiết khấu',lower)else['CD05_02']if 'compound_percentage'in features else['CD05_01']
  required={'percentage'};label='Tỉ số phần trăm'
 elif 'surface_area'in features:topics=['CD10_01','CD10_02','CD10_03'];required={'surface_area'};label='Diện tích các mặt hình khối'
 elif 'volume'in features:topics=['CD10_01','CD10_03'];required={'volume'};label='Thể tích và dung tích'
 elif 'find_x'in features:topics=['CD02_01'];required={'find_x'};label='Tìm số chưa biết'
 elif 'telescoping'in features:topics=['CD02_05'];required={'telescoping'};label='Tổng khử liên tiếp'
 elif 'river_motion'in features:topics=['CD07_02'];required={'river_motion'};label='Chuyển động trên dòng nước'
 elif 'train_motion'in features:topics=['CD07_03'];required={'train_motion'};label='Chuyển động của đoàn tàu'
 elif 'triangle'in features:topics=SKILL_TOPICS['clc-hp'];required={'triangle'}|({'area_ratio'}if 'area_ratio'in features else set());label='Hình học tam giác'
 elif 'trapezoid'in features:topics=SKILL_TOPICS['clc-hp'];required={'trapezoid'};label='Hình thang'
 elif 'quadrilateral'in features:topics=['CD08_00','CD08_06'];required={'quadrilateral'};label='Hình bình hành, hình thoi'
 elif 'circle'in features:topics=SKILL_TOPICS['clc-ht'];required={'circle'};label='Hình tròn và cung tròn'
 elif 'motion'in features:topics=SKILL_TOPICS['clc-cd'];required={'motion'};label='Chuyển động'
 elif 'net'in features:topics=['CD10_03'];required={'net'};label='Hình khai triển và gấp hộp'
 elif 'probability'in features:topics=['CD13_03'];required={'probability'};label='Xác suất'
 elif 'chart'in features:topics=['CD13_01','CD13_02'];required={'chart'};label='Biểu đồ và thống kê'
 if not topics:
  primary=next((s for s in skills if s in SKILL_TOPICS),None)
  topics=list(SKILL_TOPICS.get(primary,()))
  label={'clc-bt':'Tính biểu thức','clc-tx':'Tìm số chưa biết','clc-th':'Tổng, hiệu và tỉ số','clc-dd':'Đổi đơn vị và thời gian','clc-ps':'Phân số','clc-ch':'Chia hết và số dư','clc-sc':'Cấu tạo số','clc-ds':'Dãy số và quy luật','clc-ns':'Công việc và năng suất','clc-tb':'Trung bình cộng','clc-gt':'Giả thiết tạm','clc-kt':'Khử và thay thế','clc-ng':'Tính ngược','clc-tt':'Thừa và thiếu'}.get(primary,'Luyện kỹ năng cùng dạng')
 return {'topics':topics,'requiredFeatures':sorted(required),'features':sorted(features),'skills':list(skills),'label':label,'revision':REVISION,'review':'editorial_mapping_pending_teacher'}

def compatible(spec,topic,features):
 return topic in spec['topics']and set(spec['requiredFeatures'])<=set(features)

def records(db,*,grade=None):
 from .export_selection_index import get as selection_index
 index=selection_index(db,grade)if grade in range(1,6)else None
 if index is not None:return index['semantic']
 from .practice_inventory_cache import get
 def load():
  result={}
  for r in db.execute("SELECT c.source_question_id,c.sub_topic_code,json_extract(c.raw_json,'$.stem_markdown') FROM cdnc_question_versions_v1 c WHERE c.eligible=1 AND c.active_core=1 AND NOT EXISTS(SELECT 1 FROM cdnc_response_variants_v1 v WHERE v.version_id=c.version_id)"):
   value=native(r[1],r[2]or'');result[r[0]]={**value,'features':sorted(value['features']),'skills':sorted(value['skills'])}
  return result
 return {k:{**v,'features':set(v['features']),'skills':set(v['skills'])}for k,v in get(db,('core-semantics',REVISION),load).items()}

def version_tag(db,key):
 if not key.startswith('version:')or not key[8:].isdigit():return None
 if not schema_probe(db,'cdnc_question_versions_v1').fetchone():return None
 import json
 row=db.execute("SELECT source_question_id,sub_topic_code,practice_level,json_extract(raw_json,'$.stem_markdown') FROM cdnc_question_versions_v1 WHERE version_id=?",(int(key[8:]),)).fetchone()
 if row is None:return None
 core,topic,level,text=row
 value=native(topic,text or'')
 return {'canonical_key':'cdnc-core:'+core,'skills_json':json.dumps(sorted(value['skills'])),'equivalence_key':'','difficulty':level,'visual_json':None}
