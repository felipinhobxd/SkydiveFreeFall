"""Transcrição PT-BR em processo isolado com modelo residente na GPU ou CPU.

O pai entrega um bloco por vez. O primeiro campo é o tamanho em bytes
(uint32 little-endian), seguido pelo PCM16 mono de 16 kHz. Cada resposta é
uma única linha em UTF-8. NUL indica uma saída truncada. EOF libera o modelo.
"""

import argparse
from array import array
import ctypes as c
import hashlib
from pathlib import Path
import re
import struct
import sys


# Ajustes para a versão Small. A janela cresce para acompanhar falas longas.
CONTEXTO = 384
PROMPT = ""
SEM_TEMPOS = False
UNICO = True
MAX_BYTES = 60 * 16_000 * 2

# A verificação fixa a ABI da DLL, particularmente importante para estruturas
# passadas por valor. Para atualizar o pacote, confira também include/whisper.h.
ARQUIVOS = {
    "ggml-base-whisper.dll": "c93203d665cc1dff6d8a30887780f714dbad488dff35e77bb69d7580c6507bc3",
    "ggml-cpu-whisper.dll": "06fc010ea462f92024dc15e60d83566be7b9349033009d26e0b5764934df25b6",
    "ggml-vulkan-whisper.dll": "c580e2310b6bd5b5e76b07830abf2347014cda6008f6d51ee74ca20119955239",
    "ggml-whisper.dll": "33ba7c112cc450dcc8a10678bc155f8acc8988938522c43986ef27f20fdad34e",
    "whisper.dll": "8292f1e4134e2983d341d3d4a5cc666807793bc8e1136eee0756ffd23ac54006",
}

# Layout de whisper.cpp 96ec4d9, Windows x64. Em grupos sem ajustes, cada
# elemento do array corresponde a um campo consecutivo do cabeçalho C.
B, F, I, P, S = c.c_bool, c.c_float, c.c_int, c.c_void_p, c.c_char_p


class Contexto(c.Structure):
    _fields_ = [
        ("use_gpu", B), ("flash_attn", B), ("gpu_device", I),
        ("dtw_token_timestamps", B), ("dtw_aheads_preset", I),
        ("dtw_n_top", I), ("n_heads", c.c_size_t), ("heads", P),
        ("dtw_mem_size", c.c_size_t),
    ]


class Detector(c.Structure):
    _fields_ = [("n_threads", I), ("use_gpu", B), ("gpu_device", I)]


class Parametros(c.Structure):
    _fields_ = [
        ("strategy", I), ("n_threads", I), ("n_max_text_ctx", I),
        ("offset_ms", I), ("duration_ms", I), ("translate", B),
        ("no_context", B), ("no_timestamps", B), ("single_segment", B),
        ("print_flags", B * 4), ("token_timestamps", B),
        ("thold_pt", F), ("thold_ptsum", F), ("max_len", I),
        ("split_on_word", B), ("max_tokens", I), ("debug_mode", B),
        ("audio_ctx", I), ("tdrz_enable", B), ("suppress_regex", S),
        ("initial_prompt", S), ("carry_initial_prompt", B),
        ("prompt_tokens", P), ("prompt_n_tokens", I), ("language", S),
        ("detect_language", B), ("suppress_blank", B), ("suppress_nst", B),
        ("temperature", F), ("max_initial_ts", F), ("length_penalty", F),
        ("temperature_inc", F), ("entropy_thold", F), ("logprob_thold", F),
        ("no_speech_thold", F), ("best_of", I), ("beam_size", I),
        ("patience", F), ("callbacks_e_dados", P * 10), ("grammar_rules", P),
        ("n_grammar_rules", c.c_size_t), ("i_start_rule", c.c_size_t),
        ("grammar_penalty", F), ("vad", B), ("vad_model_path", S),
        ("vad_threshold", F), ("vad_min_speech_duration_ms", I),
        ("vad_min_silence_duration_ms", I), ("vad_max_speech_duration_s", F),
        ("vad_speech_pad_ms", I), ("vad_samples_overlap", F),
    ]


