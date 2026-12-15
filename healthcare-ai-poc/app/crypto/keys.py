"""서버 RSA 키 — 개인키는 서버에만 두고, 공개키는 앱에 넣는다.

    python -m app.crypto.keys --out secrets/api_rsa.pem      # 키 만들기 (한 번)
    → 개인키 파일(권한 600) + 앱에 넣을 공개키(AX_RN/src/api/serverKey.ts 형식)를 출력한다.

키 id(kid)는 공개키(DER)의 SHA-256 앞 8바이트. 앱은 자기가 가진 공개키의 kid 를 함께 보내고,
서버 키가 바뀌었으면(다른 kid) 거절한다 — 앱을 새 공개키로 다시 빌드해야 한다.
"""
import argparse
import hashlib
import os
from functools import lru_cache
from pathlib import Path

from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import rsa

KEY_BITS = 3072   # 2030년 이후까지 권장되는 길이 (NIST SP 800-57)


def kid_of(public_key) -> str:
    der = public_key.public_bytes(serialization.Encoding.DER, serialization.PublicFormat.SubjectPublicKeyInfo)
    return hashlib.sha256(der).hexdigest()[:16]


def public_pem(public_key) -> str:
    return public_key.public_bytes(serialization.Encoding.PEM,
                                   serialization.PublicFormat.SubjectPublicKeyInfo).decode()


@lru_cache(maxsize=4)
def load_private_key(path: str):
    """개인키를 읽는다 (없으면 FileNotFoundError). 같은 경로는 한 번만 읽는다."""
    return serialization.load_pem_private_key(Path(path).read_bytes(), password=None)


def generate(out: Path) -> tuple[str, str]:
    """새 키를 만들어 저장하고 (kid, 공개키 PEM) 을 돌려준다. 이미 있으면 덮어쓰지 않는다."""
    if out.exists():
        raise FileExistsError(f"이미 키가 있어요: {out} (바꾸려면 직접 지우고 다시 만드세요 — 앱도 다시 빌드해야 해요)")
    key = rsa.generate_private_key(public_exponent=65537, key_size=KEY_BITS)
    out.parent.mkdir(parents=True, exist_ok=True)
    pem = key.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8,
                            serialization.NoEncryption())
    fd = os.open(out, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)   # 처음부터 나만 읽을 수 있게
    with os.fdopen(fd, "wb") as f:
        f.write(pem)
    return kid_of(key.public_key()), public_pem(key.public_key())


def app_key_module(kid: str, pem: str) -> str:
    """앱 src/api/serverKey.ts 내용."""
    return (
        "// 자동 생성 — python -m app.crypto.keys. 서버 공개키라 공개돼도 괜찮다 (개인키는 서버에만 있다).\n"
        f"export const SERVER_KEY_ID: string = '{kid}';\n\n"
        "export const SERVER_PUBLIC_KEY_PEM: string = `" + pem.strip() + "`;\n"
    )


if __name__ == "__main__":
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--out", type=Path, default=Path("secrets/api_rsa.pem"))
    ap.add_argument("--app-key-file", type=Path, help="앱의 serverKey.ts 를 이 경로에 쓴다")
    a = ap.parse_args()
    kid, pem = generate(a.out)
    print(f"개인키 저장: {a.out} (권한 600)\nkid: {kid}\n")
    if a.app_key_file:
        a.app_key_file.write_text(app_key_module(kid, pem))
        print(f"앱 공개키 파일: {a.app_key_file}")
    else:
        print(app_key_module(kid, pem))
