"""scopekit.updater — atualização automática pelo GitHub Releases.

Como funciona
  1. Consulta https://api.github.com/repos/<repo>/releases/latest (sem login; limite de 60/hora por IP).
  2. Compara a tag (v1.8.0 / 1.8.0) com a versão em execução.
  3. Procura o arquivo *-x86_64.AppImage da versão (maiúsculas/minúsculas tanto faz). Se a versão tiver
     também um arquivo .sha256 (ou SHA256SUMS), o download é conferido antes de ser usado.
  4. Baixa para um arquivo temporário AO LADO do AppImage atual e só então troca um pelo outro
     (os.replace é atômico: ou fica a versão antiga inteira, ou a nova inteira).
  5. Ao reiniciar, o novo AppImage é aberto.

Só substitui o arquivo quando o app roda como AppImage (variável $APPIMAGE) e a pasta é gravável pelo
usuário; nos outros casos apenas avisa e abre a página da versão.
"""
from __future__ import annotations

import hashlib
import json
import os
import re
import tempfile
import time
import urllib.request

API = "https://api.github.com/repos/{repo}/releases/latest"
CHECK_EVERY = 24 * 3600          # verificação automática no máximo uma vez por dia
STATE_FILE = os.path.join(os.environ.get("XDG_CONFIG_HOME") or os.path.expanduser("~/.config"), "scopekit",
                          "updates.json")


class UpdateError(Exception):
    pass


# ------------------------------------------------------------------ versões
def parse_version(v: str) -> tuple:
    """'v1.10.2' → (1, 10, 2); sufixos como '-beta' contam como versão anterior à final."""
    v = (v or "").strip().lstrip("vV")
    m = re.match(r"(\d+(?:\.\d+)*)(.*)", v)
    if not m:
        return ()
    nums = tuple(int(x) for x in m.group(1).split("."))
    nums = nums + (0,) * (3 - len(nums)) if len(nums) < 3 else nums
    return nums + ((0,) if m.group(2).strip() else (1,))


def is_newer(remote: str, local: str) -> bool:
    r, l_ = parse_version(remote), parse_version(local)
    return bool(r) and bool(l_) and r > l_


# ------------------------------------------------------------------ estado (última verificação, versão ignorada)
def _load_state() -> dict:
    try:
        with open(STATE_FILE, encoding="utf-8") as f:
            return json.load(f)
    except (OSError, ValueError):
        return {}


def _save_state(st: dict):
    try:
        os.makedirs(os.path.dirname(STATE_FILE), exist_ok=True)
        with open(STATE_FILE, "w", encoding="utf-8") as f:
            json.dump(st, f)
    except OSError:
        pass


def auto_enabled(app: str) -> bool:
    return _load_state().get(app, {}).get("auto", True)


def set_auto(app: str, on: bool):
    st = _load_state()
    st.setdefault(app, {})["auto"] = bool(on)
    _save_state(st)


def skip_version(app: str, version: str):
    st = _load_state()
    st.setdefault(app, {})["skip"] = version
    _save_state(st)


def due(app: str) -> bool:
    s = _load_state().get(app, {})
    return s.get("auto", True) and time.time() - s.get("last", 0) > CHECK_EVERY


def _mark_checked(app: str):
    st = _load_state()
    st.setdefault(app, {})["last"] = time.time()
    _save_state(st)


# ------------------------------------------------------------------ rede
def _get(url: str, timeout: int = 15, accept: str = "application/vnd.github+json"):
    req = urllib.request.Request(url, headers={"Accept": accept, "User-Agent": "scopekit-updater"})
    try:
        return urllib.request.urlopen(req, timeout=timeout)
    except urllib.error.HTTPError as e:
        if e.code == 404:
            raise UpdateError("Nenhuma versão publicada no GitHub ainda.") from e
        if e.code == 403:
            raise UpdateError("O GitHub limitou as consultas por agora. Tente de novo mais tarde.") from e
        raise UpdateError(f"O GitHub respondeu com erro {e.code}.") from e
    except (urllib.error.URLError, OSError) as e:
        raise UpdateError(f"Sem conexão com o GitHub ({getattr(e, 'reason', e)}).") from e


