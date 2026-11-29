"""Import a reviewed boss bank from stdin, with an explicit existing admin ID.

Run against the local database only after a teacher has reviewed the material:
python -m backend.boss_import --database PATH --admin-id ID --file reviewed.json
"""
import argparse
import getpass
import json
from pathlib import Path

from .boss_bank import activate
from .platform_api import connect, verify_password


def main():
    parser=argparse.ArgumentParser(description='Activate a teacher-reviewed boss question bank')
    parser.add_argument('--database',required=True)
    parser.add_argument('--admin-id',required=True,type=int)
    parser.add_argument('--file',required=True,type=Path)
    args=parser.parse_args()
    with args.file.open('rb') as source:
        data=source.read(4_000_001)
    if len(data)>4_000_000:
        raise SystemExit('Question bank exceeds 4 MB')
    try:
        document=json.loads(data)
        password=getpass.getpass('Mật khẩu quản trị: ')
        with connect(args.database,True) as db:
            user=db.execute("SELECT * FROM staff_users WHERE id=? AND status='active'",(args.admin_id,)).fetchone()
            if not user or not verify_password(password,user['password_hash']):
                raise ValueError('Thông tin quản trị không hợp lệ')
            result=activate(db,user,document)
    except (ValueError,TypeError) as error:
        raise SystemExit(str(error)) from error
    print(json.dumps(result,ensure_ascii=False))


if __name__=='__main__':
    main()
