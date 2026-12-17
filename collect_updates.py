#!/usr/bin/env python3
"""PUBG update notifier: public official notices -> individual Discord webhooks."""
from __future__ import annotations
import argparse
from concurrent.futures import ThreadPoolExecutor, as_completed
from dataclasses import dataclass, asdict
from datetime import datetime, timedelta, timezone
import hashlib
import json
import os
from pathlib import Path
import re
import sys
import time
from urllib.parse import urlencode, urlparse, parse_qs, urljoin
from urllib.request import Request, urlopen
from urllib.error import HTTPError, URLError
from zoneinfo import ZoneInfo
from lxml import html

KST = ZoneInfo("Asia/Seoul")
STATE = Path(__file__).with_name("sent-updates.json")
NAVER = "https://apis.naver.com/cafe-web"
CAFE_ID = 28866679
KAKAO = "https://bbs-pubg.kakaogames.com/gaia/do/pubg"
LABEL = {"steam": "STEAM", "kakao": "KAKAO"}
LOOKBACK = timedelta(days=7)
TRACK_FOR = timedelta(days=30)
# Revisit the public listing every run; refresh older tracked details hourly.
PAGE_LIMIT = 20
HEADERS = {"User-Agent": "Mozilla/5.0 (compatible; PUBGUpdateNotifier/1.0)",
           "Accept": "application/json, text/html, */*"}
CHEAT = re.compile(r"불법\s*프로그램|부정\s*행위|비인가|핵\s*(?:사용|제재)|이용\s*제한|제재|안티\s*치트|anti[- ]?cheat|ban(?:ned|s)?\b|비매너", re.I)
MAINT = re.compile(r"무\s*점검\s*(?:패치|업데이트)|정기\s*점검|긴급\s*점검|임시\s*점검|서버\s*점검|점검\s*(?:안내|일정|완료|연장|종료)|\[점검\]")
EXCLUDE = re.compile(r"당첨자|이벤트\s*(?:안내|오픈|종료|참여|매치)|상점|확률형|개인정보|운영정책|커뮤니티\s*서포터|프로모션|런처\s*및\s*패치\s*진행\s*문제")
PATCH = re.compile(r"패치\s*노트|맵\s*서비스\s*리포트|업데이트\s*(?:\d+\.\d+|안내|이후\s*확인된\s*현상)|패치\s*(?:안내|업데이트)|핫픽스|게임\s*내\s*오류\s*수정")
GENERIC = re.compile(r"^(?:\d+[.)]\s*)?(?:서비스|서버)\s*안정화(?:\s*작업)?[.!]?$|^(?:게임\s*내\s*)?(?:오류|버그)\s*수정[.!]?$")
BOILER = re.compile(r"안녕하세요|플레이어 여러분|카카오 배틀그라운드입니다|후라이드입니다|아리입니다|감사합니다|고맙습니다|기다려주셔서|너그러운 양해|노력하겠습니다|참고 부탁|참고해 주|확인해 주세요|공지.{0,15}통해|변경.{0,15}(?:안내|공지)|패치 (?:진행 시|용량|파일을)|디스크 용량|게임 종료 후 다시|클라이언트 패치를 적용|톡채널|게임시작 버튼|게임 시작이 제한|게임 서버에 접속되지|점검이 시작되면|확인해 보세요|공유드립니다|변경될 수 있습니다|실제 게임|사용된 이미지|모든 플랫폼|^※|^예시\)|^\[\[\[CONTENT|제공해드릴|더욱 안정적|불편을 드려|자세한 사항은|서비스 이용에|점검.{0,6}(?:일시|시간|일정)|^적용 방식|^점검 안내|^적용 사항|^점검 내용|점검이 (?:완료|진행|예정)|업데이트가 진행될 예정|^\s*[-─=]+\s*$")
SIGNAL = re.compile(r"추가|개선|변경|조정|수정|완화|삭제|제거|로테이션|밸런스|신규|최적화|크래시|현상|패치\s*업데이트|스폰|감소|증가|적용|제한")
DATE_RE = re.compile(r"(?<!\d)(?:(?P<y>20\d{2}|\d{2})\s*[/.-]\s*)?(?P<m>\d{1,2})\s*[/.-]\s*(?P<d>\d{1,2})(?!\d)|(?:(?P<yk>20\d{2})\s*년\s*)?(?P<mk>\d{1,2})\s*월\s*(?P<dk>\d{1,2})\s*일")
TIME_RE = re.compile(r"(?<!\d)(?:(오전|오후)\s*)?(\d{1,2})(?::(\d{2})|\s*시(?!간)(?:\s*(\d{1,2})\s*분)?)(?!\d)")
COMPLETE_BODY = re.compile(r"(?:점검|무\s*점검\s*패치|패치)(?:이|가|은|는)?\s*(?:정상적으로\s*)?(?:완료|종료|진행)되었(?:습니다|음을)|점검을\s*완료하였습니다")
EXTEND_BODY = re.compile(r"(?:점검\s*(?:시간|일정)(?:이|을)?|점검(?:이|을)?)\s*(?:부득이하게\s*)?(?:\d+\s*시간\s*)?(?:연장되었|연장합니다|연장될 예정|연장하고자)")
@dataclass(frozen=True)
class Ref:
    platform: str
    id: str
    title: str
    url: str
    published: str
    menu: str
    @property
    def key(self):
        return self.platform + ":" + self.id

