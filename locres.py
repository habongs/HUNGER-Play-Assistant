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
