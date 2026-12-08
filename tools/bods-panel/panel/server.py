#!/usr/bin/env python3
"""BoDsAiPaNeL - local model control panel.

Runs on its own (no model loaded, ~25 MB of RAM) at http://127.0.0.1:8099/.
From the page you can start/stop local builds on port 8080 and pick the
context window.  The page keeps working while no model is running.
Pure stdlib; no packages needed.
"""
import ctypes
import hashlib
import json
import os
import re
import shlex
import shutil
import subprocess
import sys
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

STRATA = r"C:\Users\bodwo\AppData\Local\Strata\terminal\current\bin\strata.cmd"
DATA = r"G:\qwen\strata"
LOG = r"G:\qwen\logs\panel-launch.log"
COLAB_LOG = r"G:\qwen\logs\colab-glm53.log"
PIDFILE = r"G:\qwen\panel\helper.pid"
ENGINE = "http://127.0.0.1:8080"
HOST, PORT = "127.0.0.1", 8099
ALLOWED_ORIGINS = {"http://127.0.0.1:8080", "http://127.0.0.1:8099"}

GGUF_CTX = [65536, 131072, 262144, 524288, 1048576]

MODELS_DIR = r"G:\qwen\models"
GSQ_DIR = r"G:\qwen\models\qwen4-gsq"
GSQ_SHARED = os.path.join(GSQ_DIR, "_shared")
ISTA_REPO = "ISTA-DASLab/Qwen4-35B-A3B-GSQ-RCO-GGUF"
ISTA_REVISION = "main"
NGRAM_FILE = "Qwen4-35B-A3B-ngram-Q8_0.gguf"
NGRAM_BYTES = 21_760_487_616
NGRAM_SHA = "537fac733dd303202d4d13e517fd27eb0726b4e6452a45ae6540fa5db067ba0e"
PRESETS = r"G:\qwen\panel\presets.json"
HIDDEN = r"G:\qwen\panel\hidden-models.json"
OPENCODE = r"C:\Users\bodwo\.config\opencode\opencode.json"
EXPECTED_MODELS = ["qwen4-35b-a3b-q8_0", "qwen3.8-flash-next-ud-iq4_xs",
                   "inkling-2-mini-sq-15"]

SETTINGS_PATH = r"G:\qwen\panel\settings.json"
AUTOSTART_TASK = "BoDsAiPaNeL"
AUTOSTART_ON = r"G:\qwen\panel\autostart-on.ps1"
AUTOSTART_OFF = r"G:\qwen\panel\autostart-off.ps1"
PANEL_DIR = r"G:\qwen\panel"
LOGS_DIR = r"G:\qwen\logs"
AGENTD = "http://127.0.0.1:8097"
AGENTD_DIR = r"G:\qwen\mcp"
AGENTD_SCRIPT = os.path.join(AGENTD_DIR, "agentd.js")
AGENTD_LOG = os.path.join(LOGS_DIR, "agentd.out.log")
AGENTD_OC_LOG = os.path.join(LOGS_DIR, "opencode-agentd.log")

# Basalt backend (v0.7.1).  The pack is a .basalt file read by the engine; the
# panel only writes the config and spawns `basalt serve --config`.
BASALT_APP = r"G:\qwen\basalt\app\basalt-v0.7.1-windows-x64"
BASALT_EXE_REL = r"bin\basalt.exe"
BASALT_MODELS = r"G:\qwen\basalt\models"
BASALT_CONFIG = r"G:\qwen\basalt\basalt_config.json"
BASALT_LOG = os.path.join(LOGS_DIR, "basalt.log")
FOLDERS = {"models": MODELS_DIR, "data": DATA, "panel": PANEL_DIR, "logs": LOGS_DIR,
           "basalt_app": BASALT_APP, "basalt_models": BASALT_MODELS}
BASALT_HF = "https://huggingface.co/jesdga/Qwen3.8-Flash-Next-Basalt"
BASALT_CTX = [65536, 131072, 262144]
# The user's intent for Basalt: present = keep it running (and auto-restart after
# a crash), absent = it was stopped on purpose, never auto-start it.
BASALT_MARKER = r"G:\qwen\basalt\.should-run"
# Published Basalt packs the Get more page offers.  `local` only means the pack
# has been used on this PC before; the live ready flag comes from G:\qwen\basalt\models.
BASALT_AVAILABLE = [
    {"name": "Qwen4-35B-A3B Uncensored NVFP4",
     "repo": "Shockem/Qwen4-35B-A3B-Uncensored-NVFP4-Basalt",
     "file": "Qwen4-35B-A3B-Uncensored-NVFP4.basalt", "size_gb": 43.58,
     "local": True},
    {"name": "Qwen4-35B-A3B NVFP4",
     "repo": "kaushikvira/Qwen4-35B-A3B-nvfp4-basalt",
     "file": "Qwen4-35B-A3B-NVFP4.basalt", "size_gb": 32.0,
     "local": False},
    {"name": "Qwen3.8-Flash-Next NVFP4-DQ6_K",
     "repo": "jesdga/Qwen3.8-Flash-Next-Basalt",
     "file": "Qwen3.8-FN-NVFP4-DQ6_K.basalt", "size_gb": 122.64,
     "local": True},
]
# Published Flash-Next pack sizes (GiB, on the card).  A file below 97% of its
# size is still downloading; Start refuses it.
BASALT_PACK_SIZES = [
    ("Qwen3.8-FN-NVFP4-DQ6_K", 122.6, "default NVFP4 experts with Q6_K dense projections"),
    ("Qwen3.8-FN-UD-Q6_K_XL", 161.2, "Unsloth UD-Q6_K_XL experts"),
    ("Qwen3.8-FN-Q8_0", 179.0, "8-bit reference pack, largest and slowest"),
]
BASALT_OFFERS = [{"name": n, "gib": g, "note": t} for n, g, t in BASALT_PACK_SIZES]
BASALT_SETTING_KEYS = (
    "basalt_gpu", "basalt_ctx", "basalt_kv", "basalt_vision", "basalt_relaxed",
    "basalt_resident", "basalt_vram_reserve", "basalt_ple_io",
    "basalt_ple_inflight", "basalt_cache_disk", "basalt_idle_sleep",
    "basalt_host", "basalt_port", "basalt_api_key",
)

DEFAULTS = {"kv": "int8", "mtp": "off", "vision": "off", "parallel": 1,
            "effort": "high", "idle": "off", "default_model": "Uncensored-Q8",
            "default_context": 262144, "theme": "dark", "mcp_enabled": True,
            "colab_quant": "2.51", "colab_ctx": 131072,
            "colab_session": "glm53", "colab_port": 18100,
            "colab_repo": "~/colab-scripts/colab-g4-glm53",
            "colab_base": "http://127.0.0.1:18100/v1",
            "backend": "basalt",
            "basalt_app": BASALT_APP, "basalt_exe": BASALT_EXE_REL,
            "basalt_models": BASALT_MODELS, "basalt_config": BASALT_CONFIG,
            "basalt_pack": "", "backend_url": ENGINE,
            "basalt_gpu": "0", "basalt_ctx": 131072, "basalt_kv": "int8",
            "basalt_vision": "off", "basalt_relaxed": 0.0,
            "basalt_resident": True, "basalt_vram_reserve": 700,
            "basalt_ple_io": "direct", "basalt_ple_inflight": 256,
            "basalt_cache_disk": 0, "basalt_idle_sleep": 0,
            "basalt_host": "127.0.0.1", "basalt_port": 8080,
            "basalt_api_key": "", "basalt_autostart": True}

ADV = {
    "kv": (("int8", "q4_0"), "int8"),
    "mtp": (("off", "on"), "off"),
    "vision": (("off", "on"), "off"),
    "parallel": (("1", "2", "3", "4"), "1"),
    "effort": (("off", "low", "high", "xhigh"), "high"),
    "idle": (("off", "1", "5", "15", "30"), "off"),
}
IDLE_SECONDS = {"off": 0, "1": 60, "5": 300, "15": 900, "30": 1800}
IDLE_FROM_SETTINGS = {"off": "off", "60": "1", "300": "5", "900": "15", "1800": "30"}


def ista_shard1(build):
    short = build[4:] if build.startswith("GSQ-") else build
    return "Qwen4-35B-A3B-GSQ-RCO-%s-00001-of-00002.gguf" % short


def ista_hf(shard1, size, sha):
    """The Hugging Face files of one ISTA GSQ-RCO build: its shard 1 plus the shared Q8 n-gram table."""
    return {"repo": ISTA_REPO, "revision": ISTA_REVISION, "files": [
        {"role": "shard1", "path": shard1, "size": size, "sha256": sha},
        {"role": "shard2", "path": "ngram/" + NGRAM_FILE, "size": NGRAM_BYTES, "sha256": NGRAM_SHA}]}


MODELS = [
    {"key": "Uncensored-Q8", "name": "Qwen4-35B-A3B Uncensored Q8_0", "meta": "Qwen4 - 55 GB - uncensored/abliterated",
     "label": "Qwen4-35B-A3B Uncensored Q8_0 - 55 GB, uncensored", "family": "qwen4-35b-a3b",
     "path": r"G:\qwen\models\qwen4-uncensored",
     "shard1": "Qwen4-35B-A3B-Uncensored-Q8_0.gguf",
     "api": "qwen4-35b-a3b-uncensored-q8", "ctx": GGUF_CTX, "pack": "qwen4-35b-a3b-uncensored-q8",
     "est": {"ram_base_gb": 52.0, "vram_base_gb": 14.8, "kv_kb_per_token": 10.6}},
    {"key": "UD-IQ4_XS", "name": "Qwen3.8-Flash-Next UD-IQ4_XS", "meta": "Flash-Next - 87 GB",
     "label": "Qwen3.8-Flash-Next UD-IQ4_XS - 87 GB", "family": "unsloth",
     "path": r"G:\qwen\models\unsloth-UD-IQ4_XS",
     "shard1": "Qwen3.8-Flash-Next-UD-IQ4_XS-00001-of-00003.gguf",
     "api": "qwen3.8-flash-next-ud-iq4_xs", "ctx": [65536, 131072, 262144, 524288], "pack": "unsloth-ud-iq4_xs",
     "est": {"ram_base_gb": 62.0, "vram_base_gb": 14.8, "kv_kb_per_token": 12.0}},
    {"key": "SQ-15", "name": "Inkling-2-Mini SQ-15", "meta": "Inkling - 14 GB - fast",
     "label": "Inkling-2-Mini SQ-15 - 14 GB, fast", "family": "inkling-2-mini",
     "path": r"G:\qwen\models\inkling-2-mini",
     "shard1": "Inkling-2-Mini-SQ-15.strata",
     "api": "inkling-2-mini-sq-15", "ctx": [65536, 131072, 262144], "pack": "inkling-2-mini-sq-15",
     "est": {"ram_base_gb": 2.5, "vram_base_gb": 13.8, "kv_kb_per_token": 6.0}},
    {"key": "GSQ-IQ2_S", "name": "Qwen4-35B-A3B GSQ-RCO IQ2_S", "meta": "Qwen4 - 35.1 GB - ISTA GSQ-RCO",
     "label": "Qwen4-35B-A3B GSQ-RCO IQ2_S - 35.1 GB, ISTA mixed GGUF", "family": "qwen4-35b-a3b",
     "path": r"G:\qwen\models\qwen4-gsq\GSQ-IQ2_S",
     "shard1": ista_shard1("GSQ-IQ2_S"),
     "api": "qwen4-35b-a3b-gsq-iq2_s", "ctx": GGUF_CTX, "pack": "pack-GSQ-IQ2_S",
     "est": {"ram_base_gb": 35.4, "vram_base_gb": 14.8, "kv_kb_per_token": 10.6},
     "hf": ista_hf(ista_shard1("GSQ-IQ2_S"), 13_386_391_840,
                   "69d0b85a261668d35177ec19c25cbbc813554febd217c8245ae47c21ed9f03e3")},
    {"key": "GSQ-Q2_K_XL", "name": "Qwen4-35B-A3B GSQ-RCO Q2_K_XL", "meta": "Qwen4 - 36.2 GB - ISTA GSQ-RCO",
     "label": "Qwen4-35B-A3B GSQ-RCO Q2_K_XL - 36.2 GB, ISTA mixed GGUF", "family": "qwen4-35b-a3b",
     "path": r"G:\qwen\models\qwen4-gsq\GSQ-Q2_K_XL",
     "shard1": ista_shard1("GSQ-Q2_K_XL"),
     "api": "qwen4-35b-a3b-gsq-q2_k_xl", "ctx": GGUF_CTX, "pack": "pack-GSQ-Q2_K_XL",
     "est": {"ram_base_gb": 36.5, "vram_base_gb": 14.8, "kv_kb_per_token": 10.6},
     "hf": ista_hf(ista_shard1("GSQ-Q2_K_XL"), 14_462_927_136,
                   "a9664f034322c58aa2f2ccc39e7dc98e4b794ffcb835493eff1580a82b45071d")},
    {"key": "GSQ-IQ3_XXS", "name": "Qwen4-35B-A3B GSQ-RCO IQ3_XXS", "meta": "Qwen4 - 37.3 GB - ISTA GSQ-RCO",
     "label": "Qwen4-35B-A3B GSQ-RCO IQ3_XXS - 37.3 GB, ISTA mixed GGUF", "family": "qwen4-35b-a3b",
     "path": r"G:\qwen\models\qwen4-gsq\GSQ-IQ3_XXS",
     "shard1": ista_shard1("GSQ-IQ3_XXS"),
     "api": "qwen4-35b-a3b-gsq-iq3_xxs", "ctx": GGUF_CTX, "pack": "pack-GSQ-IQ3_XXS",
     "est": {"ram_base_gb": 37.5, "vram_base_gb": 14.8, "kv_kb_per_token": 10.6},
     "hf": ista_hf(ista_shard1("GSQ-IQ3_XXS"), 15_537_914_144,
                   "187f5736fdbb6e5a9446ac3b84f3f161a5c031fb29ebd0d413d62b7ed3d5457d")},
    {"key": "GSQ-IQ3_S", "name": "Qwen4-35B-A3B GSQ-RCO IQ3_S", "meta": "Qwen4 - 38.4 GB - ISTA GSQ-RCO",
     "label": "Qwen4-35B-A3B GSQ-RCO IQ3_S - 38.4 GB, ISTA mixed GGUF", "family": "qwen4-35b-a3b",
     "path": r"G:\qwen\models\qwen4-gsq\GSQ-IQ3_S",
     "shard1": ista_shard1("GSQ-IQ3_S"),
     "api": "qwen4-35b-a3b-gsq-iq3_s", "ctx": GGUF_CTX, "pack": "pack-GSQ-IQ3_S",
     "est": {"ram_base_gb": 38.6, "vram_base_gb": 14.8, "kv_kb_per_token": 10.6},
     "hf": ista_hf(ista_shard1("GSQ-IQ3_S"), 16_613_949_728,
                   "8f6eca998b30c253110c9916abcdc6d3ce659e771036feed1d918c92e92beb6e")},
]

INSTALL_LOG = r"G:\qwen\logs\panel-install.log"
RAM_FIT_LIMIT_GB = 90.0
GGUF_DISK_FACTOR = 1.08
INSTALLED_CATALOG = {("Qwen3.8-Flash-Next", "UD-IQ4_XS"),
                     ("Inkling", "SQ-15")}
# Curated picks for this PC (96 GB RAM, RTX 5070 Ti 16 GB, Gen5 NVMe).  The reason
# is shown as-is; recommended is true only while the fit allows it.
CURATED_REASONS = {
    ("Qwen3.8-Flash-Next", "UD-IQ4_XS"): "Installed; best quality that keeps all 60 GB of experts in RAM.",
    ("Qwen4", "Q8_0"): "Installed; the fastest full-quality 35B.",
    ("Inkling", "SQ-15"): "Installed; fast and small.",
    ("Qwen3.6", "UD-Q6_K_XL"): "32.6 GB; strong daily driver, fits easily.",
    ("Ornith", "Q6_K"): "29.2 GB; fast alternative.",
    ("Qwen3.8-Flash-Next", "IQ2_XS"): "68 GB; big-model value if the disk allows.",
    ("Hy4-Flash", "SQ-64"): "62 GB; 220B-A12B if you want the biggest that fits RAM.",
    ("Ling-3.2-Air", "SQ-96"): "86.8 GB; 262K context, SSD-tiered.",
}


def cat(family, variant, build, size_gb, ram_gb, note, tags, install_family,
        fmt="gguf", context_max=None, arena_gb=None, install_model=None):
    out = {"family": family, "variant": variant, "build": build,
           "size_gb": size_gb, "ram_gb": ram_gb, "note": note,
           "tags": list(tags), "install_family": install_family,
           "install_model": install_model or build, "format": fmt,
           "context_max": context_max}
    if arena_gb is not None:
        out["arena_gb"] = arena_gb
    return out


def gsq_cat(build, size_gb, ram_gb, shard1_bytes, shard1_sha):
    entry = cat("Qwen4", "ista", build, size_gb, ram_gb,
                "ISTA GSQ-RCO mixed GGUF (2.75-3.5 bpw); shared Qwen4 ngram table; llama.cpp layout",
                ["gguf", "gsq", "ista"], "qwen4-35b-a3b", "gguf", 1048576)
    entry["hf"] = ista_hf(ista_shard1(build), shard1_bytes, shard1_sha)
    return entry


# Sizes are the decimal GB figures of setup.py MODELS, QWEN36_FILES, ORNITH_FILES,
# inkling_fit.BUILDS, hy4_fit/hy4_gguf BUILDS, ling32_fit.FILE_GB and
# qwen4_family's .strata / GGUF tables.  ram_gb is the table figure where one
# exists, else a floor (file size plus the OS/context reserve).
CATALOG = [
    cat("Qwen4", "strata", "Compact", 11.5, 18.0,
        "smallest .strata build: for a 12-16 GB card or limited memory",
        ["strata", "small"], "qwen4-35b-a3b", "strata", 1048576),
    cat("Qwen4", "strata", "Balanced", 22.6, 29.0,
        "middle .strata build: for a 24 GB card",
        ["strata", "quality"], "qwen4-35b-a3b", "strata", 1048576),
    cat("Qwen4", "strata", "Ultra", 28.1, 34.0,
        "best .strata quality: for a 32 GB or larger card",
        ["strata", "quality"], "qwen4-35b-a3b", "strata", 1048576),
    cat("Qwen4", "unsloth", "UD-Q4_K_XL", 36.2, 39.0,
        "Unsloth's default GGUF pick (top-1 0.9769 against BF16)",
        ["gguf", "unsloth"], "qwen4-35b-a3b", "gguf", 1048576),
    cat("Qwen4", "unsloth", "UD-IQ4_XS", 32.0, 35.0,
        "Unsloth GGUF, faster, fits fully on a 24 GB card",
        ["gguf", "unsloth"], "qwen4-35b-a3b", "gguf", 1048576),
    cat("Qwen4", "unsloth", "UD-IQ3_XXS", 28.7, 32.0,
        "Unsloth GGUF, the smallest, for 12-16 GB cards",
        ["gguf", "unsloth"], "qwen4-35b-a3b", "gguf", 1048576),
    cat("Qwen4", "unsloth", "Q8_0", 60.0, 64.0,
        "Unsloth Q8_0 GGUF: reference-quality pick, largest and slowest",
        ["gguf", "unsloth", "quality"], "qwen4-35b-a3b", "gguf", 1048576),
]

# ISTA-DASLab's GSQ-RCO quants (repo ISTA-DASLab/Qwen4-35B-A3B-GSQ-RCO-GGUF): shard 1 per
# build plus the shared Q8 n-gram table, downloaded by the panel before Strata installs.
CATALOG += [
    gsq_cat("GSQ-IQ2_S", 35.15, 34.1, 13_386_391_840,
            "69d0b85a261668d35177ec19c25cbbc813554febd217c8245ae47c21ed9f03e3"),
    gsq_cat("GSQ-Q2_K_XL", 36.22, 35.2, 14_462_927_136,
            "a9664f034322c58aa2f2ccc39e7dc98e4b794ffcb835493eff1580a82b45071d"),
    gsq_cat("GSQ-IQ3_XXS", 37.30, 36.3, 15_537_914_144,
            "187f5736fdbb6e5a9446ac3b84f3f161a5c031fb29ebd0d413d62b7ed3d5457d"),
    gsq_cat("GSQ-IQ3_S", 38.37, 37.4, 16_613_949_728,
            "8f6eca998b30c253110c9916abcdc6d3ce659e771036feed1d918c92e92beb6e"),
]

_FLASH = [
    ("Qwen3.8-Flash-Next", "qwen", "Q2_0", 66.4, 48.0, 34.0,
     "2-bit, the fastest", ("fast",)),
    ("Qwen3.8-Flash-Next", "qwen", "IQ2_XS", 68.0, 48.0, 35.5,
     "2-bit i-quant, a little better quality, close in speed", ("value",)),
    ("Qwen3.8-Flash-Next", "qwen", "IQ3_XXS", 75.8, 60.0, 42.9,
     "3-bit i-quant, better quality, slower (more CPU work per token)", ("quality",)),
    ("Qwen3.8-Flash-Next", "qwen", "IQ3_S", 83.6, 62.0, 50.3,
     "3.5-bit i-quant, the best quality (matches the full model), the slowest",
     ("quality",)),
    ("Qwen3.8-Flash-Next", "coder", "IQ1_M", 58.4, 32.0, 23.4,
     "the Coder's only size: half the experts, stored like IQ3_S",
     ("coder", "fast")),
    ("Qwen3.8-Flash-Next", "unsloth", "UD-IQ1_M", 68.0, 48.0, 34.8,
     "~1-bit (Unsloth Dynamic v3.1), the smallest Flash download", ("small",)),
    ("Qwen3.8-Flash-Next", "unsloth", "UD-Q2_0", 70.5, 48.0, 37.4,
     "2-bit (Unsloth Dynamic v3.1)", ("fast",)),
    ("Qwen3.8-Flash-Next", "unsloth", "UD-IQ2_XS", 75.8, 48.0, 42.3,
     "2-bit i-quant (Unsloth Dynamic v3.1)", ("value",)),
    ("Qwen3.8-Flash-Next", "unsloth", "UD-Q2_K_XL", 79.6, 48.0, 46.0,
     "2-bit (Unsloth Dynamic v3.1) with some 3-bit experts", ("value",)),
    ("Qwen3.8-Flash-Next", "unsloth", "UD-IQ3_XXS", 83.6, 48.0, 50.3,
     "3-bit i-quant (Unsloth Dynamic v3.1)", ("quality",)),
    ("Qwen3.8-Flash-Next", "unsloth", "UD-Q3_K_XL", 89.5, 48.0, 56.2,
     "3-bit (Unsloth Dynamic v3.1) with some 4-bit experts", ("quality",)),
    ("Qwen3.8-Flash-Next", "unsloth", "UD-IQ4_XS", 93.7, 48.0, 59.5,
     "~4-bit i-quant (Unsloth Dynamic), between IQ3_S and UD-Q4_K_XL",
     ("quality", "unsloth")),
    ("Qwen3.8-Flash-Next", "unsloth", "UD-Q4_K_XL", 111.3, 48.0, 77.0,
     "4-bit (Unsloth Dynamic): K-quant experts", ("quality",)),
    ("Qwen3.8-Flash-Next", "unsloth", "UD-Q5_K_XL", 158.3, 108.0, 98.4,
     "5-bit (Unsloth Dynamic): Q5_K experts with Q8_0 downs", ("big",)),
    ("Qwen3.8-Flash-Next", "unsloth", "UD-Q6_K_XL", 169.2, 118.0, 109.2,
     "6-bit (Unsloth Dynamic): Q6_K experts with Q8_0 downs", ("big",)),
    ("Qwen3.8-Flash-Next", "unsloth", "Q8_0", 188.2, 136.0, 128.3,
     "8-bit, the reference quality (every expert Q8_0)", ("big",)),
    ("Gyro", "gyro", "Gyro-S", 58.5, 27.6, 25.8,
     "smallest option (27.6 GB of VRAM+RAM); lower quality, Q2_0 decodes faster",
     ("nvidia", "small")),
    ("Gyro", "gyro", "Gyro-M", 92.0, 35.0, 32.1,
     "about IQ3_XXS quality with ~20% less GPU memory (35 GB of VRAM+RAM)",
     ("nvidia",)),
    ("Qwen3.8-Flash-Next", "nvfp4", "NVFP4", 128.0, 80.0, 68.0,
     "best quality of the NVFP4 versions (GPTQ pack); RTX 50 FP4 cores",
     ("nvidia", "fp4")),
    ("Qwen3.8-Flash-Next", "nvfp4", "NVFP4-NVIDIA", 128.0, 80.0, 68.0,
     "NVIDIA's own NVFP4 checkpoint (plain rounding), same size and speed as NVFP4",
     ("nvidia", "fp4")),
    ("Qwen3.8-Flash-Next", "nvfp4", "NVFP4-QAD", 102.2, 80.0, 68.0,
     "NVIDIA's FP4 trained for FP4: slightly faster on short prompts; 102 GB download plus 110 GB prepare",
     ("nvidia", "fp4")),
]
CATALOG += [cat(f, v, b, s, r, n, t, v,
                "pack" if v == "nvfp4" else "gguf", 262144, a)
            for f, v, b, s, r, a, n, t in _FLASH]

CATALOG += [
    cat("Qwen3.6", "unsloth", "UD-Q4_K_XL", 22.9, 32.0,
        "4-bit Unsloth Dynamic, the smallest", ["gguf", "mtp"],
        "qwen36", "gguf"),
    cat("Qwen3.6", "unsloth", "UD-Q6_K_XL", 32.6, 44.0,
        "6-bit Unsloth Dynamic, closer to the full model", ["gguf", "mtp"],
        "qwen36", "gguf"),
    cat("Qwen3.6", "unsloth", "Q8_0", 37.8, 52.0,
        "8-bit, the closest to the full model", ["gguf", "mtp"],
        "qwen36", "gguf"),
    cat("Ornith", "ornith", "Q4_K_M", 21.7, 21.7,
        "4-bit, the smallest", ["gguf", "mtp"], "ornith", "gguf"),
    cat("Ornith", "ornith", "Q5_K_M", 25.3, 25.3,
        "5-bit", ["gguf", "mtp"], "ornith", "gguf"),
    cat("Ornith", "ornith", "Q6_K", 29.2, 29.2,
        "6-bit, closer to the full model", ["gguf", "mtp"], "ornith", "gguf"),
    cat("Ornith", "ornith", "Q8_0", 37.8, 37.8,
        "8-bit, the closest to the full model", ["gguf", "mtp"], "ornith", "gguf"),
    cat("Inkling", "strata", "SQ-20", 19.4, 20.0,
        "lossless native SF4+MX8 build (0.00000 KLD)", ["strata", "quality"],
        "inkling-2-mini", "strata", 1048576),
    cat("Inkling", "strata", "SQ-15", 14.35, 15.0,
        "flagship 16 GB GPU / 12 GB hybrid quality build", ["strata", "fast"],
        "inkling-2-mini", "strata", 1048576),
    cat("Inkling", "strata", "SQ-10", 10.5, 11.0,
        "compact 12 GB 100%-VRAM build", ["strata", "small"],
        "inkling-2-mini", "strata", 1048576),
    cat("Inkling", "gguf", "GSQ-RCO-IQ3_S", 11.4, 12.0,
        "ISTA-DASLab GSQ-RCO GGUF, 3.50 bits per weight", ["gguf"],
        "inkling-2-mini", "gguf", 1048576),
    cat("Inkling", "gguf", "UD-Q4_K_XL", 17.6, 18.0,
        "Unsloth Dynamic GGUF (basic support)", ["gguf"],
        "inkling-2-mini", "gguf", 1048576),
    cat("Hy4-Flash", "strata", "SQ-64", 62.0, 68.0,
        "Strata .strata build for 64 GiB PCs; 220B-A12B", ["strata", "huge"],
        "hy4-flash", "strata", 131072),
    cat("Hy4-Flash", "strata", "SQ-96", 89.4, 96.0,
        "Strata .strata build for 96 GiB PCs; 220B-A12B", ["strata", "huge"],
        "hy4-flash", "strata", 131072),
    cat("Hy4-Flash", "strata", "SQ-128", 113.6, 120.0,
        "Strata .strata build for 128 GiB PCs; best quality", ["strata", "huge"],
        "hy4-flash", "strata", 131072),
    cat("Hy4-Flash", "gguf", "Q4_K_M_MTP_Q8_0", 164.8, 128.0,
        "AngelSlim GGUF, full expert set with MTP; wants ~128 GB RAM",
        ["gguf", "nvidia", "huge"], "hy4-flash", "gguf", 131072),
    cat("Hy4-Flash", "gguf", "Q4_K_M_MTP_Q8_0_Prune25", 141.4, 96.0,
        "AngelSlim GGUF, a quarter of the experts pruned; ~96 GB RAM",
        ["gguf", "nvidia", "huge"], "hy4-flash", "gguf", 131072),
    cat("Ling-3.2-Air", "strata", "SQ-96", 86.8, 92.0,
        "104B-A7.4B hybrid KDA+MLA MoE; 262K context, SSD-tiered",
        ["strata", "long-context"], "ling-3.2-air", "strata", 262144),
]

install_lock = threading.Lock()
install_state = {"installing": False, "name": None, "rc": None}

colab_lock = threading.Lock()
colab_state = {"starting": False, "name": None, "rc": None,
               "installing": False, "tunnel": False, "tunnel_rc": None}
colab_setup = {"busy": False, "step": None, "rc": None, "tail": ""}

COLAB_INSTALL_CMD = (
    'export PATH="$HOME/.local/bin:$PATH"; '
    'if command -v colab >/dev/null 2>&1; then colab version; '
    'else curl -LsSf https://astral.sh/uv/install.sh | sh && '
    '"$HOME/.local/bin/uv" tool install google-colab-cli && '
    'command -v colab; fi')
COLAB_KEY_CMD = (
    'mkdir -p "$HOME/.ssh" && chmod 700 "$HOME/.ssh" && '
    'test -f "$HOME/.ssh/id_ed25519_colab" || '
    'ssh-keygen -t ed25519 -N "" -f "$HOME/.ssh/id_ed25519_colab" -C colab')

lock = threading.Lock()
state = {"starting": False, "rc": None, "key": None, "ctx": None}
last_serving = {"seen": False, "key": None, "api": None, "context": 0}


def by_key(k):
    return next((m for m in MODELS if m["key"] == k), None)


def by_api(a):
    return next((m for m in MODELS if m["api"] == a), None)


def _read_json(path):
    try:
        with open(path, "r", encoding="utf-8") as f:
            return json.load(f)
    except (OSError, ValueError):
        return None


def _whole(value, lo, hi):
    try:
        n = int(value)
    except (TypeError, ValueError):
        return None
    return n if lo <= n <= hi else None


def _bool_value(value):
    if isinstance(value, bool):
        return value
    if isinstance(value, (int, float)) and value in (0, 1):
        return bool(value)
    v = str(value if value is not None else "").strip().lower()
    if v in ("true", "on", "1", "yes"):
        return True
    if v in ("false", "off", "0", "no"):
        return False
    return None


def _clean_abs_path(value):
    """A user path kept as given: absolute, expanded, never a relative guess."""
    v = str(value if value is not None else "").strip()
    if not v or any(c in v for c in "\r\n\x00"):
        return None
    v = os.path.expandvars(os.path.expanduser(v))
    if not os.path.isabs(v):
        return None
    return os.path.normpath(v)


def _backend_url_for(settings):
    """The local URL the helper probes: always loopback, never 0.0.0.0."""
    try:
        port = int(settings.get("basalt_port") or 8080)
    except (TypeError, ValueError):
        port = 8080
    return "http://127.0.0.1:%d" % port


def _clean_setting(key, value, model_key):
    if key == "kv":
        return value if value in ("int8", "q4_0") else None
    if key in ("mtp", "vision"):
        return value if value in ("off", "on") else None
    if key == "effort":
        v = str(value if value is not None else "").strip().lower()
        if v == "max":
            v = "xhigh"
        return v if v in ("off", "low", "high", "xhigh") else None
    if key == "parallel":
        return _whole(value, 1, 4)
    if key == "idle":
        v = str(value)
        return v if v in ("off", "60", "300", "900", "1800") else None
    if key == "default_model":
        return value if by_key(value) else None
    if key == "default_context":
        try:
            v = int(value)
        except (TypeError, ValueError):
            return None
        m = by_key(model_key)
        return v if m and v in m["ctx"] else None
    if key == "theme":
        return value if value in ("dark", "light") else None
    if key == "mcp_enabled":
        return _bool_value(value)
    if key == "colab_quant":
        v = str(value if value is not None else "")
        return v if v in ("2.51", "3.05", "4.05") else None
    if key == "colab_ctx":
        v = _whole(value, 131072, 262144)
        return v if v in (131072, 262144) else None
    if key == "colab_port":
        return _whole(value, 1024, 65535)
    if key in ("colab_session", "colab_repo", "colab_base"):
        v = str(value if value is not None else "").strip()
        if not v:
            return None
        if key == "colab_session":
            return v if re.match(r"^[a-z0-9][a-z0-9_-]{0,31}$", v) else None
        if key == "colab_repo":
            if ".." in v or not re.match(r"^[~/][A-Za-z0-9._/-]{0,200}$", v):
                return None
            return v
        return v if re.match(r"^http://(127\.0\.0\.1|localhost):[0-9]{2,5}/v1$", v) else None
    # --- Basalt backend settings -------------------------------------------
    if key == "backend":
        return value if value in ("basalt", "strata") else None
    if key in ("basalt_app", "basalt_models"):
        return _clean_abs_path(value)
    if key == "basalt_exe":
        v = str(value if value is not None else "").strip()
        if not v or any(c in v for c in "\r\n\x00") or not v.lower().endswith(".exe"):
            return None
        if os.path.isabs(v):
            return os.path.normpath(v)
        if ".." in v.replace("/", "\\").split("\\"):
            return None
        return v
    if key == "basalt_config":
        v = _clean_abs_path(value)
        return v if v and v.lower().endswith(".json") else None
    if key == "basalt_pack":
        v = str(value if value is not None else "").strip()
        if not v:
            return ""
        return v if (os.path.basename(v) == v and v.lower().endswith(".basalt")) else None
    if key == "backend_url":
        v = str(value if value is not None else "").strip().rstrip("/")
        return v if re.match(r"^http://(127\.0\.0\.1|localhost):[0-9]{2,5}$", v) else None
    if key == "basalt_gpu":
        v = str(value if value is not None else "").strip().lower()
        if v == "all":
            return "all"
        return v if re.match(r"^[0-9]{1,2}(,[0-9]{1,2}){0,7}$", v) else None
    if key == "basalt_ctx":
        v = _whole(value, 8192, 262144)
        return v if v in BASALT_CTX else None
    if key == "basalt_kv":
        return value if value in ("int8", "q4_0", "fp16") else None
    if key == "basalt_vision":
        return value if value in ("off", "dynamic") else None
    if key == "basalt_relaxed":
        try:
            v = float(value)
        except (TypeError, ValueError):
            return None
        return v if v in (0.0, 0.5) else None
    if key == "basalt_resident":
        return _bool_value(value)
    if key == "basalt_autostart":
        return _bool_value(value)
    if key == "basalt_vram_reserve":
        return _whole(value, 256, 65536)
    if key == "basalt_ple_io":
        return value if value in ("direct", "ram") else None
    if key == "basalt_ple_inflight":
        return _whole(value, 1, 65536)
    if key == "basalt_cache_disk":
        return _whole(value, 0, 1048576)
    if key == "basalt_idle_sleep":
        return _whole(value, 0, 86400)
    if key == "basalt_host":
        v = str(value if value is not None else "").strip()
        return v if re.match(r"^[A-Za-z0-9._:-]{1,64}$", v) else None
    if key == "basalt_port":
        return _whole(value, 1, 65535)
    if key == "basalt_api_key":
        v = str(value if value is not None else "").strip()
        return v if len(v) <= 256 and not any(c in v for c in "\r\n\x00") else None
    return None


def load_settings():
    out = dict(DEFAULTS)
    raw = _read_json(SETTINGS_PATH)
    if isinstance(raw, dict):
        mk = raw.get("default_model")
        if not by_key(mk):
            mk = out["default_model"]
        for key in DEFAULTS:
            if key in raw:
                val = _clean_setting(key, raw[key], mk)
                if val is not None:
                    out[key] = val
    m = by_key(out["default_model"])
    if m and out["default_context"] not in m["ctx"]:
        out["default_context"] = min(m["ctx"], key=lambda c: abs(c - out["default_context"]))
    return out


def save_settings(d):
    try:
        os.makedirs(os.path.dirname(SETTINGS_PATH), exist_ok=True)
        tmp = SETTINGS_PATH + ".tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(d, f, indent=1, ensure_ascii=True)
        os.replace(tmp, SETTINGS_PATH)
        return True
    except OSError:
        return False


# --- Basalt backend ---------------------------------------------------------
def resolved_basalt_exe(settings=None):
    s = settings or load_settings()
    exe = s.get("basalt_exe") or BASALT_EXE_REL
    if not os.path.isabs(exe):
        exe = os.path.join(s.get("basalt_app") or BASALT_APP, exe)
    return os.path.normpath(os.path.abspath(exe))


def _basalt_path_problems(settings):
    """What is wrong with the four Basalt paths; empty when they all resolve."""
    out = []
    app = settings.get("basalt_app") or ""
    models = settings.get("basalt_models") or ""
    cfg = settings.get("basalt_config") or ""
    exe = resolved_basalt_exe(settings)
    if not app or not os.path.isdir(app):
        out.append("basalt_app is not a folder: %s" % (app or "(empty)"))
    if not exe or not os.path.isfile(exe):
        out.append("basalt_exe is not a file: %s" % (exe or "(empty)"))
    if not models or not os.path.isdir(models):
        out.append("basalt_models is not a folder: %s" % (models or "(empty)"))
    if not cfg or not os.path.isdir(os.path.dirname(cfg) or "."):
        out.append("basalt_config folder is missing: %s" % (cfg or "(empty)"))
    return out


def _backend_headers(settings=None):
    s = settings or load_settings()
    key = str(s.get("basalt_api_key") or "")
    if not key:
        return {}
    return {"Authorization": "Bearer " + key, "x-api-key": key}


def _http_get_json(url, timeout=3.0, headers=None):
    """(reachable, status, parsed).  A 4xx/5xx JSON answer is still reachable."""
    req = urllib.request.Request(url, method="GET")
    req.add_header("Accept", "application/json")
    for k, v in (headers or {}).items():
        req.add_header(k, v)
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            raw = r.read()
            code = r.status
    except urllib.error.HTTPError as e:
        code = e.code
        try:
            raw = e.read()
        except Exception:  # noqa: BLE001
            raw = b""
    except Exception:  # noqa: BLE001
        return False, None, None
    try:
        data = json.loads(raw) if raw else {}
    except ValueError:
        data = None
    return True, code, data


def backend_url():
    return str(load_settings().get("backend_url") or ENGINE).rstrip("/")


def configured_pack_path(settings=None):
    """The model in basalt_config.json (relative paths are relative to the file)."""
    s = settings or load_settings()
    cfg = _read_json(s.get("basalt_config") or "")
    if isinstance(cfg, dict):
        models = cfg.get("models")
        if isinstance(models, list) and models and isinstance(models[0], dict):
            raw = models[0].get("model")
            if isinstance(raw, str) and raw.strip():
                p = os.path.expandvars(os.path.expanduser(raw.strip()))
                if not os.path.isabs(p):
                    p = os.path.join(os.path.dirname(s.get("basalt_config") or ""), p)
                return os.path.normpath(os.path.abspath(p))
    pack = str(s.get("basalt_pack") or "")
    if pack:
        return os.path.normpath(os.path.join(s.get("basalt_models") or BASALT_MODELS, pack))
    return None


def pack_expected_gib(name):
    stem = os.path.basename(str(name or ""))
    if stem.lower().endswith(".basalt"):
        stem = stem[:-7]
    up = stem.upper()
    for known, gib, _note in BASALT_PACK_SIZES:
        if up == known.upper() or up.endswith("-" + known.upper()):
            return gib
    return None


def pack_info(path):
    name = os.path.basename(str(path or ""))
    info = {"name": name[:-7] if name.lower().endswith(".basalt") else name,
            "file": name, "path": os.path.normpath(os.path.abspath(path or "")),
            "size_gb": 0.0, "expected_gb": pack_expected_gib(name),
            "complete": False}
    try:
        size = os.path.getsize(info["path"])
        info["size_gb"] = round(size / 2**30, 2)
        expected = info["expected_gb"]
        info["complete"] = bool(size > 0 and (
            expected is None or size >= expected * 2**30 * 0.97))
    except OSError:
        pass
    return info


def basalt_packs_payload():
    s = load_settings()
    folder = s.get("basalt_models") or BASALT_MODELS
    configured = configured_pack_path(s)
    configured_norm = os.path.normcase(os.path.abspath(configured)) if configured else None
    packs = []
    try:
        names = sorted(os.listdir(folder), key=str.lower)
    except OSError:
        names = []
    for name in names:
        if not name.lower().endswith(".basalt"):
            continue
        path = os.path.join(folder, name)
        if not os.path.isfile(path):
            continue
        info = pack_info(path)
        info["configured"] = bool(configured_norm
                                  and os.path.normcase(os.path.abspath(path)) == configured_norm)
        packs.append(info)
    packs.sort(key=lambda p: (not p["configured"], not p["complete"], p["name"].lower()))
    return {"backend": s.get("backend", "basalt"), "models_dir": folder,
            "configured": os.path.basename(configured) if configured else None,
            "packs": packs}


def basalt_available_payload():
    """The Get more card: the published packs plus this PC's ready flag.

    ready comes from the same scan as /api/backend/packs (a pack is ready when
    its .basalt file exists and is at least 97% of its published size).
    """
    packs = basalt_packs_payload()
    by_file = {}
    for p in packs["packs"]:
        by_file[p["file"].lower()] = p
    folder = packs["models_dir"]
    rows = []
    for item in BASALT_AVAILABLE:
        row = dict(item)
        p = by_file.get(item["file"].lower())
        row["ready"] = bool(p and p.get("complete"))
        row["size_on_disk_gb"] = p["size_gb"] if p else 0.0
        row["configured"] = bool(p and p.get("configured"))
        row["install_cmd"] = "hf download %s %s --local-dir %s" % (
            item["repo"], item["file"], folder)
        row["hf"] = "https://huggingface.co/" + item["repo"]
        rows.append(row)
    return {"backend": packs.get("backend"), "models_dir": folder,
            "ready": any(r["ready"] for r in rows), "packs": rows}


def strata_installed_keys():
    """Strata models whose first shard is on disk (the Models switch needs one to offer Strata)."""
    out = []
    for m in MODELS:
        shard = m.get("shard1")
        if shard and os.path.isfile(os.path.join(m["path"], shard)):
            out.append(m["key"])
    return out


def basalt_marker_set(on):
    """Create or remove G:\\qwen\\basalt\\.should-run.  Never raises."""
    try:
        if on:
            folder = os.path.dirname(BASALT_MARKER)
            if folder:
                os.makedirs(folder, exist_ok=True)
            with open(BASALT_MARKER, "a", encoding="utf-8"):
                pass
        elif os.path.isfile(BASALT_MARKER):
            os.remove(BASALT_MARKER)
        return True
    except OSError:
        return False


# When Basalt was last spawned.  A fresh start needs minutes to load its pack,
# so the watchdog gives every spawn this grace period before it calls it down.
_BASALT_SPAWN_AT = 0.0


def resolve_pack(raw, settings=None):
    """A pack named by the panel: a basename under basalt_models or an absolute file."""
    s = settings or load_settings()
    if not raw:
        return None
    name = os.path.basename(str(raw).strip())
    if not name.lower().endswith(".basalt"):
        return None
    path = os.path.join(s.get("basalt_models") or BASALT_MODELS, name)
    return os.path.normpath(os.path.abspath(path))


def basalt_config_payload(settings, pack):
    """The v2 config the server starts from: one model entry plus engine/server blocks."""
    s = settings
    relaxed = float(s.get("basalt_relaxed") or 0.0)
    entry = {
        "model": os.path.normpath(os.path.abspath(pack)),
        "gpu": s.get("basalt_gpu") or "0",
        "max-context": int(s.get("basalt_ctx") or 131072),
        "kv": s.get("basalt_kv") or "int8",
        "vision": s.get("basalt_vision") or "off",
    }
    # The engine refuses --relaxed-drafting 0 ("P must be in (0, 1]"), so off
    # means the key is absent, not zero.
    if relaxed > 0:
        entry["relaxed-drafting"] = relaxed
    return {
        "version": 2,
        "models": [entry],
        "engine": {
            "resident-experts": bool(s.get("basalt_resident", True)),
            "vram-reserve-mib": int(s.get("basalt_vram_reserve") or 700),
            "ple-io": s.get("basalt_ple_io") or "direct",
            "ple-inflight": int(s.get("basalt_ple_inflight") or 256),
            "conversation-cache-disk-mib": int(s.get("basalt_cache_disk") or 0),
            "idle-sleep": int(s.get("basalt_idle_sleep") or 0),
        },
        "server": {
            "host": s.get("basalt_host") or "127.0.0.1",
            "port": int(s.get("basalt_port") or 8080),
        },
    }


def validate_basalt_config(cfg):
    """The checks in docs/configuration/index.md that the panel can make without the engine."""
    bad = []
    if not isinstance(cfg, dict):
        return ["config is not an object"]
    if cfg.get("version") != 2:
        bad.append("version must be 2")
    models = cfg.get("models")
    if not isinstance(models, list) or not models or not isinstance(models[0], dict):
        bad.append("models must list at least one entry")
        models = []
    engine = cfg.get("engine")
    if not isinstance(engine, dict):
        bad.append("engine must be an object")
        engine = {}
    server = cfg.get("server")
    if not isinstance(server, dict):
        bad.append("server must be an object")
        server = {}
    for section in (models, [engine], [server]):
        for entry in section:
            if isinstance(entry, dict) and any(
                    re.sub(r"[^a-z]", "", str(k).lower()).startswith("apikey") for k in entry):
                bad.append("api-key cannot be in a config file")
    for i, entry in enumerate(models):
        if not isinstance(entry, dict) or not str(entry.get("model") or "").strip():
            bad.append("models[%d].model is required" % i)
            continue
        if entry.get("kv") not in (None, "int8", "q4_0", "fp16"):
            bad.append("models[%d].kv is not int8/q4_0/fp16" % i)
        ctx = entry.get("max-context")
        if ctx is not None and (not isinstance(ctx, int) or isinstance(ctx, bool)
                                or not 8192 <= ctx <= 262144):
            bad.append("models[%d].max-context is 8192..262144" % i)
        rel = entry.get("relaxed-drafting")
        if rel is not None and (not isinstance(rel, (int, float)) or isinstance(rel, bool)
                                or not 0 < float(rel) <= 1):
            bad.append("models[%d].relaxed-drafting is >0..1" % i)
        if entry.get("gpu") is not None and not isinstance(entry.get("gpu"), str):
            bad.append("models[%d].gpu must be a string" % i)
        if entry.get("vision") not in (None, "off", "dynamic"):
            bad.append("models[%d].vision is off/dynamic" % i)
    if "vram-reserve-mib" in engine:
        v = engine["vram-reserve-mib"]
        if not isinstance(v, int) or isinstance(v, bool) or v < 256:
            bad.append("engine.vram-reserve-mib is at least 256 on Windows")
    if "ple-inflight" in engine:
        v = engine["ple-inflight"]
        if not isinstance(v, int) or isinstance(v, bool) or v < 1:
            bad.append("engine.ple-inflight is at least 1")
    if engine.get("ple-io") not in (None, "direct", "ram"):
        bad.append("engine.ple-io is direct/ram")
    for key in ("conversation-cache-disk-mib", "idle-sleep", "max-context"):
        if key in engine:
            v = engine[key]
            if not isinstance(v, int) or isinstance(v, bool) or v < 0:
                bad.append("engine.%s must be a whole number >= 0" % key)
    if server.get("host") is not None and not isinstance(server.get("host"), str):
        bad.append("server.host must be a string")
    port = server.get("port")
    if port is not None and (not isinstance(port, int) or isinstance(port, bool)
                             or not 1 <= port <= 65535):
        bad.append("server.port is 1..65535")
    return bad


def write_basalt_config(path, cfg):
    bad = validate_basalt_config(cfg)
    if bad:
        raise ValueError("; ".join(bad))
    os.makedirs(os.path.dirname(path) or ".", exist_ok=True)
    tmp = path + ".panel.tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(cfg, f, indent=2, ensure_ascii=False)
        f.write("\n")
    os.replace(tmp, path)


def merge_basalt_fields(out, body):
    """Validate the engine-settings fields in a POST body into a settings dict."""
    for key in BASALT_SETTING_KEYS:
        if key not in body:
            continue
        val = _clean_setting(key, body[key], out.get("default_model"))
        if val is None:
            raise ValueError("invalid " + key)
        out[key] = val
    if "basalt_ctx" not in body and body.get("context") is not None:
        val = _clean_setting("basalt_ctx", body.get("context"), out.get("default_model"))
        if val is None:
            raise ValueError("invalid context")
        out["basalt_ctx"] = val
    if "backend_url" in body:
        val = _clean_setting("backend_url", body["backend_url"], out.get("default_model"))
        if val is None:
            raise ValueError("invalid backend_url")
        out["backend_url"] = val
    elif "basalt_host" in body or "basalt_port" in body:
        out["backend_url"] = _backend_url_for(out)
    return out


def backend_health(settings=None):
    """Basalt's /health, with load.percent and load.gib filled from /metrics when absent."""
    s = settings or load_settings()
    url = str(s.get("backend_url") or ENGINE).rstrip("/")
    headers = _backend_headers(s)
    ok, code, raw = _http_get_json(url + "/health", 2.5, headers)
    if not ok:
        return None
    out = dict(raw) if isinstance(raw, dict) else {"raw": raw}
    load = out.get("load") if isinstance(out.get("load"), dict) else {}
    percent = out.get("percent", load.get("percent"))
    gib = load.get("gib")
    if gib is None or percent is None:
        mok, _mcode, metrics = _http_get_json(url + "/metrics", 2.5, headers)
        ml = (metrics or {}).get("live") if mok and isinstance(metrics, dict) else {}
        mload = ml.get("load") if isinstance(ml, dict) and isinstance(ml.get("load"), dict) else {}
        if gib is None:
            gib = mload.get("gib")
        if percent is None:
            percent = mload.get("percent")
    out["percent"] = percent
    out["gib"] = gib
    out["load"] = {"percent": percent, "gib": gib}
    out["http_status"] = code
    return out


def backend_up(settings=None):
    s = settings or load_settings()
    url = str(s.get("backend_url") or ENGINE).rstrip("/")
    headers = _backend_headers(s)
    ok, _code, _data = _http_get_json(url + "/v1/models", 1.5, headers)
    if ok:
        return True
    ok, _code, _data = _http_get_json(url + "/health", 1.5, headers)
    return bool(ok)


def backend_status_payload():
    s = load_settings()
    url = str(s.get("backend_url") or ENGINE).rstrip("/")
    headers = _backend_headers(s)
    health = backend_health(s)
    ok, _code, models_raw = _http_get_json(url + "/v1/models", 2.5, headers)
    models = []
    if ok and isinstance(models_raw, dict):
        for m in models_raw.get("data") or []:
            if not isinstance(m, dict):
                continue
            status = m.get("status")
            if isinstance(status, dict):
                status = status.get("value")
            meta = m.get("meta") if isinstance(m.get("meta"), dict) else {}
            models.append({"id": m.get("id"), "status": status,
                           "context": m.get("context_length") or meta.get("n_ctx") or 0})
    pack_path = configured_pack_path(s)
    pack = pack_info(pack_path) if pack_path else None
    problems = _basalt_path_problems(s)
    dirs = {"app": s.get("basalt_app"), "exe": resolved_basalt_exe(s),
            "models": s.get("basalt_models"), "config": s.get("basalt_config"),
            "log": BASALT_LOG, "pack": pack_path}
    for key, path in list(dirs.items()):
        if not path:
            continue
        if key in ("models", "app"):
            dirs[key + "_exists"] = os.path.isdir(path)
        elif key == "config":
            dirs[key + "_exists"] = os.path.isfile(path)
        else:
            dirs[key + "_exists"] = os.path.isfile(path)
    return {"backend": s.get("backend", "basalt"), "up": bool(health is not None or ok),
            "url": url, "health": health, "models": models,
            "strata_models": strata_installed_keys(),
            "model_ids": [m.get("id") for m in models if m.get("id")], "pack": pack,
            "dirs": dirs, "problems": problems,
            "server": {"host": s.get("basalt_host"), "port": s.get("basalt_port")},
            "log": BASALT_LOG, "log_exists": os.path.isfile(BASALT_LOG)}


def basalt_logs_payload(n=200):
    text = tail_lines(BASALT_LOG, n)
    return {"path": BASALT_LOG, "exists": text is not None,
            "lines": len(text.splitlines()) if text else 0, "log": text or ""}


def basalt_start_payload(body):
    s = load_settings()
    url = str(s.get("backend_url") or ENGINE).rstrip("/")
    if backend_up(s):
        return {"error": "backend-running",
                "detail": "Basalt already answers at %s" % url}, 409
    try:
        s = merge_basalt_fields(s, body)
    except ValueError as e:
        return {"error": str(e)}, 400
    if str(s.get("basalt_host") or "") in ("0.0.0.0", "::") and not str(s.get("basalt_api_key") or ""):
        return {"error": "api-key-required",
                "detail": "0.0.0.0 serves the network; set an API key first"}, 400
    raw_pack = body.get("pack")
    pack = resolve_pack(raw_pack, s) if raw_pack else configured_pack_path(s)
    if raw_pack and not pack:
        return {"error": "invalid-pack", "detail": "pack must be a .basalt file name"}, 400
    if not pack or not os.path.isfile(pack):
        return {"error": "pack-missing",
                "detail": "no .basalt pack in %s" % s.get("basalt_models")}, 409
    info = pack_info(pack)
    if info["size_gb"] <= 0:
        return {"error": "pack-missing", "detail": "pack is empty"}, 409
    if not info["complete"]:
        return {"error": "pack-incomplete", "pack": info["name"],
                "size_gb": info["size_gb"], "expected_gb": info["expected_gb"],
                "detail": "the pack is still downloading"}, 409
    exe = resolved_basalt_exe(s)
    if not os.path.isfile(exe):
        return {"error": "basalt-missing", "detail": exe}, 409
    problems = _basalt_path_problems(s)
    if problems:
        return {"error": "basalt-paths", "problems": problems}, 409
    # The panel fields are the source of truth for the config it starts from.
    s["basalt_pack"] = os.path.basename(pack)
    s["backend_url"] = _backend_url_for(s)
    if not save_settings(s):
        return {"error": "could not save settings.json"}, 500
    try:
        write_basalt_config(s["basalt_config"], basalt_config_payload(s, pack))
    except (OSError, ValueError) as e:
        return {"error": "config-write-failed", "detail": str(e)}, 500
    cmd = ["cmd", "/c", exe, "serve", "--config", s["basalt_config"]]
    _py = os.environ.get("BASALT_PYTHON") or r"C:\Python314\python.exe"
    if os.path.isfile(_py):
        cmd += ["--python", _py]
    key = str(s.get("basalt_api_key") or "")
    if key:
        cmd += ["--api-key", key]
    flags = subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0
    try:
        os.makedirs(os.path.dirname(BASALT_LOG), exist_ok=True)
        with open(BASALT_LOG, "ab") as out:
            out.write(("\n=== basalt start %s pack=%s ctx=%s ===\n"
                       % (time.strftime("%Y-%m-%d %H:%M:%S"), os.path.basename(pack),
                          s["basalt_ctx"])).encode())
            out.flush()
            child_env = os.environ.copy()
            for _k in ("PYTHONHOME", "PYTHONPATH", "PYTHONNOUSERSITE", "PYTHONSTARTUP"):
                child_env.pop(_k, None)
            _py = shutil.which("python") or ""
            if _py:
                child_env["PATH"] = os.path.dirname(_py) + os.pathsep + child_env.get("PATH", "")
            p = subprocess.Popen(cmd, cwd=s["basalt_app"], stdout=out,
                                 stderr=subprocess.STDOUT, stdin=subprocess.DEVNULL,
                                 creationflags=flags, env=child_env)
    except Exception as e:  # noqa: BLE001
        return {"error": "spawn-failed", "detail": str(e)}, 500
    global _BASALT_SPAWN_AT
    _BASALT_SPAWN_AT = time.time()
    return {"started": True, "pid": p.pid, "pack": os.path.basename(pack),
            "context": s["basalt_ctx"], "url": url, "config": s["basalt_config"],
            "log": BASALT_LOG}, 202


def basalt_stop():
    flags = subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0
    task_rc = None
    try:
        p = subprocess.run(["taskkill", "/IM", "basalt.exe", "/F"],
                           capture_output=True, text=True, timeout=20,
                           creationflags=flags, stdin=subprocess.DEVNULL)
        task_rc = p.returncode
    except Exception:  # noqa: BLE001
        pass
    # Filter at the WMI level: scanning every process is very slow on Windows.
    ps = ('Get-CimInstance Win32_Process -Filter "Name LIKE \'python%\'" | Where-Object { '
          "$_.CommandLine -like '*serve.server*' } | "
          'ForEach-Object { Stop-Process -Id $_.ProcessId -Force -ErrorAction SilentlyContinue; '
          '$_.ProcessId }')
    killed = []
    python_rc = None
    try:
        p = subprocess.run(["powershell", "-NoProfile", "-Command", ps],
                           capture_output=True, text=True, timeout=25,
                           creationflags=flags, stdin=subprocess.DEVNULL)
        python_rc = p.returncode
        killed = [int(x) for x in (p.stdout or "").split() if x.isdigit()]
    except Exception:  # noqa: BLE001
        pass
    deadline = time.time() + 15
    while time.time() < deadline:
        try:
            if not backend_up(load_settings()):
                break
        except Exception:
            break
        time.sleep(0.5)
    return {"stopped": True, "taskkill_rc": task_rc, "python_rc": python_rc,
            "python_killed": killed}


def _basalt_log(text):
    """Append one watchdog line to G:\\qwen\\logs\\basalt.log."""
    try:
        os.makedirs(os.path.dirname(BASALT_LOG), exist_ok=True)
        with open(BASALT_LOG, "a", encoding="utf-8") as f:
            f.write(text.rstrip("\n") + "\n")
    except OSError:
        pass


def basalt_watchdog(interval=15, backoff=60, spawn_grace=240):
    """Auto-restart Basalt after a crash, only while the user's marker exists.

    backend=basalt + basalt_autostart + .should-run + two down checks in a row
    -> basalt_start_payload({}) once.  A failed start backs off 60s.  With no
    marker it never acts.  The 240s spawn grace keeps a slow pack load from
    being mistaken for a dead engine.
    """
    misses = 0
    retry_after = 0.0
    try:
        s0 = load_settings()
        _basalt_log("=== autostart watchdog armed: every %ds, backend=%s, autostart=%s, marker %s ==="
                    % (interval, s0.get("backend"), s0.get("basalt_autostart"),
                       "present" if os.path.isfile(BASALT_MARKER) else "absent"))
    except Exception:  # noqa: BLE001
        pass
    while True:
        time.sleep(interval)
        try:
            s = load_settings()
            if s.get("backend") != "basalt" or not s.get("basalt_autostart"):
                misses = 0
                continue
            if not os.path.isfile(BASALT_MARKER):
                misses = 0
                continue
            now = time.time()
            if now < retry_after:
                continue
            if now - _BASALT_SPAWN_AT < spawn_grace:
                misses = 0
                continue
            if backend_up(s):
                misses = 0
                continue
            misses += 1
            if misses < 2:
                continue
            misses = 0
            _basalt_log("=== autostart %s: backend down, starting Basalt (marker present) ==="
                        % time.strftime("%Y-%m-%d %H:%M:%S"))
            payload, code = basalt_start_payload({})
            if code in (200, 202):
                _basalt_log("=== autostart: pid=%s pack=%s ==="
                            % (payload.get("pid"), payload.get("pack")))
            else:
                retry_after = time.time() + backoff
                _basalt_log("=== autostart failed (%s): %s - retry in %ds ==="
                            % (code, json.dumps(payload)[:300], backoff))
        except Exception as e:  # noqa: BLE001
            retry_after = time.time() + backoff
            _basalt_log("=== autostart error: %s - retry in %ds ===" % (e, backoff))


def basalt_apply_panel(body, select=False):
    """Persist panel fields and write basalt_config.json, only while Basalt is stopped."""
    s = load_settings()
    if backend_up(s):
        return {"error": "backend-running",
                "detail": "stop Basalt before writing basalt_config.json"}, 409
    try:
        s = merge_basalt_fields(s, body)
    except ValueError as e:
        return {"error": str(e)}, 400
    if str(s.get("basalt_host") or "") in ("0.0.0.0", "::") and not str(s.get("basalt_api_key") or ""):
        return {"error": "api-key-required",
                "detail": "0.0.0.0 serves the network; set an API key first"}, 400
    raw = body.get("pack")
    if raw:
        pack = resolve_pack(raw, s)
        if not pack:
            return {"error": "invalid-pack"}, 400
    else:
        pack = configured_pack_path(s)
    if not pack or not os.path.isfile(pack):
        try:
            names = sorted(n for n in os.listdir(s.get("basalt_models") or "")
                           if n.lower().endswith(".basalt"))
        except OSError:
            names = []
        pack = resolve_pack(names[0], s) if names else None
    if not pack or not os.path.isfile(pack):
        return {"error": "pack-missing",
                "detail": "no .basalt pack in %s" % s.get("basalt_models")}, 409
    s["basalt_pack"] = os.path.basename(pack)
    s["backend_url"] = _backend_url_for(s)
    if not save_settings(s):
        return {"error": "could not save settings.json"}, 500
    try:
        write_basalt_config(s["basalt_config"], basalt_config_payload(s, pack))
    except (OSError, ValueError) as e:
        return {"error": "config-write-failed", "detail": str(e)}, 500
    return {"ok": True, "selected": bool(raw) if select else False,
            "pack": os.path.basename(pack), "config": s["basalt_config"],
            "settings": s}, 200


def basalt_agent_model():
    """Point agentd at the served Basalt model.  agentd takes basalt/<id> or strata/<id>."""
    if not mcp_enabled():
        return {"error": "mcp-disabled"}, 503
    if not agentd_installed():
        return {"error": "agentd-not-installed"}, 503
    st = engine_status()
    model_id = st.get("model_id") if st.get("serving") else None
    if not model_id:
        return {"error": "engine-not-running"}, 409
    attempts = ["basalt/" + str(model_id), str(model_id), "strata/" + str(model_id)]
    last = None
    for name in attempts:
        try:
            code, data, _ctype = mcp_http("POST", "/config",
                                          json.dumps({"model": name}).encode(),
                                          timeout=15)
        except McpUnavailable as e:
            return {"error": e.code}, 503
        if 200 <= code < 300:
            try:
                payload = json.loads(data.decode("utf-8", "replace"))
            except ValueError:
                payload = {}
            return {"ok": True, "model": name, "daemon": payload,
                    "note": "agentd names the local provider basalt/<id>"}, 200
        last = (code, data)
    detail = ""
    if last:
        try:
            detail = json.loads(last[1].decode("utf-8", "replace")).get("error", "")
        except ValueError:
            detail = ""
    return {"error": "daemon-rejected-model", "model": model_id,
            "detail": detail}, 400


def opencode_basalt_sync():
    """Write/update the basalt provider in opencode.json and make it the default model."""
    st = engine_status()
    model_id = st.get("model_id") if st.get("serving") else None
    if not model_id:
        return {"error": "engine-not-running",
                "detail": "start Basalt and wait for /v1/models"}, 409
    s = load_settings()
    try:
        with open(OPENCODE, "r", encoding="utf-8") as f:
            cfg = json.load(f)
        if not isinstance(cfg, dict):
            raise ValueError("not a JSON object")
    except (OSError, ValueError) as e:
        return {"error": "opencode-unreadable", "detail": str(e)}, 400
    backup = OPENCODE + ".bak-basalt"
    try:
        if os.path.isfile(OPENCODE):
            shutil.copyfile(OPENCODE, backup)
    except OSError as e:
        return {"error": "backup-failed", "detail": str(e)}, 500
    prov = cfg.get("provider")
    if not isinstance(prov, dict):
        prov = {}
        cfg["provider"] = prov
    options = {"baseURL": backend_url() + "/v1"}
    key = str(s.get("basalt_api_key") or "")
    if key:
        options["apiKey"] = key
    ctx = st.get("context") or int(s.get("basalt_ctx") or 131072)
    entry = {"npm": "@ai-sdk/openai-compatible", "name": "Basalt (local)",
             "options": options,
             "models": {str(model_id): {"name": str(model_id), "tool_call": True,
                                       "reasoning": True,
                                       "limit": {"context": int(ctx), "output": 16384}}}}
    prov["basalt"] = entry
    cfg["model"] = "basalt/" + str(model_id)
    try:
        os.makedirs(os.path.dirname(OPENCODE), exist_ok=True)
        tmp = OPENCODE + ".tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(cfg, f, indent=2, ensure_ascii=False)
            f.write("\n")
        os.replace(tmp, OPENCODE)
    except OSError as e:
        return {"error": "opencode-write-failed", "detail": str(e)}, 500
    return {"ok": True, "model": cfg["model"], "id": model_id,
            "baseURL": options["baseURL"], "backup": backup,
            "config": OPENCODE, "provider": entry}, 200


def strata_version():
    try:
        flags = subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0
        p = subprocess.run(["cmd", "/c", STRATA, "--version"], capture_output=True,
                           text=True, timeout=5, creationflags=flags,
                           stdin=subprocess.DEVNULL)
        text = (p.stdout or "").strip() or (p.stderr or "").strip()
        line = text.splitlines()[0].strip() if text else ""
        return line or "unknown"
    except Exception:  # noqa: BLE001
        return "unknown"


def basalt_version():
    s = load_settings()
    app = os.path.basename(str(s.get("basalt_app") or BASALT_APP).rstrip("\\/"))
    m = re.search(r"basalt-v([0-9][0-9.]*)", app)
    return m.group(1) if m else "unknown"


def version_info():
    s = load_settings()
    port = 8080 if s.get("backend") == "strata" else (s.get("basalt_port") or 8080)
    return {"panel": "1.2", "python": sys.version.split()[0],
            "strata": strata_version(), "basalt": basalt_version(),
            "backend": s.get("backend"), "port": PORT, "engine": port}


def autostart_state():
    try:
        flags = subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0
        p = subprocess.run(["schtasks", "/Query", "/TN", AUTOSTART_TASK],
                           capture_output=True, text=True, timeout=15,
                           creationflags=flags, stdin=subprocess.DEVNULL)
        return {"enabled": p.returncode == 0}
    except Exception:  # noqa: BLE001
        return {"enabled": False}


def apply_autostart(on):
    script = AUTOSTART_ON if on else AUTOSTART_OFF
    if not os.path.isfile(script):
        return False, "missing " + os.path.basename(script)
    try:
        flags = subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0
        p = subprocess.run(["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass",
                            "-File", script], capture_output=True, text=True,
                           timeout=60, creationflags=flags, stdin=subprocess.DEVNULL)
    except subprocess.TimeoutExpired:
        return False, "powershell timed out after 60s"
    except Exception as e:  # noqa: BLE001
        return False, str(e)
    if p.returncode != 0:
        detail = (p.stderr or "").strip() or (p.stdout or "").strip() or ("exit code %d" % p.returncode)
        return False, (detail.splitlines()[0].strip() if detail else "failed")
    return True, ""


def _model_state(row):
    if not isinstance(row, dict):
        return ""
    status = row.get("status")
    if isinstance(status, dict):
        status = status.get("value")
    return str(status or "")


def engine_status():
    url = backend_url()
    try:
        req = urllib.request.Request(url + "/v1/models", method="GET")
        req.add_header("Accept", "application/json")
        for k, v in _backend_headers().items():
            req.add_header(k, v)
        with urllib.request.urlopen(req, timeout=3) as r:
            d = json.load(r)
        rows = d.get("data") or []
        loaded = [m for m in rows if _model_state(m) == "loaded"]
        m = (loaded or rows or [{}])[0]
        meta = m.get("meta") if isinstance(m.get("meta"), dict) else {}
        return {"serving": True, "model_id": m.get("id"),
                "context": m.get("context_length") or meta.get("n_ctx") or 0,
                "engine": str(m.get("owned_by") or "") or None}
    except Exception:
        return {"serving": False, "model_id": None, "context": 0, "engine": None}


def sys_mem():
    if os.name != "nt":
        return {}

    class MEMORYSTATUSEX(ctypes.Structure):
        _fields_ = [("dwLength", ctypes.c_ulong), ("dwMemoryLoad", ctypes.c_ulong),
                    ("ullTotalPhys", ctypes.c_ulonglong), ("ullAvailPhys", ctypes.c_ulonglong),
                    ("ullTotalPageFile", ctypes.c_ulonglong), ("ullAvailPageFile", ctypes.c_ulonglong),
                    ("ullTotalVirtual", ctypes.c_ulonglong), ("ullAvailVirtual", ctypes.c_ulonglong),
                    ("ullAvailExtendedVirtual", ctypes.c_ulonglong)]

    st = MEMORYSTATUSEX()
    st.dwLength = ctypes.sizeof(st)
    try:
        ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(st))
        return {"ram_total_gb": round(st.ullTotalPhys / 2**30, 1),
                "ram_free_gb": round(st.ullAvailPhys / 2**30, 1),
                "ram_pct": int(st.dwMemoryLoad)}
    except Exception:
        return {}


def gpu_info():
    try:
        out = subprocess.run(
            ["nvidia-smi", "--query-gpu=name,memory.used,memory.total,utilization.gpu",
             "--format=csv,noheader,nounits"],
            capture_output=True, text=True, timeout=3,
            creationflags=subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0)
        line = (out.stdout or "").strip().splitlines()[0]
        name, used, total, util = [x.strip() for x in line.split(",", 3)]
        return {"gpu_name": name, "vram_used_mb": int(used),
                "vram_total_mb": int(total), "gpu_util": int(util)}
    except Exception:
        return {}


def tail(n=1800):
    try:
        with open(LOG, "rb") as f:
            f.seek(0, 2)
            size = f.tell()
            f.seek(max(0, size - n))
            return f.read().decode("utf-8", "replace")
    except OSError:
        return ""


def launch_cmd(model, ctx, opts):
    args = [STRATA, "launch", "--family", model.get("family", "qwen4-35b-a3b"), "--model", model["key"]]
    if model["path"]:
        args += ["--model-path", model["path"]]
    args += ["--context", str(ctx), "--data-dir", DATA, "--tune", "skip", "--access", "local",
             "--port", "8080", "--yes", "--no-tui", "--restart",
             "--kv", opts["kv"], "--mtp", opts["mtp"], "--vision", opts["vision"],
             "--parallel", opts["parallel"], "--effort", opts["effort"]]
    idle = IDLE_SECONDS.get(opts.get("idle", "off"), 0)
    if idle:
        args += ["--set", "idle-unload=%d" % idle]
    else:
        args += ["--set", "idle-unload=off"]
    return ["cmd", "/c"] + args


def run_start(model, ctx, opts):
    rc = -1
    try:
        os.makedirs(os.path.dirname(LOG), exist_ok=True)
        with open(LOG, "ab") as out:
            out.write(("\n=== start %s ctx=%s kv=%s mtp=%s vision=%s parallel=%s effort=%s idle=%s ===\n"
                       % (model["key"], ctx, opts["kv"], opts["mtp"], opts["vision"],
                          opts["parallel"], opts["effort"], opts.get("idle", "off"))).encode())
            out.flush()
            flags = subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0
            p = subprocess.Popen(launch_cmd(model, ctx, opts), stdout=out,
                                 stderr=subprocess.STDOUT, stdin=subprocess.DEVNULL,
                                 creationflags=flags)
            rc = p.wait()
    except Exception as e:  # noqa: BLE001
        try:
            with open(LOG, "ab") as out:
                out.write(("start failed: %r\n" % (e,)).encode())
        except OSError:
            pass
    with lock:
        state.update(starting=False, rc=rc)


def clean_opts(body):
    out = {}
    for key, (allowed, default) in ADV.items():
        raw = body.get(key)
        val = default if raw is None else str(raw)
        out[key] = val if val in allowed else default
    return out


def disk_g():
    try:
        u = shutil.disk_usage("G:\\")
        return {"free_gb": round(u.free / 2**30, 1),
                "used_gb": round(u.used / 2**30, 1),
                "total_gb": round(u.total / 2**30, 1),
                "pct": int(round(100.0 * u.used / u.total)) if u.total else 0}
    except OSError:
        return {}


def _gb(v):
    return ("%.1f" % float(v)).rstrip("0").rstrip(".")


def install_line(entry, folder=None):
    extra = (' --gguf-dir "%s"' % folder) if folder else ""
    return ('"%s" install --family %s --model %s%s --data-dir "%s" '
            "--vision no --mtp off --drafter off --yes --no-start"
            % (STRATA, entry["install_family"], entry["install_model"], extra, DATA))


def install_argv(entry, folder=None):
    args = ["cmd", "/c", STRATA, "install", "--family", entry["install_family"],
            "--model", entry["install_model"]]
    if folder:
        args += ["--gguf-dir", folder]
    return args + ["--data-dir", DATA, "--vision", "no",
                   "--mtp", "off", "--drafter", "off", "--yes", "--no-start"]


def hf_dir(entry):
    """The model folder of a catalog or MODELS entry that carries "hf"."""
    if entry.get("install_model"):
        return os.path.join(GSQ_DIR, entry["install_model"])
    return entry.get("path") or ""


def hf_installed(entry):
    """True once the entry's shard 1 file is on disk (the install's other files follow it)."""
    files = ((entry.get("hf") or {}).get("files") or [])
    first = next((f for f in files if f.get("role") == "shard1"), None)
    folder = hf_dir(entry)
    return bool(first and folder and os.path.isfile(os.path.join(folder, os.path.basename(first["path"]))))


def hf_plan(entry):
    """The download plan of an entry with "hf": one item per Hugging Face file (no network)."""
    hf = entry.get("hf") or {}
    folder = hf_dir(entry)
    plan = []
    for f in hf.get("files") or []:
        path = str(f.get("path") or "")
        name = os.path.basename(path)
        if f.get("role") == "shard2":
            local = os.path.join(GSQ_SHARED, name)
            link = os.path.join(folder, name)
        else:
            local = os.path.join(folder, name)
            link = None
        plan.append({"role": f.get("role"), "name": name, "path": path,
                     "url": "https://huggingface.co/%s/resolve/%s/%s"
                            % (hf.get("repo"), urllib.parse.quote(str(hf.get("revision") or "main")),
                               urllib.parse.quote(path)),
                     "local": local, "link": link, "size": int(f.get("size") or 0),
                     "sha256": str(f.get("sha256") or "")})
    return plan


def hf_sha256(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest()


def hf_note(out, name, pct):
    out.write(("downloading %s %d%%\n" % (name, pct)).encode())
    out.flush()


def hf_download_file(item, out):
    """One file with a range resume, then the pinned size and sha256 checked (raises on mismatch)."""
    dst, part = item["local"], item["local"] + ".part"
    size, sha = item["size"], item["sha256"]
    os.makedirs(os.path.dirname(dst), exist_ok=True)
    if (os.path.isfile(dst) and (not size or os.path.getsize(dst) == size)
            and (not sha or hf_sha256(dst) == sha)):
        hf_note(out, item["name"], 100)
        return
    pos = os.path.getsize(part) if os.path.isfile(part) else 0
    if size and pos > size:
        os.remove(part)
        pos = 0
    req = urllib.request.Request(item["url"])
    req.add_header("User-Agent", "BoDsAiPaNeL/1.0")
    if pos:
        req.add_header("Range", "bytes=%d-" % pos)
    try:
        resp = urllib.request.urlopen(req, timeout=60)
    except urllib.error.HTTPError as e:
        if e.code != 416 or not pos:
            raise
        os.remove(part)
        pos = 0
        req = urllib.request.Request(item["url"])
        req.add_header("User-Agent", "BoDsAiPaNeL/1.0")
        resp = urllib.request.urlopen(req, timeout=60)
    with resp:
        mode = "ab" if pos and getattr(resp, "status", 200) == 206 else "wb"
        if mode == "wb":
            pos = 0
        total = size or pos + int(resp.headers.get("Content-Length") or 0)
        last = -1
        with open(part, mode) as f:
            while True:
                chunk = resp.read(4 * 1024 * 1024)
                if not chunk:
                    break
                f.write(chunk)
                pos += len(chunk)
                pct = min(100, int(pos * 100 / total)) if total else 0
                if pct >= last + 2 or pct == 100:
                    hf_note(out, item["name"], pct)
                    last = pct
    got = os.path.getsize(part)
    if size and got != size:
        raise RuntimeError("%s is %d bytes, not the %d it should be" % (item["name"], got, size))
    if sha and hf_sha256(part) != sha:
        raise RuntimeError("%s failed its sha256 check" % item["name"])
    os.replace(part, dst)
    hf_note(out, item["name"], 100)


def hf_link(src, dst, out):
    """The shared n-gram table beside the build: a hardlink when the volume makes one, else a copy."""
    os.makedirs(os.path.dirname(dst), exist_ok=True)
    if os.path.isfile(dst):
        try:
            if os.path.samefile(src, dst):
                return
        except OSError:
            pass
        if os.path.getsize(dst) == os.path.getsize(src):
            return
        os.remove(dst)
    try:
        os.link(src, dst)
    except OSError:
        shutil.copyfile(src, dst)


def hf_download(entry, out):
    """Download every file of an "hf" entry and link the shared table into the build folder."""
    plan = hf_plan(entry)
    for item in plan:
        hf_download_file(item, out)
    for item in plan:
        if item.get("link"):
            hf_link(item["local"], item["link"], out)
    out.write(("downloaded %d file(s) for %s\n" % (len(plan), entry["build"])).encode())
    out.flush()


def find_catalog(family, build):
    for entry in CATALOG:
        if (family in (entry["install_family"], entry["family"], entry["variant"])
                and build in (entry["install_model"], entry["build"])):
            return entry
    return None


def install_tail(n=1500):
    try:
        with open(INSTALL_LOG, "rb") as f:
            f.seek(0, 2)
            size = f.tell()
            f.seek(max(0, size - n))
            return f.read().decode("utf-8", "replace")
    except OSError:
        return ""


def run_install(entry):
    rc = -1
    folder = hf_dir(entry) if entry.get("hf") else None
    try:
        os.makedirs(os.path.dirname(INSTALL_LOG), exist_ok=True)
        with open(INSTALL_LOG, "ab") as out:
            out.write(("\n=== install %s / %s at %s ===\n"
                       % (entry["family"], entry["build"],
                          time.strftime("%Y-%m-%d %H:%M:%S"))).encode())
            if entry.get("hf"):
                hf_download(entry, out)
            out.write((install_line(entry, folder) + "\n").encode())
            out.flush()
            flags = subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0
            p = subprocess.Popen(install_argv(entry, folder), stdout=out,
                                 stderr=subprocess.STDOUT,
                                 stdin=subprocess.DEVNULL, creationflags=flags)
            rc = p.wait()
    except Exception as e:  # noqa: BLE001
        try:
            with open(INSTALL_LOG, "ab") as out:
                out.write(("install failed: %r\n" % (e,)).encode())
        except OSError:
            pass
    with install_lock:
        install_state.update(installing=False, rc=rc)


def catalog_payload():
    """The static catalog plus this PC's fit.  No engine calls, no directory scans."""
    free = disk_g().get("free_gb") or 0.0
    mem = sys_mem()
    gpu = gpu_info()
    models = []
    for entry in CATALOG:
        disk_gb = round(entry["size_gb"]
                        * (GGUF_DISK_FACTOR if entry["format"] == "gguf" else 1.0), 1)
        installed = (entry["family"], entry["build"]) in INSTALLED_CATALOG
        if not installed and entry.get("hf"):
            installed = hf_installed(entry)
        if installed:
            fit = "installed"
            recommended = True
            reason = "installed - ready to run"
        else:
            if entry["ram_gb"] > RAM_FIT_LIMIT_GB:
                fit = "needs-ram"
            elif disk_gb > free:
                fit = "needs-disk"
            elif (entry["ram_gb"] > RAM_FIT_LIMIT_GB - 6
                  or (free and disk_gb > free * 0.9)):
                fit = "tight"
            else:
                fit = "ok"
            curated = CURATED_REASONS.get((entry["family"], entry["build"]))
            recommended = curated is not None and fit in ("ok", "tight")
            if curated is not None:
                reason = curated
            elif fit == "ok":
                reason = "Fits: %s GB on disk, ~%s GB RAM." % (_gb(disk_gb), _gb(entry["ram_gb"]))
            elif fit == "tight":
                reason = ("Tight fit: %s GB of %s GB free disk, ~%s GB RAM."
                          % (_gb(disk_gb), _gb(free), _gb(entry["ram_gb"])))
            elif fit == "needs-disk":
                reason = ("Needs %s GB more disk (%s GB total, %s GB free)."
                          % (_gb(disk_gb - free), _gb(disk_gb), _gb(free)))
            else:
                reason = ("Needs more RAM than %s GB (asks ~%s GB)."
                          % (_gb(RAM_FIT_LIMIT_GB), _gb(entry["ram_gb"])))
        item = dict(entry)
        item.update({"disk_gb": disk_gb, "fit": fit, "recommended": recommended,
                     "reason": reason, "installed": installed,
                     "install_cmd": install_line(entry, hf_dir(entry) if entry.get("hf") else None)})
        models.append(item)
    rank = {"installed": 0, "ok": 0, "tight": 0, "needs-disk": 1, "needs-ram": 2}
    models.sort(key=lambda m: (0 if m["recommended"] else 1,
                               rank.get(m["fit"], 3), m["size_gb"],
                               m["family"], m["build"]))
    counts = {}
    for entry in CATALOG:
        counts[entry["family"]] = counts.get(entry["family"], 0) + 1
    return {"ram_total_gb": mem.get("ram_total_gb") or 0.0,
            "vram_total_mb": gpu.get("vram_total_mb") or 0,
            "disk_free_gb": free, "ram_limit_gb": RAM_FIT_LIMIT_GB,
            "basalt_packs": BASALT_OFFERS, "basalt_link": BASALT_HF,
            "families": [{"name": k, "count": counts[k]} for k in sorted(counts)],
            "models": models}


def list_trunks():
    out = []
    try:
        for entry in os.scandir(MODELS_DIR):
            if not entry.is_dir():
                continue
            try:
                for f in os.scandir(entry.path):
                    if f.is_file() and f.name.startswith("trunk40") and f.name.endswith(".gguf"):
                        out.append({"name": f.name, "sub": entry.name, "size": f.stat().st_size})
            except OSError:
                continue
    except OSError:
        pass
    out.sort(key=lambda x: x["size"], reverse=True)
    return out


def load_hidden():
    try:
        with open(HIDDEN, "r", encoding="utf-8") as f:
            d = json.load(f)
        return [str(x) for x in d] if isinstance(d, list) else []
    except (OSError, ValueError):
        return []


def save_hidden(keys):
    try:
        os.makedirs(os.path.dirname(HIDDEN), exist_ok=True)
        tmp = HIDDEN + ".tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(list(keys), f, indent=1, ensure_ascii=True)
        os.replace(tmp, HIDDEN)
    except OSError:
        pass


def load_presets():
    try:
        with open(PRESETS, "r", encoding="utf-8") as f:
            d = json.load(f)
        return d if isinstance(d, dict) else {}
    except (OSError, ValueError):
        return {}


def save_presets(d):
    try:
        os.makedirs(os.path.dirname(PRESETS), exist_ok=True)
        tmp = PRESETS + ".tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(d, f, indent=1, ensure_ascii=True)
        os.replace(tmp, PRESETS)
        return True
    except OSError:
        return False


def opencode_status():
    try:
        with open(OPENCODE, "r", encoding="utf-8") as f:
            cfg = json.load(f)
    except (OSError, ValueError) as e:
        return {"ok": False, "provider_found": False, "models": [],
                "expected": EXPECTED_MODELS, "missing": list(EXPECTED_MODELS),
                "basalt_provider": False, "basalt_models": [], "error": str(e)}
    prov = cfg.get("provider") or {}
    strata = prov.get("strata") or {}
    basalt = prov.get("basalt") or {}
    ids = list((strata.get("models") or {}).keys())
    bids = list((basalt.get("models") or {}).keys())
    missing = [x for x in EXPECTED_MODELS if x not in ids]
    return {"ok": True, "provider_found": "strata" in prov, "models": ids,
            "basalt_provider": "basalt" in prov, "basalt_models": bids,
            "default_model": cfg.get("model"),
            "basalt_base_url": (basalt.get("options") or {}).get("baseURL"),
            "expected": EXPECTED_MODELS, "missing": missing}


def run_bench(prompt, max_tokens):
    url = backend_url()
    headers = _backend_headers()
    try:
        req = urllib.request.Request(url + "/v1/models", method="GET")
        for k, v in headers.items():
            req.add_header(k, v)
        with urllib.request.urlopen(req, timeout=4) as r:
            md = json.load(r)
        rows = md.get("data") or [{}]
        loaded = [m for m in rows if _model_state(m) == "loaded"]
        model = (loaded or rows or [{}])[0].get("id")
        if not model:
            return {"error": "engine returned no model"}, 502
    except Exception:  # noqa: BLE001
        return {"error": "engine-not-running"}, 503
    effort = "none" if load_settings().get("backend") == "basalt" else "off"
    payload = json.dumps({"model": model,
                          "messages": [{"role": "user", "content": prompt}],
                          "max_tokens": max_tokens, "temperature": 0.7,
                          "reasoning_effort": effort}).encode()
    req = urllib.request.Request(url + "/v1/chat/completions", data=payload, method="POST")
    req.add_header("Content-Type", "application/json")
    for k, v in headers.items():
        req.add_header(k, v)
    t0 = time.time()
    try:
        with urllib.request.urlopen(req, timeout=900) as r:
            resp = json.load(r)
    except urllib.error.HTTPError as e:
        return {"error": "engine HTTP %s" % e.code}, 502
    except Exception:  # noqa: BLE001
        return {"error": "engine-not-running"}, 503
    secs = max(1e-6, time.time() - t0)
    choice = (resp.get("choices") or [{}])[0]
    content = ((choice.get("message") or {}).get("content") or "")[:400]
    usage = resp.get("usage") or {}
    comp = usage.get("completion_tokens")
    ptok = usage.get("prompt_tokens")
    tps = round(comp / secs, 2) if isinstance(comp, (int, float)) else None
    return {"ok": True, "model_id": model, "content": content,
            "completion_tokens": comp, "prompt_tokens": ptok,
            "seconds": round(secs, 3), "tok_per_s": tps}, 200


def _wsl_path(path):
    path = str(path or "")
    if path.startswith("~/"):
        return '"$HOME"/' + shlex.quote(path[2:])
    return shlex.quote(path)


def wsl_run(cmd, timeout=20):
    try:
        flags = subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0
        return subprocess.run(["wsl.exe", "-e", "bash", "-lc", cmd],
                              capture_output=True, text=True, encoding="utf-8",
                              errors="replace", timeout=timeout,
                              creationflags=flags, stdin=subprocess.DEVNULL)
    except Exception:  # noqa: BLE001
        return None


def colab_log(text):
    try:
        os.makedirs(os.path.dirname(COLAB_LOG), exist_ok=True)
        with open(COLAB_LOG, "ab") as f:
            f.write(str(text).encode("utf-8", "replace"))
            f.flush()
    except OSError:
        pass


def colab_tail(n=1200):
    try:
        with open(COLAB_LOG, "rb") as f:
            f.seek(0, 2)
            size = f.tell()
            f.seek(max(0, size - max(2400, n * 2)))
            text = f.read().decode("utf-8", "replace")
        return text[-n:]
    except OSError:
        return ""


def colab_clone_cmd():
    repo = load_settings()["colab_repo"]
    return ("mkdir -p ~/colab-scripts && "
            "if [ ! -d ~/colab-scripts/tools-src/.git ]; then "
            "git clone --depth 1 --filter=blob:none --sparse "
            "https://github.com/alesha-pro/tools.git ~/colab-scripts/tools-src; "
            "fi && cd ~/colab-scripts/tools-src && "
            "git sparse-checkout set colab-g4-glm53 && "
            "ln -sfn ~/colab-scripts/tools-src/colab-g4-glm53 " + _wsl_path(repo))


def colab_commands():
    s = load_settings()
    repo = _wsl_path(s["colab_repo"])
    session = shlex.quote(str(s["colab_session"]))
    port = int(s["colab_port"])
    return {
        "install-cli": COLAB_INSTALL_CMD,
        "key": COLAB_KEY_CMD,
        "scripts": colab_clone_cmd(),
        "start": "cd %s && ./start.sh %s --ctx %d --bg"
                 % (repo, shlex.quote(str(s["colab_quant"])), int(s["colab_ctx"])),
        "tunnel": "cd %s && ./tunnel.sh %s %d --bg" % (repo, session, port),
        "stop": "cd %s && ./stop.sh --session %s --port %d" % (repo, session, port),
    }


def colab_setup_info():
    with colab_lock:
        busy = bool(colab_setup["busy"] or colab_state["installing"])
        step = colab_setup["step"]
        if step is None and colab_state["installing"]:
            step = "scripts"
        rc = colab_setup["rc"]
    return {"busy": busy, "step": step, "rc": rc, "tail": colab_tail()}


def colab_run_step(step, cmd, timeout):
    with colab_lock:
        colab_setup.update(busy=True, step=step)
    colab_log("\n=== setup %s at %s ===\n$ wsl %s\n"
              % (step, time.strftime("%Y-%m-%d %H:%M:%S"), cmd))
    rc = -1
    try:
        flags = subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0
        with open(COLAB_LOG, "ab") as out:
            p = subprocess.Popen(["wsl.exe", "-e", "bash", "-lc", cmd],
                                 stdout=out, stderr=subprocess.STDOUT,
                                 stdin=subprocess.DEVNULL, creationflags=flags)
            try:
                rc = p.wait(timeout=timeout)
            except subprocess.TimeoutExpired:
                p.kill()
                try:
                    p.wait(timeout=10)
                except Exception:  # noqa: BLE001
                    pass
                colab_log("%s timed out after %d s\n" % (step, timeout))
    except Exception as e:  # noqa: BLE001
        colab_log("%s failed: %r\n" % (step, e))
    colab_log("%s exited with code %d\n" % (step, rc))
    return rc


def colab_setup_finish(rc):
    t = colab_tail()
    with colab_lock:
        colab_setup.update(busy=False, rc=rc, tail=t)


def run_colab_install_cli():
    rc = colab_run_step("colab-cli", COLAB_INSTALL_CMD, 600)
    colab_log("colab CLI install finished with code %d\n" % rc)
    colab_setup_finish(rc)


def run_colab_setup():
    rc = -1
    try:
        env = colab_env()
        rc = colab_run_step("key", COLAB_KEY_CMD, 120)
        if rc == 0 and not env["repo"]:
            rc = colab_run_step("scripts", colab_clone_cmd(), 600)
        if rc == 0 and not env["colab_ok"]:
            rc = colab_run_step("colab-cli", COLAB_INSTALL_CMD, 600)
    finally:
        colab_log("setup finished with code %d\n" % rc)
        colab_setup_finish(rc)


def colab_cli_present():
    p = wsl_run(
        'C=$(command -v colab 2>/dev/null || true); '
        'if [ -z "$C" ] && [ -x "$HOME/.local/bin/colab" ]; then '
        'C="$HOME/.local/bin/colab"; fi; [ -n "$C" ]', timeout=2)
    return bool(p is not None and p.returncode == 0)


def colab_install_cli(dry_run):
    if dry_run:
        return {"commands": [COLAB_INSTALL_CMD]}, 200
    if colab_cli_present():
        return {"ok": True, "already": True}, 200
    with colab_lock:
        if colab_setup["busy"] or colab_state["installing"]:
            return {"error": "a setup or install is already running"}, 409
        colab_setup.update(busy=True, step="colab-cli", rc=None, tail="")
    threading.Thread(target=run_colab_install_cli, daemon=True).start()
    return {"accepted": True, "state": "colab-installing", "step": "colab-cli",
            "log": COLAB_LOG}, 202


def colab_key(dry_run):
    if dry_run:
        return {"commands": [COLAB_KEY_CMD]}, 200
    colab_log("\n=== key %s ===\n$ wsl %s\n"
              % (time.strftime("%Y-%m-%d %H:%M:%S"), COLAB_KEY_CMD))
    p = wsl_run(COLAB_KEY_CMD, timeout=120)
    if p is None:
        colab_log("key failed: no WSL response or timeout\n")
        return {"ok": False, "rc": -1, "tail": colab_tail()}, 200
    colab_log((p.stdout or "") + (p.stderr or ""))
    colab_log("key exited with code %d\n" % p.returncode)
    return {"ok": p.returncode == 0, "rc": p.returncode, "tail": colab_tail()}, 200


def colab_setup_start(dry_run):
    if dry_run:
        return {"commands": [COLAB_KEY_CMD, colab_clone_cmd(),
                             COLAB_INSTALL_CMD]}, 200
    with colab_lock:
        if colab_setup["busy"] or colab_state["installing"]:
            return {"error": "a setup or install is already running"}, 409
        colab_setup.update(busy=True, step="key", rc=None, tail="")
    threading.Thread(target=run_colab_setup, daemon=True).start()
    return {"accepted": True, "state": "colab-setup", "step": "key",
            "log": COLAB_LOG}, 202


def colab_env():
    out = {"wsl": False, "home": "", "colab": None, "colab_ok": False,
           "key": False, "repo": False, "git": False, "ssh": False}
    try:
        settings = load_settings()
        repo = settings.get("colab_repo") or DEFAULTS["colab_repo"]
        script = (
            'echo "HOME=$HOME"; '
            'C=$(command -v colab 2>/dev/null || true); '
            'if [ -z "$C" ] && [ -x "$HOME/.local/bin/colab" ]; then '
            'C="$HOME/.local/bin/colab"; fi; '
            'echo "COLAB=$C"; '
            'if [ -f "$HOME/.ssh/id_ed25519_colab" ]; then echo "KEY=1"; '
            'else echo "KEY=0"; fi; '
            'if command -v git >/dev/null 2>&1; then echo "GIT=1"; '
            'else echo "GIT=0"; fi; '
            'if command -v ssh >/dev/null 2>&1; then echo "SSH=1"; '
            'else echo "SSH=0"; fi; '
            'if [ -d ' + _wsl_path(repo) + ' ]; then echo "REPO=1"; '
            'else echo "REPO=0"; fi')
        p = wsl_run(script, timeout=20)
        if p is None or p.returncode != 0:
            return out
        vals = {}
        for line in (p.stdout or "").splitlines():
            k, sep, v = line.partition("=")
            if sep:
                vals[k.strip()] = v.strip()
        colab = vals.get("COLAB") or ""
        out.update({"wsl": True, "home": vals.get("HOME") or "",
                    "colab": colab or None, "colab_ok": bool(colab),
                    "key": vals.get("KEY") == "1", "repo": vals.get("REPO") == "1",
                    "git": vals.get("GIT") == "1", "ssh": vals.get("SSH") == "1"})
    except Exception:  # noqa: BLE001
        return {"wsl": False, "home": "", "colab": None, "colab_ok": False,
                "key": False, "repo": False, "git": False, "ssh": False}
    return out


def colab_status():
    try:
        settings = load_settings()
        base = settings["colab_base"]
        env = colab_env()
        connected = False
        model_id = None
        context = 0
        try:
            with urllib.request.urlopen(base.rstrip("/") + "/models", timeout=3) as r:
                data = json.load(r)
            m = (data.get("data") or [{}])[0] or {}
            model_id = m.get("id")
            if model_id:
                connected = True
                context = m.get("context_length") or settings["colab_ctx"]
        except Exception:  # noqa: BLE001
            connected = False
            model_id = None
        with colab_lock:
            starting = colab_state["starting"]
            name = colab_state["name"]
            rc = colab_state["rc"]
            installing = colab_state["installing"]
            tunnel = colab_state["tunnel"]
            tunnel_rc = colab_state["tunnel_rc"]
        setup = colab_setup_info()
        return {"connected": connected, "model_id": model_id, "context": context,
                "endpoint": base, "repo_ok": env["repo"], "colab_ok": env["colab_ok"],
                "installing": installing, "starting": starting, "name": name,
                "rc": rc, "tunnel": tunnel, "tunnel_rc": tunnel_rc,
                "busy": setup["busy"], "step": setup["step"], "setup": setup,
                "tail": colab_tail()}
    except Exception:  # noqa: BLE001
        return {"connected": False, "model_id": None, "context": 0,
                "endpoint": DEFAULTS["colab_base"], "repo_ok": False,
                "colab_ok": False, "installing": False, "starting": False,
                "name": None, "rc": None, "tunnel": False, "tunnel_rc": None,
                "busy": False, "step": None,
                "setup": {"busy": False, "step": None, "rc": None, "tail": ""},
                "tail": ""}


def run_colab_start(repo, quant, ctx):
    rc = -1
    cmd = "cd %s && ./start.sh %s --ctx %d --bg" % (_wsl_path(repo), quant, ctx)
    colab_log("\n=== start %s --ctx %s at %s ===\n$ wsl %s\n"
              % (quant, ctx, time.strftime("%Y-%m-%d %H:%M:%S"), cmd))
    try:
        flags = subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0
        with open(COLAB_LOG, "ab") as out:
            p = subprocess.Popen(["wsl.exe", "-e", "bash", "-lc", cmd],
                                 stdout=out, stderr=subprocess.STDOUT,
                                 stdin=subprocess.DEVNULL, creationflags=flags)
            rc = p.wait()
        colab_log("start exited with code %d\n" % rc)
    except Exception as e:  # noqa: BLE001
        colab_log("start failed: %r\n" % (e,))
    with colab_lock:
        colab_state.update(starting=False, rc=rc)


def run_colab_tunnel(repo, session, port):
    rc = -1
    cmd = "cd %s && ./tunnel.sh %s %d --bg" % (_wsl_path(repo), shlex.quote(str(session)), port)
    colab_log("\n=== tunnel %s %s at %s ===\n$ wsl %s\n"
              % (session, port, time.strftime("%Y-%m-%d %H:%M:%S"), cmd))
    try:
        flags = subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0
        with open(COLAB_LOG, "ab") as out:
            p = subprocess.Popen(["wsl.exe", "-e", "bash", "-lc", cmd],
                                 stdout=out, stderr=subprocess.STDOUT,
                                 stdin=subprocess.DEVNULL, creationflags=flags)
            rc = p.wait()
        colab_log("tunnel exited with code %d\n" % rc)
    except Exception as e:  # noqa: BLE001
        colab_log("tunnel failed: %r\n" % (e,))
    with colab_lock:
        colab_state.update(tunnel=False, tunnel_rc=rc)


def colab_clone(dry_run=False):
    cmd = colab_clone_cmd()
    if dry_run:
        return {"commands": [cmd]}, 200
    if colab_env()["repo"]:
        return {"ok": True, "already": True, "tail": colab_tail()}, 200
    with colab_lock:
        if colab_setup["busy"] or colab_state["installing"]:
            return {"error": "a setup or install is already running"}, 409
        colab_state["installing"] = True
        colab_setup.update(busy=True, step="scripts", rc=None, tail="")
    colab_log("\n=== clone %s ===\n$ wsl %s\n"
              % (time.strftime("%Y-%m-%d %H:%M:%S"), cmd))
    ok = False
    rc = -1
    try:
        p = wsl_run(cmd, timeout=600)
        if p is None:
            colab_log("clone failed: no WSL response or timeout\n")
        else:
            colab_log((p.stdout or "") + (p.stderr or ""))
            colab_log("clone exited with code %d\n" % p.returncode)
            rc = p.returncode
            ok = p.returncode == 0
    finally:
        with colab_lock:
            colab_state["installing"] = False
        colab_setup_finish(rc)
    return {"ok": ok, "rc": rc, "tail": colab_tail()}, 200


def colab_start(quant, ctx):
    settings = load_settings()
    if quant is None or str(quant) == "":
        quant = settings["colab_quant"]
    quant = str(quant)
    if quant not in ("2.51", "3.05", "4.05"):
        return {"error": "invalid quant"}, 400
    if ctx is None or str(ctx) == "":
        ctx = settings["colab_ctx"]
    try:
        ctx = int(ctx)
    except (TypeError, ValueError):
        return {"error": "invalid ctx"}, 400
    if ctx not in (131072, 262144):
        return {"error": "invalid ctx"}, 400
    env = colab_env()
    missing = []
    if not env["wsl"]:
        missing.append("wsl")
    if not env["colab_ok"]:
        missing.append("colab-cli")
    if not env["repo"]:
        missing.append("scripts")
    if missing:
        return {"error": "prerequisites", "missing": missing}, 409
    name = "glm53 %s %d" % (quant, ctx)
    with colab_lock:
        if colab_state["starting"]:
            return {"error": "a start is already running"}, 409
        colab_state.update(starting=True, name=name, rc=None)
    threading.Thread(target=run_colab_start, args=(settings["colab_repo"], quant, ctx),
                     daemon=True).start()
    return {"accepted": True, "quant": quant, "ctx": ctx, "name": name,
            "log": COLAB_LOG}, 202


def colab_tunnel():
    settings = load_settings()
    env = colab_env()
    missing = []
    if not env["wsl"]:
        missing.append("wsl")
    if not env["colab_ok"]:
        missing.append("colab")
    if not env["repo"]:
        missing.append("scripts")
    if not env["key"]:
        missing.append("key")
    if missing:
        return {"error": "prerequisites", "missing": missing}, 409
    with colab_lock:
        if colab_state["tunnel"]:
            return {"error": "a tunnel is already running"}, 409
        colab_state.update(tunnel=True, tunnel_rc=None)
    threading.Thread(target=run_colab_tunnel,
                     args=(settings["colab_repo"], settings["colab_session"],
                           int(settings["colab_port"])), daemon=True).start()
    return {"accepted": True, "session": settings["colab_session"],
            "port": int(settings["colab_port"])}, 202


def colab_stop():
    settings = load_settings()
    cmd = "cd %s && ./stop.sh --session %s --port %d" % (
        _wsl_path(settings["colab_repo"]),
        shlex.quote(str(settings["colab_session"])), int(settings["colab_port"]))
    colab_log("\n=== stop %s at %s ===\n$ wsl %s\n"
              % (settings["colab_session"], time.strftime("%Y-%m-%d %H:%M:%S"), cmd))
    p = wsl_run(cmd, timeout=180)
    if p is None:
        colab_log("stop failed: no WSL response or timeout\n")
        return {"ok": False, "rc": -1, "tail": colab_tail()}, 200
    colab_log((p.stdout or "") + (p.stderr or ""))
    colab_log("stop exited with code %d\n" % p.returncode)
    return {"ok": p.returncode == 0, "rc": p.returncode, "tail": colab_tail()}, 200


def colab_opencode():
    settings = load_settings()
    ctx = settings["colab_ctx"]
    cfg = {"provider": {"glm-cloud": {
        "npm": "@ai-sdk/openai-compatible",
        "name": "GLM Cloud",
        "options": {"baseURL": settings["colab_base"], "apiKey": "sk-local"},
        "models": {"glm-5.3-flash-uncensored": {
            "name": "GLM-5.3-Flash (Colab)",
            "tool_call": True,
            "reasoning": True,
            "limit": {"context": ctx, "output": 16384}}}}}}
    return {"json": json.dumps(cfg, indent=2), "baseURL": settings["colab_base"],
            "model": "glm-5.3-flash-uncensored", "context": ctx}


# --- Agent daemon bridge (G:\qwen\mcp\agentd.js on 127.0.0.1:8097) ----------
agentd_lock = threading.Lock()


class McpUnavailable(Exception):
    def __init__(self, code, detail=""):
        Exception.__init__(self, code)
        self.code = code
        self.detail = detail or ""


def mcp_enabled():
    return bool(load_settings().get("mcp_enabled", True))


def agentd_installed():
    return os.path.isfile(AGENTD_SCRIPT)


def agentd_health(timeout=3):
    try:
        req = urllib.request.Request(AGENTD + "/health", method="GET")
        req.add_header("Accept", "application/json")
        with urllib.request.urlopen(req, timeout=timeout) as r:
            data = json.loads(r.read().decode("utf-8", "replace"))
        return data if isinstance(data, dict) else {"ok": True}
    except Exception:  # noqa: BLE001
        return None


def agentd_launch(wait=12):
    if not agentd_installed():
        return None, "agentd-not-installed"
    try:
        wait = max(3, min(20, int(wait)))
    except (TypeError, ValueError):
        wait = 12
    with agentd_lock:
        h = agentd_health(2)
        if h is not None:
            return h, ""
        node = shutil.which("node") or "node"
        try:
            os.makedirs(LOGS_DIR, exist_ok=True)
            out = open(AGENTD_LOG, "ab")
        except OSError as e:
            return None, "log-open-failed: %s" % e
        try:
            flags = 0
            if os.name == "nt":
                flags = subprocess.DETACHED_PROCESS | subprocess.CREATE_NEW_PROCESS_GROUP
            p = subprocess.Popen([node, AGENTD_SCRIPT], cwd=AGENTD_DIR,
                                 stdout=out, stderr=subprocess.STDOUT,
                                 stdin=subprocess.DEVNULL, close_fds=True,
                                 creationflags=flags)
            try:
                out.write(("\n=== agentd start %s pid=%d ===\n"
                           % (time.strftime("%Y-%m-%d %H:%M:%S"), p.pid)).encode())
                out.flush()
            except OSError:
                pass
        except Exception as e:  # noqa: BLE001
            return None, "spawn-failed: %s" % e
        finally:
            try:
                out.close()
            except OSError:
                pass
        deadline = time.time() + wait
        while time.time() < deadline:
            h = agentd_health(1.5)
            if h is not None:
                return h, ""
            time.sleep(0.4)
        return None, "daemon-start-timeout"


def mcp_http(method, subpath, body=None, timeout=15):
    req = urllib.request.Request(AGENTD + subpath, data=body, method=method)
    req.add_header("Accept", "application/json")
    if body is not None:
        req.add_header("Content-Type", "application/json")
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            return r.status, r.read(), (r.headers.get("Content-Type") or "application/json")
    except urllib.error.HTTPError as e:
        try:
            data = e.read()
        except Exception:  # noqa: BLE001
            data = b'{"error":"daemon-error"}'
        ctype = (e.headers.get("Content-Type") if e.headers else None) or "application/json"
        return e.code, data, ctype
    except Exception as e:  # noqa: BLE001
        if not agentd_installed():
            raise McpUnavailable("agentd-not-installed")
        raise McpUnavailable("daemon-offline", str(e))


def tail_lines(path, n=200):
    try:
        n = max(1, min(2000, int(n)))
    except (TypeError, ValueError):
        n = 200
    try:
        with open(path, "rb") as f:
            f.seek(0, 2)
            size = f.tell()
            f.seek(max(0, size - 128 * 1024))
            text = f.read().decode("utf-8", "replace")
    except OSError:
        return None
    lines = text.splitlines()
    return "\n".join(lines[-n:]) if lines else ""


def mcp_logs_payload(n=200):
    files = []
    parts = []
    for path in (AGENTD_LOG, AGENTD_OC_LOG):
        text = tail_lines(path, n)
        files.append({"path": path, "exists": text is not None,
                      "lines": len(text.splitlines()) if text else 0})
        if text:
            parts.append("== " + path + " ==\n" + text)
    return {"logs": "\n\n".join(parts), "files": files}


# ---- MCP observability -----------------------------------------------------
# The stdio MCP server posts one event per connection/tool call.  Events are
# kept in a small in-memory ring for the panel and appended to JSONL on disk.
MCP_EVENT_LOG = os.path.join(LOGS_DIR, "mcp-events.jsonl")
MCP_EVENTS = []
MCP_EVENTS_MAX = 600
MCP_CONNS = {}
MCP_EVENTS_LOCK = threading.Lock()


def _mcp_str(value, maxlen):
    return str(value if value is not None else "")[:maxlen]


def mcp_event_add(body):
    now = time.time()
    ev = {
        "ts": now,
        "type": _mcp_str(body.get("type") or "event", 24).lower(),
        "caller": _mcp_str(body.get("caller") or "unknown", 40),
        "pid": body.get("pid") if isinstance(body.get("pid"), int) else None,
        "tool": _mcp_str(body.get("tool"), 80) or None,
        "ok": bool(body.get("ok", True)),
        "ms": max(0, min(3600000, int(body.get("ms") or 0))),
        "args": _mcp_str(body.get("args"), 700),
        "result": _mcp_str(body.get("result"), 1400),
        "error": _mcp_str(body.get("error"), 700) or None,
    }
    key = "%s|%s" % (ev["caller"], ev["pid"] if ev["pid"] is not None else "?")
    with MCP_EVENTS_LOCK:
        MCP_EVENTS.append(ev)
        if len(MCP_EVENTS) > MCP_EVENTS_MAX:
            del MCP_EVENTS[:len(MCP_EVENTS) - MCP_EVENTS_MAX]
        conn = MCP_CONNS.get(key)
        if conn is None:
            conn = {"key": key, "caller": ev["caller"], "pid": ev["pid"],
                    "started": now, "last_seen": now, "calls": 0, "errors": 0,
                    "last_tool": None, "last_ms": 0, "connected": True}
            MCP_CONNS[key] = conn
        conn["last_seen"] = now
        if ev["type"] == "connect":
            conn["connected"] = True
            conn["started"] = now
        elif ev["type"] == "disconnect":
            conn["connected"] = False
        elif ev["type"] == "call":
            conn["calls"] += 1
            if not ev["ok"]:
                conn["errors"] += 1
            conn["last_tool"] = ev["tool"]
            conn["last_ms"] = ev["ms"]
        if len(MCP_CONNS) > 40:
            for k in [k for k, c in MCP_CONNS.items() if now - c["last_seen"] > 86400]:
                MCP_CONNS.pop(k, None)
    try:
        if os.path.isfile(MCP_EVENT_LOG) and os.path.getsize(MCP_EVENT_LOG) > 5 * 1024 * 1024:
            os.replace(MCP_EVENT_LOG, MCP_EVENT_LOG + ".1")
    except OSError:
        pass
    try:
        with open(MCP_EVENT_LOG, "a", encoding="utf-8") as f:
            f.write(json.dumps(ev, ensure_ascii=False) + "\n")
    except OSError:
        pass
    return ev


def mcp_events_payload(limit=100):
    now = time.time()
    limit = max(1, min(500, int(limit or 100)))
    with MCP_EVENTS_LOCK:
        events = list(reversed(MCP_EVENTS[-limit:]))
        conns = []
        for c in MCP_CONNS.values():
            item = dict(c)
            item["idle_s"] = round(now - c["last_seen"], 1)
            item["active"] = bool(c.get("connected")) and (now - c["last_seen"] < 90)
            conns.append(item)
    conns.sort(key=lambda c: (not c["active"], -c["last_seen"]))
    return {"ok": True, "events": events, "connections": conns,
            "event_log": MCP_EVENT_LOG, "event_count": len(MCP_EVENTS)}


def mcp_policies_payload():
    home = os.path.expanduser("~")
    out = []
    md_files = [
        ("claude-md", "~/.claude/CLAUDE.md", os.path.join(home, ".claude", "CLAUDE.md")),
        ("codex-agents", "~/.codex/AGENTS.md", os.path.join(home, ".codex", "AGENTS.md")),
        ("antigravity-memory", "~/.gemini/config/memory.txt",
         os.path.join(home, ".gemini", "config", "memory.txt")),
        ("antigravity-mcp", "Antigravity MCP instructions",
         os.path.join(home, ".gemini", "antigravity", "mcp", "local-qwen-agents", "instructions.md")),
    ]
    for pid, label, path in md_files:
        try:
            with open(path, "rb") as f:
                text = f.read(256 * 1024).decode("utf-8", "replace")
        except OSError:
            text = None
        low = (text or "").lower()
        managed = bool(text) and ("strata" in low) and any(
            k in low for k in ("agentd", "delegation", "mcp"))
        out.append({"id": pid, "label": label, "path": path,
                    "exists": text is not None, "managed": managed,
                    "bytes": len(text) if text is not None else 0})
    hooks = [
        ("claude-hooks", "Claude hooks", os.path.join(home, ".claude", "settings.json")),
        ("codex-hooks", "Codex hooks", os.path.join(home, ".codex", "config.toml")),
    ]
    for pid, label, path in hooks:
        try:
            with open(path, "rb") as f:
                text = f.read(256 * 1024).decode("utf-8", "replace")
        except OSError:
            text = None
        low = (text or "").lower()
        present = bool(text) and (
            "delegation-reminder" in low or "edit-guard" in low
            or ("hook" in low and ("strata" in low or "agentd" in low or "local-qwen" in low)))
        out.append({"id": pid, "label": label, "path": path,
                    "exists": text is not None, "managed": present,
                    "bytes": len(text) if text is not None else 0})
    return {"policies": out,
            "note": "Read-only. The enforcement toggle only affects the edit-guard hook."}


PANEL = r"""<!doctype html>
<html lang="en" data-theme="dark">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>BoDsAiPaNeL</title>
<link rel="icon" href="data:image/svg+xml,%3Csvg xmlns='http://www.w3.org/2000/svg' viewBox='0 0 64 64'%3E%3Crect width='64' height='64' rx='14' fill='%23141821'/%3E%3Cpath d='M32 10 L54 21 L32 32 L10 21 Z' fill='%2393c5fd'/%3E%3Cpath d='M10 27 L32 38 L54 27 L54 33 L32 44 L10 33 Z' fill='%2338bdf8'/%3E%3Cpath d='M10 40 L32 51 L54 40 L54 47 L32 58 L10 47 Z' fill='%232563eb'/%3E%3C/svg%3E">
<style>
  :root{
    --bg:#070a0f; --card:#0f141c; --card2:#151b26; --ink:#eef2f8; --muted:#8d97a8;
    --line:rgba(255,255,255,.075); --pri:#6366f1; --pri2:#22d3ee; --pri-ink:#fff;
    --ok:#34d399; --warn:#fbbf24; --bar:rgba(255,255,255,.08); --accent:#22d3ee;
    --glow:rgba(99,102,241,.35); --ring:rgba(99,102,241,.55);
  }
  [data-theme="light"]{
    --bg:#eef1f6; --card:#ffffff; --card2:#f6f8fc; --ink:#121722; --muted:#5f6a7d;
    --line:rgba(15,23,42,.10); --pri:#4f46e5; --pri2:#0891b2; --accent:#0891b2;
    --bar:rgba(15,23,42,.08); --glow:rgba(79,70,229,.22); --ring:rgba(79,70,229,.45);
  }
  *{box-sizing:border-box}
  ::selection{background:rgba(99,102,241,.35)}
  html{scrollbar-color:rgba(255,255,255,.16) transparent}
  ::-webkit-scrollbar{width:10px;height:10px}
  ::-webkit-scrollbar-thumb{background:rgba(255,255,255,.14);border-radius:8px;border:2px solid transparent;background-clip:content-box}
  ::-webkit-scrollbar-track{background:transparent}
  body{margin:0;padding-left:88px;min-height:100vh;color:var(--ink);
       font:14px/1.5 "Segoe UI Variable","Segoe UI",system-ui,sans-serif;
       background:
         radial-gradient(1100px 600px at 85% -10%, rgba(34,211,238,.10), transparent 55%),
         radial-gradient(900px 520px at -8% 105%, rgba(99,102,241,.14), transparent 60%),
         var(--bg);
       background-attachment:fixed;background-repeat:no-repeat;}
  body::before{content:"";position:fixed;inset:0;pointer-events:none;z-index:0;opacity:.035;
       background-image:url("data:image/svg+xml,%3Csvg xmlns='http://www.w3.org/2000/svg' width='160' height='160'%3E%3Cfilter id='n'%3E%3CfeTurbulence type='fractalNoise' baseFrequency='.9' numOctaves='2' stitchTiles='stitch'/%3E%3C/filter%3E%3Crect width='160' height='160' filter='url(%23n)'/%3E%3C/svg%3E");
       background-size:160px 160px;}
  body::after{content:"";position:fixed;right:-120px;bottom:-90px;width:640px;height:640px;pointer-events:none;
       z-index:0;opacity:.045;
       background:url("data:image/svg+xml,%3Csvg xmlns='http://www.w3.org/2000/svg' viewBox='0 0 256 256'%3E%3Cpath d='M128 34 L214 78 L128 122 L42 78 Z' fill='%2338bdf8'/%3E%3Cpath d='M42 100 L128 144 L214 100 L214 118 L128 162 L42 118 Z' fill='%236366f1'/%3E%3Cpath d='M42 144 L128 188 L214 144 L214 166 L128 210 L42 166 Z' fill='%231e40af'/%3E%3C/svg%3E") center/contain no-repeat;}
  .rail{position:fixed;inset:0 auto 0 0;width:88px;display:flex;flex-direction:column;align-items:center;
        gap:6px;padding:16px 8px 14px;z-index:30;border-right:1px solid var(--line);
        background:linear-gradient(180deg,rgba(16,21,30,.92),rgba(8,11,16,.96));backdrop-filter:blur(14px)}
  [data-theme="light"] .rail{background:linear-gradient(180deg,rgba(255,255,255,.94),rgba(244,246,250,.97))}
  .rail-logo svg{width:42px;height:42px;display:block;filter:drop-shadow(0 4px 14px rgba(99,102,241,.35))}
  .rail-nav{display:flex;flex-direction:column;gap:6px;width:100%;margin-top:18px}
  .rail-btn{display:flex;flex-direction:column;align-items:center;gap:5px;padding:11px 4px;width:100%;
            border:1px solid transparent;border-radius:13px;background:transparent;color:var(--muted);
            cursor:pointer;font:inherit;font-size:10.5px;font-weight:600;letter-spacing:.2px;transition:.16s}
  .rail-btn svg{width:22px;height:22px}
  .rail-btn:hover{background:rgba(255,255,255,.05);color:var(--ink)}
  .rail-btn[aria-selected="true"]{color:#fff;
            background:linear-gradient(180deg,rgba(99,102,241,.32),rgba(34,211,238,.10));
            border-color:rgba(99,102,241,.45);
            box-shadow:0 6px 24px var(--glow),inset 0 1px 0 rgba(255,255,255,.12)}
  [data-theme="light"] .rail-btn[aria-selected="true"]{color:#312e81}
  .rail-bottom{margin-top:auto}
  header{display:flex;align-items:center;gap:14px;padding:16px 30px;position:sticky;top:0;z-index:20;
         border-bottom:1px solid var(--line);background:color-mix(in srgb,var(--bg) 72%,transparent);
         backdrop-filter:blur(14px)}
  .brand{display:flex;align-items:center;gap:12px}
  h1{font-size:19px;margin:0;font-weight:700;letter-spacing:.2px;
     background:linear-gradient(90deg,#ffffff,#b6c2d9);-webkit-background-clip:text;background-clip:text;color:transparent}
  [data-theme="light"] h1{background:linear-gradient(90deg,#0f172a,#3b4a66);-webkit-background-clip:text;background-clip:text;color:transparent}
  .sub{display:block;font-size:10.5px;color:var(--muted);letter-spacing:1.4px;text-transform:uppercase;margin-top:2px}
  .spacer{flex:1}
  .pill{display:inline-flex;align-items:center;gap:8px;padding:7px 14px;border:1px solid var(--line);
        border-radius:999px;font-size:12px;color:var(--muted);background:var(--card2)}
  .dot{width:8px;height:8px;border-radius:50%;background:#6b7280}
  .dot.on{background:var(--ok);box-shadow:0 0 10px rgba(52,211,153,.8)}
  .dot.busy{background:var(--warn);animation:pulse 1.1s infinite}
  @keyframes pulse{50%{opacity:.3}}
  .iconbtn{width:38px;height:38px;border-radius:12px;border:1px solid var(--line);background:var(--card2);
           color:var(--ink);cursor:pointer;font-size:16px;transition:.15s}
  .iconbtn:hover{border-color:rgba(99,102,241,.5);box-shadow:0 0 18px var(--glow)}
  main{max-width:1120px;margin:26px auto 80px;padding:0 26px;position:relative;z-index:1;animation:fade .25s ease}
  @keyframes fade{from{opacity:0;transform:translateY(4px)}to{opacity:1;transform:none}}
  .grid{display:grid;grid-template-columns:1fr 340px;gap:18px;align-items:start}
  @media(max-width:900px){
    body{padding-left:0;padding-bottom:78px}
    .rail{inset:auto 0 0 0;width:auto;height:66px;flex-direction:row;justify-content:center;padding:6px;
          border-right:0;border-top:1px solid var(--line)}
    .rail-logo{display:none}
    .rail-nav{flex-direction:row;margin:0;width:auto;gap:6px}
    .rail-btn{width:88px;flex-direction:row;justify-content:center;padding:9px 6px}
    .rail-bottom{margin:0 0 0 8px}
    main{padding:0 16px 30px}
    .grid{grid-template-columns:1fr}
  }
  .card{position:relative;border:1px solid var(--line);border-radius:18px;padding:18px;
        background:linear-gradient(180deg,var(--card),color-mix(in srgb,var(--card) 84%,#000 16%));
        box-shadow:0 1px 0 rgba(255,255,255,.045) inset,0 14px 40px rgba(0,0,0,.22)}
  [data-theme="light"] .card{background:linear-gradient(180deg,#ffffff,#f8fafd);
        box-shadow:0 1px 0 #ffffff inset,0 12px 30px rgba(15,23,42,.06)}
  .cardhead{display:flex;justify-content:space-between;align-items:center;gap:10px;font-size:11px;
            font-weight:700;letter-spacing:1.1px;text-transform:uppercase;color:var(--muted);margin-bottom:14px}
  .models{display:flex;flex-direction:column;gap:10px}
  .mcard{display:flex;align-items:center;gap:13px;text-align:left;padding:14px;border-radius:14px;
         border:1px solid var(--line);background:var(--card2);color:var(--ink);cursor:pointer;
         font:inherit;transition:border-color .16s,transform .16s,box-shadow .16s}
  .mcard:hover{border-color:rgba(99,102,241,.45);transform:translateY(-1px)}
  .mcard.sel{border-color:var(--ring);box-shadow:0 0 0 1px var(--ring) inset,0 10px 30px var(--glow)}
  .radio{width:18px;height:18px;border-radius:50%;border:2px solid var(--line);flex:0 0 auto;position:relative;transition:.15s}
  .mcard.sel .radio{border-color:var(--pri)}
  .mcard.sel .radio:after{content:"";position:absolute;inset:3px;border-radius:50%;
        background:linear-gradient(135deg,var(--pri),var(--pri2));box-shadow:0 0 10px var(--glow)}
  .mbody{display:flex;flex-direction:column;gap:2px;min-width:0}
  .mname{font-weight:650;font-size:14.5px}
  .mmeta{font-size:12px;color:var(--muted)}
  .mtag{margin-left:auto;font-size:10px;font-weight:800;letter-spacing:.6px;text-transform:uppercase;
        color:#04140c;background:linear-gradient(135deg,#34d399,#22d3ee);padding:4px 9px;border-radius:999px}
  .seg{display:flex;flex-wrap:wrap;gap:8px}
  .seg button{padding:8px 15px;border-radius:11px;border:1px solid var(--line);background:var(--card2);
              color:var(--muted);cursor:pointer;font:inherit;font-weight:650;font-size:12.5px;transition:.14s}
  .seg button:hover{border-color:rgba(99,102,241,.4);color:var(--ink)}
  .seg button[aria-pressed="true"]{background:linear-gradient(135deg,var(--pri),#7c3aed);border-color:transparent;color:#fff;
              box-shadow:0 6px 20px var(--glow)}
  .est{display:flex;gap:8px;flex-wrap:wrap;align-items:center;margin-top:14px}
  .echip{display:flex;flex-direction:column;gap:1px;background:var(--card2);border:1px solid var(--line);
         border-radius:12px;padding:8px 13px;min-width:100px}
  .echip span{font-size:10px;text-transform:uppercase;letter-spacing:.7px;color:var(--muted)}
  .echip b{font-size:14px}
  .efit{font-size:10px;font-weight:800;text-transform:uppercase;letter-spacing:.6px;padding:6px 11px;
        border-radius:999px;margin-left:auto;border:1px solid transparent}
  .efit[data-s="ok"]{background:rgba(52,211,153,.15);color:var(--ok);border-color:rgba(52,211,153,.35)}
  .efit[data-s="tight"]{background:rgba(251,191,36,.15);color:var(--warn);border-color:rgba(251,191,36,.35)}
  .efit[data-s="over"]{background:rgba(239,68,68,.16);color:#f87171;border-color:rgba(239,68,68,.35)}
  .estnote{font-size:11.5px;color:var(--muted);margin:8px 0 0}
  .actions{display:flex;align-items:center;gap:10px;margin-top:16px;flex-wrap:wrap}
  button.btn{font:inherit;font-weight:650;padding:10px 20px;border-radius:12px;border:1px solid var(--line);
             background:var(--card2);color:var(--ink);cursor:pointer;transition:.15s}
  button.btn:hover{border-color:rgba(99,102,241,.45)}
  button.btn.primary{background:linear-gradient(135deg,var(--pri),#7c3aed);border-color:transparent;color:#fff;
             box-shadow:0 8px 24px var(--glow)}
  button.btn.primary:hover{filter:brightness(1.08)}
  button.btn:disabled{opacity:.45;cursor:default;box-shadow:none;filter:none}
  button.btn.warn{color:var(--warn);border-color:rgba(251,191,36,.45)}
  button.btn.warn:hover{border-color:var(--warn)}
  .status{font-size:13px;color:var(--muted);flex:1 1 240px;min-width:200px}
  .status b{color:var(--ink)}
  details{margin-top:14px;border-top:1px solid var(--line);padding-top:12px}
  summary{cursor:pointer;color:var(--muted);font-size:12.5px;user-select:none}
  summary:hover{color:var(--ink)}
  pre{white-space:pre-wrap;word-break:break-word;font:11.5px/1.5 Consolas,monospace;background:var(--bg);
      border:1px solid var(--line);border-radius:12px;padding:11px;max-height:220px;overflow:auto;margin:8px 0 0}
  .bar{height:10px;border-radius:8px;background:var(--bar);overflow:hidden;margin:8px 0 12px}
  .bar>div{height:100%;width:0;background:linear-gradient(90deg,var(--pri),var(--pri2));
           transition:width .5s cubic-bezier(.2,.7,.3,1)}
  .kv{display:grid;grid-template-columns:minmax(84px,max-content) minmax(0,1fr);gap:4px 12px;font-size:13px;color:var(--muted);align-items:start}
  .kv b{color:var(--ink);font-weight:650;font-variant-numeric:tabular-nums;min-width:0;overflow-wrap:anywhere;text-align:right}
  code{background:var(--bg);border:1px solid var(--line);padding:1px 6px;border-radius:7px;font-size:12px}
  a{color:var(--accent)}
  .hint{color:var(--muted);font-size:12.5px;line-height:1.65}
  .hint b{color:var(--ink)}
  .badge{font-size:10px;font-weight:800;text-transform:uppercase;letter-spacing:.6px;padding:5px 11px;
         border-radius:999px;border:1px solid var(--line);background:var(--card2);color:var(--muted)}
  .badge[data-s="generating"]{color:var(--ok);border-color:rgba(52,211,153,.45)}
  .badge[data-s="reading"]{color:#60a5fa;border-color:rgba(96,165,250,.45)}
  .badge[data-s="queued"],.badge[data-s="unloaded"]{color:var(--warn);border-color:rgba(251,191,36,.45)}
  .badge[data-s="ok"]{color:var(--ok);border-color:rgba(52,211,153,.45)}
  .badge[data-s="bad"]{color:#f87171;border-color:rgba(239,68,68,.45)}
  .badge[data-s="warn"]{color:var(--warn);border-color:rgba(251,191,36,.45)}
  .monstate{display:flex;justify-content:space-between;gap:14px;flex-wrap:wrap;font-size:13.5px;margin-bottom:10px}
  .big{display:flex;align-items:baseline;gap:6px;margin:6px 0 10px}
  .big b{font-size:40px;line-height:1;font-weight:750;font-variant-numeric:tabular-nums;
         background:linear-gradient(135deg,#ffffff,var(--pri2));-webkit-background-clip:text;background-clip:text;color:transparent}
  [data-theme="light"] .big b{background:linear-gradient(135deg,#0f172a,var(--pri));-webkit-background-clip:text;background-clip:text;color:transparent}
  .big span{color:var(--muted);font-size:12px}
  .spark{width:100%;height:52px;margin-top:10px;display:block}
  .spark polyline{fill:none;stroke:var(--pri2);stroke-width:2;vector-effect:non-scaling-stroke;
                  filter:drop-shadow(0 0 6px rgba(34,211,238,.5))}
  .tablewrap{overflow:auto}
  .tbl{width:100%;border-collapse:collapse;font-size:12.5px}
  .tbl th,.tbl td{padding:8px;border-bottom:1px solid var(--line);text-align:left;white-space:nowrap}
  .tbl th{color:var(--muted);font-size:10px;text-transform:uppercase;letter-spacing:.8px;font-weight:700}
  .tbl .n{text-align:right;font-variant-numeric:tabular-nums}
  .tbl tbody tr:hover{background:rgba(255,255,255,.03)}
  .tbl tbody tr.sel{background:rgba(99,102,241,.16)}
  .tbl tr:last-child td{border-bottom:0}
  iframe{width:100%;height:680px;border:1px solid var(--line);border-radius:14px;background:#fff}
  .monmsg{color:var(--muted);font-size:13px}
  .muted{color:var(--muted)}
  input[type=number],input[type=text],select,textarea{background:var(--card2);border:1px solid var(--line);
    color:var(--ink);border-radius:11px;padding:8px 11px;font:inherit;font-size:13px;transition:.14s}
  input:focus,select:focus,textarea:focus{outline:none;border-color:var(--ring);box-shadow:0 0 0 3px rgba(99,102,241,.18)}
  textarea{width:100%;resize:vertical;min-height:62px;line-height:1.5}
  select{cursor:pointer}
  .fld{display:flex;flex-direction:column;gap:5px;font-size:10.5px;text-transform:uppercase;
       letter-spacing:.7px;color:var(--muted)}
  .presetbar{display:flex;gap:6px;align-items:center;flex-wrap:wrap}
  .cardhead .btn{padding:5px 10px;font-size:11.5px;font-weight:650;text-transform:none}
  .cardhead select{text-transform:none;font-weight:600}
  .advgrid{display:grid;grid-template-columns:repeat(auto-fit,minmax(120px,1fr));gap:10px;margin-top:12px}
  .trow{display:flex;align-items:center;gap:10px;padding:9px 0;border-bottom:1px solid var(--line)}
  .trow:last-child{border-bottom:0}
  .tname{flex:1;min-width:0;font-size:12.5px;word-break:break-word}
  .tsize{font-size:12px;color:var(--muted);font-variant-numeric:tabular-nums}
  .chatwrap{display:flex;flex-direction:column;gap:14px}
  .chathead{display:flex;align-items:center;gap:10px;flex-wrap:wrap;font-size:12.5px;color:var(--muted)}
  .chathead b{color:var(--ink);font-weight:650}
  .chatlog{display:flex;flex-direction:column;gap:12px;overflow-y:auto;max-height:60vh;
           min-height:180px;padding:6px 4px}
  .msg{max-width:82%;padding:12px 15px;border-radius:16px;border:1px solid var(--line);
       white-space:pre-wrap;word-break:break-word;font-size:14px;line-height:1.55;
       box-shadow:0 6px 18px rgba(0,0,0,.15)}
  .msg.user{align-self:flex-end;border-color:transparent;color:#fff;
            background:linear-gradient(135deg,var(--pri),#7c3aed);border-bottom-right-radius:5px}
  .msg.assistant{align-self:flex-start;background:var(--card2);border-bottom-left-radius:5px}
  .msg .role,.think .role{display:block;font-size:10px;text-transform:uppercase;letter-spacing:.7px;
                          font-weight:800;opacity:.6;margin-bottom:5px}
  .think{align-self:flex-start;max-width:82%;background:var(--bg);border:1px solid var(--line);
         border-left:3px solid rgba(99,102,241,.6);border-radius:12px;padding:10px 13px;color:var(--muted);
         font-size:12.5px;font-style:italic;white-space:pre-wrap;word-break:break-word;line-height:1.5}
  .think .role{font-style:normal}
  .chatempty{align-self:center;margin:auto;color:var(--muted);font-size:14px;text-align:center;padding:44px 0}
  .composer{display:flex;flex-direction:column;gap:10px}
  .composer textarea{min-height:56px}
  .chatbar{display:flex;align-items:center;gap:10px;flex-wrap:wrap}
  @media(max-width:640px){.rail-btn{width:64px;font-size:0}.rail-btn svg{width:24px;height:24px}.rail-btn span{display:none}}
  .badge.rec{color:var(--accent);border-color:color-mix(in srgb,var(--accent) 45%,transparent)}
  .catcard{padding:14px}
  .cathead{display:flex;align-items:center;gap:8px;flex-wrap:wrap;margin-bottom:4px}
</style>
</head>
<body>
<aside class="rail">
  <div class="rail-logo" title="BoDsAiPaNeL">
    <svg viewBox="0 0 64 64" aria-hidden="true">
      <rect width="64" height="64" rx="15" fill="#0f1520"/>
      <path d="M32 10 L54 21 L32 32 L10 21 Z" fill="#93c5fd"/>
      <path d="M10 27 L32 38 L54 27 L54 33 L32 44 L10 33 Z" fill="#38bdf8"/>
      <path d="M10 40 L32 51 L54 40 L54 47 L32 58 L10 47 Z" fill="#6366f1"/>
    </svg>
  </div>
  <nav class="rail-nav" role="tablist" aria-label="Views">
    <button class="tab rail-btn" role="tab" data-tab="models" aria-selected="true">
      <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.7" stroke-linejoin="round"><rect x="3" y="3" width="8" height="8" rx="2"/><rect x="13" y="3" width="8" height="8" rx="2"/><rect x="3" y="13" width="8" height="8" rx="2"/><rect x="13" y="13" width="8" height="8" rx="2"/></svg>
      <span>Models</span>
    </button>
    <button class="tab rail-btn" role="tab" data-tab="colab" aria-selected="false">
      <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.7" stroke-linecap="round" stroke-linejoin="round"><path d="M17.5 19a4.5 4.5 0 0 0 .4-9A6.5 6.5 0 0 0 5.2 12.5 3.8 3.8 0 0 0 6 20h11.5Z"/></svg>
      <span>GLM Cloud</span>
    </button>
    <button class="tab rail-btn" role="tab" data-tab="getmore" aria-selected="false">
      <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.7" stroke-linecap="round" stroke-linejoin="round"><path d="M3 13v8h18v-8"/><path d="M12 3v10"/><path d="m8 9 4 4 4-4"/></svg>
      <span>Get more</span>
    </button>
    <button class="tab rail-btn" role="tab" data-tab="chat" aria-selected="false">
      <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.7" stroke-linejoin="round"><path d="M21 11.5a8.4 8.4 0 0 1-8.5 8.3H6l-3 2.2V11.5A8.4 8.4 0 0 1 11.5 3 8.4 8.4 0 0 1 21 11.5Z"/></svg>
      <span>Chat</span>
    </button>
    <button class="tab rail-btn" role="tab" data-tab="agents" aria-selected="false">
      <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.7" stroke-linecap="round" stroke-linejoin="round"><rect x="4" y="8" width="16" height="11" rx="3"/><path d="M12 4v4"/><circle cx="9" cy="13" r="1"/><circle cx="15" cy="13" r="1"/><path d="M9 16h6"/><path d="m19 3 .6 1.6L21 5l-1.4.6L19 7l-.6-1.4L17 5l1.4-.4Z"/></svg>
      <span>Agents</span>
    </button>
    <button class="tab rail-btn" role="tab" data-tab="mcp" aria-selected="false">
      <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.7" stroke-linecap="round" stroke-linejoin="round"><path d="M8 3v4"/><path d="M16 3v4"/><rect x="5" y="7" width="14" height="8" rx="3"/><path d="M12 15v6"/><path d="m8 21 4-4 4 4"/></svg>
      <span>MCP</span>
    </button>
    <button class="tab rail-btn" role="tab" data-tab="monitor" aria-selected="false">
      <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.7" stroke-linecap="round" stroke-linejoin="round"><path d="M3 12h4l3-8 4 16 3-8h4"/></svg>
      <span>Monitor</span>
    </button>
    <button class="tab rail-btn" role="tab" data-tab="settings" aria-selected="false">
      <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.7" stroke-linecap="round" stroke-linejoin="round"><circle cx="12" cy="12" r="3"/><path d="M19.4 15a1.65 1.65 0 0 0 .33 1.82l.06.06a2 2 0 1 1-2.83 2.83l-.06-.06a1.65 1.65 0 0 0-1.82-.33 1.65 1.65 0 0 0-1 1.51V21a2 2 0 1 1-4 0v-.09A1.65 1.65 0 0 0 9 19.4a1.65 1.65 0 0 0-1.82.33l-.06.06a2 2 0 1 1-2.83-2.83l.06-.06A1.65 1.65 0 0 0 4.6 15a1.65 1.65 0 0 0-1.51-1H3a2 2 0 1 1 0-4h.09A1.65 1.65 0 0 0 4.6 9a1.65 1.65 0 0 0-.33-1.82l-.06-.06a2 2 0 1 1 2.83-2.83l.06.06A1.65 1.65 0 0 0 9 4.6h.09A1.65 1.65 0 0 0 10.6 3V3a2 2 0 1 1 4 0v.09A1.65 1.65 0 0 0 15 4.6a1.65 1.65 0 0 0 1.82-.33l.06-.06a2 2 0 1 1 2.83 2.83l-.06.06A1.65 1.65 0 0 0 19.4 9v.09A1.65 1.65 0 0 0 21 10.6h.09a2 2 0 1 1 0 4H21a1.65 1.65 0 0 0-1.6 1.4Z"/></svg>
      <span>Settings</span>
    </button>
  </nav>
  <div class="rail-bottom">
    <button class="iconbtn" id="theme" title="Light / dark" aria-label="Light / dark">&#9681;</button>
  </div>
</aside>
<header>
  <div class="brand">
    <div><h1>BoDsAiPaNeL</h1><span class="sub">local model control</span></div>
  </div>
  <span class="spacer"></span>
  <span class="pill"><i class="dot" id="dot"></i><span id="pilltext">checking</span></span>
</header>
<main>

  <section id="view-models">
    <div class="card" id="crashbanner" hidden style="border-color:rgba(251,146,60,.5);margin-bottom:16px">
      <div class="cardhead"><span>Engine stopped</span></div>
      <div class="actions" style="margin-top:0">
        <span class="status" id="crashinfo"></span>
        <button class="btn primary" id="crash-restart" type="button">Restart</button>
      </div>
    </div>
    <div class="card" id="backendbar" style="margin-bottom:16px">
      <div class="cardhead" style="margin-bottom:10px"><span>Backend</span><span class="badge" id="backend-badge" data-s="ok">basalt</span></div>
      <div class="seg" id="backend-seg">
        <button type="button" data-backend="basalt" aria-pressed="true">Basalt (default)</button>
        <button type="button" data-backend="strata" aria-pressed="false">Strata (fallback)</button>
      </div>
      <p class="estnote" id="backend-strata-note" hidden>Strata fallback has no installed models.</p>
      <p class="estnote" id="backend-note">Basalt is the default backend: Blackwell-only, runs a .basalt pack. Strata stays available as the fallback.</p>
    </div>
    <div class="grid">
      <div class="card" id="strata-card">
        <div class="cardhead">
          <span>Model <span id="modelcount" class="muted" style="font-weight:400;text-transform:none"></span> <button class="btn" id="restore-models" type="button" hidden>Restore deleted</button></span>
          <span class="presetbar">
            <select id="preset-sel" title="Saved presets"></select>
            <button class="btn" id="preset-apply" type="button">Apply</button>
            <button class="btn" id="preset-save" type="button">Save current</button>
            <button class="btn" id="preset-del" type="button">Delete</button>
          </span>
        </div>
        <div class="models" id="models"></div>
        <div class="cardhead" style="margin-top:20px"><span>Context window</span><span id="ctxmax"></span></div>
        <div class="seg" id="ctx"></div>
        <div class="est">
          <div class="echip"><span>RAM est.</span><b id="est-ram">&ndash;</b></div>
          <div class="echip"><span>VRAM est.</span><b id="est-vram">&ndash;</b></div>
          <div class="echip"><span>Context</span><b id="est-ctx">&ndash;</b></div>
          <span class="efit" id="est-fit" data-s="ok">&ndash;</span>
        </div>
        <p class="estnote">Estimates only - experts and KV stream, so real use moves a few GB.</p>
        <div class="actions">
          <button class="btn primary" id="start">Start model</button>
          <button class="btn" id="stop">Stop</button>
          <button class="btn" id="delete-model" type="button" style="border-color:rgba(239,68,68,.45);color:#f87171" title="Delete this model's files from disk">Delete files</button>
          <span class="status" id="status">Checking&hellip;</span>
        </div>
        <details id="advanced">
          <summary>Advanced start options</summary>
          <div class="advgrid">
            <label class="fld">KV<select id="adv-kv"><option value="int8">int8</option><option value="q4_0">q4_0</option></select></label>
            <label class="fld">MTP<select id="adv-mtp"><option value="off">off</option><option value="on">on</option></select></label>
            <label class="fld">Vision<select id="adv-vision"><option value="off">off</option><option value="on">on</option></select></label>
            <label class="fld">Parallel<select id="adv-parallel"><option value="1">1</option><option value="2">2</option><option value="4">4</option></select></label>
            <label class="fld">Effort<select id="adv-effort"><option value="off">off</option><option value="low">low</option><option value="high">high</option><option value="xhigh">xhigh</option></select></label>
            <label class="fld">Idle unload<select id="adv-idle"><option value="off">off</option><option value="1">1 min</option><option value="5">5 min</option><option value="15">15 min</option><option value="30">30 min</option></select></label>
          </div>
        </details>
        <details id="logwrap" hidden><summary>Start log</summary><pre id="tail"></pre></details>
      </div>

      <div class="card" id="basalt-card" hidden>
        <div class="cardhead">
          <span>Basalt packs <span id="bpackcount" class="muted" style="font-weight:400;text-transform:none"></span></span>
          <button class="btn" id="bpack-refresh" type="button">Refresh</button>
        </div>
        <div class="models" id="bpacks"></div>
        <div class="cardhead" style="margin-top:20px"><span>Context window</span><span id="bctxmax"></span></div>
        <div class="seg" id="bctx"></div>
        <label style="display:flex;align-items:center;gap:8px;margin-top:10px;font-size:13px;color:var(--muted)">
          <input type="checkbox" id="b-vision" style="width:16px;height:16px;accent-color:var(--pri)">
          <span><b style="color:var(--ink)">Vision</b> &ndash; read images (Basalt vision: dynamic)</span></label>
        <div class="est">
          <div class="echip"><span>Pack</span><b id="b-est-size">&ndash;</b></div>
          <div class="echip"><span>Status</span><b id="b-est-status">&ndash;</b></div>
          <div class="echip"><span>Context</span><b id="b-est-ctx">&ndash;</b></div>
          <span class="efit" id="b-est-fit" data-s="ok">&ndash;</span>
        </div>
        <p class="estnote">Basalt is Blackwell-only (RTX 50 series) and needs a .basalt pack. Loading progress shows on Monitor. Config: <code id="b-config-path">G:\qwen\basalt\basalt_config.json</code></p>
        <div class="actions">
          <button class="btn primary" id="bstart" type="button">Start model</button>
          <button class="btn" id="bstop" type="button">Stop model</button>
          <button class="btn" id="brestart" type="button" title="Stop and start Basalt with the selected pack/context">Restart with pack</button>
          <button class="btn" id="bsavecfg" type="button" title="Write this pack and the engine settings to basalt_config.json">Save config</button>
          <button class="btn" id="blog-btn" type="button">Show log</button>
          <span class="status" id="bstatus">Checking&hellip;</span>
        </div>
        <details id="blogwrap" hidden><summary>Basalt log</summary><pre id="blog"></pre></details>
      </div>

      <div>
        <div class="card" style="margin-bottom:16px">
          <div class="cardhead"><span>System RAM</span><span id="rampct"></span></div>
          <div class="bar"><div id="rambar"></div></div>
          <div class="kv" id="ramkv"></div>
        </div>
        <div class="card" style="margin-bottom:16px">
          <div class="cardhead"><span>Graphics card</span><span id="gpuutil"></span></div>
          <div class="bar"><div id="vrambar"></div></div>
          <div class="kv" id="gpukv"></div>
        </div>
        <div class="card hint" id="side-hint">
          <p><b>Nothing runs until you press Start.</b> Stop unloads the model and frees the RAM.
          The model API stays at <code>127.0.0.1:8080/v1</code>.</p>
          <p>Helper: <code>127.0.0.1:8099</code></p>
        </div>
      </div>
    </div>

    <div class="card" id="basalt-engine-card" style="margin-top:16px" hidden>
      <div class="cardhead"><span>Engine settings</span><span class="badge" id="bcfg-badge" data-s="idle">basalt</span></div>
      <div class="advgrid" style="margin-top:0">
        <label class="fld">GPU<input id="bcfg-gpu" type="text" value="0" autocomplete="off" title="nvidia-smi numbers: 0, 0,1 or all"></label>
        <label class="fld">Max context
          <select id="bcfg-ctx"><option value="65536">65536</option><option value="131072">131072</option><option value="262144">262144</option></select>
        </label>
        <label class="fld">KV
          <select id="bcfg-kv"><option value="int8">int8</option><option value="q4_0">q4_0</option><option value="fp16">fp16</option></select>
        </label>
        <label class="fld">Vision
          <select id="bcfg-vision"><option value="off">off</option><option value="dynamic">dynamic</option></select>
        </label>
        <label class="fld">Relaxed drafting
          <select id="bcfg-relaxed"><option value="0">0 - off (exact)</option><option value="0.5">0.5 - lossy</option></select>
        </label>
        <label class="fld">Resident experts
          <select id="bcfg-resident"><option value="true">on</option><option value="false">off</option></select>
        </label>
        <label class="fld">VRAM reserve (MiB)<input id="bcfg-vram" type="number" min="256" max="65536" step="64" value="700"></label>
        <label class="fld">PLE I/O
          <select id="bcfg-ple-io"><option value="direct">direct</option><option value="ram">ram</option></select>
        </label>
        <label class="fld">PLE in-flight<input id="bcfg-ple-inflight" type="number" min="1" max="65536" value="256"></label>
        <label class="fld">Conversation cache disk (MiB)<input id="bcfg-cache-disk" type="number" min="0" max="1048576" step="1024" value="0"></label>
        <label class="fld">Idle sleep (s, 0 = off)<input id="bcfg-idle-sleep" type="number" min="0" max="86400" step="30" value="0"></label>
        <label class="fld">Host<input id="bcfg-host" type="text" value="127.0.0.1" autocomplete="off"></label>
        <label class="fld">Port<input id="bcfg-port" type="number" min="1" max="65535" value="8080"></label>
        <label class="fld">API key (optional)<input id="bcfg-api-key" type="password" autocomplete="off" placeholder="passed on the command line"></label>
      </div>
      <p class="estnote">From Basalt's configuration reference: <code>vram-reserve-mib</code> at least 256 on Windows, <code>ple-inflight</code> at least 1, and <code>kv</code> int8/q4_0/fp16 for Flash-Next. The API key is never written to basalt_config.json (Basalt refuses it there); the helper passes <code>--api-key</code> at start. Blackwell-only: RTX 50 series and a .basalt pack are required.</p>
      <div class="actions">
        <button class="btn primary" id="bcfg-save" type="button">Save engine settings</button>
        <span class="status" id="bcfg-status"></span>
      </div>
      <div class="trow" style="margin-top:12px">
        <span class="tname"><b>Auto-restart if it stops</b><br><span class="muted" style="font-size:11.5px">Watches <code>G:\qwen\basalt\.should-run</code> and restarts Basalt after a crash. Only starts what was started from here.</span></span>
        <button class="btn" id="bcfg-autorestart" type="button" aria-pressed="true">Enabled</button>
      </div>
      <p class="estnote" id="bcfg-autostart-status"></p>
    </div>

    <div class="card" style="margin-top:16px">
      <div class="cardhead"><span>Benchmark</span><span id="bench-model" class="muted" style="text-transform:none;font-weight:400"></span></div>
      <textarea id="bench-prompt" rows="3" spellcheck="false">Write a 12-line poem about the sea.</textarea>
      <div class="actions" style="margin-top:12px">
        <label class="fld" style="max-width:150px">Max tokens
          <input id="bench-max" type="number" min="1" max="8192" value="128">
        </label>
        <button class="btn primary" id="bench-run" type="button">Run</button>
        <span class="status" id="bench-status"></span>
      </div>
      <div id="bench-result" hidden>
        <div class="est" style="margin-top:12px">
          <div class="echip"><span>Tokens</span><b id="bench-tok">--</b></div>
          <div class="echip"><span>Seconds</span><b id="bench-sec">--</b></div>
          <div class="echip"><span>Speed</span><b id="bench-tps">--</b></div>
          <div class="echip"><span>Prompt</span><b id="bench-ptok">--</b></div>
        </div>
        <pre id="bench-content"></pre>
      </div>
    </div>

    <div class="grid" style="margin-top:16px">
      <div class="card">
        <div class="cardhead"><span>System</span><span id="disk-label"></span></div>
        <div class="bar"><div id="diskbar"></div></div>
        <div class="kv" id="diskkv"></div>
        <div class="cardhead" style="margin-top:16px"><span>Trunk40 files</span><span id="trunkcount"></span></div>
        <div id="trunks" class="hint"></div>
      </div>
      <div class="card">
        <div class="cardhead"><span>OpenCode</span><span class="badge" id="oc-status" data-s="idle">checking</span></div>
        <div class="kv" id="oc-kv"></div>
        <p class="estnote" id="oc-missing"></p>
      </div>
    </div>
  </section>

  <section id="view-colab" hidden>
    <div class="grid">
      <div>
        <div class="card" style="margin-bottom:16px">
          <div class="cardhead"><span>Connection</span><span class="badge" id="colab-badge" data-s="idle">checking</span></div>
          <div class="kv" id="colab-conn"></div>
          <div class="actions">
            <button class="btn primary" id="colab-start" type="button" disabled>Start</button>
            <button class="btn" id="colab-tunnel" type="button" disabled>Reconnect tunnel</button>
            <button class="btn warn" id="colab-stop" type="button">Stop (end billing)</button>
            <span class="status" id="colab-status"></span>
          </div>
          <p class="estnote" id="colab-missing"></p>
        </div>
        <div class="card" style="margin-bottom:16px">
          <div class="cardhead"><span>Session</span><span class="muted" id="colab-session-name" style="text-transform:none;font-weight:400"></span></div>
          <div class="advgrid" style="margin-top:0">
            <label class="fld">Quant
              <select id="colab-quant">
                <option value="2.51">2.51 - speed ~102 tok/s</option>
                <option value="3.05">3.05 - balanced</option>
                <option value="4.05">4.05 - quality</option>
              </select>
            </label>
            <label class="fld">Context
              <select id="colab-ctx"><option value="131072">131072</option><option value="262144">262144</option></select>
            </label>
          </div>
          <p class="estnote" id="colab-estimate"></p>
          <div class="actions">
            <button class="btn primary" id="colab-save" type="button">Save options</button>
            <span class="status" id="colab-save-status"></span>
          </div>
          <p class="estnote" style="color:var(--warn)">Billable: ~10.05 CU/hr while the G4 session runs. Stop ends billing.</p>
        </div>
        <div class="card">
          <div class="cardhead"><span>Log</span><span class="muted" id="colab-state" style="text-transform:none;font-weight:400"></span></div>
          <details><summary>Session log</summary><pre id="colab-log"></pre></details>
        </div>
      </div>
      <div>
        <div class="card" style="margin-bottom:16px">
          <div class="cardhead"><span>Prerequisites</span></div>
          <div class="kv" id="colab-prereq"></div>
          <p class="estnote" id="colab-hint" hidden></p>
          <div class="actions" style="margin-top:12px">
            <button class="btn primary" id="colab-setup-btn" type="button" hidden>Set up all</button>
            <button class="btn" id="colab-install-btn" type="button">Install colab CLI</button>
            <button class="btn" id="colab-key-btn" type="button">Create SSH key</button>
            <button class="btn" id="colab-clone" type="button">Get scripts</button>
          </div>
          <p class="estnote" id="colab-setup-status"></p>
          <details>
            <summary>Commands this page runs</summary>
            <pre id="colab-cmds-pre"></pre>
            <div class="actions" style="margin-top:8px">
              <button class="btn" id="colab-cmds-copy" type="button">Copy</button>
              <span class="status" id="colab-cmds-status"></span>
            </div>
          </details>
        </div>
        <div class="card">
          <div class="cardhead"><span>OpenCode</span></div>
          <pre id="colab-oc-json"></pre>
          <div class="actions">
            <button class="btn" id="colab-oc-copy" type="button">Copy</button>
            <span class="status" id="colab-oc-status"></span>
          </div>
        </div>
      </div>
    </div>
  </section>

  <section id="view-getmore" hidden>
    <div class="card" style="margin-bottom:16px">
      <div class="cardhead" style="margin-bottom:10px">
        <span style="font-size:20px;font-weight:700;letter-spacing:.2px;text-transform:none;color:var(--ink)">Strata offers (fallback)</span>
        <span class="badge" id="cat-count" data-s="idle">loading</span>
      </div>
      <div class="est" id="cat-chips"></div>
      <p class="estnote">Strata downloads land in G:\qwen\strata. Every install runs with --no-start: it never starts a model. Install buttons need the Strata backend.</p>
    </div>
    <div class="card" style="margin-bottom:16px">
      <div class="cardhead"><span>Basalt packs</span><span class="badge" id="basalt-offers-badge" data-s="idle">loading</span></div>
      <div class="tablewrap"><table class="tbl">
        <thead><tr><th>Pack</th><th class="n">Size</th><th>On this PC</th><th>Commands</th></tr></thead>
        <tbody id="basalt-offers"><tr><td colspan="4" class="muted">Loading&hellip;</td></tr></tbody>
      </table></div>
      <p class="estnote">Copy downloads one pack into <code id="basalt-models-dir">G:\qwen\basalt\models</code>; pick it on Models afterward. Nothing starts.
      Blackwell-only. <a id="basalt-hf" href="https://huggingface.co/jesdga/Qwen3.8-Flash-Next-Basalt" target="_blank" rel="noopener">Hugging Face packs</a></p>
    </div>
    <div class="grid">
      <div class="models" id="cat-models"></div>
      <div>
        <div class="card" style="margin-bottom:16px">
          <div class="cardhead"><span>Filters</span><span class="muted" id="cat-shown" style="text-transform:none;font-weight:400"></span></div>
          <div class="seg" id="cat-families"></div>
          <div class="seg" style="margin-top:12px">
            <button id="cat-rec" type="button" aria-pressed="false">Recommended only</button>
          </div>
          <label class="fld" style="margin-top:14px">Search
            <input id="cat-search" type="text" placeholder="family, build, tag" autocomplete="off">
          </label>
          <p class="estnote">Order: recommended first, then what fits, smallest download first.</p>
        </div>
        <div class="card" id="cat-progress" hidden style="margin-bottom:16px">
          <div class="cardhead"><span>Install</span><span class="badge" id="cat-inst-badge" data-s="queued">running</span></div>
          <div class="monstate" style="margin-bottom:4px"><b id="cat-inst-name">--</b></div>
          <pre id="cat-inst-log"></pre>
          <div class="actions" style="margin-top:10px">
            <button class="btn" id="cat-inst-hide" type="button">Hide</button>
            <span class="status" id="cat-inst-status"></span>
          </div>
        </div>
        <div class="card hint">
          <p><b>Nothing starts.</b> Installs download and prepare files only; Strata finds a model on its next start.</p>
          <p>Use Copy install command to run the exact line yourself.</p>
        </div>
      </div>
    </div>
  </section>

  <section id="view-chat" hidden>
    <div class="card chatwrap">
      <div class="chathead">
        <span>Model</span><b id="chat-model">checking&hellip;</b>
        <span>Source</span>
        <select id="chat-target" title="Chat source" style="padding:5px 9px;font-size:12px">
          <option value="local">Local</option>
          <option value="cloud">GLM Cloud</option>
        </select>
        <span class="spacer"></span>
        <span class="muted" id="chat-speed"></span>
      </div>
      <div class="chatlog" id="chat-log"></div>
      <div class="composer">
        <textarea id="chat-input" rows="2" spellcheck="false" placeholder="Message the local model..."></textarea>
        <div class="chatbar">
          <button class="btn primary" id="chat-send" type="button">Send</button>
          <button class="btn" id="chat-stop" type="button" hidden>Stop</button>
          <button class="btn" id="chat-new" type="button">New chat</button>
          <span class="status" id="chat-status"></span>
        </div>
      </div>
    </div>
  </section>

  <section id="view-agents" hidden>
    <div class="card" style="margin-bottom:16px">
      <div class="cardhead"><span>Token savings</span><span class="muted" id="ag-rollup-note" style="text-transform:none;font-weight:400"></span></div>
      <div class="est" id="ag-rollup-chips"></div>
      <div class="tablewrap" style="margin-top:12px"><table class="tbl">
        <thead><tr><th>Platform</th><th class="n">Jobs</th><th class="n">In</th><th class="n">Out</th><th class="n">Reasoning</th><th class="n">Cache R/W</th><th class="n">Saved</th><th class="n">$ saved</th></tr></thead>
        <tbody id="ag-rollup-rows"><tr><td colspan="8" class="muted">Loading token stats&hellip;</td></tr></tbody>
      </table></div>
    </div>
    <div class="grid">
      <div>
        <div class="card" style="margin-bottom:16px">
          <div class="cardhead"><span>Bridge</span><span class="badge" id="ag-daemon" data-s="idle">checking</span></div>
          <div class="trow">
            <span class="tname"><b>MCP master switch</b><br><span class="muted" style="font-size:11.5px">Allows the panel to start the daemon on demand. Off = no daemon calls.</span></span>
            <button class="btn" id="ag-master" type="button" aria-pressed="false">Enabled</button>
          </div>
          <div class="kv" id="ag-bridge-kv" style="margin-top:10px"></div>
          <p class="estnote" id="ag-how">Claude / Codex / Antigravity &#8594; MCP &#8594; daemon &#8594; persistent OpenCode server &#8594; local Basalt (or Strata).</p>
          <div class="actions">
            <button class="btn primary" id="ag-start" type="button">Start</button>
            <button class="btn warn" id="ag-stop" type="button">Stop</button>
            <button class="btn" id="ag-refresh" type="button">Refresh</button>
            <button class="btn" id="ag-basalt-model" type="button" title="POST the served model id to the daemon /config">Use Basalt model</button>
            <button class="btn" id="ag-oc-sync" type="button" title="Write the basalt provider in opencode.json">OpenCode sync</button>
            <span class="status" id="ag-bridge-status"></span>
          </div>
        </div>

        <div class="card" style="margin-bottom:16px">
          <div class="cardhead"><span>Jobs</span><span class="muted" id="ag-jobs-note" style="text-transform:none;font-weight:400"></span></div>
          <div class="tablewrap"><table class="tbl">
            <thead><tr><th>ID</th><th>Platform</th><th>Role</th><th>Repo</th><th>Status</th><th class="n">Elapsed</th><th class="n">tok/s</th><th class="n">Ctx</th><th class="n">In/Out</th><th class="n">Saved</th><th class="n">Files</th></tr></thead>
            <tbody id="ag-jobs"><tr><td colspan="11" class="muted">Loading jobs&hellip;</td></tr></tbody>
          </table></div>
          <div class="actions" style="margin-top:12px">
            <button class="btn" id="ag-cancel-sel" type="button" disabled>Cancel selected</button>
            <button class="btn warn" id="ag-cancel-all" type="button">Cancel all</button>
            <span class="status" id="ag-jobs-status"></span>
          </div>
          <div id="ag-peek" hidden style="margin-top:14px;border-top:1px solid var(--line);padding-top:12px">
            <div class="cardhead" style="margin-bottom:8px"><span>Peek <span id="ag-peek-id"></span></span><span class="badge" id="ag-peek-badge" data-s="idle">--</span></div>
            <div class="kv" id="ag-peek-meta"></div>
            <pre id="ag-peek-log"></pre>
            <div id="ag-peek-error-wrap" hidden>
              <div class="cardhead" style="margin:12px 0 6px"><span>Error</span></div>
              <pre id="ag-peek-error" style="border-color:rgba(239,68,68,.45)"></pre>
            </div>
            <div id="ag-peek-summary-wrap" hidden>
              <div class="cardhead" style="margin:12px 0 6px"><span>Summary</span></div>
              <pre id="ag-peek-summary"></pre>
            </div>
            <div id="ag-peek-tests-wrap" hidden>
              <div class="cardhead" style="margin:12px 0 6px"><span>Tests</span></div>
              <pre id="ag-peek-tests"></pre>
            </div>
            <div id="ag-peek-files-wrap" hidden>
              <div class="cardhead" style="margin:12px 0 6px"><span>Files changed</span></div>
              <pre id="ag-peek-files"></pre>
            </div>
            <div class="actions" style="margin-top:10px">
              <button class="btn warn" id="ag-peek-cancel" type="button" hidden>Cancel job</button>
            </div>
          </div>
        </div>

        <div class="card">
          <div class="cardhead"><span>Config</span><span class="badge" id="ag-cfg-badge" data-s="idle">loading</span></div>
          <div class="advgrid" style="margin-top:0">
            <label class="fld">defaultVariant<select id="ag-cfg-variant"><option value="high">high</option><option value="xhigh">xhigh</option><option value="max">max (&#8594;xhigh)</option><option value="low">low</option><option value="off">off</option></select></label>
            <label class="fld">maxConcurrent<select id="ag-cfg-max"><option value="1">1</option><option value="2">2</option><option value="3">3</option><option value="4">4</option></select></label>
            <label class="fld">defaultWait<select id="ag-cfg-wait"><option value="true">on</option><option value="false">off</option></select></label>
            <label class="fld">enforceEdits<select id="ag-cfg-enforce"><option value="true">on</option><option value="false">off</option></select></label>
            <label class="fld">model lifecycle<select id="ag-cfg-lifecycle"><option value="true">on demand</option><option value="false">keep loaded</option></select></label>
            <label class="fld">free after<select id="ag-cfg-idle"><option value="0">immediately</option><option value="15000">15 s</option><option value="30000">30 s</option><option value="60000">1 min</option><option value="300000">5 min</option></select></label>
          </div>
          <div class="actions">
            <button class="btn primary" id="ag-cfg-save" type="button">Save config</button>
            <span class="status" id="ag-cfg-status"></span>
          </div>
          <p class="estnote">On demand starts the configured engine (Basalt or Strata) when the first job arrives and stops it after the queue drains, freeing VRAM/RAM. Keep loaded leaves the model up. maxConcurrent caps how many daemon jobs run at once.</p>
        </div>
      </div>

      <div>
        <div class="card" style="margin-bottom:16px">
          <div class="cardhead"><span>Clients</span><span class="muted" id="ag-clients-status" style="text-transform:none;font-weight:400"></span></div>
          <div id="ag-clients"><p class="estnote">Loading clients&hellip;</p></div>
          <div class="actions" style="margin-top:12px">
            <button class="btn" id="ag-clients-all" type="button">Register all</button>
          </div>
          <pre id="ag-install-out" hidden></pre>
          <p class="estnote">Each install only writes that app's MCP config; backups are kept. Nothing is installed system-wide.
          Each client is tagged so its token savings are counted per platform.</p>
        </div>

        <div class="card" style="margin-bottom:16px">
          <div class="cardhead"><span>Policies</span><span class="muted" style="text-transform:none;font-weight:400">read-only</span></div>
          <div id="ag-policies"><p class="estnote">Checking policy files&hellip;</p></div>
          <p class="estnote">The enforceEdits toggle only affects the edit-guard hook; these files are not edited from here.</p>
        </div>

        <div class="card" style="margin-bottom:16px">
          <div class="cardhead"><span>Basalt / OpenCode</span><span class="badge" id="ag-basalt-badge" data-s="idle">checking</span></div>
          <div class="kv" id="ag-basalt-kv"></div>
          <p class="estnote" id="ag-basalt-msg">Provider <code>basalt</code>: baseURL <code>http://127.0.0.1:8080/v1</code> with the Basalt model id. Sync keeps every other provider and a .bak-basalt backup.</p>
          <pre id="ag-basalt-json" hidden></pre>
        </div>

        <div class="card">
          <div class="cardhead"><span>Logs</span><span class="muted" style="text-transform:none;font-weight:400">last 60</span></div>
          <pre id="ag-logs">(no agent logs yet)</pre>
        </div>
      </div>
    </div>
  </section>

  <section id="view-mcp" hidden>
    <div class="card" style="margin-bottom:16px">
      <div class="cardhead"><span>MCP bridge</span><span class="badge" id="mcp-badge" data-s="idle">checking</span></div>
      <div class="kv" id="mcp-kv" style="margin-top:8px"></div>
      <div class="actions">
        <button class="btn primary" id="mcp-start" type="button">Start daemon</button>
        <button class="btn warn" id="mcp-stop" type="button">Stop daemon</button>
        <button class="btn" id="mcp-refresh" type="button">Refresh</button>
        <span class="status" id="mcp-status"></span>
      </div>
      <p class="estnote">Every MCP client (Claude, Codex, Antigravity) gets its own stdio server tagged with its platform; the shared daemon and OpenCode stay up. The daemon is started at login by the panel helper.</p>
    </div>
    <div class="grid">
      <div>
        <div class="card" style="margin-bottom:16px">
          <div class="cardhead"><span>Connections</span><span class="muted" id="mcp-conn-note" style="text-transform:none;font-weight:400"></span></div>
          <div class="tablewrap"><table class="tbl">
            <thead><tr><th>Client</th><th>PID</th><th>State</th><th class="n">Calls</th><th class="n">Errors</th><th>Last tool</th><th class="n">Idle</th></tr></thead>
            <tbody id="mcp-conns"><tr><td colspan="7" class="muted">No MCP clients seen yet</td></tr></tbody>
          </table></div>
        </div>
        <div class="card">
          <div class="cardhead"><span>Recent tool calls</span><span class="muted" id="mcp-events-note" style="text-transform:none;font-weight:400"></span></div>
          <div class="tablewrap"><table class="tbl">
            <thead><tr><th>Time</th><th>Client</th><th>Tool</th><th class="n">ms</th><th>Status</th><th>Detail</th></tr></thead>
            <tbody id="mcp-events"><tr><td colspan="6" class="muted">No MCP calls yet</td></tr></tbody>
          </table></div>
          <p class="estnote">Args and results are truncated here; the full JSONL is <code id="mcp-event-log">G:\qwen\logs\mcp-events.jsonl</code>.</p>
        </div>
      </div>
      <div>
        <div class="card" style="margin-bottom:16px">
          <div class="cardhead"><span>Lifecycle</span></div>
          <div class="kv" id="mcp-lifecycle"></div>
        </div>
        <div class="card">
          <div class="cardhead"><span>Output</span><span class="muted" style="text-transform:none;font-weight:400">daemon + OpenCode tail</span></div>
          <pre id="mcp-output">(no output yet)</pre>
        </div>
      </div>
    </div>
  </section>

  <section id="view-monitor" hidden>
    <div class="card" id="monplaceholder"><div class="monmsg" id="monmsg">No model is running. Start one on the Models tab.</div></div>
    <div id="monbasalt" hidden>
      <div class="grid">
        <div>
          <div class="card" style="margin-bottom:16px">
            <div class="cardhead"><span>Model state</span><span class="badge" id="mb-state" data-s="idle">idle</span></div>
            <div class="monstate"><b id="mb-label">Waiting</b><span class="muted" id="mb-detail"></span></div>
            <div class="bar"><div id="mb-bar"></div></div>
          </div>
          <div class="card" style="margin-bottom:16px">
            <div class="cardhead"><span>Speed</span><span id="mb-speed-label" class="muted"></span></div>
            <div class="big"><b id="mb-speed">--</b><span>tok/s</span></div>
            <div class="kv"><span>Prefill</span><b id="mb-prefill">--</b><span>Slots / queue</span><b id="mb-slots">--</b></div>
            <svg class="spark" viewBox="0 0 260 46" preserveAspectRatio="none" aria-hidden="true"><polyline id="mb-spark" points=""/></svg>
          </div>
          <div class="card">
            <div class="cardhead"><span>Recent requests</span><span id="mb-count"></span></div>
            <div class="tablewrap"><table class="tbl">
              <thead><tr><th>Time</th><th>Status</th><th class="n">Prompt</th><th class="n">Out</th><th class="n">Prefill</th><th class="n">Decode</th><th class="n">Dur</th></tr></thead>
              <tbody id="mb-rows"><tr><td colspan="7" class="muted">No requests yet</td></tr></tbody>
            </table></div>
          </div>
        </div>
        <div>
          <div class="card" style="margin-bottom:16px"><div class="cardhead"><span>Model</span></div><div class="kv" id="mb-model"></div></div>
          <div class="card" style="margin-bottom:16px"><div class="cardhead"><span>Tokens / experts</span></div><div class="kv" id="mb-experts"></div></div>
          <div class="card" style="margin-bottom:16px"><div class="cardhead"><span>GPU / RAM</span><span id="mb-gpuutil"></span></div><div class="bar"><div id="mb-vram"></div></div><div class="kv" id="mb-hw"></div></div>
          <div class="card">
            <div class="cardhead"><span>Memory</span></div>
            <div class="actions" style="margin-top:0">
              <button class="btn" id="mb-stop" type="button">Stop Basalt</button>
              <button class="btn" id="mb-refresh" type="button">Refresh</button>
            </div>
            <p class="monmsg" style="margin:10px 0 0"><a id="mb-open" href="http://127.0.0.1:8080/" target="_blank" rel="noopener">Open Basalt's own page (new tab)</a></p>
          </div>
        </div>
      </div>
    </div>
    <div id="monlive" hidden>
      <div class="grid">
        <div>
          <div class="card" style="margin-bottom:16px">
            <div class="cardhead"><span>Model state</span><span class="badge" id="m-state" data-s="idle">idle</span></div>
            <div class="monstate"><b id="m-label">Waiting for a request</b><span class="muted" id="m-detail"></span></div>
            <div class="bar"><div id="m-bar"></div></div>
          </div>
          <div class="card" style="margin-bottom:16px">
            <div class="cardhead"><span>Speed</span><span id="m-speed-label" class="muted"></span></div>
            <div class="big"><b id="m-speed">--</b><span>tok/s</span></div>
            <div class="kv"><span>Prefill</span><b id="m-prefill">--</b><span>Per request</span><b id="m-req">--</b></div>
            <svg class="spark" viewBox="0 0 260 46" preserveAspectRatio="none" aria-hidden="true"><polyline id="m-spark" points=""/></svg>
          </div>
          <div class="card">
            <div class="cardhead"><span>Recent requests</span><span id="m-count"></span></div>
            <div class="tablewrap"><table class="tbl">
              <thead><tr><th>Time</th><th>Status</th><th class="n">Prompt</th><th class="n">Out</th><th class="n">Prefill</th><th class="n">Decode</th><th class="n">Dur</th></tr></thead>
              <tbody id="m-rows"><tr><td colspan="7" class="muted">No requests yet</td></tr></tbody>
            </table></div>
          </div>
        </div>
        <div>
          <div class="card" style="margin-bottom:16px"><div class="cardhead"><span>Model</span></div><div class="kv" id="m-model"></div></div>
          <div class="card" style="margin-bottom:16px"><div class="cardhead"><span>GPU</span><span id="m-gpuutil"></span></div><div class="bar"><div id="m-vram"></div></div><div class="kv" id="m-gpu"></div></div>
          <div class="card" style="margin-bottom:16px"><div class="cardhead"><span>RAM</span></div><div class="bar"><div id="m-ram"></div></div><div class="kv" id="m-ramkv"></div></div>
          <div class="card">
            <div class="cardhead"><span>Memory</span></div>
            <div class="actions" style="margin-top:0">
              <button class="btn" id="m-unload">Unload (free RAM)</button>
              <button class="btn" id="m-load">Load</button>
            </div>
            <p class="monmsg" style="margin:10px 0 0"><a id="m-open" href="http://127.0.0.1:8080/#monitor" target="_blank" rel="noopener">Open the full Strata UI</a></p>
          </div>
        </div>
      </div>
    </div>
  </section>

  <section id="view-settings" hidden>
    <div class="card" style="margin-bottom:16px">
      <div class="cardhead" style="margin-bottom:8px">
        <span style="font-size:20px;font-weight:700;letter-spacing:.2px;text-transform:none;color:var(--ink)">Program settings</span>
        <span class="badge" id="set-badge" data-s="idle">loading</span>
      </div>
      <p class="hint" id="set-status" style="margin:0">Loading&hellip;</p>
    </div>
    <div class="grid">
      <div>
        <div class="card" style="margin-bottom:16px">
          <div class="cardhead"><span>Appearance</span></div>
          <div class="advgrid" style="margin-top:0">
            <label class="fld">Theme
              <select id="set-theme"><option value="dark">Dark</option><option value="light">Light</option></select>
            </label>
          </div>
          <p class="estnote">Applies immediately and is saved for this browser and the panel.</p>
        </div>

        <div class="card" style="margin-bottom:16px">
          <div class="cardhead"><span id="set-defaults-title">Launch defaults</span><span class="badge" id="set-saved" data-s="idle">loaded</span></div>
          <div class="advgrid" style="margin-top:0">
            <label class="fld">Backend<select id="set-backend"><option value="basalt">Basalt</option><option value="strata">Strata</option></select></label>
            <label class="fld">Model<select id="set-model"></select></label>
            <label class="fld">Context<select id="set-context"></select></label>
            <label class="fld">KV<select id="set-kv"><option value="int8">int8</option><option value="q4_0">q4_0</option></select></label>
            <label class="fld">MTP<select id="set-mtp"><option value="off">off</option><option value="on">on</option></select></label>
            <label class="fld">Vision<select id="set-vision"><option value="off">off</option><option value="on">on</option></select></label>
            <label class="fld">Parallel<select id="set-parallel"><option value="1">1</option><option value="2">2</option><option value="3">3</option><option value="4">4</option></select></label>
            <label class="fld">Effort<select id="set-effort"><option value="off">off</option><option value="low">low</option><option value="high">high</option><option value="xhigh">xhigh</option></select></label>
            <label class="fld">Idle unload<select id="set-idle"><option value="off">off</option><option value="60">1 min</option><option value="300">5 min</option><option value="900">15 min</option><option value="1800">30 min</option></select></label>
          </div>
          <p class="estnote" id="set-defaults-note">Used when a start request does not name them.</p>
          <div class="actions">
            <button class="btn primary" id="set-save" type="button">Save defaults</button>
            <span class="status" id="set-save-status"></span>
          </div>
        </div>

        <div class="card">
          <div class="cardhead"><span>Folders</span></div>
          <div class="trow">
            <span class="tname"><b>Models</b><br><span class="muted" style="font-size:11.5px">G:\qwen\models</span></span>
            <button class="btn" type="button" data-folder="models">Open</button>
          </div>
          <div class="trow">
            <span class="tname"><b>Data</b><br><span class="muted" style="font-size:11.5px">G:\qwen\strata</span></span>
            <button class="btn" type="button" data-folder="data">Open</button>
          </div>
          <div class="trow">
            <span class="tname"><b>Panel</b><br><span class="muted" style="font-size:11.5px">G:\qwen\panel</span></span>
            <button class="btn" type="button" data-folder="panel">Open</button>
          </div>
          <div class="trow">
            <span class="tname"><b>Logs</b><br><span class="muted" style="font-size:11.5px">G:\qwen\logs</span></span>
            <button class="btn" type="button" data-folder="logs">Open</button>
          </div>
          <div class="trow">
            <span class="tname"><b>Basalt app</b><br><span class="muted" style="font-size:11.5px">G:\qwen\basalt\app\basalt-v0.7.1-windows-x64</span></span>
            <button class="btn" type="button" data-folder="basalt_app">Open</button>
          </div>
          <div class="trow">
            <span class="tname"><b>Basalt packs</b><br><span class="muted" style="font-size:11.5px">G:\qwen\basalt\models</span></span>
            <button class="btn" type="button" data-folder="basalt_models">Open</button>
          </div>
          <p class="estnote" id="set-folder-status" style="margin:8px 0 0"></p>
        </div>
      </div>
      <div>
        <div class="card" style="margin-bottom:16px">
          <div class="cardhead"><span>Startup with Windows</span><span class="badge" id="auto-badge" data-s="idle">checking</span></div>
          <button class="btn" id="auto-toggle" type="button" aria-pressed="false" disabled>Checking</button>
          <p class="estnote" id="auto-note">Starts the helper only, not the browser.</p>
        </div>

        <div class="card" style="margin-bottom:16px">
          <div class="cardhead"><span>OpenCode</span><span class="badge" id="set-oc-status" data-s="idle">checking</span></div>
          <div class="kv" id="set-oc-kv"></div>
          <p class="estnote" id="set-oc-missing"></p>
          <div class="actions"><button class="btn" id="set-oc-check" type="button">Check again</button></div>
        </div>

        <div class="card" style="margin-bottom:16px">
          <div class="cardhead"><span>About</span><span class="muted" id="set-ver" style="text-transform:none;font-weight:400"></span></div>
          <div class="kv" id="set-about"></div>
        </div>

        <div class="card">
          <div class="cardhead"><span>Maintenance</span></div>
          <div class="actions" style="margin-top:0">
            <button class="btn" id="set-clear" type="button">Clear chat history</button>
            <span class="status" id="set-clear-status"></span>
          </div>
          <p class="estnote">Removes the saved chat transcript from this browser.</p>
        </div>
      </div>
    </div>
  </section>
</main>
<script>
(() => {
  const $ = (id) => document.getElementById(id);
  let models = [], sel = null, ctxSel = 262144, currentTab = "models", sparkData = [], colabTimer = null;
  let backend = "basalt", basaltPacks = [], bpackSel = null, bctx = 131072, bStatus = null,
      bLoaded = false, bBackendTimer = null, monBBusy = false, sparkB = [];
  let strataModels = null, basaltAutostart = true, basaltAvailable = null, setDefaultsModel = "";
  let mcpTimer = null, mcpLogTimer = null;
  let agentsTimer = null, agentsLogTimer = null, agOn = true, agHealth = null,
      agErr = "", agJobs = [], agSel = null, agPeek = null, agCfg = null,
      agClientsData = null, agBusy = false, agDeepLoaded = false, agRefreshing = false,
      agStats = null, agStatsErr = "";
  const kb = (v) => (v >= 1048576 ? "1M" : Math.round(v / 1024) + "K");

  function mcpWhen(ts) {
    try { return new Date(Number(ts) * 1000).toLocaleTimeString(); } catch (e) { return "--"; }
  }

  async function refreshMcpLog() {
    try {
      const d = await api("/api/mcp/output?tail=140");
      $("mcp-output").textContent = d.logs || "(no output yet)";
    } catch (e) {
      $("mcp-output").textContent = "Log unavailable: " + e.message;
    }
  }

  async function refreshMcp() {
    const badge = $("mcp-badge"), status = $("mcp-status");
    try {
      const [ev, h] = await Promise.all([
        api("/api/mcp/events?limit=100"),
        api("/api/mcp/health").catch((e) => ({ ok: false, error: e.message }))
      ]);
      const conns = ev.connections || [];
      const calls = (ev.events || []).filter((e) => e.type === "call");
      const active = conns.filter((c) => c.active).length;
      $("mcp-event-log").textContent = ev.event_log || "G:\\qwen\\logs\\mcp-events.jsonl";
      $("mcp-conn-note").textContent = conns.length
        ? active + " active / " + conns.length + " seen" : "none yet";
      $("mcp-conns").innerHTML = conns.length ? conns.map((c) => {
        const live = !!c.active;
        return "<tr><td>" + escH(c.caller) + "</td><td>" + (c.pid == null ? "--" : c.pid) + "</td>" +
          '<td><span class="badge" data-s="' + (live ? "ok" : "idle") + '">' + (live ? "active" : "idle") + "</span></td>" +
          '<td class="n">' + (c.calls || 0) + '</td><td class="n">' + (c.errors || 0) + "</td>" +
          "<td>" + escH(c.last_tool || "--") + '</td><td class="n">' + Math.round(c.idle_s || 0) + "s</td></tr>";
      }).join("") : '<tr><td colspan="7" class="muted">No MCP clients seen yet. Register one on Agents, then start Claude/Codex.</td></tr>';
      $("mcp-events-note").textContent = calls.length ? calls.length + " shown" : "none yet";
      $("mcp-events").innerHTML = calls.length ? calls.slice(0, 60).map((e) => {
        const ok = !!e.ok;
        const detail = e.error || e.result || e.args || "";
        return "<tr><td>" + mcpWhen(e.ts) + "</td><td>" + escH(e.caller) + "</td>" +
          "<td>" + escH(e.tool || e.type) + '</td><td class="n">' + (e.ms || 0) + "</td>" +
          '<td><span class="badge" data-s="' + (ok ? "ok" : "bad") + '">' + (ok ? "ok" : "error") + "</span></td>" +
          '<td title="' + escH(detail) + '">' + escH(detail.slice(0, 180)) + "</td></tr>";
      }).join("") : '<tr><td colspan="6" class="muted">No MCP calls yet.</td></tr>';

      if (h && h.ok) {
        badge.dataset.s = "ok"; badge.textContent = "up";
        const d = h.daemon || {}, q = h.queue || {}, oc = h.opencode || {}, s = h.strata || {}, lc = h.lifecycle || {};
        kvRows($("mcp-kv"), [
          ["Daemon", "http://127.0.0.1:" + (d.port || 8097) + " - pid " + (d.pid || "?") + " - " + Math.round((d.uptime_s || 0) / 60) + "m up"],
          ["Model", (s.model || "none") + " - " + (s.ready ? "ready" : s.up ? "loading" : "down")],
          ["Daemon model", h.config ? h.config.model : "--"],
          ["OpenCode", oc.up ? "up :" + (oc.port || 4097) : "down"],
          ["Queue", (q.running || 0) + " running / " + (q.queued || 0) + " queued"]
        ]);
        kvRows($("mcp-lifecycle"), [
          ["On demand", lc.auto ? "on" : "off"],
          ["Lease", lc.leased ? lc.backend + " - stops in " + (lc.idle_stop_in_s == null ? "?" : lc.idle_stop_in_s) + "s" : "none"],
          ["Engine", s.ready ? "ready" : s.up ? "loading" : "down"],
          ["Model", s.model || "none"],
          ["Connections", active + " active"]
        ]);
      } else {
        badge.dataset.s = "bad"; badge.textContent = "down";
        kvRows($("mcp-kv"), [["Daemon", (h && h.error) || "offline"]]);
        kvRows($("mcp-lifecycle"), [["Lifecycle", "daemon offline"]]);
      }
      status.textContent = "";
    } catch (e) {
      badge.dataset.s = "bad"; badge.textContent = "error";
      status.textContent = "Refresh failed: " + e.message;
    }
  }

  async function loadMcpPage() {
    await refreshMcp();
    await refreshMcpLog();
  }

  function setTab(name) {
    currentTab = name;
    const titles = { models: "Models", colab: "GLM Cloud", chat: "Chat", agents: "Agents", mcp: "MCP", monitor: "Monitor", settings: "Settings", getmore: "Get more" };
    document.title = "BoDsAiPaNeL - " + (titles[name] || name);
    for (const b of document.querySelectorAll(".tab")) b.setAttribute("aria-selected", String(b.dataset.tab === name));
    $("view-models").hidden = name !== "models";
    $("view-colab").hidden = name !== "colab";
    $("view-chat").hidden = name !== "chat";
    $("view-agents").hidden = name !== "agents";
    $("view-mcp").hidden = name !== "mcp";
    $("view-monitor").hidden = name !== "monitor";
    $("view-settings").hidden = name !== "settings";
    $("view-getmore").hidden = name !== "getmore";
    if (name === "colab") {
      loadColabPage();
      if (!colabTimer) colabTimer = setInterval(() => { if (currentTab === "colab") refreshColabStatus(); }, 3000);
    } else if (colabTimer) {
      clearInterval(colabTimer); colabTimer = null;
    }
    if (name === "agents") {
      loadAgentsPage();
      if (!agentsTimer) agentsTimer = setInterval(() => { if (currentTab === "agents") refreshAgents(); }, 2000);
      if (!agentsLogTimer) agentsLogTimer = setInterval(() => { if (currentTab === "agents") refreshAgentLogs(); }, 4000);
    } else {
      if (agentsTimer) { clearInterval(agentsTimer); agentsTimer = null; }
      if (agentsLogTimer) { clearInterval(agentsLogTimer); agentsLogTimer = null; }
    }
    if (name === "mcp") {
      loadMcpPage();
      if (!mcpTimer) mcpTimer = setInterval(() => { if (currentTab === "mcp") refreshMcp(); }, 2500);
      if (!mcpLogTimer) mcpLogTimer = setInterval(() => { if (currentTab === "mcp") refreshMcpLog(); }, 5000);
    } else {
      if (mcpTimer) { clearInterval(mcpTimer); mcpTimer = null; }
      if (mcpLogTimer) { clearInterval(mcpLogTimer); mcpLogTimer = null; }
    }
    if (name === "monitor") pollMonitor();
    if (name === "models") refresh();
    if (name === "settings") loadSettingsPage();
    if (name === "getmore") loadCatalog();
    if (name === "chat") {
      refresh(); scrollChat();
      if (chatTarget() === "cloud") refreshChatCloud();
      try { $("chat-input").focus(); } catch (e) {}
    }
  }
  document.querySelectorAll(".tab").forEach((b) => (b.onclick = () => setTab(b.dataset.tab)));

  $("mcp-refresh").onclick = () => { refreshMcp(); refreshMcpLog(); };
  $("mcp-start").onclick = async () => {
    const b = $("mcp-start"); b.disabled = true;
    $("mcp-status").textContent = "Starting the MCP daemon...";
    try {
      await api("/api/mcp/start", { method: "POST" });
      $("mcp-status").textContent = "Daemon started.";
      await refreshMcp();
    } catch (e) {
      $("mcp-status").textContent = "Start failed: " + e.message;
    }
    b.disabled = false;
  };
  $("mcp-stop").onclick = async () => {
    const b = $("mcp-stop"); b.disabled = true;
    $("mcp-status").textContent = "Stopping the MCP daemon...";
    try {
      await api("/api/mcp/stop", { method: "POST" });
      $("mcp-status").textContent = "Daemon stopped.";
      await refreshMcp();
    } catch (e) {
      $("mcp-status").textContent = "Stop failed: " + e.message;
    }
    b.disabled = false;
  };

  async function api(path, opts) {
    const r = await fetch(path, Object.assign({ cache: "no-store" }, opts || {}));
    let data = null;
    try { data = await r.json(); } catch (e) {}
    if (!r.ok) throw new Error((data && data.error) || ("HTTP " + r.status));
    return data;
  }

  function selected() { return models.find((m) => m.key === sel) || models[0]; }

  function drawContexts(want) {
    const m = selected();
    const list = (m && m.contexts) || [65536, 131072, 262144];
    const box = $("ctx"); box.innerHTML = "";
    if (!list.includes(want)) want = list.includes(262144) ? 262144 : list[list.length - 1];
    ctxSel = want;
    for (const v of list) {
      const b = document.createElement("button");
      b.type = "button"; b.textContent = kb(v); b.dataset.v = v;
      b.title = v === list[list.length - 1] ? "model maximum" : "";
      b.setAttribute("aria-pressed", String(v === ctxSel));
      b.onclick = () => { ctxSel = v; drawContexts(v); computeEst(); };
      box.appendChild(b);
    }
    $("ctxmax").textContent = "max " + kb(list[list.length - 1]);
    computeEst();
    restoreBench();
  }

  function drawModels() {
    const box = $("models"); box.innerHTML = "";
    $("modelcount").textContent = models.length ? models.length + " available" : "";
    for (const m of models) {
      const b = document.createElement("button");
      b.type = "button"; b.className = "mcard" + (m.key === sel ? " sel" : ""); b.dataset.key = m.key;
      b.innerHTML = '<span class="radio"></span><span class="mbody"><span class="mname"></span><span class="mmeta"></span></span>';
      b.querySelector(".mname").textContent = m.name;
      b.querySelector(".mmeta").textContent = m.meta + " - max " + kb(m.max_context || Math.max.apply(null, m.contexts || [0])) + (m.ready ? "" : " - downloads on first start");
      b.onclick = () => { sel = m.key; try { localStorage.setItem("bodsaipanel.model", sel); } catch (e) {} drawModels(); drawContexts(ctxSel); };
      box.appendChild(b);
    }
  }

  // --- Basalt backend -----------------------------------------------------
  function basaltSelected() { return basaltPacks.find((p) => p.path === bpackSel) || null; }

  function applyBasaltSettings(s) {
    if (!s) return;
    bctx = Number(s.basalt_ctx) || 131072;
    const set = (id, v) => { const el = $(id); if (el && v != null) el.value = String(v); };
    set("bcfg-gpu", s.basalt_gpu || "0");
    set("bcfg-ctx", s.basalt_ctx || 131072);
    set("bcfg-kv", s.basalt_kv || "int8");
    set("bcfg-vision", s.basalt_vision || "off");
    if ($("b-vision")) $("b-vision").checked = (s.basalt_vision === "dynamic");
    set("bcfg-relaxed", Number(s.basalt_relaxed || 0));
    set("bcfg-resident", s.basalt_resident === false ? "false" : "true");
    set("bcfg-vram", s.basalt_vram_reserve || 700);
    set("bcfg-ple-io", s.basalt_ple_io || "direct");
    set("bcfg-ple-inflight", s.basalt_ple_inflight || 256);
    set("bcfg-cache-disk", s.basalt_cache_disk || 0);
    set("bcfg-idle-sleep", s.basalt_idle_sleep || 0);
    set("bcfg-host", s.basalt_host || "127.0.0.1");
    set("bcfg-port", s.basalt_port || 8080);
    set("bcfg-api-key", s.basalt_api_key || "");
    basaltAutostart = s.basalt_autostart !== false;
    applyBasaltAutostart(basaltAutostart);
    drawBasaltCtx(bctx);
  }

  function applyBasaltAutostart(on) {
    basaltAutostart = !!on;
    const b = $("bcfg-autorestart");
    if (!b) return;
    b.textContent = basaltAutostart ? "Enabled" : "Disabled";
    b.title = basaltAutostart ? "Click to disable auto-restart" : "Click to enable auto-restart";
    b.setAttribute("aria-pressed", String(basaltAutostart));
  }

  function drawBasaltCtx(want) {
    const list = [65536, 131072, 262144];
    if (!list.includes(want)) want = 131072;
    bctx = want;
    const box = $("bctx"); if (!box) return;
    box.innerHTML = "";
    for (const v of list) {
      const b = document.createElement("button");
      b.type = "button"; b.textContent = kb(v); b.dataset.v = v;
      b.title = v === 262144 ? "Flash-Next maximum" : "";
      b.setAttribute("aria-pressed", String(v === bctx));
      b.onclick = () => { bctx = v; drawBasaltCtx(v); const c = $("bcfg-ctx"); if (c) c.value = String(v); computeBasaltEst(); };
      box.appendChild(b);
    }
    $("bctxmax").textContent = "max " + kb(262144);
    const c = $("bcfg-ctx"); if (c) c.value = String(bctx);
    computeBasaltEst();
  }

  function drawBasaltPacks() {
    const box = $("bpacks"); if (!box) return;
    box.innerHTML = "";
    $("bpackcount").textContent = basaltPacks.length ? basaltPacks.length + " available" : "";
    if (!basaltPacks.length) {
      const p = document.createElement("p"); p.className = "muted";
      p.textContent = "No .basalt packs found. Download one into G:\\qwen\\basalt\\models.";
      box.appendChild(p); return;
    }
    for (const pack of basaltPacks) {
      const b = document.createElement("button");
      b.type = "button"; b.className = "mcard" + (pack.path === bpackSel ? " sel" : "");
      b.dataset.path = pack.path; b.dataset.key = pack.name;
      b.innerHTML = '<span class="radio"></span><span class="mbody"><span class="mname"></span><span class="mmeta"></span></span>';
      b.querySelector(".mname").textContent = pack.name;
      const bits = [fmtN(pack.size_gb, 1) + " GiB"];
      if (!pack.complete && pack.expected_gb) bits.push("downloading - " + fmtN(pack.expected_gb, 1) + " GiB expected");
      else if (!pack.complete) bits.push("empty / downloading");
      else bits.push("ready");
      if (pack.configured) bits.push("in config");
      b.querySelector(".mmeta").textContent = bits.join(" - ");
      b.onclick = () => { bpackSel = pack.path; drawBasaltPacks(); computeBasaltEst(); };
      if (pack.configured && bStatus && bStatus.up) {
        const t = document.createElement("span"); t.className = "mtag"; t.textContent = "running"; b.appendChild(t);
      }
      box.appendChild(b);
    }
  }

  function computeBasaltEst() {
    const p = basaltSelected();
    const size = $("b-est-size"), status = $("b-est-status"), ctx = $("b-est-ctx"), fit = $("b-est-fit");
    if (!size) return;
    if (!p) {
      size.textContent = "--"; status.textContent = "no pack"; ctx.textContent = kb(bctx);
      fit.textContent = "no pack"; fit.dataset.s = "over"; return;
    }
    size.textContent = fmtN(p.size_gb, 1) + " GiB";
    if (!p.complete && p.expected_gb) status.textContent = fmtN(100 * p.size_gb / p.expected_gb, 0) + "% of " + fmtN(p.expected_gb, 1) + " GiB";
    else status.textContent = p.complete ? "ready" : "empty";
    ctx.textContent = kb(bctx);
    fit.textContent = p.complete ? "ready" : "incomplete";
    fit.dataset.s = p.complete ? "ok" : "tight";
  }

  async function loadPacks() {
    try {
      const d = await api("/api/backend/packs");
      basaltPacks = d.packs || [];
      if (!bpackSel || !basaltPacks.some((p) => p.path === bpackSel)) {
        const c = basaltPacks.find((p) => p.configured) || basaltPacks.find((p) => p.complete) || basaltPacks[0];
        bpackSel = c ? c.path : null;
      }
      drawBasaltPacks(); computeBasaltEst();
    } catch (e) {
      $("bpackcount").textContent = "unavailable";
    }
  }

  async function loadBackendStatus() {
    try {
      const d = await api("/api/backend/status");
      bStatus = d;
      strataModels = Array.isArray(d.strata_models) ? d.strata_models : [];
      drawBackendSwitch();
      const badge = $("backend-badge");
      if (badge) { badge.textContent = d.backend; badge.dataset.s = d.backend === "basalt" ? "ok" : "idle"; }
      const cfgPath = $("b-config-path"); if (cfgPath && d.dirs) cfgPath.textContent = d.dirs.config || "";
      const url = d.url || "http://127.0.0.1:8080";
      const p = d.pack ? d.pack.name + " (" + fmtN(d.pack.size_gb, 1) + " GiB" + (d.pack.complete ? "" : ", downloading") + ")" : "none";
      $("backend-note").textContent = "Basalt " + url + " is " + (d.up ? "UP" : "down") + " - pack: " + p +
        " - log: " + (d.log || "");
      if ($("mb-open")) $("mb-open").href = url + "/";
      $("bstart").disabled = !!d.up || !basaltPacks.length;
      $("bstop").disabled = !d.up;
      drawBasaltPacks();
      return d;
    } catch (e) {
      $("backend-note").textContent = "Backend status failed: " + e.message;
      return null;
    }
  }

  async function loadBackendLogs() {
    try {
      const d = await api("/api/backend/logs?tail=200");
      $("blogwrap").hidden = false;
      $("blog").textContent = d.log || "(no Basalt log yet)";
    } catch (e) { $("blogwrap").hidden = false; $("blog").textContent = "Log unavailable: " + e.message; }
  }

  async function loadBasaltPage() {
    bLoaded = true;
    try { applyBasaltSettings(await api("/api/settings")); } catch (e) {}
    await loadPacks();
    await loadBackendStatus();
  }

  function basaltCfgPayload() {
    return {
      basalt_gpu: $("bcfg-gpu").value.trim(), basalt_ctx: Number($("bcfg-ctx").value),
      basalt_kv: $("bcfg-kv").value, basalt_vision: $("bcfg-vision").value,
      basalt_relaxed: Number($("bcfg-relaxed").value),
      basalt_resident: $("bcfg-resident").value === "true",
      basalt_vram_reserve: Number($("bcfg-vram").value),
      basalt_ple_io: $("bcfg-ple-io").value,
      basalt_ple_inflight: Number($("bcfg-ple-inflight").value),
      basalt_cache_disk: Number($("bcfg-cache-disk").value),
      basalt_idle_sleep: Number($("bcfg-idle-sleep").value),
      basalt_host: $("bcfg-host").value.trim(), basalt_port: Number($("bcfg-port").value),
      basalt_api_key: $("bcfg-api-key").value
    };
  }

  async function saveBasaltCfg(withPack) {
    const payload = basaltCfgPayload();
    if (withPack && bpackSel) payload.pack = bpackSel;
    const r = await api(withPack ? "/api/backend/select" : "/api/backend/config",
      { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(payload) });
    if (r.settings) applyBasaltSettings(r.settings);
    drawBasaltCtx(Number($("bcfg-ctx").value));
    await loadBackendStatus();
    return r;
  }

  function markBasaltRunning() {
    const configured = bStatus && bStatus.pack ? bStatus.pack.path : null;
    document.querySelectorAll("#bpacks .mcard").forEach((b) => {
      const on = !!configured && b.dataset.path === configured && bStatus && bStatus.up;
      b.classList.toggle("sel", on || b.dataset.path === bpackSel);
      const tag = b.querySelector(".mtag");
      if (on && !tag) { const t = document.createElement("span"); t.className = "mtag"; t.textContent = "running"; b.appendChild(t); }
      else if (!on && tag) tag.remove();
    });
  }

  function drawBackendSwitch() {
    const btn = document.querySelector('#backend-seg button[data-backend="strata"]');
    const known = Array.isArray(strataModels);
    const empty = known && !strataModels.length;
    if (btn) {
      btn.disabled = empty;
      btn.title = empty ? "No Strata models are installed - install one from Get more first"
                        : (known ? strataModels.length + " Strata model(s) installed" : "");
    }
    const note = $("backend-strata-note");
    if (note) {
      note.hidden = !(backend === "basalt" && empty);
      note.textContent = "Strata fallback has no installed models.";
    }
    updateDefaultsScope();
  }

  function updateDefaultsScope() {
    const isB = backend === "basalt";
    const title = $("set-defaults-title");
    if (title) title.textContent = "Launch defaults" + (isB ? " (Strata only)" : "");
    const note = $("set-defaults-note");
    if (!note) return;
    if (isB) {
      note.textContent = "Strata only - Basalt starts from the Engine settings card on Models. "
        + "The saved Strata default" + (setDefaultsModel ? " (" + setDefaultsModel + ")" : "")
        + " is kept but not used while Basalt is the backend.";
    } else {
      note.textContent = "Used when a start request does not name them.";
    }
  }

  async function loadBackendInfo() {
    try {
      const d = await api("/api/backend/status");
      bStatus = d;
      strataModels = Array.isArray(d.strata_models) ? d.strata_models : [];
    } catch (e) {
      if (!Array.isArray(strataModels)) strataModels = [];
    }
    drawBackendSwitch();
    return strataModels;
  }

  function applyBackend(forceLoad) {
    const isB = backend === "basalt";
    $("strata-card").hidden = isB;
    $("basalt-card").hidden = !isB;
    $("basalt-engine-card").hidden = !isB;
    document.querySelectorAll("#backend-seg button").forEach((b) =>
      b.setAttribute("aria-pressed", String(b.dataset.backend === backend)));
    $("backend-badge").textContent = isB ? "basalt" : "strata";
    $("backend-badge").dataset.s = isB ? "ok" : "idle";
    if ($("m-unload")) $("m-unload").textContent = isB ? "Stop model" : "Unload (free RAM)";
    if ($("m-load")) $("m-load").textContent = isB ? "Start model" : "Load";
    $("side-hint").innerHTML = isB
      ? '<p><b>Basalt is the default backend.</b> Stop frees the server and its engine. The API stays at <code>127.0.0.1:8080/v1</code>; OpenCode uses the same URL.</p><p>Helper: <code>127.0.0.1:8099</code></p>'
      : '<p><b>Strata fallback.</b> Stop unloads the model and frees the RAM. The model API stays at <code>127.0.0.1:8080/v1</code>.</p><p>Helper: <code>127.0.0.1:8099</code></p>';
    drawBackendSwitch();
    if (catData) drawCatModels();
    if (isB) { if (forceLoad || !bLoaded) loadBasaltPage(); }
    else bLoaded = false;
  }

  async function setBackend(name) {
    if (name !== "basalt" && name !== "strata") return;
    if (name === backend) return;
    if (name === "strata" && !(Array.isArray(strataModels) && strataModels.length)) {
      await loadBackendInfo();
    }
    if (name === "strata" && Array.isArray(strataModels) && !strataModels.length) {
      $("backend-note").textContent = "No Strata models are installed - install one from Get more first";
      drawBackendSwitch();
      return;
    }
    try {
      const s = await api("/api/settings", { method: "POST", headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ backend: name }) });
      backend = s.backend;
      applyBackend(true);
      await refresh();
    } catch (e) {
      $("backend-note").textContent = "Backend switch failed: " + e.message;
    }
  }

  function refreshBasaltState(st) {
    const dot = $("dot");
    if (st.serving) {
      dot.className = "dot on"; $("pilltext").textContent = "online";
      if (st.served && st.served !== "basalt") {
        $("bstatus").textContent = "Another engine (" + st.served + ") answers on " + ((bStatus && bStatus.url) || "8080") +
          ". Stop it before starting Basalt.";
      } else {
        $("bstatus").textContent = "Serving " + (st.model_id || "Basalt") + " - " + (st.context || 0).toLocaleString() + " tokens";
      }
      $("bstart").textContent = "Start model";
      $("bstart").disabled = true;
      $("bstop").disabled = false;
      $("brestart").disabled = false;
      markBasaltRunning();
    } else {
      dot.className = "dot"; $("pilltext").textContent = "idle";
      $("bstatus").textContent = "No Basalt server on " + ((bStatus && bStatus.url) || "127.0.0.1:8080") +
        ". Pick a pack and press Start.";
      $("bstart").textContent = "Start model";
      $("bstart").disabled = !basaltPacks.length;
      $("bstop").disabled = true;
      $("brestart").disabled = true;
    }
    if (st.crashed && st.last) {
      $("crashbanner").hidden = false;
      $("crashinfo").textContent = "Was serving " + (st.last.api || st.last.model_key || "Basalt") +
        " at " + kb(st.last.context || 0) + ". The server is unreachable - nothing is starting.";
      $("crash-restart").textContent = "Restart Basalt";
      lastCrash = st.last;
    } else {
      $("crashbanner").hidden = true; lastCrash = null;
    }
    const now = Date.now();
    if (now - (refreshBasaltState.at || 0) > 8000) {
      refreshBasaltState.at = now;
      loadBackendStatus();
    }
  }

  let sysTotals = { ram: 93.4, vram: 15.9 };
  function computeEst() {
    const m = selected(); if (!m) return;
    const e = m.est || {};
    const kv = (e.kv_kb_per_token || 10) * 1024 * ctxSel / 1e9;
    const ram = (e.ram_base_gb || 0) + kv;
    const vram = (e.vram_base_gb || 0) + (ctxSel >= 524288 ? 0.4 : 0.2);
    $("est-ram").textContent = "~" + ram.toFixed(1) + " GB";
    $("est-vram").textContent = "~" + Math.min(vram, sysTotals.vram).toFixed(1) + " GB";
    $("est-ctx").textContent = kb(ctxSel);
    const fit = $("est-fit");
    if (ram <= sysTotals.ram - 4 && vram <= sysTotals.vram - 0.5) {
      fit.textContent = "fits"; fit.dataset.s = "ok";
    } else if (ram <= sysTotals.ram && vram <= sysTotals.vram + 1.5) {
      fit.textContent = "tight"; fit.dataset.s = "tight";
    } else {
      fit.textContent = "over"; fit.dataset.s = "over";
    }
  }

  async function loadModels() {
    try {
      const data = await api("/api/models");
      models = data.models;
      if ($("restore-models")) $("restore-models").hidden = !(data.hidden_count > 0);
      let saved = null;
      try { saved = localStorage.getItem("bodsaipanel.model"); } catch (e) {}
      sel = (saved && models.some((m) => m.key === saved)) ? saved : (models[0] && models[0].key);
      drawModels(); drawContexts(ctxSel);
    } catch (e) {
      $("status").textContent = "Helper is not running - start it with start-panel.bat";
    }
  }

  function escH(s) { return String(s == null ? "" : s).replace(/[&<>"]/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;" }[c])); }
  function fmtN(v, d) { if (v == null || isNaN(v)) return "--"; const n = Number(v); return n.toLocaleString(undefined, { maximumFractionDigits: d == null ? 0 : d, minimumFractionDigits: d == null ? 0 : d }); }
  function fmtGB(v) { return v == null ? "--" : (v / 1073741824).toFixed(1) + " GB"; }
  function showMonOff(msg) {
    $("monplaceholder").hidden = false;
    $("monlive").hidden = true;
    $("monbasalt").hidden = true;
    $("monmsg").textContent = msg || "No model is running. Start one on the Models tab.";
  }
  async function pollMonitor() {
    if (currentTab !== "monitor") return;
    if (backend === "basalt") return pollBasaltMonitor();
    let m;
    try { m = await api("/api/engine/metrics"); }
    catch (e) {
      const msg = String(e.message || "");
      showMonOff(msg.indexOf("engine-not-running") >= 0 || msg.indexOf("HTTP 503") === 0
        ? "No model is running. Start one on the Models tab."
        : "Engine error: " + msg);
      return;
    }
    $("monplaceholder").hidden = true;
    $("monlive").hidden = false;
    $("monbasalt").hidden = true;
    renderMetrics(m);
  }

  async function pollBasaltMonitor() {
    if (monBBusy) return;
    monBBusy = true;
    const res = await Promise.allSettled([
      api("/api/basalt/health"), api("/api/basalt/metrics"), api("/api/sys")]);
    monBBusy = false;
    const h = res[0].status === "fulfilled" ? res[0].value : null;
    const m = res[1].status === "fulfilled" ? res[1].value : null;
    const sys = res[2].status === "fulfilled" ? res[2].value : null;
    if (!h && !m) {
      showMonOff("Basalt is not answering on " + ((bStatus && bStatus.url) || "127.0.0.1:8080") +
        ". Start it on the Models tab.");
      return;
    }
    $("monplaceholder").hidden = true;
    $("monlive").hidden = true;
    $("monbasalt").hidden = false;
    renderBasaltMonitor(h, m, sys);
    if (sys) applySys(sys);
  }

  function renderBasaltMonitor(h, m, sys) {
    h = h || {}; m = m || {};
    const live = m.live || {}, eng = m.engine || {}, totals = m.totals || {},
          reqs = m.requests || [], best = m.best || {};
    const load = (live.load && typeof live.load === "object") ? live.load : (h.load || {});
    const loading = !!h.loading || live.state === "loading";
    let state = live.state || (h.loaded ? "idle" : "unloaded");
    if (loading) state = "loading";
    const pct = h.percent != null ? Number(h.percent) : (load.percent != null ? Number(load.percent) : null);
    const gib = h.gib != null ? Number(h.gib) : (load.gib != null ? Number(load.gib) : null);
    const badge = $("mb-state"); badge.textContent = state; badge.dataset.s = state;
    let label = "Waiting for a request", detail = "", bar = 0;
    if (state === "loading") {
      label = "Loading weights";
      bar = pct != null && isFinite(pct) ? Math.max(0, Math.min(100, pct)) : 0;
      detail = (gib != null ? fmtN(gib, 1) + " GiB placed" : "loading") +
        (live.queued ? " - " + fmtN(live.queued) + " queued" : "");
    } else if (state === "generating") {
      label = "Generating";
      detail = fmtN(live.generated) + " tokens at " + fmtN(live.tok_s, 1) + " tok/s";
    } else if (state === "reading") {
      label = "Reading prompt";
      detail = live.prompt_tokens != null ? fmtN(live.prompt_tokens) + " prompt tokens" : "reading";
    } else if (state === "asleep") {
      label = "Asleep"; detail = "The next request wakes it.";
    } else if (state === "unloaded") {
      label = "Model unloaded"; detail = "Start it on the Models tab.";
    } else {
      const last = reqs[0];
      if (last) detail = "Last: " + fmtN(last.output_tokens) + " tokens" +
        (last.decode_tok_s ? " at " + fmtN(last.decode_tok_s, 1) + " tok/s" : "");
    }
    $("mb-label").textContent = label;
    $("mb-detail").textContent = detail;
    $("mb-bar").style.width = bar + "%";

    let speed = live.tok_s;
    if (speed == null && best.decode) speed = best.decode.tok_s;
    if (speed == null && reqs[0]) speed = reqs[0].decode_tok_s;
    $("mb-speed").textContent = speed == null ? "--" : fmtN(speed, 1);
    $("mb-speed-label").textContent = state === "generating" ? "decode now" : "best / last";
    const slots = live.slots || {};
    $("mb-slots").textContent = (slots.active != null ? slots.active : 0) + " / " +
      (slots.total != null ? slots.total : "--") + " active - queue " +
      (live.queued != null ? live.queued : (slots.queue_depth != null ? slots.queue_depth : 0));
    const bestPre = best.prefill && best.prefill.tok_s;
    const pre = live.prefill_tok_s_mean != null ? live.prefill_tok_s_mean : bestPre;
    $("mb-prefill").textContent = pre == null ? "--" : fmtN(pre, 0) + " t/s";
    if (speed != null && state === "generating") { sparkB.push(speed); if (sparkB.length > 60) sparkB.shift(); }
    const mx = Math.max.apply(null, sparkB.concat([1]));
    $("mb-spark").setAttribute("points", sparkB.map((v, i) =>
      ((sparkB.length < 2 ? 0 : i / (sparkB.length - 1) * 260) + "," + (46 - (v / mx) * 40))).join(" "));

    let outSum = 0;
    for (const r of reqs) outSum += Number(r.output_tokens) || 0;
    kvRows($("mb-model"), [
      ["Model", h.model || eng.model || "--"],
      ["Loaded", h.loaded ? "yes" : (loading ? "loading" : "no")],
      ["Max context", (h.max_context || eng.max_context) ? fmtN(h.max_context || eng.max_context) : "--"],
      ["Slots", (slots.total != null ? slots.total : "--")],
      ["Server", (bStatus && bStatus.url) || "127.0.0.1:8080"]
    ]);
    kvRows($("mb-experts"), [
      ["Requests", fmtN(totals.requests)],
      ["Prompt tokens", fmtN(totals.prompt != null ? totals.prompt : totals.prompt_tokens)],
      ["Reused tokens", fmtN(totals.reused)],
      ["Out (recent)", fmtN(outSum)],
      ["Decode time", totals.decode_ms != null ? fmtN(Number(totals.decode_ms) / 1000, 1) + " s" : "--"],
      ["Expert slots", eng.expert_slots != null ? fmtN(eng.expert_slots) : "--"]
    ]);
    const em = m.experts_map;
    const tiers = [0, 0, 0, 0];
    let tierTotal = null;
    if (em && Array.isArray(em.tier)) {
      tierTotal = em.total || em.tier.length;
      for (const t of em.tier) if (t >= 0 && t < 4) tiers[t]++;
    }
    const spill = eng.spill || {};
    const rows = document.createElement("div");
    kvRows(rows, [
      ["Tier: VRAM", tierTotal == null ? "--" : fmtN(tiers[0])],
      ["Tier: peer", tierTotal == null ? "--" : fmtN(tiers[1])],
      ["Tier: RAM", tierTotal == null ? "--" : fmtN(tiers[2])],
      ["Tier: SSD", tierTotal == null ? "--" : fmtN(tiers[3])],
      ["SSD experts", spill.experts != null ? fmtN(spill.experts) + (spill.total ? " / " + fmtN(spill.total) : "") : "--"]
    ]);
    const expertBox = $("mb-experts");
    expertBox.innerHTML += rows.innerHTML;

    if (sys && sys.vram_total_mb) {
      const used = Number(sys.vram_used_mb) || 0, total = Number(sys.vram_total_mb) || 0;
      $("mb-gpuutil").textContent = (sys.gpu_util != null ? sys.gpu_util + "% util" : "");
      $("mb-vram").style.width = total ? Math.round(100 * used / total) + "%" : "0%";
      kvRows($("mb-hw"), [
        ["GPU", sys.gpu_name || "GPU"],
        ["VRAM", fmtN(used / 1024, 1) + " / " + fmtN(total / 1024, 1) + " GB"],
        ["RAM", sys.ram_free_gb != null ? sys.ram_free_gb + " / " + sys.ram_total_gb + " GB free" : "--"],
        ["G: free", sys.free_gb != null ? sys.free_gb + " GB" : "--"]
      ]);
    } else {
      kvRows($("mb-hw"), [["GPU", "--"], ["VRAM", "--"], ["RAM", "--"], ["G: free", "--"]]);
    }

    $("mb-count").textContent = totals.requests ? fmtN(totals.requests) + " total" : "";
    if (!reqs.length) {
      $("mb-rows").innerHTML = '<tr><td colspan="7" class="muted">No requests yet</td></tr>';
    } else {
      $("mb-rows").innerHTML = reqs.slice(0, 8).map((r) => {
        const t = new Date((r.time || 0) * 1000).toLocaleTimeString([], { hour: "2-digit", minute: "2-digit", second: "2-digit" });
        const fresh = r.prompt_tokens == null ? null : Math.max(0, r.prompt_tokens - (r.reused || 0));
        const pr = fresh > 0 && r.prompt_ms > 0 ? fresh / (r.prompt_ms / 1000) : null;
        return "<tr><td>" + escH(t) + "</td><td>" + escH(r.finish || "") + "</td><td class=\"n\">" +
          fmtN(r.prompt_tokens) + "</td><td class=\"n\">" + fmtN(r.output_tokens) + "</td><td class=\"n\">" +
          fmtN(pr) + "</td><td class=\"n\">" + fmtN(r.decode_tok_s, 1) + "</td><td class=\"n\">" +
          fmtN(r.duration_s, 1) + "s</td></tr>";
      }).join("");
    }
  }
  function kvRows(el, rows) {
    el.innerHTML = rows.map(([k, v]) => "<span>" + escH(k) + "</span><b>" + escH(v) + "</b>").join("");
  }
  function renderMetrics(m) {
    const live = m.live || {}, hw = m.hardware || {}, eng = m.engine || {}, reqs = m.requests || [], totals = m.totals || {};
    const state = live.state || "idle";
    const badge = $("m-state"); badge.textContent = state; badge.dataset.s = state;
    let label = "Waiting for a request", detail = "", pct = 0;
    if (state === "reading") {
      label = "Reading prompt";
      if (live.prompt_total) { pct = 100 * (live.prompt_read || 0) / live.prompt_total; detail = fmtN(live.prompt_read) + " / " + fmtN(live.prompt_total) + " tokens"; }
      else detail = fmtN(live.prompt_tokens) + " tokens";
    } else if (state === "generating") {
      label = "Generating";
      pct = live.max_tokens ? Math.min(100, 100 * (live.generated || 0) / live.max_tokens) : 0;
      detail = fmtN(live.generated) + " tokens at " + fmtN(live.tok_s, 1) + " tok/s";
    } else if (state === "unloaded") {
      label = "Unloaded"; detail = "Press Load to bring the model back.";
    } else {
      const last = reqs[0];
      if (last) detail = "Last: " + fmtN(last.output_tokens) + " tokens" + (last.decode_tok_s ? " at " + fmtN(last.decode_tok_s, 1) + " tok/s" : "");
    }
    $("m-label").textContent = label; $("m-detail").textContent = detail; $("m-bar").style.width = pct + "%";

    const speed = state === "generating" ? live.tok_s
      : (totals.decode_ms > 0 && totals.output_tokens > 0 ? totals.output_tokens / (totals.decode_ms / 1000) : (reqs[0] && reqs[0].decode_tok_s));
    $("m-speed").textContent = speed == null ? "--" : fmtN(speed, 1);
    $("m-speed-label").textContent = state === "generating" ? "decode now" : "run average";
    const readTok = totals.prompt_tokens ? (totals.prompt_tokens - (totals.reused || 0)) : 0;
    const avgPre = totals.prompt_ms > 0 && readTok > 0 ? readTok / (totals.prompt_ms / 1000) : null;
    const pre = state !== "idle" && live.prefill_tok_s_mean != null ? live.prefill_tok_s_mean : avgPre;
    $("m-prefill").textContent = pre == null ? "--" : fmtN(pre, 0) + " t/s";
    $("m-req").textContent = totals.requests ? fmtN(totals.prompt_tokens / totals.requests) + " in / " + fmtN(totals.output_tokens / totals.requests, 1) + " out" : "--";
    if (speed != null && state === "generating") { sparkData.push(speed); if (sparkData.length > 60) sparkData.shift(); }
    const mx = Math.max.apply(null, sparkData.concat([1]));
    $("m-spark").setAttribute("points", sparkData.map((v, i) => ((sparkData.length < 2 ? 0 : i / (sparkData.length - 1) * 260) + "," + (46 - (v / mx) * 40))).join(" "));

    kvRows($("m-model"), [["Model", eng.model || "--"], ["Max context", eng.max_context ? fmtN(eng.max_context) : "--"],
                          ["Parallel", live.parallel || 1], ["Expert slots", eng.expert_slots ? fmtN(eng.expert_slots) : "--"],
                          ["Cache", eng.expert_cache_mib ? fmtN(eng.expert_cache_mib / 1024, 1) + " GB" : "--"]]);

    const vu = hw.gpu_mem_used, vt = hw.gpu_mem_total;
    $("m-gpuutil").textContent = hw.gpu_util == null ? "" : hw.gpu_util + "% util";
    $("m-vram").style.width = (vu != null && vt) ? Math.round(100 * vu / vt) + "%" : "0%";
    kvRows($("m-gpu"), [["GPU", (m.hardware_static && m.hardware_static.gpu_name) || hw.gpu_name || "GPU"],
                        ["VRAM", vu != null && vt ? fmtN(vu / 1073741824, 1) + " / " + fmtN(vt / 1073741824, 1) + " GB" : "--"],
                        ["Temp", hw.gpu_temp == null ? "--" : fmtN(hw.gpu_temp) + " C"],
                        ["Power", hw.gpu_power == null ? "--" : fmtN(hw.gpu_power) + " W"]]);

    const ru = hw.ram_used, rt = hw.ram_total;
    $("m-ram").style.width = (ru != null && rt) ? Math.round(100 * ru / rt) + "%" : "0%";
    kvRows($("m-ramkv"), [["Used", ru != null && rt ? fmtGB(ru) + " / " + fmtGB(rt) : "--"]]);

    const rows = reqs.slice(0, 8);
    $("m-count").textContent = totals.requests ? fmtN(totals.requests) + " total" : "";
    if (!rows.length) {
      $("m-rows").innerHTML = '<tr><td colspan="7" class="muted">No requests yet</td></tr>';
    } else {
      $("m-rows").innerHTML = rows.map((r) => {
        const t = new Date((r.time || 0) * 1000).toLocaleTimeString([], { hour: "2-digit", minute: "2-digit", second: "2-digit" });
        const fresh = r.prompt_tokens == null ? null : Math.max(0, r.prompt_tokens - (r.reused || 0));
        const pr = fresh > 0 && r.prompt_ms > 0 ? fresh / (r.prompt_ms / 1000) : null;
        return "<tr><td>" + escH(t) + "</td><td>" + escH(r.finish || "") + "</td><td class=\"n\">" + fmtN(r.prompt_tokens) + "</td><td class=\"n\">" + fmtN(r.output_tokens) + "</td><td class=\"n\">" + fmtN(pr) + "</td><td class=\"n\">" + fmtN(r.decode_tok_s, 1) + "</td><td class=\"n\">" + fmtN(r.duration_s, 1) + "s</td></tr>";
      }).join("");
    }
  }

  const CHAT_KEY = "bodsaipanel.chat";
  const CHAT_TARGET_KEY = "bodsaipanel.chattarget";
  let chat = [], chatAbort = null, chatStreaming = false;

  function chatTarget() {
    const el = $("chat-target");
    return el && el.value === "cloud" ? "cloud" : "local";
  }
  async function refreshChatCloud() {
    const el = $("chat-model"); if (!el) return;
    try {
      const st = await api("/api/colab/status");
      if (st.connected) el.textContent = "GLM Cloud - " + (st.model_id || "GLM-5.3-Flash");
      else el.textContent = "cloud offline";
    } catch (e) { el.textContent = "cloud offline"; }
  }

  function saveChat() { try { localStorage.setItem(CHAT_KEY, JSON.stringify(chat)); } catch (e) {} }
  function loadChat() {
    try {
      const a = JSON.parse(localStorage.getItem(CHAT_KEY) || "[]");
      chat = Array.isArray(a) ? a.filter((m) => m && (m.role === "user" || m.role === "assistant"))
        .map((m) => ({ role: m.role, content: String(m.content || ""), reasoning: String(m.reasoning || "") })) : [];
    } catch (e) { chat = []; }
  }
  function scrollChat() { const log = $("chat-log"); log.scrollTop = log.scrollHeight; }
  function setChatModel(st) {
    const el = $("chat-model"); if (!el) return;
    if (chatTarget() === "cloud") return;
    if (st && st.serving) {
      const served = st.served || st.backend;
      const m = models.find((x) => x.api === st.model_id);
      el.textContent = served === "basalt"
        ? ("Basalt - " + (st.model_id || "model"))
        : (m ? m.name : (st.model_id || "model"));
      return;
    } else {
      el.textContent = "No model running - start one on the Models tab";
    }
  }
  function bubbleEl(role, text, idx) {
    const d = document.createElement("div");
    d.className = "msg " + role; d.dataset.idx = String(idx);
    const r = document.createElement("span"); r.className = "role";
    r.textContent = role === "user" ? "You" : "Assistant";
    const b = document.createElement("span"); b.className = "msgbody"; b.textContent = text || "";
    d.appendChild(r); d.appendChild(b);
    return d;
  }
  function thinkEl(text, idx) {
    const d = document.createElement("div");
    d.className = "think"; d.dataset.idx = String(idx);
    const r = document.createElement("span"); r.className = "role"; r.textContent = "Thinking";
    const b = document.createElement("span"); b.className = "thinkbody"; b.textContent = text || "";
    d.appendChild(r); d.appendChild(b);
    return d;
  }
  function renderChat() {
    const log = $("chat-log"); log.innerHTML = "";
    if (!chat.length) {
      const e = document.createElement("div"); e.className = "chatempty";
      e.textContent = "Ask anything. It runs on this PC."; log.appendChild(e); return;
    }
    chat.forEach((m, idx) => {
      if (m.role === "user") { log.appendChild(bubbleEl("user", m.content, idx)); return; }
      if (m.reasoning) log.appendChild(thinkEl(m.reasoning, idx));
      log.appendChild(bubbleEl("assistant", m.content, idx));
    });
    scrollChat();
  }
  function updateChatSpeed(t0, tok, usage) {
    const secs = (performance.now() - t0) / 1000;
    if (secs <= 0.15) return;
    const used = usage != null ? usage : tok;
    $("chat-speed").textContent = used > 0 ? "~" + fmtN(used / secs, 1) + " tok/s" : "";
  }
  async function sendChat() {
    if (chatStreaming) return;
    const ta = $("chat-input"); const text = (ta.value || "").trim();
    if (!text) return;
    ta.value = "";
    chat.push({ role: "user", content: text, reasoning: "" });
    chat.push({ role: "assistant", content: "", reasoning: "" });
    const ai = chat.length - 1;
    renderChat(); saveChat();
    const log = $("chat-log");
    const bubble = log.querySelector('.msg.assistant[data-idx="' + ai + '"]');
    const body = bubble ? bubble.querySelector(".msgbody") : null;
    let thinkNode = null, thinkBody = null;
    chatStreaming = true;
    $("chat-send").disabled = true; $("chat-stop").hidden = false;
    $("chat-status").textContent = ""; $("chat-speed").textContent = "";
    const ac = new AbortController(); chatAbort = ac;
    const t0 = performance.now();
    const target = chatTarget();
    if (target === "cloud") refreshChatCloud();
    let tok = 0, usage = null, aborted = false, engineDown = false, cloudDown = false, errOther = "";
    const payload = { messages: chat.slice(0, ai).map((m) => ({ role: m.role, content: m.content })), max_tokens: 2048, target: target };
    try {
      const r = await fetch("/api/chat", { method: "POST", signal: ac.signal,
        headers: { "Content-Type": "application/json" }, body: JSON.stringify(payload) });
      if (!r.ok) {
        if (target === "cloud" && r.status === 503) cloudDown = true;
        else if (r.status === 503) engineDown = true;
        let em = ""; try { const d = await r.json(); em = (d && d.error) || ""; } catch (e) {}
        if (em.indexOf("engine-not-running") >= 0) engineDown = true;
        if (em.indexOf("cloud-not-connected") >= 0) cloudDown = true;
        throw new Error("engine HTTP " + r.status);
      }
      const reader = r.body.getReader(); const dec = new TextDecoder(); let buf = "";
      outer:
      while (true) {
        const rd = await reader.read();
        if (rd.done) break;
        buf += dec.decode(rd.value, { stream: true });
        let nl;
        while ((nl = buf.indexOf("\n")) >= 0) {
          const line = buf.slice(0, nl).replace(/\r$/, ""); buf = buf.slice(nl + 1);
          if (line.indexOf("data:") !== 0) continue;
          const data = line.slice(5).trim();
          if (data === "[DONE]") break outer;
          let j; try { j = JSON.parse(data); } catch (e) { continue; }
          if (j.usage && j.usage.completion_tokens != null) usage = j.usage.completion_tokens;
          const delta = ((j.choices || [{}])[0] || {}).delta || {};
          if (delta.reasoning_content) {
            chat[ai].reasoning += delta.reasoning_content; tok++;
            if (!thinkNode) { thinkNode = thinkEl("", ai); log.insertBefore(thinkNode, bubble); thinkBody = thinkNode.querySelector(".thinkbody"); }
            if (thinkBody) thinkBody.textContent = chat[ai].reasoning;
          }
          if (typeof delta.content === "string" && delta.content) {
            chat[ai].content += delta.content; tok++;
            if (body) body.textContent = chat[ai].content;
          }
          if (delta.reasoning_content || delta.content) { scrollChat(); updateChatSpeed(t0, tok, usage); }
        }
      }
    } catch (e) {
      if (ac.signal.aborted) aborted = true;
      else if (engineDown || cloudDown) { /* flagged */ }
      else {
        const s = String(e.message || "");
        if (s.indexOf("503") >= 0) { if (target === "cloud") cloudDown = true; else engineDown = true; }
        else errOther = s || "request failed";
      }
    } finally {
      const cur = chat[ai];
      const had = cur && (cur.content || cur.reasoning);
      if ((aborted || engineDown || cloudDown || errOther) && cur && !had) { chat.pop(); renderChat(); }
      if (aborted && chat.length) { $("chat-status").textContent = "stopped"; }
      else if (cloudDown) { $("chat-status").textContent = "cloud offline - start the tunnel on the GLM Cloud tab."; $("chat-speed").textContent = ""; refreshChatCloud(); }
      else if (engineDown) { $("chat-status").textContent = "No model is running - start one on the Models tab."; $("chat-speed").textContent = ""; }
      else if (errOther) { $("chat-status").textContent = "Error: " + errOther; $("chat-speed").textContent = ""; }
      else if (usage != null || tok > 0) { updateChatSpeed(t0, tok, usage); }
      chatStreaming = false; chatAbort = null;
      $("chat-send").disabled = false; $("chat-stop").hidden = true;
      saveChat();
    }
  }
  $("chat-send").onclick = sendChat;
  $("chat-stop").onclick = () => { if (chatAbort) chatAbort.abort(); };
  $("chat-new").onclick = () => {
    if (chatStreaming && chatAbort) chatAbort.abort();
    chat = []; saveChat(); renderChat();
    $("chat-status").textContent = ""; $("chat-speed").textContent = ""; $("chat-input").value = "";
  };
  $("chat-input").addEventListener("keydown", (e) => {
    if (e.key === "Enter" && !e.shiftKey) { e.preventDefault(); sendChat(); }
  });
  loadChat(); renderChat();
  try {
    if (localStorage.getItem(CHAT_TARGET_KEY) === "cloud") $("chat-target").value = "cloud";
  } catch (e) {}
  if (chatTarget() === "cloud") $("chat-input").placeholder = "Message GLM-5.3-Flash on Colab...";
  $("chat-target").onchange = () => {
    try { localStorage.setItem(CHAT_TARGET_KEY, chatTarget()); } catch (e) {}
    if (chatTarget() === "cloud") {
      $("chat-input").placeholder = "Message GLM-5.3-Flash on Colab...";
      refreshChatCloud();
    } else {
      $("chat-input").placeholder = "Message the local model...";
      refresh();
    }
  };
  setInterval(() => {
    if (currentTab === "chat" && chatTarget() === "cloud") refreshChatCloud();
  }, 10000);

  function markRunning(key) {
    for (const b of document.querySelectorAll(".mcard")) {
      const on = b.dataset.key === key;
      b.classList.toggle("sel", on || b.dataset.key === sel);
      const tag = b.querySelector(".mtag");
      if (on && !tag) {
        const t = document.createElement("span"); t.className = "mtag"; t.textContent = "running"; b.appendChild(t);
      } else if (!on && tag) tag.remove();
    }
  }

  const ADV_KEY = "bodsaipanel.adv";
  const ADV_DEFAULTS = { kv: "int8", mtp: "off", vision: "off", parallel: "1", effort: "high", idle: "off" };
  let adv = Object.assign({}, ADV_DEFAULTS), lastCrash = null, presets = {};

  function loadAdv() {
    try {
      const s = JSON.parse(localStorage.getItem(ADV_KEY) || "{}");
      for (const k in ADV_DEFAULTS) if (s[k] != null && String(s[k]) !== "") adv[k] = String(s[k]);
    } catch (e) {}
    applyAdv();
  }
  function applyAdv() { for (const k in ADV_DEFAULTS) { const el = $("adv-" + k); if (el) el.value = adv[k]; } }
  function bindAdv() {
    for (const k in ADV_DEFAULTS) {
      const el = $("adv-" + k); if (!el) continue;
      if (!Array.prototype.some.call(el.options, (o) => o.value === adv[k])) adv[k] = ADV_DEFAULTS[k];
      el.value = adv[k];
      el.onchange = () => { adv[k] = el.value; try { localStorage.setItem(ADV_KEY, JSON.stringify(adv)); } catch (e) {} };
    }
  }

  const BENCH_KEY = "bodsaipanel.bench";
  function benchStore() { try { return JSON.parse(localStorage.getItem(BENCH_KEY) || "{}"); } catch (e) { return {}; } }
  function benchIdent() { const m = selected(); return (m ? m.key : "") + "@" + ctxSel; }
  function renderBench(r) {
    const box = $("bench-result");
    if (!r) { box.hidden = true; return; }
    box.hidden = false;
    $("bench-tok").textContent = fmtN(r.completion_tokens);
    $("bench-sec").textContent = fmtN(r.seconds, 2) + " s";
    $("bench-tps").textContent = fmtN(r.tok_per_s, 1) + " tok/s";
    $("bench-ptok").textContent = fmtN(r.prompt_tokens);
    $("bench-content").textContent = r.content || "";
    $("bench-model").textContent = r.model_id || "";
  }
  function restoreBench() { renderBench(benchStore()[benchIdent()] || null); }
  async function runBench() {
    const prompt = $("bench-prompt").value || "";
    const mt = Math.max(1, Math.min(8192, parseInt($("bench-max").value, 10) || 128));
    const b = $("bench-run"); b.disabled = true;
    $("bench-status").textContent = "Running " + (selected() ? selected().name : "") + " ...";
    try {
      const r = await api("/api/bench", { method: "POST", headers: { "Content-Type": "application/json" },
                                          body: JSON.stringify({ prompt: prompt, max_tokens: mt }) });
      r.model_id = selected() ? selected().api : "";
      const all = benchStore(); all[benchIdent()] = r;
      try { localStorage.setItem(BENCH_KEY, JSON.stringify(all)); } catch (e) {}
      $("bench-status").textContent = "";
      renderBench(r);
    } catch (e) {
      const msg = String(e.message || "");
      $("bench-status").textContent = msg.indexOf("engine-not-running") >= 0
        ? "No model is running - start one on the Models tab, then run the benchmark."
        : "Bench failed: " + msg;
    }
    b.disabled = false;
  }

  async function loadPresets() {
    try { const d = await api("/api/presets"); presets = d.presets || {}; } catch (e) { presets = {}; }
    drawPresets();
  }
  function drawPresets() {
    const s = $("preset-sel"); const cur = s.value; s.innerHTML = "";
    const o0 = document.createElement("option"); o0.value = ""; o0.textContent = "Presets"; s.appendChild(o0);
    Object.keys(presets).sort().forEach((n) => {
      const o = document.createElement("option"); o.value = n; o.textContent = n; s.appendChild(o);
    });
    if (cur && presets[cur]) s.value = cur;
  }
  function applyPreset() {
    const name = $("preset-sel").value; const p = presets[name];
    if (!p) return;
    if (p.model && models.some((m) => m.key === p.model)) sel = p.model;
    for (const k in ADV_DEFAULTS) if (p[k] != null && String(p[k]) !== "") adv[k] = String(p[k]);
    applyAdv(); try { localStorage.setItem(ADV_KEY, JSON.stringify(adv)); } catch (e) {}
    try { localStorage.setItem("bodsaipanel.model", sel); } catch (e) {}
    drawModels();
    drawContexts(p.context != null ? Number(p.context) : ctxSel);
  }
  async function savePreset() {
    const name = (prompt("Preset name") || "").trim(); if (!name) return;
    const m = selected(); if (!m) return;
    const payload = Object.assign({ name: name, model: m.key, context: ctxSel }, adv);
    try {
      await api("/api/presets", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(payload) });
      await loadPresets(); $("preset-sel").value = name;
    } catch (e) { $("status").textContent = "Save failed: " + e.message; }
  }
  async function deletePreset() {
    const name = $("preset-sel").value; if (!name) { $("status").textContent = "Select a preset first."; return; }
    if (!confirm("Delete preset \"" + name + "\"?")) return;
    try {
      await api("/api/presets/delete", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ name: name }) });
      await loadPresets();
    } catch (e) { $("status").textContent = "Delete failed: " + e.message; }
  }

  function renderTrunks(list) {
    const box = $("trunks");
    list = list || [];
    $("trunkcount").textContent = list.length ? list.length + " file" + (list.length > 1 ? "s" : "") : "";
    if (!list.length) { box.innerHTML = '<span class="muted">No trunk40*.gguf files found.</span>'; return; }
    box.innerHTML = "";
    list.forEach((t) => {
      const row = document.createElement("div"); row.className = "trow";
      const nm = document.createElement("span"); nm.className = "tname"; nm.textContent = t.sub + " / " + t.name;
      const sz = document.createElement("span"); sz.className = "tsize"; sz.textContent = fmtGB(t.size);
      const b = document.createElement("button"); b.className = "btn"; b.type = "button"; b.textContent = "Delete";
      b.onclick = async () => {
        if (!confirm("Delete " + t.name + " (" + fmtGB(t.size) + ")?\n\nThis cannot be undone.")) return;
        b.disabled = true;
        try {
          const r = await api("/api/free-trunk", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ name: t.name }) });
          b.textContent = "Freed " + fmtN(r.freed_gb, 2) + " GB"; setTimeout(refresh, 600);
        } catch (e) { b.textContent = "Failed"; b.disabled = false; }
      };
      row.appendChild(nm); row.appendChild(sz); row.appendChild(b); box.appendChild(row);
    });
  }

  async function loadOpencode() {
    const badge = $("oc-status");
    try {
      const d = await api("/api/opencode");
      const good = backend === "basalt" && d.basalt_provider
        ? true : (d.ok && d.provider_found && (!d.missing || !d.missing.length));
      badge.dataset.s = good ? "ok" : (d.ok ? "warn" : "bad");
      badge.textContent = good ? "configured" : (d.ok ? "needs setup" : "unreadable");
      kvRows($("oc-kv"), [["Config", d.ok ? "read" : "missing"],
                          ["Strata provider", d.provider_found ? "present" : "absent"],
                          ["Basalt provider", d.basalt_provider ? "present" : "absent"],
                          ["Default model", d.default_model || "--"]]);
      const miss = d.missing || [];
      if (backend === "basalt") {
        $("oc-missing").textContent = d.basalt_provider
          ? "Basalt provider is set (" + ((d.basalt_models || [])[0] || "model") + "). Sync again from Agents after a model change."
          : "No basalt provider yet - press OpenCode sync on Agents while Basalt is up.";
        $("oc-missing").style.color = d.basalt_provider ? "var(--muted)" : "var(--warn)";
      } else {
        $("oc-missing").textContent = miss.length ? ("Missing: " + miss.join(", ")) : "All expected models present.";
        $("oc-missing").style.color = miss.length ? "var(--warn)" : "var(--muted)";
      }
    } catch (e) {
      badge.dataset.s = "bad"; badge.textContent = "helper error";
      $("oc-missing").textContent = "Could not read /api/opencode: " + e.message;
      $("oc-missing").style.color = "var(--warn)";
    }
  }

  function applySys(sys) {
    if (sys.ram_total_gb) {
      sysTotals.ram = sys.ram_total_gb;
      if (sys.vram_total_mb) sysTotals.vram = sys.vram_total_mb / 1024;
      $("rampct").textContent = sys.ram_pct + "% used";
      $("rambar").style.width = sys.ram_pct + "%";
      $("ramkv").innerHTML = "<span>Free</span><b>" + sys.ram_free_gb + " GB</b><span>Total</span><b>" + sys.ram_total_gb + " GB</b>";
    }
    if (sys.vram_total_mb) {
      const pct = Math.round(100 * sys.vram_used_mb / sys.vram_total_mb);
      $("gpuutil").textContent = sys.gpu_util + "% util";
      $("vrambar").style.width = pct + "%";
      $("gpukv").innerHTML = "<span>VRAM used</span><b>" + sys.vram_used_mb + " / " + sys.vram_total_mb + " MB</b><span>GPU load</span><b>" + sys.gpu_util + "%</b>";
    }
    if (sys.free_gb != null) {
      $("disk-label").textContent = sys.free_gb + " GB free";
      $("diskbar").style.width = (sys.pct || 0) + "%";
      $("diskkv").innerHTML = "<span>Free</span><b>" + sys.free_gb + " GB</b><span>Used</span><b>" +
        (sys.used_gb || 0) + " GB</b><span>Total</span><b>" + (sys.total_gb || 0) + " GB</b>";
    }
    renderTrunks(sys.trunks);
  }

  async function refresh() {
    let st;
    try {
      st = await api("/api/state");
    } catch (e) {
      $("dot").className = "dot"; $("pilltext").textContent = "helper down";
      $("status").textContent = "Helper is not running - start it with start-panel.bat";
      return;
    }
    backend = st.backend === "strata" ? "strata" : "basalt";
    applyBackend();
    setChatModel(st);
    if (currentTab === "monitor") {
      if (!st.serving && !st.starting) showMonOff();
      else pollMonitor();
    }
    if (backend === "basalt") {
      refreshBasaltState(st);
    } else {
      const dot = $("dot");
      if (st.serving) {
        dot.className = "dot on"; $("pilltext").textContent = "online";
        $("status").innerHTML = "Serving <b>" + escH(st.model_id) + "</b> - " + (st.context || 0).toLocaleString() + " tokens";
        $("logwrap").hidden = true;
        markRunning(st.model_key);
        $("start").textContent = "Switch model";
      } else if (st.starting) {
        dot.className = "dot busy"; $("pilltext").textContent = "starting";
        $("status").textContent = "Starting " + (st.model_key || "") + " - loading (first start of a size also prepares it)...";
        $("logwrap").hidden = false; $("tail").textContent = (st.log_tail || "").slice(-1600);
        $("start").textContent = "Starting...";
      } else {
        dot.className = "dot"; $("pilltext").textContent = "idle";
        $("status").textContent = "No model running. Pick one and press Start.";
        $("logwrap").hidden = !(st.last_rc && st.last_rc !== 0);
        if (!$("logwrap").hidden) $("tail").textContent = "Last start exited with code " + st.last_rc + ". See G:\\qwen\\logs\\panel-launch.log";
        markRunning(null);
        $("start").textContent = "Start model";
      }
      $("start").disabled = !!st.starting;
      $("stop").disabled = !!st.starting;
      $("delete-model").disabled = !!st.starting || !!st.serving;

      if (st.crashed && st.last && st.last.model_key) {
        const lm = models.find((x) => x.key === st.last.model_key);
        const nm = lm ? lm.name : st.last.model_key;
        $("crashbanner").hidden = false;
        $("crashinfo").textContent = "Was serving " + nm + " at " + kb(st.last.context || 0) +
          ". The engine is unreachable - nothing is starting.";
        $("crash-restart").textContent = "Restart " + nm + " @ " + kb(st.last.context || 0);
        lastCrash = st.last;
      } else {
        $("crashbanner").hidden = true; lastCrash = null;
      }
    }
    try { applySys(await api("/api/sys")); } catch (e) {}
    if (backend === "strata") computeEst();
  }

  $("start").onclick = async () => {
    const m = selected(); if (!m) return;
    $("status").textContent = "Starting " + m.name + " at " + kb(ctxSel) + "...";
    try {
      await api("/api/start", { method: "POST", headers: { "Content-Type": "application/json" },
                                body: JSON.stringify(Object.assign({ model: m.key, context: ctxSel }, adv)) });
    } catch (e) { $("status").textContent = "Start failed: " + e.message; }
    setTimeout(refresh, 800);
  };
  $("stop").onclick = async () => {
    $("status").textContent = "Stopping...";
    try { await api("/api/stop", { method: "POST" }); } catch (e) { $("status").textContent = "Stop failed: " + e.message; }
    if (currentTab === "monitor") showMonOff();
    setTimeout(refresh, 800);
  };
  $("restore-models").onclick = async () => {
    try { await api("/api/unhide-models", { method: "POST" }); await loadModels(); await refresh(); }
    catch (e) { $("status").textContent = "Restore failed: " + e.message; }
  };
  $("delete-model").onclick = async () => {
    const m = selected(); if (!m) return;
    if (!confirm("Delete " + m.name + "?\n\nThis removes its files from disk. It cannot be undone.")) return;
    try {
      const r = await api("/api/delete-model", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ model: m.key }) });
      $("status").textContent = "Deleted " + m.name + " (" + fmtN(r.freed_gb, 2) + " GB freed)";
      await loadModels(); await refresh();
    } catch (e) { $("status").textContent = "Delete failed: " + e.message; }
  };
  function applyTheme(t, save) {
    t = t === "light" ? "light" : "dark";
    document.documentElement.dataset.theme = t;
    try { localStorage.setItem("bodsaipanel.theme", t); } catch (e) {}
    const sel = $("set-theme"); if (sel) sel.value = t;
    if (save) {
      api("/api/settings", { method: "POST", headers: { "Content-Type": "application/json" },
                             body: JSON.stringify({ theme: t }) }).catch(() => {});
    }
  }
  $("theme").onclick = () => {
    applyTheme(document.documentElement.dataset.theme === "dark" ? "light" : "dark", true);
  };
  try { const t = localStorage.getItem("bodsaipanel.theme"); if (t) document.documentElement.dataset.theme = t; } catch (e) {}

  $("m-unload").onclick = async () => {
    const b = $("m-unload"); b.disabled = true;
    try {
      if (backend === "basalt") { await api("/api/backend/stop", { method: "POST" }); }
      else { await api("/api/engine/unload", { method: "POST" }); }
    } catch (e) { showMonOff("Stop failed: " + e.message); }
    b.disabled = false; setTimeout(pollMonitor, 600);
  };
  $("m-load").onclick = async () => {
    const b = $("m-load"); b.disabled = true;
    try {
      if (backend === "basalt") {
        const p = basaltSelected();
        if (!p) throw new Error("pick a pack first");
        await api("/api/backend/start", { method: "POST", headers: { "Content-Type": "application/json" },
          body: JSON.stringify(Object.assign(basaltCfgPayload(), { pack: p.path, context: bctx })) });
      } else { await api("/api/engine/load", { method: "POST" }); }
    } catch (e) { showMonOff("Start failed: " + e.message); }
    b.disabled = false; setTimeout(pollMonitor, 1200);
  };
  $("mb-refresh").onclick = pollMonitor;
  $("mb-stop").onclick = async () => {
    if (!confirm("Stop Basalt and its engine?")) return;
    const b = $("mb-stop"); b.disabled = true;
    try { await api("/api/backend/stop", { method: "POST" }); } catch (e) { showMonOff("Stop failed: " + e.message); }
    b.disabled = false; setTimeout(pollMonitor, 1200); setTimeout(refresh, 1200);
  };

  function basaltErr(e) {
    const s = String((e && e.message) || e || "error");
    if (s.indexOf("pack-incomplete") >= 0) return "The pack is still downloading - wait for it to finish, then Start.";
    if (s.indexOf("pack-missing") >= 0) return "No .basalt pack found in G:\\qwen\\basalt\\models.";
    if (s.indexOf("backend-running") >= 0) return "Basalt already answers on 127.0.0.1:8080 - Stop it first.";
    if (s.indexOf("basalt-missing") >= 0) return "bin\\basalt.exe is missing under the Basalt app folder.";
    if (s.indexOf("basalt-paths") >= 0) return "A Basalt path is invalid - check Settings and basalt_config.json.";
    return s;
  }

  document.querySelectorAll("#backend-seg button").forEach((b) => (b.onclick = () => setBackend(b.dataset.backend)));
  $("bpack-refresh").onclick = async () => { await loadPacks(); await loadBackendStatus(); };
  $("bstart").onclick = async () => {
    const p = basaltSelected();
    if (!p) { $("bstatus").textContent = "Pick a pack first."; return; }
    $("bstatus").textContent = "Starting Basalt with " + p.name + " at " + kb(bctx) + "...";
    try {
      const r = await api("/api/backend/start", { method: "POST", headers: { "Content-Type": "application/json" },
        body: JSON.stringify(Object.assign(basaltCfgPayload(), { pack: p.path, context: bctx })) });
      $("bstatus").textContent = "Start accepted (pid " + r.pid + ") - loading; watch Monitor.";
      setTimeout(refresh, 1500); setTimeout(loadBackendStatus, 3000);
    } catch (e) {
      $("bstatus").textContent = basaltErr(e);
      loadBackendLogs();
    }
  };
  $("brestart").onclick = async () => {
    const p = basaltSelected();
    if (!p) { $("bstatus").textContent = "Pick a pack first."; return; }
    if (!confirm("Restart Basalt with " + p.name + " at " + kb(bctx) + "?")) return;
    $("bstatus").textContent = "Restarting with " + p.name + "...";
    try {
      await api("/api/backend/stop", { method: "POST" });
      const r = await api("/api/backend/start", { method: "POST", headers: { "Content-Type": "application/json" },
        body: JSON.stringify(Object.assign(basaltCfgPayload(), { pack: p.path, context: bctx })) });
      $("bstatus").textContent = "Restart accepted (pid " + r.pid + ") - loading; watch Monitor.";
    } catch (e) { $("bstatus").textContent = basaltErr(e); }
    setTimeout(refresh, 1500); setTimeout(loadBackendStatus, 3000);
  };
  $("bstop").onclick = async () => {
    if (!confirm("Stop Basalt and its engine? The 8080 API goes away until the next start.")) return;
    $("bstatus").textContent = "Stopping Basalt...";
    try {
      const r = await api("/api/backend/stop", { method: "POST" });
      $("bstatus").textContent = "Stopped - python processes killed: " + ((r.python_killed || []).length) + ".";
    } catch (e) { $("bstatus").textContent = "Stop failed: " + e.message; }
    setTimeout(refresh, 1000); setTimeout(loadBackendStatus, 1500);
  };
  $("bsavecfg").onclick = async () => {
    $("bcfg-status").textContent = "Writing basalt_config.json...";
    try {
      const r = await saveBasaltCfg(true);
      $("bcfg-status").textContent = "Wrote " + r.pack + " to " + r.config + ".";
      $("bstatus").textContent = "Config saved - press Start to load it.";
    } catch (e) { $("bcfg-status").textContent = "Save config failed: " + basaltErr(e); }
  };
  if ($("b-vision")) {
    $("b-vision").onchange = () => {
      const v = $("b-vision").checked ? "dynamic" : "off";
      $("bcfg-vision").value = v;
      api("/api/settings", { method: "POST", headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ basalt_vision: v }) }).then(() => {
          $("bstatus").textContent = v === "dynamic"
            ? "Vision enabled - press Start/Restart to load the image reader."
            : "Vision disabled - press Start/Restart to apply.";
        }).catch(() => {});
    };
  }
  if ($("bcfg-vision")) {
    $("bcfg-vision").addEventListener("change", () => {
      if ($("b-vision")) $("b-vision").checked = ($("bcfg-vision").value === "dynamic");
    });
  }
  $("bcfg-save").onclick = async () => {
    $("bcfg-status").textContent = "Saving...";
    try {
      const r = await saveBasaltCfg(false);
      $("bcfg-status").textContent = "Saved " + new Date().toLocaleTimeString() + " - config: " + r.config + ".";
      $("bcfg-badge").dataset.s = "ok"; $("bcfg-badge").textContent = "saved";
    } catch (e) { $("bcfg-status").textContent = "Save failed: " + basaltErr(e); }
  };
  $("blog-btn").onclick = loadBackendLogs;
  $("bcfg-ctx").onchange = () => { bctx = Number($("bcfg-ctx").value) || 131072; drawBasaltCtx(bctx); };

  $("preset-apply").onclick = applyPreset;
  $("preset-save").onclick = savePreset;
  $("preset-del").onclick = deletePreset;
  $("bench-run").onclick = runBench;
  $("crash-restart").onclick = async () => {
    if (!lastCrash) return;
    if (backend === "basalt" || lastCrash.api) {
      $("crashinfo").textContent = "Restarting Basalt ...";
      try {
        await api("/api/backend/start", { method: "POST", headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ context: lastCrash.context }) });
      } catch (e) { $("crashinfo").textContent = "Restart failed: " + basaltErr(e); }
      setTimeout(refresh, 1200);
      return;
    }
    if (!lastCrash.model_key) return;
    $("crashinfo").textContent = "Restarting " + lastCrash.model_key + " ...";
    try {
      await api("/api/start", { method: "POST", headers: { "Content-Type": "application/json" },
          body: JSON.stringify(Object.assign({ model: lastCrash.model_key, context: lastCrash.context }, adv)) });
    } catch (e) { $("crashinfo").textContent = "Restart failed: " + e.message; }
    setTimeout(refresh, 800);
  };

  const FALLBACK_CTX = { "Q8_0": [65536, 131072, 262144, 524288, 1048576],
                         "UD-IQ4_XS": [65536, 131072, 262144, 524288],
                         "SQ-15": [65536, 131072, 262144] };
  let autoOn = false, setBusy = false;

  function drawSetModels(want) {
    const sel = $("set-model"); sel.innerHTML = "";
    for (const m of models) {
      const o = document.createElement("option");
      o.value = m.key; o.textContent = m.name + " - " + m.key;
      sel.appendChild(o);
    }
    if (!models.length) {
      for (const k of Object.keys(FALLBACK_CTX)) {
        const o = document.createElement("option"); o.value = k; o.textContent = k; sel.appendChild(o);
      }
    }
    const keys = Array.prototype.map.call(sel.options, (o) => o.value);
    sel.value = keys.includes(want) ? want : (keys[0] || "Q8_0");
  }

  function drawSetContexts(modelKey, want) {
    const m = models.find((x) => x.key === modelKey);
    let list = (m && m.contexts && m.contexts.length) ? m.contexts.slice() : (FALLBACK_CTX[modelKey] || [262144]);
    if (m && m.max_context) list = list.filter((v) => v <= m.max_context);
    if (!list.length) list = [262144];
    const mx = Math.max.apply(null, list);
    const sel = $("set-context"); sel.innerHTML = "";
    for (const v of list) {
      const o = document.createElement("option");
      o.value = String(v); o.textContent = kb(v) + (v === mx ? " - max" : "");
      sel.appendChild(o);
    }
    const w = Number(want);
    const pick = list.includes(w) ? w : (list.includes(262144) ? 262144 : mx);
    sel.value = String(pick);
  }

  function applySettings(s) {
    $("set-theme").value = document.documentElement.dataset.theme === "light" ? "light" : "dark";
    $("set-backend").value = s.backend === "strata" ? "strata" : "basalt";
    setDefaultsModel = s.default_model || "";
    drawSetModels(s.default_model);
    drawSetContexts($("set-model").value, s.default_context);
    $("set-kv").value = s.kv;
    $("set-mtp").value = s.mtp;
    $("set-vision").value = s.vision;
    $("set-parallel").value = String(s.parallel);
    $("set-effort").value = s.effort;
    $("set-idle").value = String(s.idle);
    updateDefaultsScope();
  }

  function applyAutostart(on) {
    autoOn = !!on;
    const b = $("auto-toggle"), badge = $("auto-badge");
    b.disabled = false;
    b.textContent = autoOn ? "Enabled" : "Disabled";
    b.title = autoOn ? "Click to disable" : "Click to enable";
    b.setAttribute("aria-pressed", String(autoOn));
    badge.dataset.s = autoOn ? "ok" : "idle";
    badge.textContent = autoOn ? "enabled" : "disabled";
    $("auto-note").textContent = (autoOn ? "Enabled" : "Disabled") +
      " - starts the helper only, not the browser.";
  }

  async function loadAutostart() {
    const badge = $("auto-badge");
    badge.dataset.s = "idle"; badge.textContent = "checking";
    $("auto-toggle").disabled = true;
    try { const st = await api("/api/autostart"); applyAutostart(st.enabled); }
    catch (e) {
      badge.dataset.s = "bad"; badge.textContent = "error";
      $("auto-note").textContent = "Could not check autostart: " + e.message;
      $("auto-toggle").disabled = false;
    }
  }

  async function loadSetOpencode() {
    const badge = $("set-oc-status");
    badge.dataset.s = "idle"; badge.textContent = "checking";
    try {
      const d = await api("/api/opencode");
      const good = !!(d.ok && (d.provider_found || d.basalt_provider));
      badge.dataset.s = good ? "ok" : "bad";
      badge.textContent = good ? "configured" : (d.ok ? "needs setup" : "unreadable");
      kvRows($("set-oc-kv"), [["Config", d.ok ? "read" : "missing"],
                              ["Strata provider", d.provider_found ? "present" : "absent"],
                              ["Basalt provider", d.basalt_provider ? "present" : "absent"],
                              ["Default model", d.default_model || "--"]]);
      const miss = d.missing || [];
      $("set-oc-missing").textContent = d.basalt_provider
        ? "Basalt provider present. Run OpenCode sync on Agents after changing packs."
        : (miss.length ? ("Strata missing: " + miss.join(", ")) : "All expected Strata models present.");
      $("set-oc-missing").style.color = (!d.basalt_provider && miss.length) ? "var(--warn)" : "var(--muted)";
    } catch (e) {
      badge.dataset.s = "bad"; badge.textContent = "error";
      $("set-oc-missing").textContent = "Could not read /api/opencode: " + e.message;
      $("set-oc-missing").style.color = "var(--warn)";
    }
  }

  async function loadAbout() {
    try {
      const v = await api("/api/version");
      $("set-ver").textContent = "v" + v.panel;
      const rows = [["Panel", "v" + v.panel], ["Backend", String(v.backend || "basalt")],
                    ["Basalt", String(v.basalt || "unknown")], ["Strata", String(v.strata || "unknown")],
                    ["Python", String(v.python || "unknown")],
                    ["Panel port", String(v.port)], ["Engine port", String(v.engine)]];
      try {
        const sys = await api("/api/sys");
        rows.push(["GPU", sys.gpu_name || "--"]);
        rows.push(["RAM total", sys.ram_total_gb != null ? sys.ram_total_gb + " GB" : "--"]);
      } catch (e) {
        rows.push(["GPU", "--"]); rows.push(["RAM total", "--"]);
      }
      kvRows($("set-about"), rows);
    } catch (e) {
      $("set-ver").textContent = "unavailable";
      kvRows($("set-about"), [["Version", "unavailable"], ["Error", e.message]]);
    }
  }

  async function loadSettingsPage() {
    if (setBusy) return;
    const badge = $("set-badge");
    badge.dataset.s = "idle"; badge.textContent = "loading";
    $("set-status").textContent = "Loading settings...";
    try {
      const s = await api("/api/settings");
      if (!models.length) { try { await loadModels(); } catch (e) {} }
      applySettings(s);
      $("set-status").textContent = "Loaded from G:\\qwen\\panel\\settings.json. Defaults are used by start requests that do not name them.";
      badge.dataset.s = "ok"; badge.textContent = "ready";
      loadAutostart(); loadSetOpencode(); loadAbout();
    } catch (e) {
      $("set-status").textContent = "Could not load settings: " + e.message;
      badge.dataset.s = "bad"; badge.textContent = "error";
    }
  }

  function bindSettings() {
    $("set-model").onchange = () => {
      drawSetContexts($("set-model").value, Number($("set-context").value));
    };
    $("set-theme").onchange = async () => {
      const t = $("set-theme").value;
      applyTheme(t, false);
      try {
        await api("/api/settings", { method: "POST", headers: { "Content-Type": "application/json" },
                                    body: JSON.stringify({ theme: t }) });
        $("set-status").textContent = "Theme saved: " + (t === "light" ? "Light" : "Dark") + ".";
      } catch (e) {
        $("set-status").textContent = "Theme applied locally but not saved: " + e.message;
      }
    };
    $("set-save").onclick = async () => {
      if (setBusy) return;
      setBusy = true;
      const b = $("set-save"); b.disabled = true;
      const st = $("set-save-status"); st.textContent = "Saving...";
      try {
        applyTheme($("set-theme").value, false);
        const payload = {
          backend: $("set-backend").value,
          kv: $("set-kv").value, mtp: $("set-mtp").value, vision: $("set-vision").value,
          parallel: Number($("set-parallel").value), effort: $("set-effort").value,
          idle: String($("set-idle").value), default_model: $("set-model").value,
          default_context: Number($("set-context").value), theme: $("set-theme").value
        };
        const saved = await api("/api/settings", { method: "POST", headers: { "Content-Type": "application/json" },
                                                   body: JSON.stringify(payload) });
        applySettings(saved);
        const was = backend;
        backend = saved.backend === "strata" ? "strata" : "basalt";
        if (was !== backend) { bLoaded = false; applyBackend(true); }
        $("set-saved").dataset.s = "ok"; $("set-saved").textContent = "saved";
        st.textContent = "Saved " + new Date().toLocaleTimeString() + ".";
        $("set-status").textContent = "Launch defaults saved. They are used by start requests that do not name them.";
      } catch (e) {
        st.textContent = "Save failed: " + e.message;
      }
      b.disabled = false; setBusy = false;
    };
    $("auto-toggle").onclick = async () => {
      const b = $("auto-toggle"); b.disabled = true;
      try {
        const st = await api("/api/autostart", { method: "POST", headers: { "Content-Type": "application/json" },
                                                 body: JSON.stringify({ on: !autoOn }) });
        applyAutostart(st.enabled);
      } catch (e) {
        b.disabled = false;
        try { applyAutostart((await api("/api/autostart")).enabled); } catch (e2) {}
        $("auto-note").textContent = "Change failed: " + e.message;
      }
    };
    $("set-oc-check").onclick = loadSetOpencode;
    $("bcfg-autorestart").onclick = async () => {
      const b = $("bcfg-autorestart");
      const st = $("bcfg-autostart-status");
      b.disabled = true;
      if (st) st.textContent = "Saving...";
      try {
        const s = await api("/api/settings", { method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ basalt_autostart: !basaltAutostart }) });
        applyBasaltAutostart(s.basalt_autostart !== false);
        if (st) st.textContent = "Saved " + new Date().toLocaleTimeString() + ".";
      } catch (e) {
        if (st) st.textContent = "Save failed: " + e.message;
      }
      b.disabled = false;
    };
    document.querySelectorAll("#view-settings [data-folder]").forEach((b) => {
      b.onclick = async () => {
        const which = b.dataset.folder;
        b.disabled = true;
        try {
          await api("/api/open-folder", { method: "POST", headers: { "Content-Type": "application/json" },
                                          body: JSON.stringify({ which: which }) });
          $("set-folder-status").textContent = "Opened " + which + ".";
        } catch (e) {
          $("set-folder-status").textContent = "Open failed: " + e.message;
        }
        b.disabled = false;
      };
    });
    $("set-clear").onclick = () => {
      if (!confirm("Clear the saved chat history? This cannot be undone.")) return;
      try { localStorage.removeItem(CHAT_KEY); } catch (e) {}
      chat = [];
      const log = $("chat-log"); if (log) log.innerHTML = "";
      renderChat();
      $("chat-status").textContent = ""; $("chat-speed").textContent = "";
      $("set-clear-status").textContent = "Chat history cleared.";
    };
  }

  let catData = null, catFamily = "All", catRec = false, catSearch = "";
  let catInstalling = false, catPollTimer = null;

  function gbText(v) { return v == null ? "--" : (Math.round(Number(v) * 10) / 10) + " GB"; }

  function catWarnText(m) {
    if (m.fit === "needs-disk" && catData) {
      const need = Math.max(0.1, m.disk_gb - catData.disk_free_gb);
      return "needs " + (Math.round(need * 10) / 10) + " GB more disk";
    }
    if (m.fit === "needs-ram") return "needs more RAM";
    if (m.fit === "tight") return "tight fit";
    return "";
  }

  function drawCatHeader() {
    const d = catData; if (!d) return;
    $("cat-count").textContent = d.models.length + " builds - " + d.families.length + " families";
    const box = $("cat-chips"); box.innerHTML = "";
    const chips = [["RAM", gbText(d.ram_total_gb)],
                   ["VRAM", d.vram_total_mb ? Math.round(d.vram_total_mb / 1024) + " GB" : "--"],
                   ["G: free", gbText(d.disk_free_gb)]];
    for (const pair of chips) {
      const el = document.createElement("div"); el.className = "echip";
      const k = document.createElement("span"); k.textContent = pair[0];
      const v = document.createElement("b"); v.textContent = pair[1];
      el.appendChild(k); el.appendChild(v); box.appendChild(el);
    }
  }

  function drawCatFamilies() {
    const d = catData; if (!d) return;
    const box = $("cat-families"); box.innerHTML = "";
    const list = [{ name: "All", count: d.models.length }].concat(d.families);
    for (const f of list) {
      const b = document.createElement("button");
      b.type = "button"; b.textContent = f.name + " (" + f.count + ")";
      b.setAttribute("aria-pressed", String(catFamily === f.name));
      b.onclick = () => { catFamily = f.name; drawCatFamilies(); drawCatModels(); };
      box.appendChild(b);
    }
    $("cat-rec").setAttribute("aria-pressed", String(catRec));
  }

  async function copyText(text) {
    try { await navigator.clipboard.writeText(text); return true; }
    catch (e) {
      try {
        const ta = document.createElement("textarea");
        ta.value = text; ta.style.position = "fixed"; ta.style.opacity = "0";
        document.body.appendChild(ta); ta.select();
        const ok = document.execCommand("copy"); ta.remove(); return ok;
      } catch (e2) { return false; }
    }
  }

  function setInstallBusy(on) {
    catInstalling = !!on;
    document.querySelectorAll("#cat-models [data-install]").forEach((b) => {
      b.disabled = catInstalling || backend === "basalt";
    });
  }

  function drawCatModels() {
    const d = catData; if (!d) return;
    const box = $("cat-models"); box.innerHTML = "";
    const q = catSearch.trim().toLowerCase();
    const list = d.models.filter((m) => {
      if (catFamily !== "All" && m.family !== catFamily) return false;
      if (catRec && !m.recommended) return false;
      if (!q) return true;
      return (m.family + " " + m.build + " " + m.variant + " " + m.note + " " + (m.tags || []).join(" ")).toLowerCase().indexOf(q) >= 0;
    });
    $("cat-shown").textContent = list.length + " shown";
    if (!list.length) {
      const p = document.createElement("p"); p.className = "muted";
      p.textContent = "No models match these filters.";
      box.appendChild(p); return;
    }
    for (const m of list) {
      const card = document.createElement("div"); card.className = "card catcard";
      const head = document.createElement("div"); head.className = "cathead";
      const nm = document.createElement("span"); nm.className = "mname";
      nm.textContent = m.family + " " + m.build; head.appendChild(nm);
      if (m.installed) {
        const b = document.createElement("span"); b.className = "badge";
        b.dataset.s = "ok"; b.textContent = "installed"; head.appendChild(b);
      }
      if (m.hf) {
        const b = document.createElement("span"); b.className = "badge";
        b.textContent = "GSQ-RCO"; head.appendChild(b);
      }
      if (m.recommended) {
        const b = document.createElement("span"); b.className = "badge rec";
        b.textContent = "recommended"; head.appendChild(b);
      }
      const warn = catWarnText(m);
      if (warn) {
        const b = document.createElement("span"); b.className = "badge";
        b.dataset.s = "warn"; b.textContent = warn; head.appendChild(b);
      }
      card.appendChild(head);
      const meta = document.createElement("div"); meta.className = "mmeta";
      meta.textContent = gbText(m.size_gb) + " download - ~" + gbText(m.ram_gb) + " RAM - " + m.variant +
        (m.context_max ? " - max " + kb(m.context_max) : "");
      card.appendChild(meta);
      const note = document.createElement("div"); note.className = "hint";
      note.style.marginTop = "6px"; note.textContent = m.note; card.appendChild(note);
      const acts = document.createElement("div"); acts.className = "actions"; acts.style.marginTop = "10px";
      const copy = document.createElement("button"); copy.className = "btn"; copy.type = "button";
      copy.textContent = "Copy install command";
      const ins = document.createElement("button"); ins.className = "btn primary"; ins.type = "button";
      ins.textContent = "Install (download only)"; ins.dataset.install = "1";
      ins.disabled = catInstalling || backend === "basalt";
      ins.title = backend === "basalt" ? "Strata backend only" : "";
      const st = document.createElement("span"); st.className = "status"; st.textContent = m.reason;
      copy.onclick = async () => {
        const ok = await copyText(m.install_cmd);
        st.textContent = ok ? "Command copied." : m.install_cmd;
      };
      ins.onclick = async () => {
        if (!confirm("Download " + gbText(m.size_gb) + " for " + m.family + " " + m.build +
                     "? It will NOT start a model.")) return;
        ins.disabled = true; setInstallBusy(true);
        try {
          await api("/api/install", { method: "POST", headers: { "Content-Type": "application/json" },
                                      body: JSON.stringify({ family: m.install_family, build: m.install_model }) });
          $("cat-progress").hidden = false;
          $("cat-inst-name").textContent = m.family + " " + m.build;
          $("cat-inst-badge").dataset.s = "queued"; $("cat-inst-badge").textContent = "installing";
          $("cat-inst-log").textContent = ""; $("cat-inst-status").textContent = "Starting download...";
          startInstallPoll();
        } catch (e) {
          ins.disabled = false; setInstallBusy(false);
          st.textContent = "Install failed: " + e.message;
        }
      };
      acts.appendChild(copy); acts.appendChild(ins); acts.appendChild(st);
      card.appendChild(acts); box.appendChild(card);
    }
  }

  function showInstall(st) {
    const card = $("cat-progress"); card.hidden = false;
    $("cat-inst-name").textContent = st.name || "--";
    const badge = $("cat-inst-badge");
    if (st.installing) { badge.dataset.s = "queued"; badge.textContent = "installing"; }
    else if (st.rc === 0) { badge.dataset.s = "ok"; badge.textContent = "done"; }
    else { badge.dataset.s = "bad"; badge.textContent = "failed"; }
    $("cat-inst-log").textContent = st.tail || "(no log yet)";
    if (st.installing) {
      $("cat-inst-status").textContent = "Downloading in the background - no model is started.";
    } else if (st.rc === 0) {
      $("cat-inst-status").textContent = "installed - Strata will find it on its next start.";
    } else if (st.rc != null) {
      $("cat-inst-status").textContent = "Install exited with code " + st.rc + " - see G:\\qwen\\logs\\panel-install.log.";
    }
    setInstallBusy(st.installing);
  }

  async function pollInstallState() {
    catPollTimer = null;
    let st = null;
    try { st = await api("/api/install/state"); }
    catch (e) { catPollTimer = setTimeout(pollInstallState, 4000); return; }
    showInstall(st);
    if (st.installing) catPollTimer = setTimeout(pollInstallState, 2000);
  }

  function startInstallPoll() {
    if (catPollTimer) return;
    pollInstallState();
  }

  async function loadCatalog() {
    try {
      catData = await api("/api/catalog");
      drawCatHeader(); drawCatFamilies(); drawCatModels();
      const st = await api("/api/install/state");
      if (st.installing) { showInstall(st); startInstallPoll(); }
    } catch (e) {
      $("cat-count").textContent = "unavailable";
      $("cat-chips").innerHTML = '<span class="muted">Could not load the catalog: ' + escH(e.message) + '</span>';
    }
    loadBasaltAvailable();
  }

  async function loadBasaltAvailable() {
    try { basaltAvailable = await api("/api/basalt/available"); }
    catch (e) { basaltAvailable = { error: e.message, packs: [] }; }
    drawBasaltOffers();
  }

  function drawBasaltOffers() {
    const body = $("basalt-offers");
    if (!body) return;
    const packs = (basaltAvailable && basaltAvailable.packs) || [];
    const badge = $("basalt-offers-badge");
    const dir = $("basalt-models-dir");
    if (basaltAvailable && basaltAvailable.models_dir && dir) dir.textContent = basaltAvailable.models_dir;
    if (!packs.length) {
      const why = basaltAvailable && basaltAvailable.error
        ? "Could not load the Basalt list: " + escH(basaltAvailable.error)
        : "No Basalt packs are listed.";
      body.innerHTML = '<tr><td colspan="4" class="muted">' + why + "</td></tr>";
      if (badge) { badge.dataset.s = "bad"; badge.textContent = "unavailable"; }
      return;
    }
    body.innerHTML = "";
    for (const p of packs) {
      const tr = document.createElement("tr");
      const tdName = document.createElement("td");
      const nm = document.createElement("b"); nm.textContent = p.name; tdName.appendChild(nm);
      const localTag = document.createElement("span");
      localTag.className = "badge"; localTag.dataset.s = p.local ? "ok" : "idle";
      localTag.textContent = p.local ? "local" : "available";
      localTag.style.marginLeft = "8px"; tdName.appendChild(localTag);
      if (p.ready) {
        const rt = document.createElement("span");
        rt.className = "badge"; rt.dataset.s = "ok"; rt.textContent = "ready";
        rt.style.marginLeft = "6px"; tdName.appendChild(rt);
      }
      tr.appendChild(tdName);
      const tdSize = document.createElement("td"); tdSize.className = "n";
      tdSize.textContent = fmtN(p.size_gb, 2) + " GB"; tr.appendChild(tdSize);
      const tdDisk = document.createElement("td");
      tdDisk.textContent = p.ready ? "on disk - " + fmtN(p.size_on_disk_gb, 2) + " GB" : "not downloaded";
      tr.appendChild(tdDisk);
      const tdAct = document.createElement("td");
      const copy = document.createElement("button");
      copy.className = "btn"; copy.type = "button"; copy.textContent = "Copy";
      const st = document.createElement("span");
      st.className = "status"; st.style.marginLeft = "8px";
      copy.onclick = async () => {
        const ok = await copyText(p.install_cmd);
        st.textContent = ok ? "Copied." : p.install_cmd;
      };
      const link = document.createElement("a");
      link.href = p.hf || ("https://huggingface.co/" + p.repo);
      link.target = "_blank"; link.rel = "noopener"; link.textContent = "HF";
      link.style.marginLeft = "10px";
      tdAct.appendChild(copy); tdAct.appendChild(st); tdAct.appendChild(link);
      tr.appendChild(tdAct);
      body.appendChild(tr);
    }
    if (badge) {
      const ready = packs.filter((p) => p.ready).length;
      badge.dataset.s = ready ? "ok" : "idle";
      badge.textContent = ready + "/" + packs.length + " ready";
    }
  }

  $("cat-rec").onclick = () => {
    catRec = !catRec;
    $("cat-rec").setAttribute("aria-pressed", String(catRec));
    drawCatModels();
  };
  $("cat-search").oninput = () => { catSearch = $("cat-search").value || ""; drawCatModels(); };
  $("cat-inst-hide").onclick = () => { $("cat-progress").hidden = true; };

  const COLAB_EST = {
    "2.51": "2.51: 98 GiB weights; ~10-12 min cold start; ~10.05 CU/hr",
    "3.05": "3.05: balanced; ~10-12 min cold start; ~10.05 CU/hr",
    "4.05": "4.05: quality; ~10-12 min cold start; ~10.05 CU/hr"
  };
  let colabEnv = null, colabStatus = null, colabBusyWas = false, colabSetupPoll = null;

  function colabCheck(on) {
    return on ? '<span style="color:var(--ok)">&#10003;</span>'
              : '<span style="color:#f87171">&#10007;</span>';
  }

  function updateColabEstimate() {
    const q = $("colab-quant").value;
    $("colab-estimate").textContent = COLAB_EST[q] || COLAB_EST["2.51"];
  }

  function currentStartCmd() {
    const c = (colabEnv && colabEnv.commands) || {};
    let start = c.start || "";
    const q = $("colab-quant") ? $("colab-quant").value : "";
    const ctx = $("colab-ctx") ? $("colab-ctx").value : "";
    if (start && q && ctx) {
      start = start.replace(/(\.\/start\.sh\s+)\S+(\s+--ctx\s+)\d+/, "$1" + q + "$2" + ctx);
    }
    return start;
  }

  function renderColabCommands() {
    const c = (colabEnv && colabEnv.commands) || {};
    const lines = [];
    if (c["install-cli"]) { lines.push("# install colab CLI", c["install-cli"]); }
    if (c.key) { lines.push("# create SSH key", c.key); }
    if (c.scripts) { lines.push("# get scripts", c.scripts); }
    if (c.start) { lines.push("# start", currentStartCmd()); }
    if (c.tunnel) { lines.push("# tunnel", c.tunnel); }
    if (c.stop) { lines.push("# stop", c.stop); }
    $("colab-cmds-pre").textContent = lines.join("\n");
  }

  function updateColabButtons() {
    const env = colabEnv || {};
    const st = colabStatus || {};
    const busy = !!(st.busy || (st.setup && st.setup.busy));
    const missing = [];
    if (!env.wsl) missing.push("WSL");
    if (!env.colab_ok) missing.push("colab CLI");
    if (!env.repo) missing.push("scripts");
    const all = missing.slice();
    if (!env.key) all.push("SSH key");
    $("colab-start").disabled = !!st.starting || missing.length > 0;
    const tmiss = missing.slice();
    if (!env.key) tmiss.push("SSH key");
    $("colab-tunnel").disabled = !!st.starting || tmiss.length > 0;
    $("colab-tunnel").title = env.key ? "" : "Needs ~/.ssh/id_ed25519_colab";
    $("colab-missing").textContent = missing.length
      ? "Missing: " + missing.join(", ") + ". Use the buttons to set them up."
      : "";
    $("colab-setup-btn").hidden = !all.length;
    $("colab-setup-btn").disabled = busy;
    $("colab-install-btn").disabled = busy || !!env.colab_ok;
    $("colab-key-btn").disabled = busy || !!env.key;
    $("colab-clone").disabled = busy || !!env.repo;
    const cmds = env.commands || {};
    $("colab-install-btn").title = cmds["install-cli"] || "";
    $("colab-key-btn").title = cmds.key || "";
    $("colab-clone").title = cmds.scripts || "";
    $("colab-setup-btn").title = [cmds.key, cmds.scripts, cmds["install-cli"]]
      .filter(Boolean).join(" && ");
    const hint = $("colab-hint");
    if (!all.length) {
      hint.hidden = false;
      hint.textContent = "Setup complete - press Start.";
      hint.style.color = "var(--ok)";
    } else {
      hint.hidden = true;
      hint.textContent = "";
      hint.style.color = "";
    }
  }

  function applyColabEnv(env) {
    colabEnv = env || { wsl: false, home: "", colab: null, colab_ok: false,
                        key: false, repo: false, git: false, ssh: false };
    const rows = [["WSL", colabEnv.wsl], ["git", colabEnv.git], ["ssh", colabEnv.ssh],
                  ["colab CLI", colabEnv.colab_ok], ["SSH key", colabEnv.key],
                  ["scripts", colabEnv.repo]];
    $("colab-prereq").innerHTML = rows.map((r) =>
      "<span>" + escH(r[0]) + "</span><b>" + colabCheck(r[1]) + "</b>").join("");
    renderColabCommands();
    updateColabButtons();
  }

  function renderColab(st) {
    colabStatus = st;
    const badge = $("colab-badge");
    if (st.starting) { badge.dataset.s = "warn"; badge.textContent = "starting"; }
    else if (st.connected) { badge.dataset.s = "ok"; badge.textContent = "online"; }
    else { badge.dataset.s = "idle"; badge.textContent = "offline"; }
    const rows = [["Endpoint", st.endpoint || "--"]];
    if (st.connected) {
      rows.push(["Model", st.model_id || "--"]);
      rows.push(["Context", st.context ? fmtN(st.context) : "--"]);
    }
    if (st.starting && st.name) rows.push(["Launching", st.name]);
    kvRows($("colab-conn"), rows);
    $("colab-log").textContent = st.tail || "(no log yet)";
    $("colab-state").textContent = st.starting ? "starting " + (st.name || "")
      : (st.rc != null ? "last start rc " + st.rc : "");
    const setup = st.setup || {};
    const busy = !!(setup.busy != null ? setup.busy : st.busy);
    const step = setup.step != null ? setup.step : st.step;
    const line = $("colab-setup-status");
    if (busy) {
      const tailText = String(setup.tail || "").trim().split("\n").filter(Boolean).slice(-1)[0] || "";
      line.textContent = "Working: " + (step || "setup") + (tailText ? " - " + tailText : "");
      line.style.color = "var(--warn)";
    } else if (setup.rc != null) {
      line.textContent = (setup.rc === 0 ? "Finished: " : "Failed: ") + (step || "setup") +
        " (rc " + setup.rc + ")" + (setup.rc === 0 ? "" : " - see the log");
      line.style.color = setup.rc === 0 ? "var(--ok)" : "#f87171";
    } else {
      line.textContent = "";
      line.style.color = "";
    }
    if (!colabEnv) {
      colabEnv = { wsl: false, home: "", colab: null, colab_ok: false,
                   key: false, repo: false, git: false, ssh: false };
    }
    if (st.repo_ok != null) colabEnv.repo = !!st.repo_ok;
    if (st.colab_ok != null) colabEnv.colab_ok = !!st.colab_ok;
    applyColabEnv(colabEnv);
    if (colabBusyWas && !busy) refreshColabEnv();
    colabBusyWas = busy;
  }

  async function refreshColabStatus() {
    try { renderColab(await api("/api/colab/status")); }
    catch (e) {
      const badge = $("colab-badge");
      if (badge) { badge.dataset.s = "idle"; badge.textContent = "offline"; }
    }
  }

  async function refreshColabEnv() {
    try { applyColabEnv(await api("/api/colab/env")); }
    catch (e) {
      applyColabEnv({ wsl: false, home: "", colab: null, colab_ok: false,
                      key: false, repo: false, git: false, ssh: false });
    }
  }

  async function pollColabSetup() {
    colabSetupPoll = null;
    let st = null;
    try { st = await api("/api/colab/status"); }
    catch (e) { colabSetupPoll = setTimeout(pollColabSetup, 3000); return; }
    renderColab(st);
    if (st.busy || (st.setup && st.setup.busy)) {
      colabSetupPoll = setTimeout(pollColabSetup, 3000);
    } else {
      refreshColabEnv();
    }
  }

  function startColabPoll() {
    if (colabSetupPoll) return;
    pollColabSetup();
  }

  async function loadColabSettings() {
    try {
      const s = await api("/api/settings");
      $("colab-quant").value = s.colab_quant || "2.51";
      $("colab-ctx").value = String(s.colab_ctx || 131072);
    } catch (e) {}
    updateColabEstimate();
    renderColabCommands();
  }

  async function loadColabOpencode() {
    try {
      const d = await api("/api/colab/opencode");
      $("colab-oc-json").textContent = d.json || "";
    } catch (e) {
      $("colab-oc-json").textContent = "Could not build the snippet: " + e.message;
    }
  }

  async function loadColabPage() {
    updateColabEstimate();
    await refreshColabEnv();
    loadColabSettings();
    loadColabOpencode();
    refreshColabStatus();
  }

  $("colab-quant").onchange = () => { updateColabEstimate(); renderColabCommands(); };
  $("colab-ctx").onchange = renderColabCommands;
  $("colab-save").onclick = async () => {
    const b = $("colab-save"); b.disabled = true;
    $("colab-save-status").textContent = "Saving...";
    try {
      await api("/api/settings", { method: "POST", headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ colab_quant: $("colab-quant").value,
                               colab_ctx: Number($("colab-ctx").value) }) });
      $("colab-save-status").textContent = "Saved " + new Date().toLocaleTimeString() + ".";
      loadColabOpencode();
    } catch (e) { $("colab-save-status").textContent = "Save failed: " + e.message; }
    b.disabled = false; updateColabEstimate();
  };
  $("colab-start").onclick = async () => {
    const b = $("colab-start"); b.disabled = true;
    $("colab-status").textContent = "Starting the G4 session...";
    try {
      await api("/api/colab/start", { method: "POST", headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ quant: $("colab-quant").value,
                               ctx: Number($("colab-ctx").value) }) });
      $("colab-status").textContent = "Start accepted - this bills the G4 while it runs.";
      setTimeout(refreshColabStatus, 800);
    } catch (e) { $("colab-status").textContent = "Start failed: " + e.message; }
    b.disabled = false; updateColabButtons();
  };
  $("colab-tunnel").onclick = async () => {
    const b = $("colab-tunnel"); b.disabled = true;
    $("colab-status").textContent = "Opening the SSH tunnel...";
    try {
      await api("/api/colab/tunnel", { method: "POST" });
      $("colab-status").textContent = "Tunnel request accepted.";
      setTimeout(refreshColabStatus, 1500);
    } catch (e) { $("colab-status").textContent = "Tunnel failed: " + e.message; }
    b.disabled = false; updateColabButtons();
  };
  $("colab-stop").onclick = async () => {
    if (!confirm("Stop the Colab session? Billing ends.")) return;
    const b = $("colab-stop"); b.disabled = true;
    $("colab-status").textContent = "Stopping the session...";
    try {
      const r = await api("/api/colab/stop", { method: "POST" });
      $("colab-status").textContent = r.ok ? "Stopped - billing ended."
        : "Stop exited with code " + r.rc + " - check the log.";
    } catch (e) { $("colab-status").textContent = "Stop failed: " + e.message; }
    b.disabled = false; refreshColabStatus();
  };
  $("colab-setup-btn").onclick = async () => {
    const cmds = (colabEnv && colabEnv.commands) || {};
    const line = [cmds.key, cmds.scripts, cmds["install-cli"]].filter(Boolean).join(" && ");
    if (!line) { $("colab-setup-status").textContent = "Commands not loaded yet - reopen the tab."; return; }
    if (!confirm("Run: " + line + "?")) return;
    $("colab-setup-status").textContent = "Setting up (key, scripts, colab CLI)...";
    $("colab-setup-status").style.color = "var(--warn)";
    try {
      await api("/api/colab/setup", { method: "POST", headers: { "Content-Type": "application/json" }, body: "{}" });
      startColabPoll();
    } catch (e) { $("colab-setup-status").textContent = "Setup failed: " + e.message; }
    updateColabButtons();
  };
  $("colab-install-btn").onclick = async () => {
    const env = colabEnv || {};
    if (env.colab_ok) return;
    const cmd = ((env.commands || {})["install-cli"]) || "";
    if (!cmd) { $("colab-setup-status").textContent = "Commands not loaded yet - reopen the tab."; return; }
    if (!confirm("Run: " + cmd + "?")) return;
    $("colab-setup-status").textContent = "Starting the colab CLI install...";
    $("colab-setup-status").style.color = "var(--warn)";
    try {
      const r = await api("/api/colab/install-cli", { method: "POST", headers: { "Content-Type": "application/json" }, body: "{}" });
      if (r && r.already) {
        $("colab-setup-status").textContent = "colab CLI already installed.";
        $("colab-setup-status").style.color = "var(--ok)";
        await refreshColabEnv();
      } else {
        startColabPoll();
      }
    } catch (e) { $("colab-setup-status").textContent = "Install failed: " + e.message; }
    updateColabButtons();
  };
  $("colab-key-btn").onclick = async () => {
    const env = colabEnv || {};
    if (env.key) return;
    const cmd = ((env.commands || {}).key) || "";
    if (!cmd) { $("colab-setup-status").textContent = "Commands not loaded yet - reopen the tab."; return; }
    if (!confirm("Run: " + cmd + "?")) return;
    $("colab-setup-status").textContent = "Creating the SSH key...";
    $("colab-setup-status").style.color = "var(--warn)";
    try {
      const r = await api("/api/colab/key", { method: "POST", headers: { "Content-Type": "application/json" }, body: "{}" });
      $("colab-setup-status").textContent = r.ok ? "SSH key ready." : "SSH key failed (rc " + r.rc + ") - see the log.";
      $("colab-setup-status").style.color = r.ok ? "var(--ok)" : "#f87171";
      await refreshColabEnv();
    } catch (e) { $("colab-setup-status").textContent = "SSH key failed: " + e.message; }
    updateColabButtons();
  };
  $("colab-clone").onclick = async () => {
    const env = colabEnv || {};
    if (env.repo) return;
    const cmd = ((env.commands || {}).scripts) || "";
    if (!cmd) { $("colab-setup-status").textContent = "Commands not loaded yet - reopen the tab."; return; }
    if (!confirm("Run: " + cmd + "?")) return;
    $("colab-setup-status").textContent = "Cloning scripts...";
    $("colab-setup-status").style.color = "var(--warn)";
    startColabPoll();
    try {
      const r = await api("/api/colab/clone", { method: "POST", headers: { "Content-Type": "application/json" }, body: "{}" });
      $("colab-setup-status").textContent = r.ok ? "Scripts ready." : "Clone failed - see the log.";
      $("colab-setup-status").style.color = r.ok ? "var(--ok)" : "#f87171";
      await refreshColabEnv();
      refreshColabStatus();
    } catch (e) { $("colab-setup-status").textContent = "Clone failed: " + e.message; }
    updateColabButtons();
  };
  $("colab-cmds-copy").onclick = async () => {
    const ok = await copyText($("colab-cmds-pre").textContent || "");
    $("colab-cmds-status").textContent = ok ? "Copied." : "Copy failed - select the text.";
  };
  $("colab-oc-copy").onclick = async () => {
    const ok = await copyText($("colab-oc-json").textContent || "");
    $("colab-oc-status").textContent = ok ? "Copied." : "Copy failed - select the text.";
  };

  const AG_STATES = { running: "generating", queued: "queued", done: "ok", error: "bad", cancelled: "warn" };
  const AG_CLIENTS = [["claude", "Claude Code"], ["codex", "Codex CLI"], ["antigravity", "Antigravity"]];

  function agBadgeState(s) { return AG_STATES[s] || "idle"; }
  function agShortId(id) { const s = String(id || ""); return s.length > 10 ? s.slice(0, 8) + "\u2026" : (s || "--"); }
  function agErrText(e) { return String((e && e.message) || e || "error"); }
  function agFriendly(code) {
    if (code === "mcp-disabled") return "MCP is disabled in the master switch.";
    if (code === "agentd-not-installed") return "Agent daemon is not installed (G:\\qwen\\mcp\\agentd.js is missing).";
    if (code === "daemon-offline") return "Agent daemon is not running. Press Start, or it starts on the next health check.";
    if (code === "daemon-start-timeout") return "The daemon did not answer within 12 s - check G:\\qwen\\logs\\agentd.out.log.";
    return code || "Agent daemon is unreachable.";
  }
  function durText(v) {
    if (v == null || isNaN(v)) return "--";
    const n = Math.max(0, Math.round(Number(v)));
    if (n < 60) return n + "s";
    if (n < 3600) return Math.floor(n / 60) + "m " + String(n % 60).padStart(2, "0") + "s";
    return Math.floor(n / 3600) + "h " + String(Math.floor((n % 3600) / 60)).padStart(2, "0") + "m";
  }
  function tokText(v) {
    if (v == null || isNaN(v)) return "--";
    const n = Number(v);
    if (n >= 1048576) return (n / 1048576).toFixed(1) + "M";
    if (n >= 1024) return Math.round(n / 1024) + "K";
    return String(Math.round(n));
  }
  function repoName(p) {
    const s = String(p || "");
    const bits = s.split(/[\\/]/).filter(Boolean);
    return bits.length ? bits[bits.length - 1] : (s || "--");
  }
  function agNum(v) {
    if (v == null || v === "" || isNaN(Number(v))) return null;
    return Number(v);
  }
  function usdText(v) {
    if (v == null || isNaN(Number(v))) return "--";
    return "$" + Number(v).toLocaleString(undefined, { minimumFractionDigits: 2, maximumFractionDigits: 4 });
  }
  function agPlatform(j) {
    const p = String((j && j.platform) || "unknown").toLowerCase();
    return (p === "claude" || p === "codex" || p === "antigravity") ? p : "unknown";
  }
  function agPlatformLabel(p) {
    return p === "claude" ? "Claude" : p === "codex" ? "Codex" : p === "antigravity" ? "AG" : "?";
  }
  function agHasTokens(x) {
    return !!(x && ((x.tokens && typeof x.tokens === "object") ||
      x.input != null || x.output != null || x.reasoning != null));
  }
  function agTokensOf(x) {
    const t = (x && x.tokens && typeof x.tokens === "object") ? x.tokens : {};
    const pick = (k) => {
      const v = t[k] != null ? t[k] : (x ? x[k] : null);
      const n = agNum(v);
      return n == null ? 0 : n;
    };
    return { input: pick("input"), output: pick("output"), reasoning: pick("reasoning"),
             cache_read: pick("cache_read"), cache_write: pick("cache_write"),
             fresh: pick("fresh"), total: pick("total") };
  }
  function agEmptyAgg() {
    return { jobs: 0, input: 0, output: 0, reasoning: 0, cache_read: 0, cache_write: 0,
             fresh: 0, total: 0, tokens_saved: 0, saved_usd: 0 };
  }
  function agAddAgg(a, x) {
    const t = agTokensOf(x);
    a.jobs += 1;
    for (const k in t) a[k] += t[k];
    a.tokens_saved += agNum(x && x.tokens_saved) == null ? 0 : Number(x.tokens_saved);
    a.saved_usd += agNum(x && x.saved_usd) == null ? 0 : Number(x.saved_usd);
  }
  function agStatsTotals() {
    const st = agStats || {};
    const src = (st.totals && typeof st.totals === "object") ? st.totals : null;
    if (src) {
      const agg = agEmptyAgg();
      agg.jobs = agNum(src.jobs) == null ? 0 : Number(src.jobs);
      const t = agTokensOf(src);
      for (const k in t) agg[k] = t[k];
      agg.tokens_saved = agNum(src.tokens_saved) == null ? 0 : Number(src.tokens_saved);
      agg.saved_usd = agNum(src.saved_usd) == null ? 0 : Number(src.saved_usd);
      return { agg: agg, fromJobs: false };
    }
    const agg = agEmptyAgg();
    for (const j of agJobs) agAddAgg(agg, j);
    return { agg: agg, fromJobs: true };
  }
  function agStatsPlatforms() {
    const out = { claude: agEmptyAgg(), codex: agEmptyAgg(),
                  antigravity: agEmptyAgg(), unknown: agEmptyAgg() };
    const st = agStats || {};
    const src = (st.by_platform && typeof st.by_platform === "object") ? st.by_platform : null;
    if (src) {
      for (const k in out) {
        const v = src[k];
        if (!v || typeof v !== "object") continue;
        const a = out[k];
        a.jobs = agNum(v.jobs) == null ? 0 : Number(v.jobs);
        const t = agTokensOf(v);
        for (const f in t) a[f] = t[f];
        a.tokens_saved = agNum(v.tokens_saved) == null ? 0 : Number(v.tokens_saved);
        a.saved_usd = agNum(v.saved_usd) == null ? 0 : Number(v.saved_usd);
      }
      return out;
    }
    for (const j of agJobs) agAddAgg(out[agPlatform(j)], j);
    return out;
  }
  function agChip(box, label, value) {
    const el = document.createElement("div"); el.className = "echip";
    const k = document.createElement("span"); k.textContent = label;
    const v = document.createElement("b"); v.textContent = value;
    el.appendChild(k); el.appendChild(v); box.appendChild(el);
  }
  function renderAgRollup() {
    const box = $("ag-rollup-chips"), rows = $("ag-rollup-rows"), note = $("ag-rollup-note");
    if (!box || !rows) return;
    box.innerHTML = "";
    if (!agOn) {
      note.textContent = "";
      rows.innerHTML = '<tr><td colspan="8" class="muted">' + escH(agFriendly("mcp-disabled")) + "</td></tr>";
      return;
    }
    const t = agStatsTotals();
    const a = t.agg;
    const why = agStatsErr || agErr;
    note.textContent = t.fromJobs
      ? ("counted from listed jobs" + (why ? " - stats unavailable: " + agFriendly(why) : ""))
      : (agStats && agStats.since ? "since " + String(agStats.since) : "");
    agChip(box, "Jobs", fmtN(a.jobs));
    agChip(box, "Tokens in", fmtN(a.input));
    agChip(box, "Tokens out", fmtN(a.output));
    agChip(box, "Reasoning", fmtN(a.reasoning));
    agChip(box, "Cache R/W", fmtN(a.cache_read) + " / " + fmtN(a.cache_write));
    agChip(box, "Tokens saved", fmtN(a.tokens_saved));
    agChip(box, "$ saved", usdText(a.saved_usd));
    if (t.fromJobs && !agJobs.length) {
      rows.innerHTML = '<tr><td colspan="8" class="muted">' +
        escH(why ? agFriendly(why) : "No agent jobs yet.") + "</td></tr>";
      return;
    }
    const by = agStatsPlatforms();
    const order = [["claude", "Claude"], ["codex", "Codex"],
                   ["antigravity", "Antigravity"], ["unknown", "Unknown"]];
    rows.innerHTML = order.map(([k, label]) => {
      const p = by[k] || agEmptyAgg();
      return "<tr><td>" + escH(label) + '</td><td class="n">' + fmtN(p.jobs) +
        '</td><td class="n">' + fmtN(p.input) + '</td><td class="n">' + fmtN(p.output) +
        '</td><td class="n">' + fmtN(p.reasoning) + '</td><td class="n">' +
        fmtN(p.cache_read) + " / " + fmtN(p.cache_write) + '</td><td class="n">' +
        fmtN(p.tokens_saved) + '</td><td class="n">' + escH(usdText(p.saved_usd)) + "</td></tr>";
    }).join("");
  }
  function agFiles(j) {
    if (!j) return null;
    if (typeof j.files_count === "number") return j.files_count;
    if (typeof j.files === "number") return j.files;
    if (Array.isArray(j.files)) return j.files.length;
    if (Array.isArray(j.files_changed)) return j.files_changed.length;
    return null;
  }
  function agJobsOf(d) {
    if (Array.isArray(d)) return d;
    if (d && Array.isArray(d.jobs)) return d.jobs;
    if (d && Array.isArray(d.items)) return d.items;
    return [];
  }
  function listText(v) {
    if (v == null) return "";
    if (Array.isArray(v)) {
      return v.map((x) => typeof x === "string" ? x
        : ((x && (x.path || x.name || x.test || x.title)) || JSON.stringify(x))).join("\n");
    }
    if (typeof v === "object") return JSON.stringify(v, null, 1);
    return String(v);
  }

  function renderAgMaster() {
    const b = $("ag-master");
    if (!b) return;
    b.textContent = agOn ? "Enabled" : "Disabled";
    b.setAttribute("aria-pressed", String(agOn));
    b.title = agOn ? "Click to turn the MCP bridge off" : "Click to let the panel start the daemon on demand";
    const badge = $("ag-daemon");
    if (!agOn) { badge.dataset.s = "warn"; badge.textContent = "disabled"; }
    else if (agHealth) { badge.dataset.s = "ok"; badge.textContent = "online"; }
    else if (agErr === "agentd-not-installed") { badge.dataset.s = "bad"; badge.textContent = "not installed"; }
    else if (agErr) { badge.dataset.s = "idle"; badge.textContent = "offline"; }
    else { badge.dataset.s = "idle"; badge.textContent = "checking"; }
  }

  function renderAgBridge() {
    renderAgMaster();
    const kv = $("ag-bridge-kv");
    if (!agOn) {
      kvRows(kv, [["Daemon", "disabled"], ["Detail", "MCP is off; nothing was stopped."]]);
      $("ag-bridge-status").textContent = "";
      return;
    }
    if (!agHealth) {
      kvRows(kv, [["Daemon", "offline"], ["Detail", agFriendly(agErr)]]);
      $("ag-bridge-status").textContent = "";
      return;
    }
    const s = agHealth.strata || {}, o = agHealth.opencode || {}, q = agHealth.queue || {};
    kvRows(kv, [
      ["Local model", (s.up ? "up" : "down") + (s.model ? " - " + String(s.model) : "") +
                 (s.context ? " - " + tokText(s.context) : "")],
      ["OpenCode", (o.up ? "up" : "down") + (o.port ? " - port " + o.port : "") +
                   (o.pid != null ? " - pid " + o.pid : "")],
      ["Queue", (q.queued != null ? q.queued : 0) + " queued / " + (q.running != null ? q.running : 0) +
               " running / " + (q.max != null ? q.max : "--") + " max"]
    ]);
    $("ag-bridge-status").textContent = "";
  }

  function renderAgJobs() {
    const body = $("ag-jobs");
    if (!body) return;
    $("ag-jobs-note").textContent = agJobs.length ? agJobs.length + " recent" : "";
    if (!agOn) {
      body.innerHTML = '<tr><td colspan="11" class="muted">' + escH(agFriendly("mcp-disabled")) + "</td></tr>";
    } else if (!agJobs.length) {
      const msg = agErr ? agFriendly(agErr)
        : "No agent jobs yet. Jobs appear here when Claude, Codex or Antigravity delegates a task through the MCP daemon.";
      body.innerHTML = '<tr><td colspan="11" class="muted">' + escH(msg) + "</td></tr>";
    } else {
      body.innerHTML = agJobs.map((j) => {
        const st = String(j.status || "queued");
        const f = agFiles(j);
        const plat = agPlatform(j);
        const tk = agTokensOf(j);
        const saved = agNum(j.tokens_saved);
        const inout = agHasTokens(j) ? tokText(tk.input) + " / " + tokText(tk.output) : "--";
        return '<tr data-job="' + escH(j.id) + '"' + (j.id === agSel ? ' class="sel"' : "") + ">" +
          "<td>" + escH(agShortId(j.id)) + "</td>" +
          '<td><span class="badge" data-s="idle">' + escH(agPlatformLabel(plat)) + "</span></td>" +
          "<td>" + escH(j.role || "--") + "</td>" +
          "<td>" + escH(repoName(j.repo)) + "</td>" +
          '<td><span class="badge" data-s="' + agBadgeState(st) + '">' + escH(st) + "</span></td>" +
          '<td class="n">' + escH(durText(j.elapsed_s)) + "</td>" +
          '<td class="n">' + escH(fmtN(j.tok_s_now, 1) + " / " + fmtN(j.tok_s_peak, 1)) + "</td>" +
          '<td class="n">' + escH(tokText(j.context_tokens) + " / " + tokText(j.context_max)) + "</td>" +
          '<td class="n">' + escH(inout) + "</td>" +
          '<td class="n">' + escH(saved == null ? "--" : tokText(saved)) + "</td>" +
          '<td class="n">' + escH(f == null ? "--" : String(f)) + "</td></tr>";
      }).join("");
      body.querySelectorAll("tr[data-job]").forEach((tr) => {
        tr.style.cursor = "pointer";
        tr.onclick = () => openAgentPeek(tr.dataset.job);
      });
    }
    const cur = agJobs.find((j) => j.id === agSel);
    $("ag-cancel-sel").disabled = !(cur && (cur.status === "queued" || cur.status === "running"));
  }

  function renderAgentPeek() {
    const box = $("ag-peek");
    if (!agSel) { box.hidden = true; return; }
    box.hidden = false;
    const d = agPeek || {};
    const j = d.job || d;
    const st = String(j.status || "queued");
    $("ag-peek-id").textContent = agShortId(agSel);
    const badge = $("ag-peek-badge");
    badge.dataset.s = agBadgeState(st); badge.textContent = st;
    const tk = agTokensOf(j);
    const hasTok = agHasTokens(j);
    const savedTok = agNum(j.tokens_saved);
    const plat = agPlatform(j);
    let variant = j.variant ? String(j.variant) : "--";
    if (j.engine_variant && String(j.engine_variant) !== String(j.variant || "")) {
      variant += " (engine " + String(j.engine_variant) + ")";
    }
    kvRows($("ag-peek-meta"), [
      ["Platform", agPlatformLabel(plat) + " (" + plat + ")"],
      ["Variant", variant],
      ["Role", j.role || "--"], ["Repo", j.repo || "--"],
      ["Elapsed", durText(j.elapsed_s)],
      ["tok/s", (j.tok_s_now == null ? "--" : fmtN(j.tok_s_now, 1)) + " now / " +
                (j.tok_s_peak == null ? "--" : fmtN(j.tok_s_peak, 1)) + " peak"],
      ["Context", tokText(j.context_tokens) + " / " + tokText(j.context_max)],
      ["Tokens in", hasTok ? fmtN(tk.input) : "--"],
      ["Tokens out", hasTok ? fmtN(tk.output) : "--"],
      ["Reasoning", hasTok ? fmtN(tk.reasoning) : "--"],
      ["Cache read", hasTok ? fmtN(tk.cache_read) : "--"],
      ["Cache write", hasTok ? fmtN(tk.cache_write) : "--"],
      ["Fresh", hasTok ? fmtN(tk.fresh) : "--"],
      ["Total tokens", hasTok ? fmtN(tk.total || (tk.input + tk.output + tk.reasoning)) : "--"],
      ["Tokens saved", savedTok == null ? "--" : fmtN(savedTok)],
      ["$ saved", j.saved_usd == null ? "--" : usdText(j.saved_usd)],
      ["Summary", j.summary_head || j.summary || "--"]
    ]);
    const log = d.log != null ? d.log : (d.tail != null ? d.tail
      : (d.peek != null ? d.peek : (j.log != null ? j.log : j.output)));
    $("ag-peek-log").textContent = (typeof log === "string" && log.trim()) ? log : "(no output yet)";
    const err = d.error || j.error || "";
    $("ag-peek-error-wrap").hidden = !err;
    if (err) $("ag-peek-error").textContent = String(err);
    const summary = d.summary || d.result || j.summary || j.result || "";
    $("ag-peek-summary-wrap").hidden = !summary;
    if (summary) $("ag-peek-summary").textContent = typeof summary === "string" ? summary : JSON.stringify(summary, null, 1);
    const tests = listText(d.tests || d.test_output || j.tests || j.test_output || "");
    $("ag-peek-tests-wrap").hidden = !tests;
    if (tests) $("ag-peek-tests").textContent = tests;
    const files = listText(d.files_changed || d.files || j.files_changed || j.files || []);
    $("ag-peek-files-wrap").hidden = !files;
    if (files) $("ag-peek-files").textContent = files;
    const cancel = $("ag-peek-cancel");
    cancel.hidden = !(st === "queued" || st === "running");
    cancel.disabled = !!agBusy;
  }

  async function openAgentPeek(id) {
    if (!id) return;
    agSel = id;
    renderAgJobs();
    try {
      agPeek = await api("/api/mcp/jobs/" + encodeURIComponent(id) + "/peek?tail=200");
    } catch (e) {
      agPeek = { error: agFriendly(agErrText(e)) };
    }
    renderAgentPeek();
  }

  async function refreshAgents() {
    if (currentTab !== "agents" || agRefreshing || document.hidden) return;
    agRefreshing = true;
    try {
      if (!agOn) {
        agHealth = null; agErr = ""; agJobs = []; agPeek = null;
        agStats = null; agStatsErr = "";
        renderAgBridge(); renderAgJobs(); renderAgRollup(); renderAgentPeek();
        return;
      }
      try {
        agHealth = await api("/api/mcp/health");
        agErr = "";
      } catch (e) {
        agHealth = null;
        agErr = agErrText(e);
      }
      try {
        const d = await api("/api/mcp/jobs?limit=50");
        agJobs = agJobsOf(d);
        if (d && d.error && !agHealth) agErr = String(d.error);
      } catch (e) {
        agJobs = [];
        if (!agHealth) agErr = agErrText(e);
      }
      try {
        agStats = await api("/api/mcp/stats");
        agStatsErr = "";
      } catch (e) {
        agStats = null;
        agStatsErr = agErrText(e);
      }
      renderAgBridge(); renderAgJobs(); renderAgRollup();
      if (agSel) {
        try {
          agPeek = await api("/api/mcp/jobs/" + encodeURIComponent(agSel) + "/peek?tail=200");
        } catch (e) {
          agPeek = { error: agFriendly(agErrText(e)) };
        }
      }
      renderAgentPeek();
      if (agHealth && !agDeepLoaded) {
        agDeepLoaded = true;
        loadAgentConfig(); loadAgentClients(); loadAgentPolicies();
      }
      if (!agHealth) agDeepLoaded = false;
    } finally {
      agRefreshing = false;
    }
  }

  async function loadAgentsPage() {
    try {
      const s = await api("/api/settings");
      agOn = s.mcp_enabled !== false;
    } catch (e) {}
    agDeepLoaded = false;
    agSel = null; agPeek = null;
    renderAgentPeek(); renderAgMaster();
    await refreshAgents();
    if (!agHealth) { loadAgentConfig(); loadAgentClients(); loadAgentPolicies(); }
    refreshAgentLogs();
    loadAgBasalt();
  }

  async function loadAgBasalt() {
    const badge = $("ag-basalt-badge");
    try {
      const [bs, oc] = await Promise.all([api("/api/backend/status"), api("/api/opencode")]);
      const first = (bs.models || [])[0];
      const id = first ? first.id : ((bs.pack && bs.pack.name) || "--");
      kvRows($("ag-basalt-kv"), [
        ["Backend", bs.backend + " - " + (bs.up ? "up" : "down")],
        ["baseURL", (bs.url || "http://127.0.0.1:8080") + "/v1"],
        ["Model id", id],
        ["OpenCode", oc.basalt_provider ? ("basalt/" + ((oc.basalt_models || [])[0] || id)) : "not synced"],
        ["Default", oc.default_model || "--"]
      ]);
      badge.dataset.s = bs.up ? "ok" : "idle";
      badge.textContent = bs.up ? "up" : "down";
    } catch (e) {
      badge.dataset.s = "bad"; badge.textContent = "error";
      $("ag-basalt-msg").textContent = "Could not read the backend status: " + e.message;
    }
  }

  $("ag-basalt-model").onclick = async () => {
    const b = $("ag-basalt-model"); b.disabled = true;
    $("ag-basalt-msg").textContent = "Setting the daemon model...";
    try {
      const r = await api("/api/backend/agent-model", { method: "POST" });
      $("ag-basalt-msg").textContent = "Daemon model set to " + r.model + ".";
      agDeepLoaded = false; refreshAgents();
    } catch (e) {
      $("ag-basalt-msg").textContent = "Daemon model failed: " + basaltErr(e);
    }
    b.disabled = false;
  };
  $("ag-oc-sync").onclick = async () => {
    const b = $("ag-oc-sync"); b.disabled = true;
    $("ag-basalt-msg").textContent = "Writing opencode.json...";
    try {
      const r = await api("/api/backend/opencode-sync", { method: "POST" });
      $("ag-basalt-msg").textContent = "Wrote " + r.model + " to " + r.config + " (backup " + r.backup + ").";
      $("ag-basalt-json").hidden = false;
      $("ag-basalt-json").textContent = JSON.stringify(r.provider, null, 2);
      loadAgBasalt(); loadOpencode();
    } catch (e) {
      $("ag-basalt-msg").textContent = "Sync failed: " + basaltErr(e);
    }
    b.disabled = false;
  };

  function agCfgOf(d) { return (d && (d.config || d)) || {}; }

  async function loadAgentConfig() {
    const badge = $("ag-cfg-badge");
    badge.dataset.s = "idle"; badge.textContent = "loading";
    try {
      const d = await api("/api/mcp/config");
      if (d && (d.ok === false || d.error) && !d.maxConcurrent) {
        badge.dataset.s = "idle"; badge.textContent = "offline";
        $("ag-cfg-status").textContent = agFriendly(String(d.error || "daemon-offline"));
        return;
      }
      const c = agCfgOf(d);
      agCfg = c;
      const mx = Number(c.maxConcurrent != null ? c.maxConcurrent : 2);
      $("ag-cfg-max").value = String(Math.max(1, Math.min(4, isNaN(mx) ? 2 : mx)));
      const dv = String(c.defaultVariant != null ? c.defaultVariant : "high").toLowerCase();
      $("ag-cfg-variant").value = ["high", "xhigh", "max", "low", "off"].indexOf(dv) >= 0 ? dv : "high";
      $("ag-cfg-wait").value = c.defaultWait ? "true" : "false";
      $("ag-cfg-enforce").value = c.enforceEdits ? "true" : "false";
      $("ag-cfg-lifecycle").value = c.autoModelLifecycle === false ? "false" : "true";
      const idle = Number(c.modelIdleStopMs != null ? c.modelIdleStopMs : 30000);
      const idleOpt = [0, 15000, 30000, 60000, 300000].reduce((a, b) => Math.abs(b - idle) < Math.abs(a - idle) ? b : a);
      $("ag-cfg-idle").value = String(idleOpt);
      badge.dataset.s = "ok"; badge.textContent = "ready";
      $("ag-cfg-status").textContent = "";
    } catch (e) {
      const msg = agErrText(e);
      badge.dataset.s = "idle";
      badge.textContent = msg === "mcp-disabled" ? "disabled" : "offline";
      $("ag-cfg-status").textContent = agFriendly(msg);
    }
  }

  async function saveAgentConfig() {
    const b = $("ag-cfg-save"); b.disabled = true;
    $("ag-cfg-status").textContent = "Saving...";
    try {
      const d = await api("/api/mcp/config", { method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ defaultVariant: $("ag-cfg-variant").value,
                               maxConcurrent: Number($("ag-cfg-max").value),
                               defaultWait: $("ag-cfg-wait").value === "true",
                               enforceEdits: $("ag-cfg-enforce").value === "true",
                               autoModelLifecycle: $("ag-cfg-lifecycle").value === "true",
                               modelIdleStopMs: Number($("ag-cfg-idle").value) }) });
      agCfg = agCfgOf(d);
      $("ag-cfg-badge").dataset.s = "ok"; $("ag-cfg-badge").textContent = "saved";
      $("ag-cfg-status").textContent = "Saved " + new Date().toLocaleTimeString() + ".";
    } catch (e) {
      $("ag-cfg-status").textContent = "Save failed: " + agFriendly(agErrText(e));
    }
    b.disabled = false;
  }

  function agClientEntry(d, key, label) {
    let src = (d && (d.clients || d.status)) || d;
    let rec = null;
    if (Array.isArray(src)) {
      const words = (key + " " + label).toLowerCase().split(/\s+/);
      rec = src.find((c) => words.some((w) => w && JSON.stringify(c || {}).toLowerCase().indexOf(w) >= 0));
      if (rec && typeof rec === "object" && !rec.detected && !rec.registered && rec.state) rec = rec.state;
    } else if (src && typeof src === "object") {
      const names = Object.keys(src);
      const norm = (s) => String(s).toLowerCase().replace(/[_\-\s]/g, "");
      const want = norm(label);
      const k = names.find((n) => {
        const ln = norm(n);
        return ln === key || ln.indexOf(key) >= 0 || ln.indexOf(want) >= 0;
      });
      if (k != null) rec = src[k];
    }
    let detected = false, registered = false;
    if (typeof rec === "boolean") { detected = rec; registered = rec; }
    else if (rec && typeof rec === "object") {
      detected = !!(rec.detected != null ? rec.detected : (rec.installed != null ? rec.installed : rec.found));
      registered = !!(rec.registered != null ? rec.registered
        : (rec.configured != null ? rec.configured : rec.mcp_registered));
    }
    return { key: key, label: label, detected: detected, registered: registered };
  }

  function renderAgentClients() {
    const box = $("ag-clients");
    if (!box) return;
    const d = agClientsData;
    if (d == null) { box.innerHTML = '<p class="estnote">Loading clients...</p>'; return; }
    if (!agOn) { box.innerHTML = '<p class="estnote">' + escH(agFriendly("mcp-disabled")) + "</p>"; return; }
    if (d.error) { box.innerHTML = '<p class="estnote">' + escH(agFriendly(String(d.error))) + "</p>"; return; }
    box.innerHTML = "";
    for (const [key, label] of AG_CLIENTS) {
      const c = agClientEntry(d, key, label);
      const row = document.createElement("div"); row.className = "trow";
      const nm = document.createElement("span"); nm.className = "tname";
      const title = document.createElement("b"); title.textContent = label;
      const sub = document.createElement("span"); sub.className = "muted"; sub.style.fontSize = "11.5px";
      sub.textContent = (c.detected ? "detected" : "not detected") + " - " +
        (c.registered ? "registered" : "not registered");
      nm.appendChild(title); nm.appendChild(document.createElement("br")); nm.appendChild(sub);
      const det = document.createElement("span"); det.className = "badge";
      det.dataset.s = c.detected ? "ok" : "idle"; det.textContent = c.detected ? "detected" : "missing";
      const reg = document.createElement("span"); reg.className = "badge";
      reg.dataset.s = c.registered ? "ok" : "warn"; reg.textContent = c.registered ? "registered" : "not registered";
      const btn = document.createElement("button"); btn.className = "btn"; btn.type = "button";
      btn.textContent = "Install"; btn.disabled = agBusy;
      btn.onclick = () => installAgentClient(key, label);
      row.appendChild(nm); row.appendChild(det); row.appendChild(reg); row.appendChild(btn);
      box.appendChild(row);
    }
  }

  async function loadAgentClients() {
    try { agClientsData = await api("/api/mcp/clients"); }
    catch (e) { agClientsData = { error: agErrText(e), clients: [] }; }
    renderAgentClients();
  }

  function agShowInstall(text) {
    const pre = $("ag-install-out");
    pre.hidden = false;
    pre.textContent = text;
  }

  async function installAgentClient(key, label) {
    if (!confirm("Register the Strata MCP server with " + label +
                 "? This writes that app's MCP config (a backup is kept).")) return;
    agBusy = true;
    renderAgentClients(); renderAgentPeek();
    $("ag-clients-status").textContent = "Installing for " + label + "...";
    try {
      const r = await fetch("/api/mcp/clients/install", { method: "POST", cache: "no-store",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ client: key, platform: key, caller: "panel" }) });
      const text = await r.text();
      agShowInstall("$ install " + key + "\n" + (text || "(no output)"));
      $("ag-clients-status").textContent = r.ok ? (label + " done.") : (label + " failed (HTTP " + r.status + ").");
    } catch (e) {
      agShowInstall("$ install " + key + "\n" + agFriendly(agErrText(e)));
      $("ag-clients-status").textContent = label + " failed: " + agErrText(e);
    }
    agBusy = false;
    loadAgentClients();
    renderAgentPeek();
  }

  async function registerAllClients() {
    if (!confirm("Register the Strata MCP server with all three clients? Each app's MCP config is written (backups kept).")) return;
    agBusy = true;
    renderAgentClients();
    const lines = [];
    for (const [key, label] of AG_CLIENTS) {
      $("ag-clients-status").textContent = "Installing for " + label + "...";
      try {
        const r = await fetch("/api/mcp/clients/install", { method: "POST", cache: "no-store",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ client: key, platform: key, caller: "panel" }) });
        const text = await r.text();
        lines.push("== " + label + " (HTTP " + r.status + ") ==\n" + (text || "(no output)"));
      } catch (e) {
        lines.push("== " + label + " ==\n" + agFriendly(agErrText(e)));
      }
    }
    agShowInstall(lines.join("\n\n"));
    $("ag-clients-status").textContent = "Register all finished.";
    agBusy = false;
    loadAgentClients();
    renderAgentPeek();
  }

  async function loadAgentPolicies() {
    const box = $("ag-policies");
    try {
      const d = await api("/api/mcp/policies");
      const list = (d && d.policies) || [];
      if (!list.length) { box.innerHTML = '<p class="estnote">No policy files found.</p>'; return; }
      box.innerHTML = "";
      for (const p of list) {
        const isHook = String(p.id || "").indexOf("hook") >= 0;
        const row = document.createElement("div"); row.className = "trow";
        const nm = document.createElement("span"); nm.className = "tname";
        const title = document.createElement("b"); title.textContent = p.label || p.id;
        const sub = document.createElement("span"); sub.className = "muted"; sub.style.fontSize = "11.5px";
        sub.textContent = p.path || "";
        nm.appendChild(title); nm.appendChild(document.createElement("br")); nm.appendChild(sub);
        const fileB = document.createElement("span"); fileB.className = "badge";
        fileB.dataset.s = p.exists ? "ok" : "idle"; fileB.textContent = p.exists ? "present" : "missing";
        const manB = document.createElement("span"); manB.className = "badge";
        manB.dataset.s = p.managed ? "ok" : (p.exists ? "warn" : "idle");
        manB.textContent = p.managed ? (isHook ? "hook found" : "managed") : (isHook ? "no hook" : "no block");
        row.appendChild(nm); row.appendChild(fileB); row.appendChild(manB);
        box.appendChild(row);
      }
    } catch (e) {
      box.innerHTML = '<p class="estnote">' + escH(agFriendly(agErrText(e))) + "</p>";
    }
  }

  async function refreshAgentLogs() {
    if (currentTab !== "agents" || document.hidden) return;
    const pre = $("ag-logs");
    try {
      const d = await api("/api/mcp/logs?tail=60");
      if (d && d.error) { pre.textContent = agFriendly(String(d.error)); return; }
      const text = (d && d.logs) || "";
      pre.textContent = text.trim() ? text : "(no agent logs yet - G:\\qwen\\logs\\agentd.out.log)";
    } catch (e) {
      pre.textContent = agFriendly(agErrText(e));
    }
  }

  async function cancelAgentJob(id) {
    if (!id) return;
    try {
      await api("/api/mcp/jobs/" + encodeURIComponent(id) + "/cancel", { method: "POST" });
      $("ag-jobs-status").textContent = "Cancel requested.";
      await refreshAgents();
    } catch (e) {
      $("ag-jobs-status").textContent = "Cancel failed: " + agFriendly(agErrText(e));
    }
  }

  $("ag-master").onclick = async () => {
    const want = !agOn;
    const b = $("ag-master"); b.disabled = true;
    try {
      const s = await api("/api/settings", { method: "POST", headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ mcp_enabled: want }) });
      agOn = s.mcp_enabled !== false;
      agDeepLoaded = false;
      renderAgMaster();
      if (agOn) {
        $("ag-bridge-status").textContent = "MCP enabled.";
        await refreshAgents();
      } else {
        agHealth = null; agErr = ""; agJobs = []; agPeek = null;
        agStats = null; agStatsErr = "";
        renderAgBridge(); renderAgJobs(); renderAgRollup();
        renderAgentPeek(); renderAgentClients();
        $("ag-bridge-status").textContent = "MCP disabled. Nothing was stopped.";
      }
    } catch (e) {
      $("ag-bridge-status").textContent = "Could not save the switch: " + agErrText(e);
    }
    b.disabled = false;
  };
  $("ag-start").onclick = async () => {
    const b = $("ag-start"); b.disabled = true;
    $("ag-bridge-status").textContent = "Starting the daemon...";
    try {
      await api("/api/mcp/start", { method: "POST" });
      $("ag-bridge-status").textContent = "Daemon started.";
      agDeepLoaded = false;
      await refreshAgents();
    } catch (e) {
      $("ag-bridge-status").textContent = "Start failed: " + agFriendly(agErrText(e));
    }
    b.disabled = false;
  };
  $("ag-stop").onclick = async () => {
    if (!confirm("Stop the agent daemon? Its jobs and its OpenCode server stop; the Strata model stays up.")) return;
    const b = $("ag-stop"); b.disabled = true;
    $("ag-bridge-status").textContent = "Stopping the daemon...";
    try {
      await api("/api/mcp/stop", { method: "POST" });
      agHealth = null; agErr = ""; agDeepLoaded = false;
      $("ag-bridge-status").textContent = "Daemon stopped.";
    } catch (e) {
      $("ag-bridge-status").textContent = "Stop failed: " + agFriendly(agErrText(e));
    }
    b.disabled = false;
    renderAgBridge(); renderAgJobs();
  };
  $("ag-refresh").onclick = async () => {
    $("ag-bridge-status").textContent = "Refreshing...";
    agDeepLoaded = false;
    await refreshAgents();
    loadAgentConfig(); loadAgentClients(); loadAgentPolicies(); refreshAgentLogs();
    $("ag-bridge-status").textContent = "";
  };
  $("ag-cfg-save").onclick = saveAgentConfig;
  $("ag-clients-all").onclick = registerAllClients;
  $("ag-cancel-sel").onclick = () => cancelAgentJob(agSel);
  $("ag-peek-cancel").onclick = () => cancelAgentJob(agSel);
  $("ag-cancel-all").onclick = async () => {
    if (!confirm("Cancel every queued and running agent job?")) return;
    try {
      await api("/api/mcp/cancel-all", { method: "POST" });
      $("ag-jobs-status").textContent = "Cancel-all requested.";
      await refreshAgents();
    } catch (e) {
      $("ag-jobs-status").textContent = "Cancel all failed: " + agFriendly(agErrText(e));
    }
  };

  async function loadPanel() {
    await loadModels();
    try {
      const s = await api("/api/settings");
      const cur = document.documentElement.dataset.theme === "light" ? "light" : "dark";
      if (s && s.theme && s.theme !== cur) applyTheme(s.theme, false);
      if (s && s.backend) backend = s.backend === "strata" ? "strata" : "basalt";
      applyBasaltSettings(s);
      applyBackend(true);
    } catch (e) {}
    loadBackendInfo();
  }

  loadAdv(); bindAdv();
  bindSettings();
  loadPresets(); loadOpencode();
  loadPanel(); refresh();
  setInterval(refresh, 2500);
  setInterval(loadOpencode, 30000);
  setInterval(() => { if (backend === "basalt" && currentTab === "models") { loadPacks(); loadBackendStatus(); } }, 15000);
})();
</script>
</body></html>
"""


class PanelServer(ThreadingHTTPServer):
    allow_reuse_address = False


class Handler(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def _cors(self):
        origin = self.headers.get("Origin")
        if origin in ALLOWED_ORIGINS:
            self.send_header("Access-Control-Allow-Origin", origin)
            self.send_header("Vary", "Origin")
        self.send_header("Access-Control-Allow-Methods", "GET, POST, OPTIONS")
        self.send_header("Access-Control-Allow-Headers", "Content-Type")

    def _send(self, body, ctype, code=200):
        self.send_response(code)
        self._cors()
        self.send_header("Cache-Control", "no-store")
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def _json(self, obj, code=200):
        self._send(json.dumps(obj).encode(), "application/json", code)

    def _proxy(self, method, path, body=None, timeout=15):
        req = urllib.request.Request(backend_url() + path, data=body, method=method)
        req.add_header("Content-Type", "application/json")
        req.add_header("Accept", "application/json")
        for k, v in _backend_headers().items():
            req.add_header(k, v)
        try:
            with urllib.request.urlopen(req, timeout=timeout) as r:
                self._send(r.read(), "application/json", r.status)
        except urllib.error.HTTPError as e:
            try:
                data = e.read()
            except Exception:
                data = b'{"error":"upstream error"}'
            self._send(data, "application/json", e.code)
        except Exception as e:  # noqa: BLE001
            down = isinstance(e, urllib.error.URLError)
            self._json({"error": "engine-not-running" if down else "engine-error",
                        "detail": str(e)}, 503 if down else 502)

    def _backend_proxy(self, path, timeout=4):
        """GET a Basalt JSON endpoint through the helper (api-key added when set)."""
        req = urllib.request.Request(backend_url() + path, method="GET")
        req.add_header("Accept", "application/json")
        for k, v in _backend_headers().items():
            req.add_header(k, v)
        try:
            with urllib.request.urlopen(req, timeout=timeout) as r:
                self._send(r.read(), "application/json", r.status)
        except urllib.error.HTTPError as e:
            try:
                data = e.read()
            except Exception:
                data = b'{"error":"upstream error"}'
            self._send(data, "application/json", e.code)
        except Exception as e:  # noqa: BLE001
            self._json({"error": "backend-not-running", "detail": str(e)}, 503)

    def _mcp_disabled(self):
        if not mcp_enabled():
            self._json({"error": "mcp-disabled"}, 503)
            return True
        return False

    def do_OPTIONS(self):
        origin = self.headers.get("Origin")
        if origin and origin not in ALLOWED_ORIGINS:
            return self._json({"error": "origin not allowed"}, 403)
        self.send_response(204)
        self._cors()
        self.end_headers()

    def do_GET(self):
        path = self.path.split("?")[0]
        if path in ("/", "/index.html"):
            return self._send(PANEL.encode(), "text/html; charset=utf-8")
        if path == "/api/ping":
            return self._json({"ok": True, "service": "bods-panel"})
        if path == "/api/models":
            hidden = load_hidden()
            out = []
            for m in MODELS:
                if m["key"] in hidden:
                    continue
                ready = True if not m["shard1"] else os.path.isfile(
                    os.path.join(m["path"], m["shard1"]))
                out.append({"key": m["key"], "name": m["name"], "meta": m["meta"],
                            "label": m["label"], "ready": ready, "api": m["api"],
                            "contexts": m["ctx"], "max_context": max(m["ctx"]),
                            "est": m.get("est", {})})
            return self._json({"models": out, "hidden_count": len(hidden)})
        if path == "/api/backend/status":
            return self._json(backend_status_payload())
        if path == "/api/basalt/available":
            return self._json(basalt_available_payload())
        if path == "/api/backend/packs":
            return self._json(basalt_packs_payload())
        if path == "/api/backend/logs":
            q = urllib.parse.parse_qs(urllib.parse.urlsplit(self.path).query)
            try:
                n = max(1, min(2000, int((q.get("tail") or ["200"])[0])))
            except (TypeError, ValueError):
                n = 200
            return self._json(basalt_logs_payload(n))
        if path == "/api/basalt/metrics":
            return self._backend_proxy("/metrics")
        if path == "/api/basalt/health":
            return self._backend_proxy("/health")
        if path == "/api/state":
            st = engine_status()
            be = load_settings().get("backend", "basalt")
            with lock:
                starting = state["starting"]
                rc = state["rc"]
                key = state["key"]
                cur = by_api(st.get("model_id")) if st.get("serving") else None
                if st["serving"]:
                    last_serving.update(seen=True,
                                        key=(st.get("model_id") if be == "basalt"
                                             else (cur["key"] if cur else last_serving["key"])),
                                        api=st.get("model_id"),
                                        context=st.get("context") or 0)
                crashed = bool(last_serving["seen"]) and not st["serving"] and not starting
                last = ({"model_key": last_serving["key"], "api": last_serving["api"],
                         "context": last_serving["context"]}
                        if last_serving["seen"] else None)
            out = {"serving": st["serving"], "model_id": st["model_id"],
                   "context": st["context"], "backend": be, "served": st.get("engine"),
                   "model_key": (st.get("model_id") if be == "basalt" else (cur["key"] if cur else key)),
                   "starting": starting, "last_rc": rc, "crashed": crashed, "last": last}
            if starting:
                out["log_tail"] = tail()
            return self._json(out)
        if path == "/api/catalog":
            return self._json(catalog_payload())
        if path == "/api/install/state":
            with install_lock:
                out = dict(install_state)
            out["tail"] = install_tail()
            return self._json(out)
        if path == "/api/sys":
            out = {}
            out.update(sys_mem())
            out.update(gpu_info())
            out.update(disk_g())
            out["trunks"] = list_trunks()
            return self._json(out)
        if path == "/api/engine/metrics":
            return self._proxy("GET", "/metrics?requests=all")
        if path == "/api/engine/health":
            return self._proxy("GET", "/health")
        if path == "/api/log":
            return self._json({"tail": tail(6000)})
        if path == "/api/presets":
            return self._json({"presets": load_presets()})
        if path == "/api/opencode":
            return self._json(opencode_status())
        if path == "/api/settings":
            return self._json(load_settings())
        if path == "/api/colab/env":
            env = colab_env()
            env["commands"] = colab_commands()
            return self._json(env)
        if path == "/api/colab/status":
            return self._json(colab_status())
        if path == "/api/colab/opencode":
            return self._json(colab_opencode())
        if path == "/api/version":
            return self._json(version_info())
        if path == "/api/autostart":
            return self._json(autostart_state())
        if path == "/api/mcp/health":
            if self._mcp_disabled():
                return
            h = agentd_health(3)
            if h is None and agentd_installed():
                h, err = agentd_launch(12)
                if h is None:
                    return self._json({"error": err or "daemon-offline"}, 503)
            if h is None:
                return self._json({"error": "agentd-not-installed"}, 503)
            return self._json(h)
        if path.startswith("/api/mcp/"):
            if self._mcp_disabled():
                return
            q = urllib.parse.parse_qs(urllib.parse.urlsplit(self.path).query)
            if path == "/api/mcp/events":
                try:
                    limit = max(1, min(500, int((q.get("limit") or ["100"])[0])))
                except (TypeError, ValueError):
                    limit = 100
                return self._json(mcp_events_payload(limit))
            if path == "/api/mcp/output":
                try:
                    tail_n = max(1, min(1000, int((q.get("tail") or ["160"])[0])))
                except (TypeError, ValueError):
                    tail_n = 160
                payload = mcp_logs_payload(tail_n)
                payload["events_tail"] = tail_lines(MCP_EVENT_LOG, tail_n) or ""
                return self._json(payload)
            if path == "/api/mcp/jobs":
                try:
                    limit = max(1, min(200, int((q.get("limit") or ["50"])[0])))
                except (TypeError, ValueError):
                    limit = 50
                try:
                    code, data, ctype = mcp_http("GET", "/jobs?limit=%d" % limit, timeout=10)
                    return self._send(data, ctype, code)
                except McpUnavailable as e:
                    return self._json({"jobs": [], "ok": False, "error": e.code})
            if path.startswith("/api/mcp/jobs/"):
                bits = path[len("/api/mcp/jobs/"):].split("/")
                if len(bits) == 1 and bits[0]:
                    jid = urllib.parse.quote(urllib.parse.unquote(bits[0]), safe="")
                    try:
                        code, data, ctype = mcp_http("GET", "/jobs/" + jid, timeout=10)
                        return self._send(data, ctype, code)
                    except McpUnavailable as e:
                        return self._json({"ok": False, "error": e.code})
                if len(bits) == 2 and bits[0] and bits[1] == "peek":
                    jid = urllib.parse.quote(urllib.parse.unquote(bits[0]), safe="")
                    try:
                        tail_n = max(1, min(2000, int((q.get("tail") or ["200"])[0])))
                    except (TypeError, ValueError):
                        tail_n = 200
                    try:
                        code, data, ctype = mcp_http(
                            "GET", "/jobs/%s/peek?tail=%d" % (jid, tail_n), timeout=10)
                        return self._send(data, ctype, code)
                    except McpUnavailable as e:
                        return self._json({"ok": False, "error": e.code})
            if path == "/api/mcp/stats":
                try:
                    code, data, ctype = mcp_http("GET", "/stats", timeout=10)
                    return self._send(data, ctype, code)
                except McpUnavailable as e:
                    return self._json({"ok": False, "error": e.code,
                                       "totals": {}, "by_platform": {}, "since": None}, 503)
            if path == "/api/mcp/config":
                try:
                    code, data, ctype = mcp_http("GET", "/config", timeout=10)
                    return self._send(data, ctype, code)
                except McpUnavailable as e:
                    return self._json({"ok": False, "error": e.code, "config": None})
            if path == "/api/mcp/clients":
                try:
                    code, data, ctype = mcp_http("GET", "/clients/status", timeout=15)
                    return self._send(data, ctype, code)
                except McpUnavailable as e:
                    return self._json({"clients": [], "ok": False, "error": e.code})
            if path == "/api/mcp/logs":
                try:
                    tail_n = max(1, min(1000, int((q.get("tail") or ["200"])[0])))
                except (TypeError, ValueError):
                    tail_n = 200
                return self._json(mcp_logs_payload(tail_n))
            if path == "/api/mcp/policies":
                return self._json(mcp_policies_payload())
            return self._json({"error": "not found"}, 404)
        self._json({"error": "not found"}, 404)

    def do_POST(self):
        path = self.path.split("?")[0]
        origin = self.headers.get("Origin")
        if origin and origin not in ALLOWED_ORIGINS:
            return self._json({"error": "origin not allowed"}, 403)
        try:
            n = int(self.headers.get("Content-Length") or 0)
            body = json.loads(self.rfile.read(n) or b"{}")
        except Exception:
            body = {}
        if not isinstance(body, dict):
            body = {}
        if path == "/api/mcp/event":
            return self._json({"ok": True, "event": mcp_event_add(body)})
        if path == "/api/chat":
            raw_msgs = body.get("messages")
            if not isinstance(raw_msgs, list):
                return self._json({"error": "messages required"}, 400)
            msgs = []
            for m in raw_msgs:
                if not isinstance(m, dict):
                    continue
                role = m.get("role")
                content = m.get("content")
                if role not in ("user", "assistant", "system") or not isinstance(content, str):
                    continue
                msgs.append({"role": role, "content": content})
            if not msgs:
                return self._json({"error": "messages required"}, 400)
            try:
                mt = int(body.get("max_tokens") or 2048)
            except Exception:
                mt = 2048
            mt = max(1, min(8192, mt))
            try:
                temp = float(body.get("temperature") if body.get("temperature") is not None else 0.7)
            except Exception:
                temp = 0.7
            eff = str(body.get("reasoning_effort") or "high")
            if eff not in ("high", "off"):
                eff = "high"
            target = "cloud" if str(body.get("target") or "") == "cloud" else "local"
            if target == "cloud":
                base = load_settings()["colab_base"].rstrip("/")
                model_id = None
                try:
                    with urllib.request.urlopen(base + "/models", timeout=3) as r:
                        md = json.load(r)
                    model_id = ((md.get("data") or [{}])[0] or {}).get("id")
                except Exception:  # noqa: BLE001
                    model_id = None
                if not model_id:
                    return self._json({"error": "cloud-not-connected"}, 503)
                payload_obj = {"model": model_id, "messages": msgs,
                               "max_tokens": mt, "temperature": temp,
                               "stream": True}
                upstream_url = base + "/chat/completions"
                upstream_err = "cloud-not-connected"
            else:
                st = engine_status()
                if not st.get("serving") or not st.get("model_id"):
                    return self._json({"error": "engine-not-running"}, 503)
                be = load_settings().get("backend", "basalt")
                if be == "basalt":
                    eff = "none" if eff == "off" else eff
                payload_obj = {"model": st["model_id"], "messages": msgs,
                               "max_tokens": mt, "temperature": temp,
                               "reasoning_effort": eff, "stream": True}
                upstream_url = backend_url() + "/v1/chat/completions"
                upstream_err = "engine-not-running"
            payload = json.dumps(payload_obj).encode()
            req = urllib.request.Request(upstream_url, data=payload, method="POST")
            req.add_header("Content-Type", "application/json")
            if target != "cloud":
                for k, v in _backend_headers().items():
                    req.add_header(k, v)
            try:
                upstream = urllib.request.urlopen(req, timeout=900)
            except urllib.error.HTTPError as e:
                return self._json({"error": "engine HTTP %s" % e.code}, e.code)
            except Exception:  # noqa: BLE001
                return self._json({"error": upstream_err}, 503)
            self.send_response(200)
            self._cors()
            self.send_header("Content-Type", "text/event-stream")
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            try:
                with upstream:
                    for raw in upstream:
                        if not raw:
                            continue
                        try:
                            self.wfile.write(raw)
                            self.wfile.flush()
                        except (BrokenPipeError, ConnectionResetError, OSError):
                            break
            except Exception:  # noqa: BLE001
                pass
            return
        if path == "/api/bench":
            prompt = str(body.get("prompt") or "")
            try:
                mt = int(body.get("max_tokens") or 128)
            except Exception:
                mt = 128
            mt = max(1, min(8192, mt))
            res, code = run_bench(prompt, mt)
            return self._json(res, code)
        if path == "/api/presets":
            name = str(body.get("name") or "").strip()
            m = by_key(str(body.get("model") or ""))
            if not name:
                return self._json({"error": "name required"}, 400)
            if not m:
                return self._json({"error": "unknown model"}, 400)
            try:
                want = int(body.get("context") or m["ctx"][-1])
            except Exception:
                want = m["ctx"][-1]
            ctx = min(m["ctx"], key=lambda c: abs(c - want))
            entry = {"model": m["key"], "context": ctx}
            entry.update(clean_opts(body))
            presets = load_presets()
            presets[name] = entry
            if not save_presets(presets):
                return self._json({"error": "could not save presets.json"}, 500)
            return self._json({"ok": True, "name": name, "preset": entry})
        if path == "/api/presets/delete":
            name = str(body.get("name") or "").strip()
            presets = load_presets()
            if name not in presets:
                return self._json({"error": "no such preset"}, 404)
            del presets[name]
            if not save_presets(presets):
                return self._json({"error": "could not save presets.json"}, 500)
            return self._json({"ok": True, "name": name})
        if path == "/api/delete-model":
            m = by_key(str(body.get("model") or ""))
            if not m:
                return self._json({"error": "unknown model"}, 400)
            st = engine_status()
            with lock:
                busy = state["starting"]
            if st.get("serving") or busy:
                return self._json({"error": "stop the model before deleting its files"}, 409)
            target = m.get("path")
            if not target:
                return self._json({"error": "this model has no folder to delete"}, 400)
            root = os.path.abspath(MODELS_DIR)
            target_abs = os.path.abspath(target)
            try:
                inside = os.path.commonpath([root, target_abs]) == root
            except ValueError:
                inside = False
            if not inside or target_abs == root:
                return self._json({"error": "model folder is outside the models directory"}, 400)
            freed = 0
            if os.path.isdir(target_abs):
                try:
                    for base, _dirs, names in os.walk(target_abs):
                        for n in names:
                            try:
                                freed += os.path.getsize(os.path.join(base, n))
                            except OSError:
                                pass
                    shutil.rmtree(target_abs)
                except OSError as e:
                    return self._json({"error": str(e)}, 500)
            pack = str(m.get("pack") or "")
            if pack and os.path.basename(pack) == pack:
                pd = os.path.join(DATA, "packs", pack)
                if os.path.isdir(pd):
                    try:
                        for base, _dirs, names in os.walk(pd):
                            for n in names:
                                try:
                                    freed += os.path.getsize(os.path.join(base, n))
                                except OSError:
                                    pass
                        shutil.rmtree(pd)
                    except OSError:
                        pass
            hidden = load_hidden()
            if m["key"] not in hidden:
                hidden.append(m["key"])
                save_hidden(hidden)
            return self._json({"ok": True, "model": m["key"], "freed_gb": round(freed / 2**30, 2), "hidden": True})
        if path == "/api/unhide-models":
            save_hidden([])
            return self._json({"ok": True})
        if path == "/api/free-trunk":
            raw = str(body.get("name") or "")
            name = os.path.basename(raw)
            if raw != name or not (name.startswith("trunk40") and name.endswith(".gguf")):
                return self._json({"error": "invalid name"}, 400)
            found = None
            try:
                for entry in os.scandir(MODELS_DIR):
                    if not entry.is_dir():
                        continue
                    cand = os.path.join(entry.path, name)
                    if os.path.isfile(cand):
                        found = cand
                        break
            except OSError:
                pass
            if not found:
                return self._json({"error": "trunk file not found"}, 404)
            try:
                size = os.path.getsize(found)
                os.remove(found)
            except OSError as e:
                return self._json({"error": str(e)}, 500)
            return self._json({"ok": True, "name": name, "freed_gb": round(size / 2**30, 2)})
        if path == "/api/engine/unload":
            return self._proxy("POST", "/unload", b"{}", timeout=60)
        if path == "/api/engine/load":
            return self._proxy("POST", "/load", b"{}", timeout=300)
        if path == "/api/colab/clone":
            payload, code = colab_clone(bool(body.get("dry_run")))
            return self._json(payload, code)
        if path == "/api/colab/install-cli":
            payload, code = colab_install_cli(bool(body.get("dry_run")))
            return self._json(payload, code)
        if path == "/api/colab/key":
            payload, code = colab_key(bool(body.get("dry_run")))
            return self._json(payload, code)
        if path == "/api/colab/setup":
            payload, code = colab_setup_start(bool(body.get("dry_run")))
            return self._json(payload, code)
        if path == "/api/colab/start":
            payload, code = colab_start(body.get("quant"), body.get("ctx"))
            return self._json(payload, code)
        if path == "/api/colab/tunnel":
            payload, code = colab_tunnel()
            return self._json(payload, code)
        if path == "/api/colab/stop":
            payload, code = colab_stop()
            return self._json(payload, code)
        if path == "/api/settings":
            cur = load_settings()
            model_key = body.get("default_model", cur["default_model"])
            if not by_key(model_key):
                return self._json({"error": "unknown default_model"}, 400)
            out = dict(cur)
            for key in DEFAULTS:
                if key not in body:
                    continue
                val = _clean_setting(key, body[key], model_key)
                if val is None:
                    return self._json({"error": "invalid " + key}, 400)
                out[key] = val
            out["default_model"] = model_key
            if "default_context" not in body:
                m = by_key(model_key)
                out["default_context"] = min(m["ctx"], key=lambda c: abs(c - out["default_context"]))
            if ("basalt_host" in body or "basalt_port" in body) and "backend_url" not in body:
                out["backend_url"] = _backend_url_for(out)
            if out.get("backend") == "basalt" and any(
                    k in body for k in ("backend", "basalt_app", "basalt_exe",
                                        "basalt_models", "basalt_config")):
                problems = _basalt_path_problems(out)
                if problems:
                    return self._json({"error": "basalt paths", "problems": problems}, 400)
            if not save_settings(out):
                return self._json({"error": "could not save settings.json"}, 500)
            return self._json(out)
        if path == "/api/autostart":
            on = body.get("on")
            if not isinstance(on, bool):
                return self._json({"error": "on must be true or false"}, 400)
            ok, err = apply_autostart(on)
            if not ok:
                return self._json({"error": err}, 500)
            return self._json(autostart_state())
        if path == "/api/open-folder":
            which = str(body.get("which") or "")
            target = FOLDERS.get(which)
            if which == "basalt_app":
                target = load_settings().get("basalt_app")
            elif which == "basalt_models":
                target = load_settings().get("basalt_models")
            if not target:
                return self._json({"error": "unknown folder"}, 400)
            try:
                os.startfile(target)
            except Exception as e:  # noqa: BLE001
                return self._json({"error": str(e)}, 500)
            return self._json({"ok": True, "which": which, "path": target})
        if path == "/api/install":
            entry = find_catalog(str(body.get("family") or ""), str(body.get("build") or ""))
            if not entry:
                return self._json({"error": "unknown family/build"}, 400)
            folder = hf_dir(entry) if entry.get("hf") else None
            if entry.get("hf") and bool(body.get("dry_run")):
                return self._json({"ok": True, "dry_run": True,
                                   "family": entry["install_family"],
                                   "build": entry["install_model"],
                                   "folder": folder, "files": hf_plan(entry),
                                   "install_cmd": install_line(entry, folder)})
            try:
                free = shutil.disk_usage(DATA).free / 1e9
            except OSError:
                free = 0.0
            need = entry["size_gb"] * GGUF_DISK_FACTOR + 5
            if free < need:
                return self._json({"error": "not-enough-disk",
                                   "need_gb": round(need, 1),
                                   "free_gb": round(free, 1)}, 409)
            name = entry["family"] + " " + entry["build"]
            with install_lock:
                if install_state["installing"]:
                    return self._json({"error": "an install is already running"}, 409)
                install_state.update(installing=True, name=name, rc=None)
            threading.Thread(target=run_install, args=(entry,), daemon=True).start()
            return self._json({"accepted": True, "name": name,
                               "family": entry["install_family"],
                               "build": entry["install_model"],
                               "folder": folder,
                               "log": INSTALL_LOG}, 202)
        if path == "/api/start":
            m = by_key(str(body.get("model") or ""))
            if not m:
                return self._json({"error": "unknown model"}, 400)
            if m.get("hf") and not os.path.isfile(os.path.join(m["path"], m["shard1"])):
                return self._json({"error": "not-installed",
                                   "hint": "Install it from Get more first."}, 409)
            try:
                want = int(body.get("context") or 262144)
            except Exception:
                want = 262144
            ctx = min(m["ctx"], key=lambda c: abs(c - want))
            defaults = load_settings()
            opts_src = dict(body)
            for key in ("kv", "mtp", "vision", "parallel", "effort"):
                if opts_src.get(key) is None or str(opts_src.get(key)) == "":
                    opts_src[key] = defaults.get(key)
            if opts_src.get("idle") is None or str(opts_src.get("idle")) == "":
                opts_src["idle"] = IDLE_FROM_SETTINGS.get(str(defaults.get("idle")), "off")
            opts = clean_opts(opts_src)
            with lock:
                if state["starting"]:
                    return self._json({"error": "a start is already running"}, 409)
                state.update(starting=True, rc=None, key=m["key"], ctx=ctx)
            threading.Thread(target=run_start, args=(m, ctx, opts), daemon=True).start()
            return self._json({"accepted": True, "model": m["key"], "context": ctx,
                               "opts": opts}, 202)
        if path == "/api/stop":
            try:
                flags = subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0
                subprocess.run([STRATA, "launch", "--stop"], timeout=180,
                               creationflags=flags, stdout=subprocess.DEVNULL,
                               stderr=subprocess.DEVNULL, stdin=subprocess.DEVNULL)
                return self._json({"stopped": True})
            except Exception as e:  # noqa: BLE001
                return self._json({"error": str(e)}, 500)
        if path == "/api/backend/start":
            payload, code = basalt_start_payload(body)
            if code == 202:
                basalt_marker_set(True)
            return self._json(payload, code)
        if path == "/api/backend/stop":
            basalt_marker_set(False)
            return self._json(basalt_stop())
        if path == "/api/backend/select":
            payload, code = basalt_apply_panel(body, select=True)
            return self._json(payload, code)
        if path == "/api/backend/config":
            payload, code = basalt_apply_panel(body)
            return self._json(payload, code)
        if path == "/api/backend/agent-model":
            payload, code = basalt_agent_model()
            return self._json(payload, code)
        if path == "/api/backend/opencode-sync":
            payload, code = opencode_basalt_sync()
            return self._json(payload, code)
        if path.startswith("/api/mcp/"):
            if self._mcp_disabled():
                return
            if path == "/api/mcp/start":
                if not agentd_installed():
                    return self._json({"error": "agentd-not-installed"}, 503)
                h, err = agentd_launch(12)
                if h is None:
                    return self._json({"error": err or "daemon-start-failed"}, 503)
                return self._json({"ok": True, "health": h})
            if path == "/api/mcp/stop":
                try:
                    code, data, ctype = mcp_http("POST", "/shutdown", b"{}", timeout=15)
                    return self._send(data, ctype, code)
                except McpUnavailable as e:
                    return self._json({"ok": False, "error": e.code}, 503)
            if path == "/api/mcp/cancel-all":
                try:
                    code, data, ctype = mcp_http("POST", "/jobs/cancel_all", b"{}", timeout=15)
                    return self._send(data, ctype, code)
                except McpUnavailable as e:
                    return self._json({"ok": False, "error": e.code}, 503)
            if path.startswith("/api/mcp/jobs/"):
                bits = path[len("/api/mcp/jobs/"):].split("/")
                if len(bits) == 2 and bits[0] and bits[1] == "cancel":
                    jid = urllib.parse.quote(urllib.parse.unquote(bits[0]), safe="")
                    try:
                        code, data, ctype = mcp_http(
                            "POST", "/jobs/%s/cancel" % jid, b"{}", timeout=15)
                        return self._send(data, ctype, code)
                    except McpUnavailable as e:
                        return self._json({"ok": False, "error": e.code}, 503)
            if path == "/api/mcp/config":
                try:
                    payload = json.dumps(body).encode()
                    code, data, ctype = mcp_http("POST", "/config", payload, timeout=15)
                    return self._send(data, ctype, code)
                except McpUnavailable as e:
                    return self._json({"ok": False, "error": e.code}, 503)
            if path == "/api/mcp/clients/install":
                client = str(body.get("client") or "").strip()
                if not client:
                    return self._json({"error": "client required"}, 400)
                fwd = dict(body)
                fwd["client"] = client
                if not fwd.get("platform"):
                    fwd["platform"] = client
                fwd.setdefault("caller", "panel")
                try:
                    payload = json.dumps(fwd).encode()
                    code, data, ctype = mcp_http("POST", "/clients/install", payload, timeout=30)
                    return self._send(data, ctype, code)
                except McpUnavailable as e:
                    return self._json({"ok": False, "error": e.code}, 503)
            return self._json({"error": "not found"}, 404)
        self._json({"error": "not found"}, 404)


if __name__ == "__main__":
    try:
        srv = PanelServer((HOST, PORT), Handler)
    except OSError as e:
        print("BoDsAiPaNeL: cannot bind %s:%d (%s)" % (HOST, PORT, e))
        sys.exit(1)
    try:
        os.makedirs(os.path.dirname(PIDFILE), exist_ok=True)
        with open(PIDFILE, "w") as f:
            f.write(str(os.getpid()))
    except OSError:
        pass
    print("BoDsAiPaNeL on http://%s:%d/" % (HOST, PORT))
    threading.Thread(target=basalt_watchdog, name="basalt-watchdog", daemon=True).start()
    srv.serve_forever()