def carregar(pasta):
    if (sys.platform != "win32" or sys.byteorder != "little"
            or c.sizeof(Contexto) != 48 or c.sizeof(Parametros) != 304
            or Parametros.audio_ctx.offset != 56 or Parametros.language.offset != 104):
        raise RuntimeError("Este motor exige Windows x64 e a ABI do Whisper 1.9.6.")
    for nome, esperado in ARQUIVOS.items():
        with (pasta / nome).open("rb") as arquivo:
            if hashlib.file_digest(arquivo, "sha256").hexdigest() != esperado:
                raise RuntimeError(f"Versão incompatível de {nome}.")

    lib = c.CDLL(str(pasta / "whisper.dll"))

    def declarar(nome, retorno, *argumentos):
        funcao = getattr(lib, "whisper_" + nome)
        funcao.argtypes, funcao.restype = argumentos, retorno

    declarar("context_default_params", Contexto)
    declarar("full_default_params", Parametros, I)
    declarar("init_from_file_with_params", P, S, Contexto)
    declarar("full", I, P, Parametros, P, I)
    declarar("full_n_segments", I, P)
    declarar("full_n_tokens", I, P, I)
    declarar("full_get_segment_text", S, P, I)
    declarar("vad_init_from_file_with_params", P, S, Detector)
    declarar("vad_detect_speech", B, P, P, I)
    declarar("vad_n_probs", I, P)
    declarar("vad_probs", c.POINTER(F), P)
    declarar("vad_free", None, P)
    declarar("free", None, P)
    return lib


def abrir_detector(lib):
    arquivo = Path(__file__).resolve().parent / "whisper" / "silero" / "ggml-silero-v6.2.0.bin"
    with arquivo.open("rb") as dados:
        if hashlib.file_digest(dados, "sha256").hexdigest() != (
                "2aa269b785eeb53a82983a20501ddf7c1d9c48e33ab63a41391ac6c9f7fb6987"):
            raise RuntimeError("Detector de fala incompatível.")
    vad = lib.whisper_vad_init_from_file_with_params(str(arquivo).encode(), Detector(1, False, 0))
    if not vad:
        raise RuntimeError("Não foi possível abrir o detector de fala.")
    return vad


def tem_voz(lib, vad, amostras):
    # O detector de energia pausa o mouse imediatamente. O Silero faz a
    # segunda checagem sem recortar as sílabas fracas da gravação original.
    if not lib.whisper_vad_detect_speech(vad, *amostras.buffer_info()):
        raise RuntimeError("Não foi possível verificar a fala.")
    probabilidades = lib.whisper_vad_probs(vad)
    return sum(probabilidades[i] >= .35 for i in range(lib.whisper_vad_n_probs(vad))) >= 2


def eco(texto, vocabulario):
    # O Whisper às vezes completa uma sílaba incerta com parte da lista de
    # referência. Descarte também trechos da lista, mesmo sem pontuação.
    palavras = re.findall(r"\w+", texto.casefold())
    lista = " ".join(frase for frase in vocabulario.split(".") if "," in frase)
    if any(len(frase) > 20 and frase.strip() in texto for frase in vocabulario.split(".")):
        return True
    referencia = " " + " ".join(re.findall(r"\w+", lista.casefold())) + " "
    return any(" " + " ".join(palavras[i:i+3]) + " " in referencia
               for i in range(len(palavras) - 2))