@dataclass
class Notice:
    ref: Ref
    body: list[str]
    title: str
    published: datetime

def clean(s):
    return re.sub(r"\s+", " ", str(s).replace("\u200b", "").replace("\ufeff", "").replace("\xa0", " ")).strip()

def classify(title):
    if re.search(r"콘솔\s*(?:전용|점검)|\[콘솔\]|\[Console\]", title, re.I):
        return None
    if MAINT.search(title):
        return "nodown" if re.search(r"무\s*점검", title) else "maintenance"
    if CHEAT.search(title) or EXCLUDE.search(title):
        return None
    if PATCH.search(title):
        return "update"
    return None

def get(url, *, json_result=False):
    headers = HEADERS.copy()
    if "apis.naver.com" in url:
        headers.update({"Referer":"https://cafe.naver.com/", "X-Cafe-Product":"pc"})
    for n in range(2):
        try:
            with urlopen(Request(url, headers=headers), timeout=20) as r:
                data = r.read(12_000_001)
                if len(data) > 12_000_000:
                    raise ValueError("source response too large")
            return json.loads(data) if json_result else data
        except (HTTPError, URLError, TimeoutError, ValueError):
            if n == 0:
                time.sleep(1)
            else:
                raise

def tree(data):
    return html.fromstring(data.decode("utf-8", errors="replace") if isinstance(data, bytes) else data)

def parse_lines(node):
    # Official Kakao articles cross out old end times; never use struck-out text.
    for el in node.xpath('.//script|.//style|.//s|.//strike|.//del|.//*[contains(translate(@style,"ABCDEFGHIJKLMNOPQRSTUVWXYZ","abcdefghijklmnopqrstuvwxyz"),"line-through")]'):
        if el.getparent() is not None:
            el.drop_tree()
    # Keep line boundaries from BRs and content blocks; do not split inline spans.
    parts=[]
    block={"p","div","li","h1","h2","h3","h4","h5","h6","tr","section","article","br","ul","ol","blockquote"}
    def walk(el):
        if not isinstance(el.tag, str): return
        if el.tag in block: parts.append("\n")
        if el.tag in {"td","th"}: parts.append(" ")
        if el.text: parts.append(el.text)
        for child in el:
            walk(child)
            if child.tail: parts.append(child.tail)
        if el.tag in block: parts.append("\n")
    walk(node)
    return [s for line in "".join(parts).splitlines() if (s:=clean(line)) and not s.startswith("[[[CONTENT")]

