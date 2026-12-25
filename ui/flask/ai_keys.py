"""The cloud models' API keys, kept encrypted (Settings › AI).

``<data folder>/ai-keys.enc`` is a Fernet token (the ``cryptography``
package) of {provider: key}; the Fernet key is a random key in
``<config folder>/key`` — ``$PHOTOSHELL_CONFIG_DIR``, else
``~/.config/photoshell`` — the folder 0700 and the file 0600, made on the
first save. So the data folder (which may be backed up or copied) holds no
usable key on its own, and no key sits in plain text on disk.

A key may also come from the environment, as GEOCODIO_API_KEY does
(``ANTHROPIC_API_KEY``, ``OPENAI_API_KEY``, ``GEMINI_API_KEY`` or
``GOOGLE_API_KEY``); a saved key wins. A key never goes back to the browser
(status() gives its last four characters), and reaches a pipeline step only
in that step's environment.

cloud_lib() is the server's handle on scripts/lib/cloud_ai.py.
"""

import importlib.util
import json
import os
import tempfile
import threading

import user_settings

PROVIDERS = ("anthropic", "openai", "google")
ENV = {"anthropic": ("ANTHROPIC_API_KEY",), "openai": ("OPENAI_API_KEY",),
       "google": ("GEMINI_API_KEY", "GOOGLE_API_KEY")}
_lock = threading.Lock()
_LIB = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..", "scripts", "lib", "cloud_ai.py")
_lib = None


class KeysUnavailable(Exception):
    """Keys can't be stored here (no ``cryptography``, or the key file can't be read)."""


def cloud_lib():
    """scripts/lib/cloud_ai.py, loaded once."""
    global _lib
    if _lib is None:
        spec = importlib.util.spec_from_file_location("photoshell_cloud_ai", _LIB)
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)
        _lib = mod
    return _lib


def config_dir():
    return os.environ.get("PHOTOSHELL_CONFIG_DIR") or os.path.join(os.path.expanduser("~"), ".config", "photoshell")


def _store():
    return os.path.join(user_settings.data_dir(), "ai-keys.enc")


def _fernet(create):
    """The Fernet for the stored keys; None when there's no key file and ``create`` is false."""
    try:
        from cryptography.fernet import Fernet
    except ImportError:
        raise KeysUnavailable("Keys can't be stored: the Python package cryptography isn't installed "
                              "(pip install cryptography); a key in the environment still works") from None
    folder = config_dir()
    path = os.path.join(folder, "key")
    if not os.path.exists(path):
        if not create:
            return None
        os.makedirs(folder, mode=0o700, exist_ok=True)
        os.chmod(folder, 0o700)
        fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        with os.fdopen(fd, "wb") as fh:
            fh.write(Fernet.generate_key())
    try:
        with open(path, "rb") as fh:
            return Fernet(fh.read().strip())
    except (OSError, ValueError) as exc:
        raise KeysUnavailable("The key file %s can't be read: %s" % (path, exc)) from None


def _read():
    if not os.path.exists(_store()):
        return {}
    fernet = _fernet(False)
    if fernet is None:
        return {}                     # (the key file is gone: the stored keys can't be read)
    from cryptography.fernet import InvalidToken
    try:
        with open(_store(), "rb") as fh:
            data = json.loads(fernet.decrypt(fh.read()).decode("utf-8"))
    except (OSError, ValueError, InvalidToken):
        return {}
    return {p: k for p, k in data.items() if p in PROVIDERS and isinstance(k, str) and k} if isinstance(data, dict) else {}


def _write(keys):
    path = _store()
    if not keys:
        try:
            os.remove(path)
        except OSError:
            pass
        return
    token = _fernet(True).encrypt(json.dumps(keys).encode("utf-8"))
    folder = os.path.dirname(path)
    os.makedirs(folder, exist_ok=True)
    fd, tmp = tempfile.mkstemp(prefix=".ai-keys-", dir=folder)
    try:
        os.fchmod(fd, 0o600)
        with os.fdopen(fd, "wb") as fh:
            fh.write(token)
        os.replace(tmp, path)
    except BaseException:
        try:
            os.unlink(tmp)
        except OSError:
            pass
        raise


def _stored():
    try:
        return _read()
    except KeysUnavailable:
        return {}


def _from_env(provider):
    for name in ENV[provider]:
        value = os.environ.get(name, "").strip()
        if value:
            return value
    return None


def get(provider):
    """The key for ``provider`` (saved, else from the environment), or None."""
    if provider not in PROVIDERS:
        return None
    return _stored().get(provider) or _from_env(provider)


def status():
    """{provider: {"set", "source": "stored"|"env"|None, "hint": "••••abcd"|None}} — never a key."""
    stored = _stored()
    out = {}
    for provider in PROVIDERS:
        key, source = stored.get(provider), "stored"
        if not key:
            key, source = _from_env(provider), "env"
        out[provider] = {"set": bool(key), "source": source if key else None,
                         "hint": "\u2022\u2022\u2022\u2022" + key[-4:] if key else None}
    return out


def _check(provider, key):
    if provider not in PROVIDERS:
        raise ValueError("Unknown provider: %s" % provider)
    if not isinstance(key, str) or not key.strip():
        raise ValueError("Paste the key")
    if len(key) > 500 or any(c.isspace() for c in key.strip()):
        raise ValueError("That doesn't look like an API key (it has spaces in it)")


def save(provider, key):
    """Save ``key`` for ``provider``; ValueError for a bad one, KeysUnavailable without cryptography."""
    _check(provider, key)
    with _lock:
        keys = _read()
        keys[provider] = key.strip()
        _write(keys)


def remove(provider):
    if provider not in PROVIDERS:
        raise ValueError("Unknown provider: %s" % provider)
    with _lock:
        try:
            keys = _read()
        except KeysUnavailable:
            return
        if provider in keys:
            keys.pop(provider)
            _write(keys)
