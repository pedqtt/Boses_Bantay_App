import json
import threading
import time
import unittest
from unittest.mock import MagicMock, patch
from urllib.error import HTTPError
from urllib.request import Request, urlopen
from bot_client import BotUnavailable
from mobile_api import MobileChat, APIError, BoundedServer, handler_for
from sessions import MemorySessionStore

REPLY={'answer':'Ang bayad ay ₱50.','language':'tagalog','status':'answer','sources':[],'suggestions':[],'retryable':False}


class MobileAPITests(unittest.TestCase):
    def setUp(self):
        self.store=MemorySessionStore()
        self.bot=MagicMock(); self.bot.starters.return_value=['How much is a cedula?']; self.bot.cards.return_value=[]; self.bot.ask.return_value=dict(REPLY); self.bot.ready.return_value=False
        self.engine=MobileChat(self.store,b'x'*32,self.bot)

    def test_not_helpful_needs_a_chat_and_a_real_id(self):
        session=self.engine.new_session()['session_id']
        self.assertEqual(self.engine.rate({'session_id':session,'id':'0123456789ab','not_helpful':True}),{'ok':True})
        self.bot.rate.assert_called_once_with('0123456789ab',True,False,None)
        for bad in ({'session_id':session,'id':'../x','not_helpful':True},{'session_id':session,'id':'0123456789ab','not_helpful':'yes'},{'session_id':'0'*32+'.'+'0'*64,'id':'0123456789ab','not_helpful':True}):
            with self.assertRaises(Exception):
                self.engine.rate(bad)
        self.assertEqual(self.bot.rate.call_count,1)

    def test_opening_greets_with_starters_and_does_not_ask_the_bot(self):
        session=self.engine.new_session()
        self.assertIn('Kumusta',session['answer'])
        self.assertEqual(session['starters'],['How much is a cedula?'])
        self.bot.ask.assert_not_called()

    def test_opening_works_without_starters(self):
        self.bot.starters.return_value=[]
        self.assertNotIn('starters',self.engine.new_session())

    def test_answer_comes_from_the_bot_with_the_session(self):
        token=self.engine.new_session()['session_id']
        reply=self.engine.reply({'session_id':token,'query':' magkano ang cedula? '})
        self.assertEqual((reply['answer'],reply['session_id']),(REPLY['answer'],token))
        self.assertEqual(self.bot.ask.call_args.args,(token,'magkano ang cedula?',''))
        self.assertEqual(self.store.load(token).language,'tagalog')

    def test_tampered_session_fails(self):
        first=self.engine.new_session()['session_id']
        invalid=first[:-1]+('a' if first[-1]!='a' else 'b')
        with self.assertRaises(APIError): self.engine.reply({'session_id':invalid,'query':'hello'})
        self.bot.ask.assert_not_called()

    def test_failure_is_retryable_and_private(self):
        token=self.engine.new_session()['session_id']
        self.bot.ask.side_effect=BotUnavailable('private payload')
        with self.assertRaises(APIError) as caught: self.engine.reply({'session_id':token,'query':'magkano?'})
        self.assertEqual(caught.exception.status,503); self.assertNotIn('private payload',str(caught.exception))

    def ask(self,token,query,request_id=None,**options):
        return self.engine.reply({'session_id':token,'query':query,**({'request_id':request_id} if request_id else {})},**options)

    def test_blank_query_rejected(self):
        with self.assertRaises(APIError): self.ask(self.engine.new_session()['session_id'],' ')

    def test_many_residents_are_answered_one_at_a_time_in_order(self):
        order,active,most=[],[0],[0]
        def slow(key,question,token):
            active[0]+=1; most[0]=max(most[0],active[0]); time.sleep(.03); order.append(question); active[0]-=1
            return {**REPLY,'answer':question}
        self.bot.ask.side_effect=slow
        tokens=[self.engine.new_session()['session_id'] for _ in range(8)]; answers={}
        threads=[threading.Thread(target=lambda n=n:answers.update({n:self.ask(tokens[n],f'q{n}')['answer']})) for n in range(8)]
        for thread in threads: thread.start(); time.sleep(.004)
        for thread in threads: thread.join(5)
        self.assertEqual(answers,{n:f'q{n}' for n in range(8)})
        self.assertEqual(most[0],1); self.assertEqual(order,[f'q{n}' for n in range(8)])

    def crowd(self,ready,at_once=1,same_chat=False):
        """Six questions while the first is still being answered. Returns the order they were answered in and the most at one time."""
        order,active,most,go=[],[0],[0],threading.Event()
        def slow(key,question,token):
            active[0]+=1; most[0]=max(most[0],active[0])
            go.wait(5) if question=='q0' else time.sleep(.02)
            order.append(question); active[0]-=1
            return {**REPLY,'answer':question}
        self.bot.ask.side_effect=slow; self.bot.ready.side_effect=lambda key,question,token:question in ready
        one=self.engine.new_session()['session_id']; answers={}
        tokens=[one if same_chat else self.engine.new_session()['session_id'] for _ in range(6)]
        with patch('mobile_api.AT_ONCE',at_once):
            threads=[threading.Thread(target=lambda n=n:answers.update({n:self.ask(tokens[n],f'q{n}')['answer']})) for n in range(6)]
            for thread in threads: thread.start(); time.sleep(.03)
            time.sleep(.2); go.set()
            for thread in threads: thread.join(5)
        self.assertEqual(answers,{n:f'q{n}' for n in range(6)})
        self.assertEqual((self.engine.busy,list(self.engine.line)),([],[]))
        return order,most[0]

    def test_a_call_for_help_and_a_known_answer_do_not_wait_in_line(self):
        self.assertEqual(self.crowd({'q3','q5'})[0],['q3','q5','q0','q1','q2','q4'])

    def test_one_chat_gets_one_answer_at_a_time(self):
        order,most=self.crowd({'q3'},at_once=3,same_chat=True)
        self.assertEqual((order,most),([f'q{n}' for n in range(6)],1))

    def test_nobody_is_left_behind_when_all_skip_the_line(self):
        self.crowd({f'q{n}' for n in range(6)},at_once=2)

    def test_asking_again_with_the_same_id_does_not_answer_twice(self):
        token=self.engine.new_session()['session_id']; release=threading.Event()
        self.bot.ask.side_effect=lambda *a:(release.wait(5),dict(REPLY))[1]
        def hung_up(): raise ConnectionResetError
        with patch('mobile_api.HEARTBEAT',.02):
            with self.assertRaises(ConnectionResetError): self.ask(token,'cedula?','request-0001',still_here=hung_up)
            release.set()
            self.assertEqual(self.ask(token,'cedula?','request-0001')['answer'],REPLY['answer'])
        self.assertEqual(self.bot.ask.call_count,1)
        self.ask(token,'cedula?','request-0002')
        self.assertEqual(self.bot.ask.call_count,2)

    def test_a_failed_question_can_be_asked_again_with_the_same_id(self):
        token=self.engine.new_session()['session_id']
        self.bot.ask.side_effect=[BotUnavailable('off'),dict(REPLY)]
        with self.assertRaises(APIError): self.ask(token,'cedula?','request-0003')
        self.assertEqual(self.ask(token,'cedula?','request-0003')['answer'],REPLY['answer'])

    def test_a_full_line_and_abandoned_questions(self):
        token=self.engine.new_session()['session_id']
        with patch('mobile_api.MAX_WAITING',0):
            with self.assertRaises(APIError) as caught: self.ask(token,'hello')
        self.assertEqual(caught.exception.status,503)
        with patch('mobile_api.GONE_AFTER',-1):
            with self.assertRaises(APIError): self.ask(token,'hello')
        self.bot.ask.assert_not_called()

    def test_a_waiting_phone_gets_signals_then_the_answer(self):
        self.bot.ask.side_effect=lambda *a:(time.sleep(.2),dict(REPLY))[1]
        server=BoundedServer(('127.0.0.1',0),handler_for(self.engine,'test-key'))
        threading.Thread(target=server.serve_forever,daemon=True).start()
        try:
            data=json.dumps({'session_id':self.engine.new_session()['session_id'],'query':'cedula?','request_id':'request-0004'}).encode()
            with patch('mobile_api.HEARTBEAT',.05):
                text=urlopen(Request(f'http://127.0.0.1:{server.server_port}/api/chat/stream',data=data,headers={'Content-Type':'application/json','X-API-Key':'test-key'}),timeout=5).read().decode()
        finally: server.shutdown(); server.server_close()
        self.assertTrue(text.startswith(': waiting\n\n')); self.assertGreaterEqual(text.count(': waiting'),3)
        self.assertEqual(json.loads(text.rsplit('data: ',1)[1])['result']['answer'],REPLY['answer'])

    def test_http_auth_contract_and_invalid_payloads(self):
        server=BoundedServer(('127.0.0.1',0),handler_for(self.engine,'test-key'))
        thread=threading.Thread(target=server.serve_forever,daemon=True); thread.start()
        base=f'http://127.0.0.1:{server.server_port}'
        def send(path,payload,key='test-key',extra=None):
            req=Request(base+path,data=json.dumps(payload).encode(),headers={'Content-Type':'application/json','X-API-Key':key,**(extra or {})})
            with urlopen(req,timeout=5) as response: return json.load(response)
        try:
            session=send('/api/session',{})
            reply=send('/api/chat',{'session_id':session['session_id'],'query':'cedula?'})
            self.assertEqual(reply['answer'],REPLY['answer'])
            for path,body,key,extra,code in [('/api/session',{},'bad',None,401),
                    ('/api/chat',[], 'test-key',None,400),('/api/session',{},'test-key',{'Origin':'https://other.test'},403)]:
                with self.assertRaises(HTTPError) as caught: send(path,body,key,extra)
                self.assertEqual(caught.exception.code,code)
        finally:
            server.shutdown(); server.server_close(); thread.join(timeout=5)

if __name__=='__main__': unittest.main()
