from backend.shared.security import (
    generate_api_key,
    get_api_key_prefix,
    hash_api_key,
)


def test_api_key_prefix():
    key = generate_api_key()

    assert key.startswith("tm_")


def test_api_key_length():
    key = generate_api_key()

    assert len(key) == 46


def test_api_keys_are_unique():
    first_key = generate_api_key()
    second_key = generate_api_key()

    assert first_key != second_key


def test_hash_is_deterministic():
    key = generate_api_key()

    first_hash = hash_api_key(key)
    second_hash = hash_api_key(key)

    assert first_hash == second_hash


def test_hash_length():
    key = generate_api_key()

    digest = hash_api_key(key)

    assert len(digest) == 64


def test_key_prefix_extraction():
    key = generate_api_key()

    prefix = get_api_key_prefix(key)

    assert len(prefix) == 12
    assert key.startswith(prefix)