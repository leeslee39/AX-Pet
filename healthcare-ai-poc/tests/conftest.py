"""모든 테스트 공통 — app 을 불러오기 전에 임시 DB 를 지정한다.

app.config 의 설정은 처음 import 될 때 한 번 만들어진다. 어떤 테스트가 먼저 app 을 불러오든
절대 실제 healthcare.db(운영 데이터)를 건드리지 않도록 여기서 먼저 정해 둔다.
"""
import os
import tempfile

os.environ["SQLITE_PATH"] = os.path.join(tempfile.mkdtemp(prefix="ax-test-"), "test.db")
os.environ.setdefault("GAME_ADMIN_KEY", "test-admin")
os.environ.setdefault("AUTH_MODE", "off")   # 기존 기능 테스트는 토큰 없이. 인증은 test_auth.py 에서 따로 본다