def naver_list(menu):
    url=f"{NAVER}/cafe-boardlist-api/v1/cafes/{CAFE_ID}/menus/{menu}/articles?"+urlencode({"page":1,"pageSize":PAGE_LIMIT})
    items=get(url,json_result=True)["result"]["articleList"]
    if not items: raise ValueError("empty Naver article list")
    out=[]
    for row in items:
        a=row.get("item",{})
        if not a.get("articleId") or not a.get("writeDateTimestamp") or not a.get("openArticle",True): continue
        title=clean(a.get("subject",""))
        if not classify(title): continue
        aid=str(a["articleId"])
        published=datetime.fromtimestamp(a["writeDateTimestamp"]/1000,KST).isoformat()
        out.append(Ref("steam",aid,title,f"https://cafe.naver.com/playbattlegrounds/{aid}",published,str(menu)))
    return out

def naver_detail(ref):
    url=f"{NAVER}/cafe-articleapi/v1/cafes/{CAFE_ID}/articles/{ref.id}?"+urlencode({"from":"LIST","menuId":ref.menu,"useCafeId":"true","requestFrom":"A"})
    a=get(url,json_result=True)["article"]
    if not a.get("content") or not a.get("isReadable",True): raise ValueError("article unavailable")
    return Notice(ref,parse_lines(tree(a["content"])),clean(a["subject"]),datetime.fromtimestamp(a["writeDate"]/1000,KST))

def kakao_list(board):
    url=f"{KAKAO}/update/list?"+urlencode({"bbsId":board,"pageIndex":1,"objCate1":"201" if board=="PN001" else "255"})
    root=tree(get(url))
    out=[]
    rows=root.xpath('//tr[.//a[contains(@href,"articleId=")]]')
    if not rows: raise ValueError("empty Kakao article list")
    for row in rows:
        a=row.xpath('.//a[contains(@href,"articleId=")]')[0]
        q=parse_qs(urlparse(a.get("href")).query)
        if q.get("bbsId",[""])[0]!=board or not q.get("articleId"): continue
        title=clean(a.text_content())
        if not classify(title): continue
        date=re.search(r"(?<!\d)(\d{2}|20\d{2})[.-](\d{1,2})[.-](\d{1,2})(?!\d)",clean(row.text_content()))
        if not date: continue
        y,m,d=map(int,date.groups());y=y+2000 if y<100 else y
        published=datetime(y,m,d,tzinfo=KST).isoformat()
        aid=q["articleId"][0]
        link=f"{KAKAO}/update/read?"+urlencode({"articleId":aid,"bbsId":board,"objCate1":"201" if board=="PN001" else "255"})
        out.append(Ref("kakao",f"{board}-{aid}",title,link,published,board))
    return out

def kakao_detail(ref):
    root=tree(get(ref.url))
    title=root.xpath('//h4[contains(concat(" ",normalize-space(@class)," ")," tit_view ")]')
    body=root.xpath('//div[contains(concat(" ",normalize-space(@class)," ")," view_cont ")]')
    if not title or not body: raise ValueError("article not found")
    date=root.xpath('//dl[contains(@class,"date_info")]//dd')
    published=datetime.fromisoformat(ref.published)
    if date:
        s=clean(date[0].text_content())
        m=re.search(r"(20\d{2})\.(\d{2})\.(\d{2})\s*(AM|PM)?\s*(\d{1,2}):(\d{2})",s)
        if m:
            y,mo,d,ap,h,mi=m.groups();h=int(h)
            if ap: h=h%12+(12 if ap=="PM" else 0)
            published=datetime(int(y),int(mo),int(d),h,int(mi),tzinfo=KST)
    return Notice(ref,parse_lines(body[0]),clean(title[0].text_content()),published)

def date_in(s, ref):
    m=DATE_RE.search(s)
    if not m: return None
    g=m.groupdict()
    mo=int(g["m"] or g["mk"]);d=int(g["d"] or g["dk"])
    year=g["y"] or g["yk"]
    if year:
        y=int(year); y=y+2000 if y<100 else y
        try: return datetime(y,mo,d,tzinfo=KST)
        except ValueError: return None
    candidates=[]
    for y in (ref.year-1,ref.year,ref.year+1):
        try: candidates.append(datetime(y,mo,d,tzinfo=KST))
        except ValueError: pass
    return min(candidates,key=lambda x:abs(x-ref)) if candidates else None

