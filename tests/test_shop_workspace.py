import io
import os
import tempfile
from pathlib import Path
import unittest
from unittest.mock import patch
from uuid import uuid4

from fastapi.testclient import TestClient
from PIL import Image, ImageDraw, ImageFont
import app
import pizza_ai


class ShopWorkspaceTest(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.enter(patch.object(app,"DATABASE",Path(temp.name)/"test.db"))
        self.enter(patch.dict(os.environ,{"GEMINI_API_KEY":"","DEEPSEEK_API_KEY":""}))
        self.owner = self.enter(TestClient(app.app))
        self.other = self.enter(TestClient(app.app))
        self.visitor = self.enter(TestClient(app.app))
        self.stranger = self.enter(TestClient(app.app))
        self.shop = self.register(self.owner,"first")
        self.other_shop = self.register(self.other,"second")
        self.chat = "/api/shop/" + str(self.shop)
        for client in (self.visitor,self.stranger):
            client.post(self.chat+"/start").raise_for_status()

    def enter(self,cm):
        value=cm.__enter__()
        self.addCleanup(cm.__exit__,None,None,None)
        return value

    def register(self,client,name):
        client.post("/api/signup",json=dict(name=name,email=name+"@example.com",password="long password")).raise_for_status()
        client.put("/api/profile",json=dict(shop_name=name+" Pizza",phone="03001234567",address="Lahore",hours="12-9",services=["Home delivery"],delivery_area="Gulberg")).raise_for_status()
        return client.get("/api/workspace").json()["shop"]

    def ask(self,text):
        self.visitor.post(self.chat+"/chat",json={"question":text,"nonce":str(uuid4())}).raise_for_status()
        return self.visitor.get(self.chat+"/chat").json()[-1]

    def test_learning_notifications_and_private_replies(self):
        self.assertEqual(self.owner.post("/api/faqs/suggest").json()["questions"],[])
        self.owner.post("/api/faqs",json=dict(question="Which payment methods do you accept?",answer="Cash and JazzCash")).raise_for_status()
        self.assertTrue(self.owner.post("/api/faqs/suggest").json()["questions"])
        self.assertEqual(self.ask("Payment kaise karun?")["answer"],"Cash and JazzCash")
        self.assertIsNone(self.ask("Can I split a medium pizza?")["answer"])
        event=self.owner.get("/api/pending").json()
        self.assertEqual(event["count"],1)
        path=f"/api/questions/{event['latest']}/reply"
        reply=dict(answer="Only large pizzas can be split.",learn=True)
        self.assertEqual(self.other.get("/api/pending").json()["count"],0)
        self.assertEqual(self.other.post(path,json=reply).status_code,409)
        self.owner.post(path,json=reply).raise_for_status()
        self.assertEqual(self.owner.post(path,json=reply).status_code,409)
        self.assertEqual(self.visitor.get(self.chat+"/chat").json()[-1]["answer"],reply["answer"])
        self.assertFalse(self.stranger.get(self.chat+"/chat").json())
        self.assertEqual(self.ask("Can I split a medium pizza?")["source"],"FAQ")
        self.assertFalse(self.other.get("/api/workspace").json()["faqs"])
        self.assertEqual(self.owner.get("/api/pending").json()["count"],0)

    def test_menu_ocr_review_and_complete_photo_delivery(self):
        img=Image.new("RGB",(900,200),"white")
        draw=ImageDraw.Draw(img)
        fontfile=Path("C:/Windows/Fonts/arial.ttf")
        font=ImageFont.truetype(str(fontfile),42) if fontfile.exists() else ImageFont.load_default()
        draw.text((20,50),"Large Fajita - Rs 1300",fill="black",font=font)
        stream=io.BytesIO()
        img.save(stream,format="PNG")
        ids=[]
        for _ in range(2):
            r=self.owner.post("/api/menu",files={"image":("menu.png",stream.getvalue(),"image/png")})
            r.raise_for_status()
            ids.append(r.json()["id"])
        pages=self.owner.get("/api/workspace").json()["pages"]
        if pages[0]["reader"]=="Local OCR":
            self.assertIn("1300",pages[0]["draft"])
        self.assertIsNone(self.ask("Large Fajita kitne ka hai?")["answer"])
        self.owner.put("/api/menu/"+str(ids[0]),json={"text":"Large Fajita - Rs 1300"}).raise_for_status()
        self.assertEqual(self.ask("Large Fajita kitne ka hai?")["answer"],"Large Fajita - Rs 1300")
        import json
        self.assertEqual(json.loads(self.ask("Menu bhejo")["pages"]),ids)
        self.assertEqual(self.visitor.get(self.chat+"/photos/"+str(ids[0])).status_code,200)
        self.assertEqual(self.other.delete("/api/menu/"+str(ids[0])).status_code,404)
        self.assertEqual(self.owner.post("/api/menu",files={"image":("fake.jpg",b"invalid","image/jpeg")}).status_code,422)

    def test_confirm_order_handoff(self):
        with app.database() as c:
            c.execute("INSERT INTO menu_pages(owner,image,approved) VALUES(?,?,?)",
                      (self.shop,b"image","Large Fajita — Rs 1,200\nSmall Tikka - Rs 600"))
        options=self.visitor.get(self.chat+"/checkout").json()
        body=dict(lines=[{"item":options["items"][0]["item"],"quantity":2}],name="Sana",
                  phone="03001234567",address="Main Road",service="Home delivery")
        self.assertEqual(self.visitor.post(self.chat+"/confirm",json={**body,"address":""}).status_code,422)
        first=self.visitor.post(self.chat+"/confirm",json=body)
        first.raise_for_status()
        self.assertEqual(first.json(),self.visitor.post(self.chat+"/confirm",json=body).json())
        self.assertEqual(self.owner.get("/api/pending").json()["orders"],1)
        ticket=self.owner.get("/api/workspace").json()["orders"][0]
        self.assertEqual((ticket["total"],ticket["phone"]),(240000,"03001234567"))
        self.assertFalse(self.other.get("/api/workspace").json()["orders"])
        with patch("deepseek_agent.run",side_effect=AssertionError),patch("pizza_ai.answer",side_effect=AssertionError):
            self.assertEqual(self.visitor.post(self.chat+"/chat",json={"question":"ETA?","nonce":str(uuid4())}).status_code,409)
        self.owner.post(f"/api/orders/{ticket['id']}/ack").raise_for_status()
        self.assertEqual(self.owner.get("/api/pending").json()["orders"],0)
        self.visitor.post(self.chat+"/new-order").raise_for_status()
        self.visitor.post(self.chat+"/start").raise_for_status()
        self.assertIsNone(self.visitor.get(self.chat+"/checkout").json()["confirmed"])

    def test_roman_urdu_local_vectors(self):
        q="Gulberg ki delivery fee kitni hai?"
        def save(answer):
            self.owner.post("/api/faqs",json={"question":q,"answer":answer}).raise_for_status()
        save("Sau rupay.")
        with patch.dict(os.environ,{"DEEPSEEK_API_KEY":"test"}), patch("deepseek_agent.run",side_effect=AssertionError):
            self.assertEqual(self.ask(q)["answer"],"Sau rupay.")
            self.assertEqual(self.ask("Gulberg k delivery charges kya hain?")["answer"],"Sau rupay.")
            save("Dedh sau rupay.")
            self.assertEqual(self.ask("Gulberg mein delivery fee kitni hai?".replace("mein","ki"))["answer"],"Dedh sau rupay.")
        import faq_vectors
        with app.database() as c:
            for other in ("DHA k delivery charges kya hain?", "Gulberg k large pizza delivery charges kya hain?"):
                self.assertIsNone(faq_vectors.match(c,self.shop,other,pizza_ai.norm(other)))
            self.assertIsNone(faq_vectors.match(c,self.other_shop,q,pizza_ai.norm(q)))
            c.execute("DELETE FROM faq_vectors")
            faq_vectors.backfill(c)
            self.assertIsNotNone(faq_vectors.match(c,self.shop,"Gulberg delivery charges","gulberg delivery charges"))

    def test_bilingual_embeddings_without_llm(self):
        self.owner.post("/api/faqs",json=dict(question="Gulberg ki delivery fee kitni hai?",answer="Sau rupay.",answer_en="Delivery costs Rs 100.")).raise_for_status()
        with patch.dict(os.environ,{"DEEPSEEK_API_KEY":"test"}), patch("deepseek_agent.run",side_effect=AssertionError):
            self.assertEqual(self.ask("What is the delivery fee in Gulberg?")["answer"],"Delivery costs Rs 100.")
            self.assertEqual(self.ask("Gulberg k delivery charges?")["answer"],"Sau rupay.")
        self.owner.post("/api/faqs",json=dict(question="How can I pay?",answer="Cash ya JazzCash.")).raise_for_status()
        with patch("pizza_ai.answer",side_effect=AssertionError):
            self.assertEqual(self.ask("Payment kaise karun?")["answer"],"Cash ya JazzCash.")

    def test_ai_uses_selected_approved_source(self):
        faqs=[dict(id=5,question="Half and half?",answer="Large only.")]
        with patch.object(pizza_ai,"gemini",return_value={"source":"faq-5"}):
            self.assertEqual(pizza_ai.answer("Can you split the toppings?",faqs,[],{})[0],"Large only.")
        with patch.object(pizza_ai,"gemini",return_value={"source":"unknown"}):
            self.assertIsNone(pizza_ai.answer("Does that include medium?",faqs,[],{})[0])

    def test_daily_manager_report(self):
        import daily_reports
        from datetime import datetime,timedelta
        import json
        now=datetime.now(daily_reports.PKT)
        with app.database() as c:
            thread=c.execute("SELECT token FROM customer_threads WHERE owner=?",(self.shop,)).fetchone()[0]
            ticket=json.dumps({"name":"Sana","total":260050})
            oid=c.execute("INSERT INTO orders(owner,thread,ticket,created) VALUES(?,?,?,?)",(self.shop,thread,ticket,now.timestamp())).lastrowid
        self.owner.post(f"/api/orders/{oid}/complete").raise_for_status()
        for _ in range(2):
            daily_reports.generate(app.database,now.date()+timedelta(days=1))
        reports=self.owner.get("/api/workspace").json()["reports"]
        self.assertEqual(len(reports),1)
        self.assertEqual(reports[0]["summary"],{"orders":[{"id":oid,"customer":"Sana","total":260050}],"completed":1,"total":260050})
        self.assertEqual(self.other.get("/api/workspace").json()["reports"][0]["summary"]["total"],0)
        self.assertEqual(self.owner.get("/api/pending").json()["reports"],1)
        self.owner.post(f"/api/reports/{reports[0]['id']}/read").raise_for_status()
        self.assertEqual(self.owner.get("/api/pending").json()["reports"],0)

    def test_deepseek_selects_tools_and_records_manager_learning(self):
        import json
        def call(name, args=None):
            return {"tool_calls":[{"id":"tool-1","type":"function","function":{
                "name":name,"arguments":json.dumps(args or {})}}]}
        with patch.dict(os.environ,{"DEEPSEEK_API_KEY":"offline-test"}):
            with patch("deepseek_agent.completion",side_effect=[call("read_faqs"),call("ask_manager")]):
                self.assertIsNone(self.ask("Is collection after midnight possible?")["answer"])
            qid=self.owner.get("/api/pending").json()["latest"]
            self.owner.post(f"/api/questions/{qid}/reply",json={"answer":"Until 1 AM on Fridays.","learn":True}).raise_for_status()
            state=self.owner.get("/api/workspace").json()
            self.assertIn("Manager approved and saved reusable FAQ",state["runs"][0]["steps"])
            fid=state["faqs"][0]["id"]
            with patch("deepseek_agent.completion",side_effect=[call("read_faqs"),call("answer_from_source",{"source":f"faq-{fid}"})]) as model:
                result=self.ask("Can I collect after midnight?")
                self.assertEqual(result["answer"],"Until 1 AM on Fridays.")
                self.assertEqual(model.call_args.args[0][-1]["role"],"tool")
            self.assertFalse(self.other.get("/api/workspace").json()["runs"])
            with patch("deepseek_agent.completion",side_effect=[call("answer_from_source",{"source":"other-shop"}),call("ask_manager")]):
                self.assertIsNone(self.ask("Different question")["answer"])