def transcrever(lib, ctx, opcoes, pcm, vad=None):
    # Um novo conjunto de parâmetros e no_context isolam cada transcrição.
    p = lib.whisper_full_default_params(0)
    p.n_threads = 5
    p.no_context = True
    p.no_timestamps = opcoes.sem_tempos
    p.suppress_nst = True
    p.print_flags = (B * 4)()
    p.best_of = 1
    p.temperature_inc = 0.0
    p.language = b"pt"
    p.initial_prompt = opcoes.prompt.encode("utf-8") if vad and opcoes.prompt else None
    # Um quadro representa 20 ms. Reserve 2 s adicionais para o fim da frase.
    quadros = (len(pcm) + 639) // 640
    p.audio_ctx = min(1500, max(opcoes.contexto, quadros + 100))
    # Uma só janela de decodificação para comandos. Para fala longa, respeite
    # os segmentos originais do Whisper e não force um corte aos 30 segundos.
    p.single_segment = opcoes.unico and quadros < 1400
    p.max_tokens = max(40, min(210, 10 + quadros // 5))
    amostras = array("f", (x / 32768.0 for x in array("h", pcm)))
    if vad and not tem_voz(lib, vad, amostras):
        return ""
    if lib.whisper_full(ctx, p, *amostras.buffer_info()):
        raise RuntimeError("Falha na inferência local.")
    segmentos = []
    for i in range(lib.whisper_full_n_segments(ctx)):
        if lib.whisper_full_n_tokens(ctx, i) >= p.max_tokens:
            # Uma saída possivelmente truncada não pode virar um comando.
            # O pai ignora a legenda ou repete a frase completa pela CPU
            # sem descartar os pesos já carregados para o pedido seguinte.
            return "\0"
        segmentos.append(lib.whisper_full_get_segment_text(ctx, i).decode("utf-8"))
    texto = " ".join(" ".join(segmentos).split())
    if eco(texto, opcoes.prompt):
        return ""
    return texto


def servir(opcoes):
    lib = carregar(opcoes.pasta.resolve(strict=True))
    cfg = lib.whisper_context_default_params()
    cfg.use_gpu = opcoes.modo == "gpu"
    modelo = str(opcoes.modelo.resolve(strict=True)).encode("utf-8")
    ctx = lib.whisper_init_from_file_with_params(modelo, cfg)
    if not ctx:
        raise RuntimeError("O Whisper não conseguiu carregar o modelo.")
    vad = None
    try:
        vad = abrir_detector(lib)
        if not opcoes.sem_aquecimento:
            # Compila os shaders antes da primeira frase, usando apenas silêncio.
            transcrever(lib, ctx, opcoes, bytes(32_000))
        entrada, saida = sys.stdin.buffer, sys.stdout.buffer
        saida.write(b"OK\n")
        saida.flush()
        while cabecalho := entrada.read(4):
            if len(cabecalho) != 4:
                raise ValueError("Cabeçalho incompleto.")
            tamanho, = struct.unpack("<I", cabecalho)
            if tamanho > MAX_BYTES or tamanho % 2:
                raise ValueError("Tamanho de PCM inválido.")
            pcm = entrada.read(tamanho)
            if len(pcm) != tamanho:
                raise ValueError("Áudio incompleto.")
            texto = transcrever(lib, ctx, opcoes, pcm, vad) if tamanho >= 6400 and any(pcm) else ""
            saida.write(texto.encode("utf-8") + b"\n")
            saida.flush()
    finally:
        if vad:
            lib.whisper_vad_free(vad)
        lib.whisper_free(ctx)


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("modelo", type=Path)
    cli.add_argument("pasta", type=Path)
    cli.add_argument("modo", nargs="?", choices=("cpu", "gpu"), default="gpu")
    cli.add_argument("--contexto", type=int, default=CONTEXTO)
    cli.add_argument("--prompt", default=PROMPT)
    cli.add_argument("--sem-tempos", action="store_true", default=SEM_TEMPOS)
    cli.add_argument("--unico", action=argparse.BooleanOptionalAction, default=UNICO)
    cli.add_argument("--sem-aquecimento", action="store_true")
    servir(cli.parse_args())


