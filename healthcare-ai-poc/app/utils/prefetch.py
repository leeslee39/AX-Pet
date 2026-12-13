from threading import Lock

_lock = Lock()
_store: dict[str, str] = {}


def pop_prefetched(user_id: str) -> str | None:
    with _lock:
        return _store.pop(user_id, None)


def put_prefetched(user_id: str, text: str) -> None:
    with _lock:
        _store[user_id] = text
