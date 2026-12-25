import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

from sessions import MemorySessionStore, SQLiteSessionStore, SessionConflict


class SessionTests(unittest.TestCase):
    def test_expired_session_starts_again(self):
        now=[1000.0]; store=MemorySessionStore(clock=lambda:now[0])
        state=store.load('a'); state.language='tagalog'; store.save(state)
        self.assertEqual(store.load('a').language,'tagalog')
        now[0]+=1801
        fresh=store.load('a')
        self.assertEqual(fresh.language,'english')
        self.assertNotEqual(fresh.generation_id,state.generation_id)

    def test_two_ids_never_share_state(self):
        store=MemorySessionStore()
        state=store.load('a'); state.language='tagalog'; store.save(state)
        self.assertEqual(store.load('b').language,'english')

    def test_payload_never_stores_answers_or_private_fields(self):
        store=MemorySessionStore(); state=store.load('a')
        private='Alice Example lives at 123 Secret Street, ID AB123456789'
        state.last_answer=private
        state.history=[{'user_message':private,'bot_reply':private,'name':'Alice Example'}]
        store.save(state)
        payload=json.dumps(store.sessions)
        for text in ['Alice Example','Secret Street','AB123456789']:
            self.assertNotIn(text,payload)

    def test_stale_memory_save_is_rejected(self):
        store=MemorySessionStore(); first=store.load('a'); second=store.load('a')
        store.save(first)
        with self.assertRaises(SessionConflict):store.save(second)

    def test_sqlite_survives_two_actual_python_processes(self):
        module_dir=str(Path(__file__).resolve().parent)
        start="import sys;sys.path.insert(0,sys.argv[2]);from sessions import SQLiteSessionStore;s=SQLiteSessionStore(sys.argv[1]);x=s.load('opaque-chat');"
        with tempfile.TemporaryDirectory() as folder:
            path=str(Path(folder)/'sessions.sqlite3')
            for code in (start+"x.language='tagalog';s.save(x)",start+"assert x.language=='tagalog'"):
                result=subprocess.run([sys.executable,'-c',code,path,module_dir],capture_output=True,text=True,timeout=30)
                self.assertEqual(result.returncode,0,result.stderr)

    def test_sqlite_survives_restarting_store_and_expires(self):
        now=[1000.0]
        with tempfile.TemporaryDirectory() as folder:
            path=Path(folder)/'sessions.sqlite3'
            first=SQLiteSessionStore(path,clock=lambda:now[0])
            first.save(first.load('a'))
            restarted=SQLiteSessionStore(path,clock=lambda:now[0])
            a=restarted.load('a'); b=first.load('a'); restarted.save(a)
            with self.assertRaises(SessionConflict):first.save(b)
            now[0]+=1801
            restarted.purge_expired()
            with restarted.connect() as db:
                self.assertEqual(db.execute('SELECT count(*) FROM chat_sessions').fetchone()[0],0)


if __name__=='__main__':unittest.main()
