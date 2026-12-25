"""Read-only UE compact v1 localization parser; no game process access."""
import io,struct,zipfile,unicodedata
from pathlib import Path
MAGIC=bytes.fromhex('0e147475674a03fc4a15909dc3377f1b')
MAX=32*1024*1024

def parse(data):
    if len(data)>MAX or data[:16]!=MAGIC or data[16:17]!=b'\x01': raise ValueError('지원하지 않는 locres 형식 (Compact v1만 지원)')
    f=io.BytesIO(data); f.seek(17)
    def read(n):
        if n<0 or n>MAX: raise ValueError('길이 오류')
        b=f.read(n)
        if len(b)!=n: raise ValueError('잘린 locres')
        return b
    def num(fmt='<i'): return struct.unpack(fmt,read(struct.calcsize(fmt)))[0]
    def count():
        n=num()
        if not 0<=n<=250000: raise ValueError('개수 오류')
        return n
    def string():
        n=num()
        if n==0:return ''
        b=read(abs(n)*(2 if n<0 else 1))
        return b.decode('utf-16-le' if n<0 else 'utf-8').rstrip('\0')
    offset=num('<q')
    if not 25<=offset<len(data): raise ValueError('문자열 테이블 위치 오류')
    f.seek(offset); strings=[string() for _ in range(count())]
    f.seek(25); result={}
    for _ in range(count()):
        ns=string()
        for _ in range(count()):
            key=string(); h=num('<I'); idx=num()
            if not 0<=idx<len(strings): raise ValueError('문자열 인덱스 오류')
            if (ns,key) in result: raise ValueError('중복 키')
            result[ns,key]=(h,strings[idx])
    if f.tell()!=offset: raise ValueError('키 테이블 길이 불일치')
    return result

def patch_sources(path):
    p=Path(path)
    if p.is_dir():
        found={}
        for f in sorted(p.rglob('*')):
            if f.is_file() and f.name.lower()=='game.locres':
                if f.stat().st_size>MAX: raise ValueError('locres too large')
                rel=str(f.relative_to(p))
                name='bilingual' if ('한영 병기' in rel or '영문' in rel) else 'korean' if '한글' in rel else rel
                if name in found: raise ValueError('중복 번역 파일')
                found[name]=f.read_bytes()
        if not found: raise ValueError('Game.locres 없음')
        return found
    if p.suffix.lower()=='.zip':
        with zipfile.ZipFile(p) as z:
            found={}
            for i in z.infolist():
                if i.filename.lower().endswith('/game.locres'):
                    if i.file_size>MAX: raise ValueError('locres too large')
                    name='bilingual' if '한영 병기' in i.filename else 'korean' if '한글' in i.filename else i.filename
                    if name in found: raise ValueError('중복 번역 파일')
                    found[name]=z.read(i)
            if not found: raise ValueError('Game.locres 없음')
            return found
    if p.stat().st_size>MAX: raise ValueError('locres too large')
    return {'active':p.read_bytes()}

_ZERO_WIDTH = str.maketrans('', '', '\u200b\u200c\u200d\ufeff\u2060')

def clean_text(s): return str(s or '').translate(_ZERO_WIDTH).strip()

def norm(s): return ' '.join(unicodedata.normalize('NFKC',str(s or '').translate(_ZERO_WIDTH)).casefold().split())

def split_bilingual(text):
    text=clean_text(text)
    # Match final balanced parenthesis (English itself can contain parentheses).
    if not text.endswith(')'): return None
    level=0
    for i in range(len(text)-1,-1,-1):
        if text[i]==')':level+=1
        elif text[i]=='(':
            level-=1
            if level==0:
                return text[:i].strip(),text[i+1:-1].strip()
    return None

def _write_ue_string(buf: io.BytesIO, s: str) -> None:
    if not s:
        buf.write(struct.pack('<i', 0))
        return
    if s.isascii():
        raw = s.encode('ascii') + b'\x00'
        buf.write(struct.pack('<i', len(raw)))
        buf.write(raw)
    else:
        raw = s.encode('utf-16-le') + b'\x00\x00'
        buf.write(struct.pack('<i', -(len(raw) // 2)))
        buf.write(raw)

def serialize(records: dict[tuple[str, str], tuple[int, str]]) -> bytes:
    """Serialize `(namespace, key) -> (source_hash, localized_text)` into UE Compact v1 `.locres` bytes."""
    by_ns: dict[str, list[tuple[str, int, str]]] = {}
    strings: list[str] = []
    str_idx: dict[str, int] = {}
    for (ns, key), (h, text) in records.items():
        t = str(text or '')
        if t not in str_idx:
            str_idx[t] = len(strings)
            strings.append(t)
        by_ns.setdefault(str(ns), []).append((str(key), int(h) & 0xFFFFFFFF, t))

    keys_buf = io.BytesIO()
    keys_buf.write(struct.pack('<i', len(by_ns)))
    for ns, entries in by_ns.items():
        _write_ue_string(keys_buf, ns)
        keys_buf.write(struct.pack('<i', len(entries)))
        for key, h, t in entries:
            _write_ue_string(keys_buf, key)
            keys_buf.write(struct.pack('<Ii', h, str_idx[t]))

    keys_bytes = keys_buf.getvalue()
    str_offset = 17 + 8 + len(keys_bytes)

    str_buf = io.BytesIO()
    str_buf.write(struct.pack('<i', len(strings)))
    for s in strings:
        _write_ue_string(str_buf, s)

    out = io.BytesIO()
    out.write(MAGIC)
    out.write(b'\x01')
    out.write(struct.pack('<q', str_offset))
    out.write(keys_bytes)
    out.write(str_buf.getvalue())
    return out.getvalue()

