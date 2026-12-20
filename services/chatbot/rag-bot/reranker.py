"""Local multilingual cross-encoder reranker (ONNX, CPU). Optional and fail-safe.

The model folder holds tokenizer.json and onnx/model_int8.onnx. If the folder,
onnxruntime or tokenizers is missing, available() is False and search keeps its
existing order. Scores are sigmoid probabilities in [0, 1].
"""
import math
import os
import threading
from pathlib import Path

_lock = threading.Lock()
_state = {'loaded': False, 'session': None, 'tokenizer': None}


def model_dir():
    explicit = os.getenv('RERANK_MODEL_DIR', '').strip()
    if explicit:
        return Path(explicit)
    base = os.getenv('BB_MODELS_ROOT', '').strip() or str(Path(os.getenv('LOCALAPPDATA', '')) / 'BosesBantay' / 'models')
    return Path(base) / 'rerankers' / 'jina-reranker-v2-base-multilingual'


def enabled():
    return os.getenv('RERANK', '0').strip() == '1'


def _load():
    with _lock:
        if _state['loaded']:
            return _state['session'] is not None
        _state['loaded'] = True
        try:
            import onnxruntime as ort
            from tokenizers import Tokenizer
            folder = model_dir()
            onnx_file = folder / 'onnx' / 'model_int8.onnx'
            if not onnx_file.is_file() or not (folder / 'tokenizer.json').is_file():
                return False
            options = ort.SessionOptions()
            options.intra_op_num_threads = max(1, min(8, (os.cpu_count() or 4) // 2))
            session = ort.InferenceSession(str(onnx_file), options, providers=['CPUExecutionProvider'])
            tokenizer = Tokenizer.from_file(str(folder / 'tokenizer.json'))
            tokenizer.enable_truncation(max_length=int(os.getenv('RERANK_MAX_TOKENS', '256')))
            tokenizer.enable_padding()
            _state['session'], _state['tokenizer'] = session, tokenizer
            return True
        except Exception:
            _state['session'] = _state['tokenizer'] = None
            return False


def available():
    return enabled() and _load()


def warm():
    if available():
        score('warm up', ['warm up'])


def score(query, texts):
    """Return one relevance probability per text, or None when unavailable."""
    if not texts or not available():
        return None
    import numpy as np
    tokenizer, session = _state['tokenizer'], _state['session']
    encodings = tokenizer.encode_batch([(query, text) for text in texts])
    ids = np.array([e.ids for e in encodings], dtype=np.int64)
    mask = np.array([e.attention_mask for e in encodings], dtype=np.int64)
    logits = session.run(None, {'input_ids': ids, 'attention_mask': mask})[0].reshape(-1)
    return [1 / (1 + math.exp(-float(x))) for x in logits]