def times_in(s, day):
    out=[]
    for m in TIME_RE.finditer(s):
        ap,h,min1,min2=m.groups();h=int(h);mi=int(min1 or min2 or 0)
        if ap: h=h%12+(12 if ap=="오후" else 0)
        if h<=23 and mi<=59: out.append(day.replace(hour=h,minute=mi))
        elif h==24 and mi==0: out.append(day+timedelta(days=1))
    return out

def schedule(n, kind):
    if kind=="update": return None,None,None
    title=n.title
    ref=n.published
    td=date_in(title,ref)
    # Explicit start/end fields trump introductory text; title is fallback.
    preferred=[l for l in n.body if re.search(r"(?:점검|패치)\s*(?:일시|일정|시간)\s*[:：]|^PC\s*[:：]",l) and not re.search(r"콘솔|Console",l,re.I)]
    # Prefer lines containing a date and a clock, not headings or a duration.
    candidates=preferred+[title]+[l for l in n.body if re.search(r"(?:정기|라이브 서버|긴급|무점검).{0,15}(?:점검|패치)|점검이\s*(?:예정|진행)",l) and "완료되었" not in l]
    start=end=None
    for l in candidates:
        day=date_in(l,ref) or td
        if not day: continue
        ts=times_in(l,day)
        if not ts: continue
        start=ts[0]
        # For multiple times the last clock is the current end, after strike removal.
        if kind!="nodown" and len(ts)>1 and re.search(r"[~～–—-]|부터.*까지",l):
            end=ts[-1]
            # Explicit following day when a range includes two dates.
            dates=list(DATE_RE.finditer(l))
            if len(dates)>1:
                d2=date_in(dates[-1].group(),ref)
                if d2: end=end.replace(year=d2.year,month=d2.month,day=d2.day)
            if end<start: end+=timedelta(days=1)
        break
    completed=completed_notice(n,kind)
    actual=None
    if completed:
        for l in n.body:
            if COMPLETE_BODY.search(l) and (kind=="nodown" or "진행되었" not in l):
                day=date_in(l,ref) or td or (start.replace(hour=0,minute=0) if start else None)
                if day and (ts:=times_in(l,day)):
                    actual=ts[-1];break
        # Kakao replaces the end time in completed maintenance titles and schedules.
        if actual is None and n.ref.platform=="kakao" and kind=="maintenance" and end and re.search(r"\[[^\]]*완료",title):
            title_day=date_in(title,ref) or td
            tt=times_in(title,title_day) if title_day else []
            actual=tt[-1] if len(tt)>=2 else end
    return start,end,actual

def completed_notice(n,kind):
    if kind=="update":return False
    explicit=bool(re.search(r"\[[^\]]*완료[^\]]*\]|\([^)]*완료[^)]*\)|점검\s*(?:완료|종료)",n.title))
    return explicit or any(COMPLETE_BODY.search(l) and (kind=="nodown" or "진행되었" not in l) for l in n.body)

def strip_bullet(l):
    return re.sub(r"^(?:[•●○※■◆◇▶▷▣ㄴ└\-–—]+\s*|\d+[.)](?!\d)\s*)+","",l).strip()

