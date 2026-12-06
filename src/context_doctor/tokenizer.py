"""Token counting with optional tiktoken support and CJK/code-aware heuristic fallback."""

from __future__ import annotations

import math
import re
from functools import lru_cache

_CJK_RE = re.compile(r"[\u4e00-\u9fff\u3040-\u30ff\uac00-\ud7af]")
_WORD_OR_PUNCT_RE = re.compile(
    r"[A-Za-z0-9_]+|[^\sA-Za-z0-9_\u4e00-\u9fff\u3040-\u30ff\uac00-\ud7af]"
)


@lru_cache(maxsize=1)
def _load_tiktoken_encoder():
    try:
        import tiktoken  # type: ignore[import-not-found]

        return tiktoken.get_encoding("cl100k_base")
    except Exception:
        return None


def tokenizer_backend() -> str:
    """Return the active tokenizer backend label."""
    if _load_tiktoken_encoder() is not None:
        return "tiktoken:cl100k_base"
    return "heuristic:cjk-code-v1"


def count_tokens(text: str) -> int:
    """Estimate or compute token count for text.

    Uses ``tiktoken`` (cl100k_base) when installed; otherwise falls back to a
    deterministic heuristic tuned for English prose, source code, and CJK text.
    """
    if not text:
        return 0

    enc = _load_tiktoken_encoder()
    if enc is not None:
        return len(enc.encode(text, disallowed_special=()))

    cjk_chars = len(_CJK_RE.findall(text))
    non_cjk = _CJK_RE.sub(" ", text)

    # Approximate BPE splitting: short ASCII words ~1 token, longer identifiers ~4 chars/token,
    # punctuation/operators ~0.75-1 token, CJK ideographs ~1.35 tokens each on average.
    tokens = cjk_chars * 1.35
    for piece in _WORD_OR_PUNCT_RE.findall(non_cjk):
        if piece[0].isalnum() or piece[0] == "_":
            if len(piece) <= 4:
                tokens += 1.0
            else:
                tokens += math.ceil(len(piece) / 4.0)
        else:
            tokens += 0.85

    return max(1, int(round(tokens)))
