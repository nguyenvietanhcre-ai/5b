"""Fixed author-created CLC grading fixture; never a real child's submission."""
KEY = 'g5-remainders-11'
CANDIDATES = [693*k-4 for k in range(3,12)]
ANSWERS = [n for n in CANDIDATES if len(set(str(n))) == 4]
assert ANSWERS == [2075,2768,3461,7619]
assert ANSWERS == [n for n in range(2001,8000) if n%7==3 and n%9==5 and n%11==7 and len(set(str(n)))==4]

SAMPLE = '''Vì 7 - 3 = 9 - 5 = 11 - 7 = 4 nên N + 4 chia hết cho 7, 9 và 11.
Các số 7, 9, 11 đôi một không có ước chung lớn hơn 1, nên N + 4 chia hết cho 7 × 9 × 11 = 693.
Do 2000 < N < 8000 nên 2004 < N + 4 < 8004.
Các bội của 693 trong khoảng đó là 2079, 2772, 3465, 4158, 4851, 5544, 6237, 6930, 7623.
Trừ mỗi số đi 4, được 2075, 2768, 3461, 4154, 4847, 5540, 6233, 6926, 7619.
Loại 4154 (lặp 4), 4847 (lặp 4), 5540 (lặp 5), 6233 (lặp 3), 6926 (lặp 6).
Các số còn lại có bốn chữ số đôi một khác nhau.
Đáp số: N = 2075, 2768, 3461, 7619.'''

def rule(title,points,correction):
    return {'title':title,'points':points,'expressions':[],'answer':'0','correction':correction}

PROBLEM = {
 'key':KEY,'revision':1,'grade':5,'title':'Câu 11 · Mức +3 · Số dư và chữ số khác nhau',
 'prompt':'Số tự nhiên N lớn hơn 2000 và nhỏ hơn 8000. Chia N cho 7, cho 9, cho 11 lần lượt được số dư 3, 5, 7. Bốn chữ số của N đôi một khác nhau. Tìm tất cả các số N thỏa mãn.',
 'source':'Câu 11 — ảnh đề người dùng cung cấp ngày 04/12/2026; bài làm mẫu do 5BMath biên soạn',
 'review':'pending','synthetic':True,'sharedTest':True,
 'thinking':'Em thử nghĩ: mỗi số dư còn thiếu bao nhiêu để bằng số chia? Có thể cùng thêm một số vào N để chuyển cả ba phép chia có dư thành chia hết không?',
 'insight':'Cả ba số dư đều kém số chia 4 đơn vị. Vì vậy N + 4 là bội chung của 7, 9, 11. Phải xét đủ bội trong khoảng, rồi mới loại số có chữ số lặp.',
 'detail':[
  'Ta có 7 − 3 = 9 − 5 = 11 − 7 = 4. Do đó N + 4 chia hết cho cả 7, 9 và 11.',
  'Vì 7, 9, 11 đôi một không có ước chung lớn hơn 1, N + 4 chia hết cho 7 × 9 × 11 = 693.',
  'Từ 2000 < N < 8000 suy ra 2004 < N + 4 < 8004. Bội liền trước là 693 × 2 = 1386; bội liền sau là 693 × 12 = 8316, đều ngoài khoảng.',
  'Các bội cần xét (từ 693 × 3 đến 693 × 11): 2079; 2772; 3465; 4158; 4851; 5544; 6237; 6930; 7623.',
  'Trừ lần lượt 4, được các số N: 2075; 2768; 3461; 4154; 4847; 5540; 6233; 6926; 7619.',
  'Loại 4154 và 4847 vì lặp chữ số 4; 5540 vì lặp chữ số 5; 6233 vì lặp chữ số 3; 6926 vì lặp chữ số 6.',
  'Đáp số: N = 2075; 2768; 3461; 7619.'
 ],
 'sample':SAMPLE,
 'samples':[SAMPLE,SAMPLE.replace('Đáp số: N = 2075, 2768, 3461, 7619.','Đáp số: N = 2075, 2768, 3461.'),
            'Đáp số: N = 2075, 2768, 3461, 7619.'],
 'rubric':[
  rule('Nhận ra cùng thêm 4 để chia hết',2,'Giải thích ba khoảng thiếu: 7 − 3 = 9 − 5 = 11 − 7 = 4.'),
  rule('Tìm bội chung 693 hoặc cách xét tương đương',2,'7, 9, 11 đôi một nguyên tố cùng nhau; N + 4 là bội của 693. Chấp nhận xét có hệ thống bằng cách khác.'),
  rule('Giới hạn khoảng và liệt kê đủ ứng viên',2,'Xét 693 × 3 đến 693 × 11; trừ 4 cho chín ứng viên. Cách khác đúng và đủ vẫn được điểm.'),
  rule('Lọc đúng điều kiện bốn chữ số khác nhau',2,'Loại 4154, 4847, 5540, 6233, 6926 vì có chữ số lặp.'),
  rule('Kết luận đầy đủ, nhất quán',2,'Đáp số cuối phải có đúng bốn số 2075, 2768, 3461, 7619; không bỏ sót hoặc thêm số.')
 ]
}
