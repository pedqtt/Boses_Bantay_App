"""Validate source-linked claims before code generates inline citations."""
import json
import re
from pydantic import BaseModel, ConfigDict, Field

class Claim(BaseModel):
    model_config=ConfigDict(strict=True,extra='forbid')
    text:str=Field(min_length=1,max_length=800)
    source_ids:list[str]=Field(min_length=1,max_length=5)

class ConciseReply(BaseModel):
    model_config=ConfigDict(strict=True,extra='forbid')
    kind:str
    claims:list[Claim]=Field(max_length=4)
    related_questions:list[Claim]=Field(max_length=2)
    conflicts:list[list[str]]


class ClaimStreamParser:
    """Extract complete, source-mapped claims from Ollama JSON deltas.

    A claim is exposed only after its JSON object is complete and every source
    ID maps to a passage already retrieved for this request. The final response
    still passes the full schema and citation validation before it is committed.
    """
    def __init__(self, passages):
        self.passages = passages
        self.buffer = ''
        self.array_start = None
        self.scan = 0
        self.object_start = None
        self.depth = 0
        self.in_string = False
        self.escape = False
        self.kind = None
        self.pending = []

    def feed(self, chunk):
        self.buffer += chunk
        match = re.match(r'\s*\{\s*"kind"\s*:\s*"(answer|missing_information|refusal)"', self.buffer)
        if match:
            self.kind = match.group(1)
        if self.array_start is None:
            match = re.search(r'"claims"\s*:\s*\[', self.buffer)
            if not match:
                return []
            self.array_start = match.end()
            self.scan = self.array_start
        while self.scan < len(self.buffer):
            char = self.buffer[self.scan]
            self.scan += 1
            if self.object_start is None:
                if char == '{':
                    self.object_start = self.scan - 1
                    self.depth = 1
                    self.in_string = False
                    self.escape = False
                elif char == ']':
                    break
                continue
            if self.in_string:
                if self.escape:
                    self.escape = False
                elif char == '\\':
                    self.escape = True
                elif char == '"':
                    self.in_string = False
                continue
            if char == '"':
                self.in_string = True
            elif char == '{':
                self.depth += 1
            elif char == '}':
                self.depth -= 1
                if self.depth == 0:
                    raw = self.buffer[self.object_start:self.scan]
                    self.object_start = None
                    try:
                        self.pending.append(Claim.model_validate_json(raw, strict=True))
                    except Exception:
                        # The final structured-output validator will repair or
                        # reject malformed output; never stream a bad object.
                        continue
        if self.kind != 'answer':
            return []
        ready, self.pending = self.pending, []
        return [render_claim_text(claim, self.passages) for claim in ready]


def render_claim_text(claim, passages):
    mapping = {passage.source_id: passage.number for passage in passages}
    if any(source_id not in mapping for source_id in claim.source_ids):
        raise ValueError('Unretrieved claim source')
    text = re.sub(r'\[\d+\]', '', claim.text).strip()
    if not text:
        raise ValueError('Empty claim')
    markers = ' '.join(f'[{mapping[source_id]}]' for source_id in dict.fromkeys(claim.source_ids))
    return ' '.join(sentence + ' ' + markers for sentence in re.split(r'(?<=[.!?])\s+', text) if sentence)


def render_claims(raw,passages,language):
    reply=ConciseReply.model_validate_json(raw,strict=True)
    if reply.kind not in {'answer','missing_information','refusal'}:
        raise ValueError('Invalid answer kind')
    mapping={p.source_id:p.number for p in passages}
    used=[]
    def render(claim):
        if any(sid not in mapping for sid in claim.source_ids):
            raise ValueError('Unretrieved claim source')
        text=re.sub(r'\[\d+\]','',claim.text).strip()
        if not text:raise ValueError('Empty claim')
        ids=list(dict.fromkeys(claim.source_ids))
        used.extend(sid for sid in ids if sid not in used)
        markers=' '.join(f'[{mapping[sid]}]' for sid in ids)
        return ' '.join(sentence+' '+markers for sentence in re.split(r'(?<=[.!?])\s+',text) if sentence)
    answer=' '.join(render(claim) for claim in reply.claims)
    related=[render(claim) for claim in reply.related_questions]
    if reply.kind=='answer' and not answer:raise ValueError('Answer has no supported claims')
    if reply.kind!='answer':answer='No supported information found.';related=[];used=[]
    return json.dumps({'kind':reply.kind,'language':language,'overview':'','steps':[],'answer':answer,'related_topics':related,'source_ids':used,'conflicts':reply.conflicts},ensure_ascii=False)
