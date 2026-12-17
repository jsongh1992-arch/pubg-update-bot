import unittest, tempfile
from datetime import datetime
from pathlib import Path
from unittest.mock import patch
import json, os
import collect_updates as b

D=datetime(2026,12,23,9,tzinfo=b.KST)
def notice(title,lines,platform="steam"):
    r=b.Ref(platform,"1",title,"https://example.com/official/1",D.isoformat(),"6")
    return b.Notice(r,lines,title,D)
def field(e,name):
    return next((x["value"] for x in e.get("fields",[]) if x["name"]==name),"")
class TestUpdate(unittest.TestCase):
    def test_filter(self):
        self.assertIsNone(b.classify("불법 프로그램 제재 안내"))
        self.assertIsNone(b.classify("12월 상점 업데이트 안내"))
        self.assertIsNone(b.classify("크리스마스 이벤트 안내"))
        self.assertEqual(b.classify("[점검] 12/23 무점검 패치 안내"),"nodown")
        self.assertEqual(b.classify("[패치노트] 업데이트 44.2 : 이벤트 센터"),"update")
    def test_cheat_only(self):
        n=notice("12월 23일 무점검 패치 안내",["점검 일시: 12월 23일 11:00","1. 서비스 안정화 작업","2. 불법 프로그램 대응 강화","- 부정행위 제재 명단"])
        e,_=b.make_embed(n,D)
        self.assertEqual(e["title"],"🟣 12월 23일 무점검 패치")
        self.assertFalse(field(e,"주요 업데이트 내용"))
        self.assertIn("공식 공지 바로가기",e["description"])
    def test_mixed(self):
        n=notice("12월 23일 무점검 패치 안내",["점검 일시: 12월 23일 11:00","1. 불법 프로그램 대응 강화","- 특정 항목 추가","2. 게임 내 오류 수정","ㄴ 장전 오류 현상 수정"])
        e,_=b.make_embed(n,D)
        self.assertIn("장전 오류",field(e,"주요 업데이트 내용"))
        self.assertNotIn("특정 항목",field(e,"주요 업데이트 내용"))
    def test_status(self):
        n=notice("12/23 09:00~13:00 라이브 서버 점검 안내",["점검 일시: 2026/12/23 09:00~13:00"])
        e,s=b.make_embed(n,D.replace(hour=8))
        self.assertIn("점검 예정",e["description"])
        e,s=b.make_embed(n,D.replace(hour=10),s)
        self.assertIn("진행 중",e["description"])
        e,s=b.make_embed(n,D.replace(hour=14),s)
        self.assertIn("종료 확인 중",e["description"])
        self.assertNotIn("점검 완료",e["description"])
        n.body=["점검 일시: 2026/12/23 09:00~15:00","점검 시간이 연장되었습니다."]
        e,s=b.make_embed(n,D.replace(hour=14),s)
        self.assertIn("점검 연장",e["description"])
        self.assertIn("15:00",field(e,"종료 예정"))
        n.title+=" (완료)"
        n.body.insert(0,"2026/12/23 14:40에 라이브 서버 점검이 완료되었습니다.")
        e,s=b.make_embed(n,D.replace(hour=15),s)
        self.assertIn("점검 완료",e["description"])
        self.assertIn("14:40",field(e,"점검 완료"))
        self.assertIn("원문 변경 반영",e["footer"]["text"])
    def test_kakao_strike(self):
        node=b.tree("<div><p>점검 일시: 12월 23일 09:00 ~ <span style='text-decoration: line-through'>13:00</span> 12:30 (3시간 30분)</p></div>")
        lines=b.parse_lines(node)
        self.assertNotIn("13:00"," ".join(lines))
        n=notice("[완료] 12월 23일 정기점검 안내 (09:00 ~ 12:30)",lines,"kakao")
        e,_=b.make_embed(n,D)
        self.assertIn("12월 23일 12:30",field(e,"점검 완료"))
    def test_patch_no_accidental_completion(self):
        n=notice("패치노트 - 업데이트 44.2",["훈련소 미션 수정 완료","신규 무기 연발 석궁 추가"])
        e,_=b.make_embed(n,D)
        self.assertIn("업데이트 안내",e["description"])
        self.assertNotIn("점검 완료",e["description"])
    def test_year_rollover(self):
        n=notice("12월 31일 정기점검",["점검 일시: 12월 31일 23:00 ~ 1월 1일 02:00"])
        start,end,_=b.schedule(n,"maintenance")
        # With inferred second date from Dec reference, end must be upcoming Jan.
        self.assertEqual(start.day,31)
        self.assertEqual(end.month,1)
        self.assertGreater(end,start)
    def test_webhook_url(self):
        with patch.dict(os.environ,{"STEAM_WEBHOOK_URL":"https://discord.com/api/webhooks/11/abcdef\nhttps://discord.com/api/webhooks/22/ghijk"}):
            self.assertEqual(set(b.webhook_urls("steam")),{"11","22"})
    def test_idempotent_delivery(self):
        now=datetime.now(b.KST)
        r=b.Ref("steam","123","[점검] 정기점검 안내","https://cafe.naver.com/playbattlegrounds/123",now.isoformat(),"6")
        n=b.Notice(r,["게임 내 장전 오류 현상 수정"],r.title,now)
        with tempfile.TemporaryDirectory() as td, patch.object(b,"STATE",Path(td)/"state.json"), patch.object(b,"naver_list",return_value=[r]),patch.object(b,"naver_detail",return_value=n),patch.object(b,"discord",return_value="123456") as send,patch.dict(os.environ,{"STEAM_WEBHOOK_URL":"https://discord.com/api/webhooks/11/abcdef"}):
            b.run("preview",7,["steam"]);self.assertFalse(b.STATE.exists());self.assertEqual(send.call_count,0)
            b.run("send",7,["steam"]);self.assertEqual(send.call_count,1)
            b.run("send",7,["steam"]);self.assertEqual(send.call_count,1)
            n.body=["게임 내 크래시 현상 추가 수정"]
            b.run("send",7,["steam"]);self.assertEqual(send.call_count,2)
            self.assertEqual(send.call_args.args[2],"123456")
            self.assertNotIn("abcdef",b.STATE.read_text())
if __name__=="__main__": unittest.main()
