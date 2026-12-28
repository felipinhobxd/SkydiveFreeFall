"""Chave pessoal protegida pela DPAPI do perfil atual do Windows."""
import ctypes as c
from ctypes import wintypes as w


class Bloco(c.Structure):
    _fields_ = [("tamanho", w.DWORD), ("dados", c.c_void_p)]


def converter(dados, proteger):
    buf = c.create_string_buffer(dados)
    entrada = Bloco(len(dados), c.addressof(buf))
    saida = Bloco()
    api = c.WinDLL("crypt32", use_last_error=True)
    executar = api.CryptProtectData if proteger else api.CryptUnprotectData
    if not executar(c.byref(entrada), None, None, None, None, 1, c.byref(saida)):
        raise c.WinError(c.get_last_error())
    try:
        return c.string_at(saida.dados, saida.tamanho)
    finally:
        c.windll.kernel32.LocalFree(c.c_void_p(saida.dados))


def ler(arquivo):
    try:
        return converter(arquivo.read_bytes(), False).decode("ascii")
    except (OSError, UnicodeError):
        return ""


def salvar(arquivo, chave):
    arquivo.parent.mkdir(parents=True, exist_ok=True)
    temporario = arquivo.with_suffix(".tmp")
    temporario.write_bytes(converter(chave.encode("ascii"), True))
    temporario.replace(arquivo)