def summary(n,kind):
    """Extract concise, grounded update items; skip anti-cheat paragraphs and boilerplate."""
    items=[]
    cheat_block=False
    unresolved=False
    for raw in n.body:
        line=strip_bullet(raw)
        if not line:continue
        if re.search(r"^아래 현상.{0,15}수정 작업.{0,12}진행",line):
            unresolved=True
            continue
        if re.search(r"^#\d+|^\[?추가 안내\]?$|^게임 내 오류 수정과 관련|POBG 미니게임을 플레이|^점검 내용$|^적용 사항$|^로테이션(?:\s*시작일|\([^)]*\))$",line):continue
        # Explicit section heading resets a prior anti-cheat section.
        new_section=bool(re.match(r"^(?:[■◆◇]|\d+[.)])\s*",raw))
        if new_section:
            cheat_block=False
            unresolved=False
        if CHEAT.search(line):
            if new_section or len(line)<65:cheat_block=True
            continue
        if cheat_block:
            if new_section or re.match(r"^(?:게임 내 오류 수정|서비스 안정화|건 플레이|버그 수정|맵 서비스|신규 무기|경쟁전|성능|UX/UI)",line):
                cheat_block=False
            else:continue
        if BOILER.search(line) or GENERIC.fullmatch(line) or len(line)<7: continue
        if re.search(r"(?:점검|패치).{0,20}(?:진행될 예정|진행되었습니다|완료되었습니다)|^\d{1,2}[/월].{0,30}(?:점검|패치)",line):continue
        if not SIGNAL.search(line):continue
        if unresolved and re.match(r"^[-ㄴ└]",raw):
            line="수정 진행 중: "+line
        elif unresolved:unresolved=False
        # Cut at a natural sentence when long. Do not manufacture facts.
        line=re.split(r"(?<=[다요])\.\s+",line,maxsplit=1)[0]
        if len(line)>148:
            line=line[:145].rsplit(" ",1)[0]+"…"
        def normalized(x):
            return re.sub(r"\s*(?:수정|수정되었습니다[.]?)$","",x.removeprefix("수정 진행 중: ")).strip()
        key=normalized(line)
        if any(key==normalized(x) or (len(key)>20 and key in normalized(x)) or (len(normalized(x))>20 and normalized(x) in key) for x in items):continue
        items.append(line)
    if kind=="update":
        # Major patch titles carry high-level highlights, so prefer these over boilerplate.
        m=re.search(r"(?:업데이트\s*\d+\.\d+\s*[:：]\s*)(.*)",n.title)
        topics=[]
        if m:
            for t in re.split(r"\s*/\s*",m.group(1)):
                t=clean(re.sub(r"\(#\d+\)$","",t))
                if t and not CHEAT.search(t):topics.append(t)
        # Pick distinct body subjects (avoid six details of one weapon or mode).
        selected=[]
        groups=[r"신규\s*(?:무기|모드|콘텐츠)|연발\s*석궁|폭파모드",r"총기|건 플레이|밸런스|반동|피해량",r"맵\s*서비스|로테이션|월드|맵\s*변경",r"경쟁전|매치메이킹",r"UX/UI|최적화|성능|메모리",r"오류|버그|크래시",r"훈련소|시스템|플레이그라운즈|이벤트 센터"]
        for pattern in groups:
            for item in items:
                if item not in selected and re.search(pattern,item,re.I):
                    selected.append(item);break
        for item in items:
            if len(selected)>=6:break
            if item not in selected:selected.append(item)
        if topics:
            selected=["주요 변경: "+" · ".join(topics)[:190]]+selected
        items=selected
    return items[:7]

def fmt(t):
    return f"{t.month}월 {t.day}일 {t:%H:%M} (KST)" if t else "공식 시간 미공개"

def iso(t):return t.isoformat() if t else None

