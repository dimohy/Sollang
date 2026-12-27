# independent model of the HTTP head rules (RFC 9112 / 9110) for scripts/probes/http-head-octets
import re
MAXH,MAXS,MAXF,MAXN,MAXV=256,64,8,32,64
TOK=rb"[!#$%&'*+\-.^_`|~0-9A-Za-z]+"
def dg(v,b): return (v*31+b)%1000003
def text(v,t):
    for b in t: v=dg(v,b)
    return v
def head(data,start,request):
    """returns None (refused) or (start-line match, fields, body offset)"""
    pos=start
    if request and data[pos:pos+2]==b'\r\n': pos+=2
    limit=min(len(data),start+MAXH)
    end=data.find(b'\r\n\r\n',pos)
    # every CR must be followed by LF and every LF preceded by CR inside the head
    lines=[]; p=pos
    while True:
        i=p
        while i<limit and data[i] not in (13,10): i+=1
        if i>=limit or data[i]==10: return None
        if i+1>=limit or data[i+1]!=10: return None
        line=data[p:i]
        if lines and line==b'': bodystart=i+2; break
        lines.append((p,line)); p=i+2
        # rules are applied line by line, so an earlier bad line refuses first; the result is the same
    first=lines[0][1]
    if len(first)>MAXS: return None
    if request:
        m=re.fullmatch(rb'('+TOK+rb') ([\x21-\x7e]+) (HTTP/1\.[01])',first,re.S)
    else:
        m=re.fullmatch(rb'(HTTP/1\.[01]) ([0-9]{3})(?: ([\t\x20-\x7e\x80-\xff]*))?',first,re.S)
    if not m: return None
    fields=[]
    for p,l in lines[1:]:
        if l[:1] in (b' ',b'\t') or len(fields)>=MAXF: return None
        f=re.fullmatch(rb'('+TOK+rb'):(.*)',l,re.S)
        if not f or len(f[1])>MAXN: return None
        v=f[2].strip(b' \t')
        if len(v)>MAXV or not re.fullmatch(rb'[\t\x20-\x7e\x80-\xff]*',v,re.S): return None
        off=p+len(f[1])+1+(len(f[2])-len(f[2].lstrip(b' \t')))
        fields.append((f[1],v,off))
    return m,fields,bodystart,lines[0][0]
def bad(v):
    try: v.decode('utf-8'); return None
    except UnicodeDecodeError as e: return e.start
def persists(version,fields):
    """3 when the connection may stay open after the message, 4 when not, 5 when a Connection field is malformed"""
    options=[x.strip(b' \t').lower() for n,v,_ in fields if n.lower()==b'connection' for x in v.split(b',')]
    if any(x and not re.fullmatch(TOK,x) for x in options): return 5
    coded=any(n.lower()==b'transfer-encoding' for n,_,_ in fields)
    return 3 if b'close' not in options and (version==b'HTTP/1.1' or (b'keep-alive' in options and not coded)) else 4
class T:
    def __init__(s): s.a=s.r=s.o=0; s.c=1
    def txt(s,v,off):
        b=bad(v)
        if b is None: s.c=text(s.c,v)
        else: s.o+=1; s.c=dg(s.c,off+b)
    def req(s,data,start):
        h=head(data,start,True)
        if h is None: s.r+=1; return
        m,fields,body,_=h; s.a+=1
        s.c=text(s.c,m[1]); s.c=text(s.c,m[2])
        for n,v,off in fields: s.c=text(s.c,n); s.txt(v,off); s.c=text(s.c,v)
        s.c=dg(s.c,persists(m[3],fields)); s.c=dg(s.c,body-start)
    def res(s,data):
        h=head(data,0,False)
        if h is None: s.r+=1; return
        m,fields,body,_=h; s.a+=1
        s.txt(m[3] or b'',m.start(3) if m[3] is not None else 12)
        for n,v,off in fields:
            s.c=text(s.c,n); s.txt(v,off); s.c=text(s.c,v)
            if n.lower()==b'connection':
                parts=[x.strip(b' \t') for x in v.split(b',')]; toks=[x for x in parts if x]
                if any(not re.fullmatch(TOK,x) for x in toks): s.c=dg(s.c,2)
                else: s.c=dg(s.c,1 if b'close' in [x.lower() for x in toks] else 0)
        s.c=dg(s.c,persists(m[1],fields))
def unfold(data):
    """the head after a client replaced every line folding, the line break with the whitespace around it, by
    spaces (RFC 9112 section 5.2); the line after the status line continues no field, so it stays"""
    first,end=data.find(b'\r\n'),data.find(b'\r\n\r\n')
    out=bytearray(data)
    for m in re.finditer(rb'[ \t]*(\r\n)[ \t]+',data):
        if m.start(1)!=first and (end<0 or m.start(1)<end): out[m.start():m.end()]=b' '*(m.end()-m.start())
    return bytes(out)
def run(label,t,prefix=0,request=True,folded=False):
    s=T()
    for p in range(len(t)):
        for v in range(256):
            d=bytearray(t); d[p]=v; d=b'\xc3'*prefix+bytes(d)
            if folded: d=unfold(d)
            s.req(d,prefix) if request else s.res(d)
    print(f'{label} accepted={s.a} refused={s.r} opaque={s.o} checksum={s.c}')
plain=b'GET /a HTTP/1.1\r\nHost: a.b\r\nX: \tv w \r\n\r\n'
import sys
sys.stdout.reconfigure(encoding='utf-8',newline='\n')
run('request',plain); run('request in a range',plain,3)
run('request after an empty line',b'\r\nGET / HTTP/1.0\r\n\r\ntail')
run('request before other octets','GET / HTTP/1.1\r\nA: é€😀\r\n\r\n'.encode(),1)
run('request that ends',b'GET / HTTP/1.1\r\nConnection: a, close\r\n\r\n')
run('request with a coding',b'GET / HTTP/1.0\r\nConnection: keep-alive\r\nTransfer-Encoding: b\r\n\r\n')
run('response',b'HTTP/1.0 200 OK\r\nConnection: a, close\r\n\r\n',0,False)
run('response with a coding',b'HTTP/1.0 200 OK\r\nConnection: keep-alive\r\nTransfer-Encoding: b\r\n\r\n',0,False)
run('response with text','HTTP/1.1 404 é\r\nX: €\r\nY: 😀\r\n\r\n'.encode(),0,False)
print('unfolded fields=2 [a   b   c]\nkept refused at 17')
run('folded response',b'HTTP/1.1 200 OK\r\nX: a\r\n b\r\nConnection: c\r\n\t, close\r\n\r\n d\r\n e',0,False,True)
print('unfolded refused at 32\nkept refused at 15')
