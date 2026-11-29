"""Explicit local clean-library profile. No imports of legacy sample providers."""
import os

def enabled():
    return os.environ.get('MAM_TOAN_CLEAN_LIBRARY') == '1'

NOTICE = 'Bộ câu hỏi mới đang được chuẩn bị. Em có thể xem bài giảng và đề theo trường đã có quyền truy cập.'

def trial_config():
    return {'demo':True,'available':False,'pilotGrade':5,'notice':NOTICE,
            'grades':[{'grade':g,'ready':False,'reason':NOTICE} for g in range(1,6)],
            'pool':{'revision':'clean-awaiting-new-bank-v1','count':0,'reviewStatus':'not-ready','teacherReview':'pending','notice':NOTICE},
            'modes':[{'key':k,'title':t,'minimumQuestions':20 if k=='bot' else 5,'ready':False}
                     for k,t in [('bot','Đấu trí với BOT'),('capture_flag','Cướp Cờ'),('animal_race','Đua Thú')]],
            'idleSeconds':900,'warnSeconds':60,'absoluteSeconds':86400,'qaBotCheck':False,
            'preferences':False,'orderPreview':False,'mascots':[],'themes':[]}