def make_embed(n,now,old=None):
    kind=classify(n.title)
    if not kind:return None,{}
    old=old or {}
    start,end,actual=schedule(n,kind)
    done=completed_notice(n,kind)
    # Don't replace a genuine completion with a mere elapsed estimate.
    if old.get("done") and not done and kind!="update":
        done=True
        if old.get("actual"):actual=datetime.fromisoformat(old["actual"])
    if not start and old.get("start"):start=datetime.fromisoformat(old["start"])
    if not end and old.get("end"):end=datetime.fromisoformat(old["end"])
    original_end=old.get("original_end") or iso(end)
    extended=bool(kind=="maintenance" and (re.search(r"\[[^\]]*연장|점검\s*연장\s*안내|\(연장",n.title) or any(EXTEND_BODY.search(l) for l in n.body) or (end and original_end and end>datetime.fromisoformat(original_end))))
    state={"start":iso(start),"end":iso(end),"actual":iso(actual),"original_end":original_end,"done":done}
    items=summary(n,kind)
    material=digest({"title":n.title if kind=="update" else "", "items":items, "start":iso(start),"end":iso(end),"actual":iso(actual),"done":done})
    revision=old.get("revision")
    if old.get("material") and old["material"]!=material:revision=now.isoformat()
    state.update({"material":material,"revision":revision})
    if kind=="maintenance":
        if done: status,emoji,color="점검 완료","✅",0x2ECC71
        elif extended:status,emoji,color="점검 연장","🔴",0xE74C3C
        elif start and now>=start:
            if end and now>=end:status,emoji,color="종료 확인 중","🟠",0xF39C12
            else:status,emoji,color="점검 진행 중 (예정 시간 기준)","🟠",0xF39C12
        elif re.search(r"긴급|임시",n.title):status,emoji,color="긴급점검","🔴",0xE74C3C
        else: status,emoji,color="점검 예정","🔵",0x3498DB
    elif kind=="nodown":
        if done:status,emoji,color="무점검 패치 완료","✅",0x2ECC71
        else:status,emoji,color="무점검 패치","🟣",0x9B59B6
    else:status,emoji,color="업데이트 안내","📋",0x95A5A6
    t=n.title
    # Keep the concise schedule-only form when there is no substantive change or title mentions sanctions.
    if kind!="update":
        d=start or date_in(n.title,n.published)
        label="무점검 패치" if kind=="nodown" else "긴급점검" if "긴급" in n.title else "정기점검" if "정기" in n.title else "라이브 서버 점검"
        version=re.search(r"(?:#|업데이트\s*)(\d+\.\d+)",n.title)
        t=(f"{d.month}월 {d.day}일 " if d else "")+label+(f" (업데이트 {version.group(1)})" if version else "")
    else:
        t=re.sub(r"^\[(?:점검|안내|패치노트|완료(?:/추가)?|추가|수정)\]\s*","",t)
        t=re.sub(r"🛠️?","",t).strip()
    fields=[]
    if kind=="maintenance":
        fields=[{"name":"점검 시작","value":fmt(start),"inline":True}]
        if done:
            fields.append({"name":"점검 완료","value":fmt(actual),"inline":True})
            planned=datetime.fromisoformat(original_end) if original_end else end
            if planned and (not actual or planned!=actual):fields.append({"name":"기존 종료 예정","value":fmt(planned),"inline":True})
        else: fields.append({"name":"종료 예정","value":fmt(end),"inline":True})
        if extended and original_end and original_end!=iso(end):
            fields.append({"name":"변경 전 종료 예정","value":fmt(datetime.fromisoformat(original_end)),"inline":True})
    elif kind=="nodown" and (start or done):
        fields=[{"name":"패치 일시","value":fmt(start),"inline":True}]
        if done and actual and actual!=start:fields.append({"name":"패치 완료","value":fmt(actual),"inline":True})
    if items:
        fields.append({"name":"주요 업데이트 내용","value":"\n".join("• "+x.replace("@","＠") for x in items)[:1020],"inline":False})
    description=f"**{status}**\n[공식 공지 바로가기]({n.ref.url})"
    if status=="종료 확인 중":description+="\n예정 시간이 지났으나 공식 완료 공지는 아직 확인되지 않았습니다."
    embed={"title":f"{emoji} {t}"[:255],"url":n.ref.url,"description":description,
           "color":color,"footer":{"text":f"PUBG {LABEL[n.ref.platform]} UPDATE · 한국 시간"}}
    if revision:
        embed["footer"]["text"] += f" · 원문 변경 반영 {datetime.fromisoformat(revision):%m/%d %H:%M}"
    if fields:embed["fields"]=fields
    return embed,state

