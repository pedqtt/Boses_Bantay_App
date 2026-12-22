"""Optional translation step for the Tagalog summary: OPUS-MT (English to Tagalog) on the processor.

Switched on with BB_TL_TRANSLATOR=opus. The model is a CTranslate2 conversion of Helsinki-NLP/opus-mt-en-tl,
so it needs no graphics memory and only a few hundred MB of RAM. Staff still approve every summary.
"""
import functools
import os
import re
from pathlib import Path


def model_dir():
    return Path(os.getenv('BB_OPUS_DIR') or os.getenv('OPUS_DIR') or Path.home() / 'Downloads/BOSES_BANTAY/models/opus-mt-en-tl-ct2')


def chosen():
    """'gemma' (the upload model translates), 'opus', or '' when there is no separate translation step."""
    name = (os.getenv('BB_TL_TRANSLATOR') or os.getenv('TL_TRANSLATOR') or '').strip().lower()
    return name if name == 'gemma' or (name == 'opus' and (model_dir() / 'model.bin').is_file()) else ''


def enabled():
    return bool(chosen())


# Mistakes this model makes on barangay wording, seen in testing. Staff can add to the list.
FIXES = [(r'mabisang ID', 'valid ID'), (r'(isa na |isang )?may bisang ID', 'valid ID'), (r'patotoo ng (direksiyon|tirahan)', 'proof of address'), (r'Minorya', 'menor de edad'),
         (r'menor - de - edad', 'menor de edad'), (r'(?<=Isang )tango', 'tanod'), (r'araw ng pagtatrabaho', 'working days'), (r'larawan', 'photo')]


def fix(text):
    for wrong, right in FIXES:
        text = re.sub(rf'\b{wrong}\b', right, text, flags=re.I)
    return text


@functools.lru_cache(maxsize=1)
def _load():
    import ctranslate2
    import sentencepiece
    folder = model_dir()
    source, target = (sentencepiece.SentencePieceProcessor(model_file=str(folder / name)) for name in ('source.spm', 'target.spm'))
    return ctranslate2.Translator(str(folder), device='cpu', compute_type='int8', intra_threads=4), source, target


def to_tagalog(english):
    """Translates sentence by sentence, which this model handles far better than a paragraph."""
    sentences = [s for s in re.split(r'(?<=[.!?])\s+(?=[A-Z0-9])', ' '.join((english or '').split())) if s]
    if not sentences:
        return ''
    translator, source, target = _load()
    results = translator.translate_batch([source.encode(s, out_type=str) + ['</s>'] for s in sentences], beam_size=4,
                                         max_decoding_length=160, repetition_penalty=1.1)
    return fix(' '.join(target.decode(r.hypotheses[0]) for r in results))
