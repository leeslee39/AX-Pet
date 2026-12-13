"""펄린 노이즈 — 간식이 생기는 자리를 정하는 연속적인 값의 장(field).

좌표와 시드만으로 값이 정해지므로 저장할 것이 없고, 아무도 가 본 적 없는 곳도 바로 계산된다.
이웃한 지점은 값이 비슷해서, 기준값을 넘는 곳이 점이 아니라 '덩어리'로 나타난다.
"""
import math

_TAU = 2 * math.pi


def _gradient(seed: int, gx: int, gy: int) -> tuple[float, float]:
    """격자점의 기울기 벡터 — 정수 해시로 방향을 정한다 (프로세스·플랫폼과 무관하게 같은 값)."""
    h = (gx * 374761393 + gy * 668265263 + seed * 2246822519) & 0xFFFFFFFF
    h = ((h ^ (h >> 13)) * 1274126177) & 0xFFFFFFFF
    h ^= h >> 16
    a = h / 4294967296 * _TAU
    return math.cos(a), math.sin(a)


def _fade(t: float) -> float:
    return t * t * t * (t * (t * 6 - 15) + 10)


def perlin(seed: int, x: float, y: float) -> float:
    """2차원 펄린 노이즈. 대략 -1 ~ 1."""
    x0, y0 = math.floor(x), math.floor(y)
    fx, fy = x - x0, y - y0

    def corner(ix: int, iy: int) -> float:
        gx, gy = _gradient(seed, x0 + ix, y0 + iy)
        return gx * (fx - ix) + gy * (fy - iy)

    u, v = _fade(fx), _fade(fy)
    top = corner(0, 0) + u * (corner(1, 0) - corner(0, 0))
    bottom = corner(0, 1) + u * (corner(1, 1) - corner(0, 1))
    return (top + v * (bottom - top)) * 1.4142135623730951


def fbm(seed: int, x: float, y: float) -> float:
    """두 겹(큰 덩어리 + 잔무늬)을 더한 노이즈. 대략 -1 ~ 1."""
    return (perlin(seed, x, y) + 0.5 * perlin(seed + 1, x * 2, y * 2)) / 1.5