def webhook_urls(platform):
    raw=os.environ.get(f"{LABEL[platform]}_WEBHOOK_URL","")
    out={}
    for url in re.split(r"[,\s]+",raw.strip()):
        if not url:continue
        if not re.fullmatch(r"https://(?:discord\.com|discordapp\.com|canary\.discord\.com|ptb\.discord\.com)/api(?:/v\d+)?/webhooks/\d+/[\w-]+",url):
            raise ValueError(f"{LABEL[platform]}_WEBHOOK_URL 형식 오류")
        ident=urlparse(url).path.split("/")[-2]
        out[ident]=url
    return out

def discord(url,embed,message_id=None):
    # POST is not retried blindly on network errors (could have delivered already).
    payload=json.dumps({"embeds":[embed],"allowed_mentions":{"parse":[]}},ensure_ascii=False).encode()
    path=url+("/messages/"+message_id if message_id else "?wait=true")
    method="PATCH" if message_id else "POST"
    for attempt in range(3):
        req=Request(path,data=payload,method=method,headers={"Content-Type":"application/json","User-Agent":"PUBGUpdateNotifier/1.0"})
        try:
            with urlopen(req,timeout=20) as r:return str(json.load(r)["id"])
        except HTTPError as e:
            if e.code==429:
                try:wait=float(json.loads(e.read()).get("retry_after",1))
                except Exception:wait=1
                if attempt<2:time.sleep(min(wait,30)+0.2);continue
            if e.code==404 and message_id: return None
            raise RuntimeError(f"Discord HTTP {e.code}") from None
        except (URLError,TimeoutError): raise RuntimeError("Discord 네트워크 오류 (재전송 전 채널 확인 필요)") from None
    raise RuntimeError("Discord rate limit")

def save(state):
    tmp=STATE.with_suffix(".tmp")
    tmp.write_text(json.dumps(state,ensure_ascii=False,indent=2,sort_keys=True)+"\n",encoding="utf-8")
    tmp.replace(STATE)

def load():
    if not STATE.exists():return {"version":1,"notices":{}}
    state=json.loads(STATE.read_text(encoding="utf-8"))
    if state.get("version")!=1 or not isinstance(state.get("notices"),dict):
        raise ValueError("잘못된 상태 파일: 백업 확인 필요")
    return state

def digest(x):
    return hashlib.sha256(json.dumps(x,sort_keys=True,ensure_ascii=False).encode()).hexdigest()