def check(repo: str, current: str, app: str = "", manual: bool = False) -> dict | None:
    """Devolve a versão nova (dict) ou None se já está atualizado. Lança UpdateError em falhas."""
    with _get(API.format(repo=repo)) as r:
        rel = json.load(r)
    if app:
        _mark_checked(app)
    tag = rel.get("tag_name") or rel.get("name") or ""
    if rel.get("draft") or rel.get("prerelease") or not is_newer(tag, current):
        return None
    if app and not manual and _load_state().get(app, {}).get("skip") == tag:
        return None
    assets = rel.get("assets") or []
    image = next((a for a in assets if re.search(r"x86_64\.appimage$", a.get("name", ""), re.I)), None) or \
        next((a for a in assets if a.get("name", "").lower().endswith(".appimage")), None)
    sums = next((a for a in assets if re.search(r"(\.sha256|sha256sums(\.txt)?)$", a.get("name", ""), re.I)), None)
    return {"version": tag.lstrip("vV"), "tag": tag, "notes": (rel.get("body") or "").strip(),
            "page": rel.get("html_url") or f"https://github.com/{repo}/releases/latest",
            "asset": image and {"name": image["name"], "url": image["browser_download_url"],
                                "size": image.get("size") or 0},
            "sha256_url": sums and sums["browser_download_url"]}


# ------------------------------------------------------------------ instalação
def appimage_path() -> str | None:
    p = os.environ.get("APPIMAGE")
    return p if p and os.path.isfile(p) else None


def can_self_update() -> tuple[bool, str]:
    p = appimage_path()
    if not p:
        return False, "O DiskScope não está rodando como AppImage (código-fonte ou pacote da distribuição)."
    if not os.access(os.path.dirname(p), os.W_OK) or not os.access(p, os.W_OK):
        return False, f"Sem permissão para substituir {p}."
    return True, ""


def _expected_sha(info: dict) -> str | None:
    if not info.get("sha256_url"):
        return None
    with _get(info["sha256_url"], accept="application/octet-stream") as r:
        text = r.read(1 << 20).decode("utf-8", "replace")
    name = info["asset"]["name"]
    for line in text.splitlines():
        parts = line.split()
        if parts and re.fullmatch(r"[0-9a-fA-F]{64}", parts[0]):
            if len(parts) == 1 or parts[-1].lstrip("*") == name:
                return parts[0].lower()
    return None


def install(info: dict, progress=None, cancelled=lambda: False) -> str:
    """Baixa e troca o AppImage. progress(feito, total). Devolve o caminho do AppImage atualizado."""
    ok, why = can_self_update()
    if not ok:
        raise UpdateError(why)
    if not info.get("asset"):
        raise UpdateError("Esta versão não tem um arquivo AppImage para baixar.")
    target = appimage_path()
    want = _expected_sha(info)
    fd, tmp = tempfile.mkstemp(prefix=".update-", suffix=".AppImage", dir=os.path.dirname(target))
    h = hashlib.sha256()
    try:
        with os.fdopen(fd, "wb") as out, _get(info["asset"]["url"], timeout=60,
                                               accept="application/octet-stream") as r:
            total = int(r.headers.get("Content-Length") or info["asset"]["size"] or 0)
            done = 0
            while True:
                if cancelled():
                    raise UpdateError("Atualização cancelada.")
                chunk = r.read(256 * 1024)
                if not chunk:
                    break
                out.write(chunk)
                h.update(chunk)
                done += len(chunk)
                if progress:
                    progress(done, total)
        if total and done != total:
            raise UpdateError("O download veio incompleto. Tente de novo.")
        with open(tmp, "rb") as f:
            magic = f.read(16)
        if not magic.startswith(b"\x7fELF"):
            raise UpdateError("O arquivo baixado não é um AppImage válido.")
        if want and h.hexdigest() != want:
            raise UpdateError("A soma de verificação (SHA-256) do download não confere. Nada foi alterado.")
        os.chmod(tmp, os.stat(target).st_mode | 0o111)
        os.replace(tmp, target)          # troca atômica
        return target
    except BaseException:
        try:
            os.unlink(tmp)
        except OSError:
            pass
        raise


def restart(path: str | None = None, args: list | None = None):
    """Abre o AppImage (atualizado) num processo novo; quem chama fecha a janela atual."""
    import subprocess
    exe = path or appimage_path()
    if exe:
        env = {k: v for k, v in os.environ.items() if not k.startswith(("APPIMAGE", "APPDIR", "ARGV0", "OWD"))}
        subprocess.Popen([exe] + list(args or []), env=env, start_new_session=True, close_fds=True)
