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
        s.c=dg(s.c,body-start)
    def res(s,data):
        h=head(data,0,False)
        if h is None: s.r+=1; return
        m,fields,body,_=h; s.a+=1
        s.txt(m[3] or b'',m.start(3) if m[3] is not None else 12)
        closes=keep=coded=False; err=False
        for n,v,off in fields:
            s.c=text(s.c,n); s.txt(v,off); s.c=text(s.c,v)
            if n.lower()==b'connection':
                parts=[x.strip(b' \t') for x in v.split(b',')]; toks=[x for x in parts if x]
                if any(not re.fullmatch(TOK,x) for x in toks): s.c=dg(s.c,2); err=True
                else:
                    s.c=dg(s.c,1 if b'close' in [x.lower() for x in toks] else 0)
                    closes|=b'close' in [x.lower() for x in toks]; keep|=b'keep-alive' in [x.lower() for x in toks]
            if n.lower()==b'transfer-encoding': coded=True
        s.c=dg(s.c,5) if err else dg(s.c,3 if (not closes and (m[1]==b'HTTP/1.1' or (keep and not coded))) else 4)
def run(label,t,prefix=0,request=True):
    s=T()
    for p in range(len(t)):
        for v in range(256):
            d=bytearray(t); d[p]=v; d=b'\xc3'*prefix+bytes(d)
            s.req(d,prefix) if request else s.res(d)
    print(f'{label} accepted={s.a} refused={s.r} opaque={s.o} checksum={s.c}')
plain=b'GET /a HTTP/1.1\r\nHost: a.b\r\nX: \tv w \r\n\r\n'
import sys
sys.stdout.reconfigure(encoding='utf-8',newline='\n')
run('request',plain); run('request in a range',plain,3)
run('request after an empty line',b'\r\nGET / HTTP/1.0\r\n\r\ntail')
run('request before other octets','GET / HTTP/1.1\r\nA: é€😀\r\n\r\n'.encode(),1)
run('response',b'HTTP/1.0 200 OK\r\nConnection: a, close\r\n\r\n',0,False)
run('response with text','HTTP/1.1 404 é\r\nX: €\r\nY: 😀\r\n\r\n'.encode(),0,False)