def run(mode,days,platforms,refresh_all=False):
    now=datetime.now(KST)
    state=load()
    records=state["notices"]
    errors=[]
    hooks={p:webhook_urls(p) if mode=="send" else {} for p in platforms}
    if mode=="send":
        if not any(hooks.values()):raise ValueError("웹훅 Secret이 설정되어 있지 않습니다.")
        for platform in platforms:
            if not hooks[platform]: print(f"주의: {LABEL[platform]}_WEBHOOK_URL 미설정, 이 플랫폼 전송 건너뜀",file=sys.stderr)
    sources=[]
    if "steam" in platforms:sources += [("steam/공지",naver_list,6),("steam/패치노트",naver_list,33)]
    if "kakao" in platforms:sources += [("kakao/공지",kakao_list,"PN001"),("kakao/업데이트",kakao_list,"PN002")]
    refs={}
    with ThreadPoolExecutor(max_workers=4) as pool:
        jobs={pool.submit(fn,arg):name for name,fn,arg in sources}
        for job in as_completed(jobs):
            name=jobs[job]
            try:
                found=job.result()
                print(f"{name}: 대상 제목 {len(found)}개")
                for ref in found:refs[ref.key]=ref
            except Exception as e:errors.append(f"{name} 목록 조회 실패: {type(e).__name__}")
    # Recent posts, active maintenance, and previously posted articles up to 30d.
    for key,rec in records.items():
        r=Ref(**rec["ref"])
        if r.platform not in platforms:continue
        age=now-datetime.fromisoformat(r.published)
        if age<=TRACK_FOR and (refresh_all or now.minute<10 or (classify(r.title)=="maintenance" and not rec.get("schedule",{}).get("done")) or age<=timedelta(days=2)):
            refs.setdefault(key,r)
    selected=[]
    for key,r in refs.items():
        age=now-datetime.fromisoformat(r.published)
        rec=records.get(key)
        changed_title=rec and r.title!=rec["ref"]["title"]
        active=rec and classify(r.title)=="maintenance" and not rec.get("schedule",{}).get("done")
        upcoming=classify(r.title) in {"maintenance","nodown"} and (d:=date_in(r.title,now)) and d.date()>=now.date()
        if age<=timedelta(days=days) or upcoming or (rec and age<=TRACK_FOR and (refresh_all or now.minute<10 or age<=timedelta(days=2) or changed_title or active)):
            selected.append(r)
    print(f"상세 조회 {len(selected)}개 · {mode}")
    notices=[]
    with ThreadPoolExecutor(max_workers=4) as pool:
        jobs={pool.submit(naver_detail if r.platform=="steam" else kakao_detail,r):r for r in selected}
        for job in as_completed(jobs):
            r=jobs[job]
            try:
                n=job.result()
                if not n.body:raise ValueError("empty body")
                notices.append(n)
            except Exception as e:errors.append(f"{r.key} 상세 조회 실패: {type(e).__name__}")
    count=0
    for n in sorted(notices,key=lambda x:x.published):
        r=n.ref
        if mode=="send" and not hooks[r.platform]:continue
        rec=records.get(r.key,{})
        embed,sched=make_embed(n,now,rec.get("schedule"))
        if not embed:continue
        count+=1
        if mode=="preview":
            print(f"\n--- {LABEL[r.platform]} ---")
            print(json.dumps(embed,ensure_ascii=False,indent=2))
            continue
        # Use the list subject for title-change comparison, not mutable display title.
        deliveries=rec.get("deliveries",{}).copy()
        newrec={"ref":asdict(r),"schedule":sched,"deliveries":deliveries}
        fingerprint=digest(embed)
        for ident,url in hooks[r.platform].items():
            delivery=deliveries.get(ident,{})
            if delivery.get("hash")==fingerprint:continue
            mid=delivery.get("message_id")
            if not mid and now-n.published>timedelta(days=days) and not (sched.get("start") and datetime.fromisoformat(sched["start"])>=now-timedelta(days=1)):continue
            try:
                result=discord(url,embed,mid)
                if result is None:
                    print(f"{r.key}: 기존 메시지 없음; 자동 재등록하지 않음")
                    deliveries[ident]={"message_id":mid,"hash":fingerprint};continue
                deliveries[ident]={"message_id":result,"hash":fingerprint}
                records[r.key]=newrec
                save(state)  # persist successful sends even if a later request fails
                print(f"{r.key}: "+("수정" if mid else "등록"))
            except Exception as e:errors.append(f"{r.key} 전송 실패: {type(e).__name__}: {str(e) if isinstance(e,RuntimeError) else ''}")
        records[r.key]=newrec
    if mode=="send":
        # Keep permanent deduplication records; only refresh article bodies for 30 days.
        save(state)
    print(f"대상 공지 {count}개, 오류 {len(errors)}개")
    for err in errors:print(err,file=sys.stderr)
    return 1 if errors else 0

def main():
    p=argparse.ArgumentParser()
    p.add_argument("--mode",choices=["preview","send"],default="preview")
    p.add_argument("--days",type=int,default=7,choices=range(1,31))
    p.add_argument("--platform",choices=["all","steam","kakao"],default="all")
    p.add_argument("--refresh-all",action="store_true")
    a=p.parse_args()
    return run(a.mode,a.days,["steam","kakao"] if a.platform=="all" else [a.platform],a.refresh_all)
if __name__=="__main__":
    try: sys.exit(main())
    except Exception as exc:
        print(f"실행 실패: {type(exc).__name__}: {str(exc) if isinstance(exc, ValueError) else '설정과 로그 확인'}",file=sys.stderr)
        sys.exit(1)
