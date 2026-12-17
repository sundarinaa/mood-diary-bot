import bot as b
from tempfile import TemporaryDirectory
from datetime import datetime, timedelta
from unittest.mock import Mock

def send(i,s):
    msg={'chat':{'type':'private','id':i},'from':{'id':i},'text':s}
    if s.startswith('/'):b.handle({'message':msg})
    else:b.handle({'callback_query':{'message':msg,'from':msg['from'],'id':'q','data':b.user(i)['nonce']+'|'+s}})

def test():
    b.api=Mock()
    with TemporaryDirectory() as path:
        b.init(path)
        b.local=lambda u:datetime(2026,12,17,19,0)
        for i in [1,2]:
            send(i,'/start')
            assert b.api.call_args.args[0]=='sendPhoto'
            if i==1:send(i,'default')
            else:
                send(i,'custom')
                b.handle({'message':{'chat':{'type':'private','id':i},'from':{'id':i},'text':'22:30'}})
            assert ('21:00' if i==1 else '22:30') in b.api.call_args.kwargs['text']
            for x in ['demo','1','2','3']:send(i,x)
            assert b.db.execute('select count(*) from entries').fetchone()[0]==0
        for i,h,m in [(1,21,0),(2,22,30)]:
            b.local=lambda u:datetime(2026,12,17,h,m)
            b.reminders()
            args=b.api.call_args.kwargs
            button=args['reply_markup']['inline_keyboard'][0][0]
            assert button['text']=='Заполнить дневник' and args['chat_id']==i
            b.handle({'callback_query':{'message':{'chat':{'type':'private','id':i}},'from':{'id':i},'id':'q','data':button['callback_data']}})
            assert b.questions[0] in b.api.call_args.kwargs['text']
        for k in range(3):
            for i in [1,2]:
                assert len(b.user(i)['answers'])==k
                send(i,str(i))
                if k<2:assert b.questions[k+1] in b.api.call_args.kwargs["text"]
        assert b.user(1)['state']=='offer'
        send(2,'skip')
        send(1,'write')
        b.handle({'message':{'chat':{'type':'private','id':1},'from':{'id':1},'text':'Вышла на прогулку'}})
        send(1,'/proud')
        assert 'Вышла на прогулку' in b.api.call_args.kwargs['text']
        send(2,'/proud')
        assert 'Вышла на прогулку' not in b.api.call_args.kwargs['text']
        send(2,'/menu')
        assert '/proud' in b.api.call_args.kwargs['text']
        d=b.local(None).date()
        assert 'Хорошее — 0' in b.report(1,d,7)
        assert 'Хорошее — 1' in b.report(2,d,7)
        for s in ['/today','0','0','0']:send(1,s)
        for k in [6,7,29,30]:
            b.db.execute('INSERT INTO entries VALUES(1,?,?)',((d-timedelta(days=k)).isoformat(),'222'))
        assert '2 из 7' in b.report(1,d,7)
        assert '4 из 30' in b.report(1,d,30)
        send(2,'/settings')

        b.reminders()
        assert b.user(2)['state']==''
        b.local=lambda u:datetime(2026,12,18,22,30)
        b.reminders()
        assert b.user(2)['sent']=='2026-12-18'
        n=b.api.call_count
        b.reminders()
        assert b.api.call_count==n
        send(1,'/delete')
        send(1,'erase')
        b.db.close()
        b.init(path)
        assert not b.db.execute('select * from proud').fetchall()
        assert not b.user(1) and b.user(2)
        assert b.db.execute('select uid from entries').fetchall()[0][0]==2
        assert b.db.execute('select count(*) from entries').fetchone()[0]==1
        b.db.close()
    print('OK')
if __name__=='__main__':test()
