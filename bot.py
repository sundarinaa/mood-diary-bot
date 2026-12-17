import os, json, sqlite3, time, secrets, re
from datetime import datetime, timezone, timedelta
from pathlib import Path
from urllib.request import Request, urlopen
from urllib.error import HTTPError

name='Дневник настроения'
intro='Бот поможет отслеживать твое настроение, энергию и тревогу, а также помогать замечать твои успехи. Отмечай как прошел день и смотри на динамику'
privacy='Бот сохраняет твой Telegram ID, настройки, ответы и тексты маленьких побед на сервере. Другим участникам они недоступны. У администратора сервера есть доступ к базе. Удалить данные можно через /delete. Сообщения в Telegram останутся.'
questions=['Какое сегодня было настроение?', 'Сколько сил у тебя было сегодня?', 'Какой уровень тревоги был сегодня?']
labels=['Настроение','Энергия','Тревога']
options=[['Плохое','Нейтральное','Хорошее'],['Мало сил','Умеренно','Много сил'],['Без тревоги','Лёгкая','Умеренная','Сильная']]
# Сохраняем коды первых трёх оценок из v4.
options[0].extend(['Скорее плохое','Скорее хорошее'])
questions.append('Что сегодня больше всего повлияло на твоё настроение?')
options.append(['Работа','Друзья','Семья','Отношения','Учёба','Хобби','Свой вариант'])
def choices_for(n):
    order=[0,3,1,4,2] if n==0 else range(len(options[n]))
    return [(options[n][j],str(j)) for j in order]

menu=[('Сделать запись','today'),('Мои маленькие победы','proud'),('Динамика за неделю','week'),('Динамика за месяц','month'),('Настройки','settings'),('О данных','privacy')]
cover=Path(__file__).with_name('cover.jpg').read_bytes()
photo=Path(__file__).with_name('avatar.jpg').read_bytes()

commands=[('Все команды','menu')]+menu+[('Удалить данные','delete'),('Начать','start')]
navigation='\n'.join('/'+v+' — '+t for t,v in commands)
class Error(Exception): pass

def api(method,upload=False,**args):
    token=os.environ.get('BOT_TOKEN','').strip()
    if not re.fullmatch(r'[0-9]+:[A-Za-z0-9_-]+',token):
        raise SystemExit('Проверь BOT_TOKEN в Railway. Нужен только токен от BotFather без кавычек.')
    url='https://api.telegram.org/bot'+token+'/'+method
    if not args and not upload:
        req=Request(url,method='GET')
    elif not upload:
        req=Request(url,json.dumps(args,ensure_ascii=False).encode(),{'Content-Type':'application/json'})
    else:
        boundary=secrets.token_hex(16)
        body=bytearray()
        for k,v in list(args.items())+([('file',cover if method=='sendPhoto' else photo)] if upload else []):
            body.extend(f'--{boundary}\r\nContent-Disposition: form-data; name="{k}"'.encode())
            if isinstance(v,bytes):
                body.extend(b'; filename="avatar.jpg"\r\nContent-Type: image/jpeg\r\n\r\n'+v)
            else:
                body.extend(b'\r\n\r\n'+(v if isinstance(v,str) else json.dumps(v,ensure_ascii=False)).encode())
            body.extend(b'\r\n')
        body.extend(f'--{boundary}--\r\n'.encode())
        req=Request(url,bytes(body),{'Content-Type':'multipart/form-data; boundary='+boundary})
    try:
        with urlopen(req,timeout=40) as r:
            return json.load(r)['result']
    except HTTPError as e:
        if e.code==429 and method.startswith('setMy'):
            print('Telegram отложил настройку',method)
            raise Error(429) from None
        if e.code==429:
            time.sleep(json.load(e).get('parameters',{}).get('retry_after',5))
            return api(method,upload,**args)
        detail=''
        if method=='getMe':
            try:detail=json.load(e).get('description','').replace(token,'[hidden]')[:160]
            except (ValueError,AttributeError):pass
        print('Telegram',method,e.code,detail)
        raise Error(e.code) from None

def init(folder):
    global db
    Path(folder).mkdir(parents=True,exist_ok=True)
    db=sqlite3.connect(Path(folder)/'diary.sqlite')
    db.row_factory=sqlite3.Row
    db.executescript("""
    PRAGMA foreign_keys=ON;
    CREATE TABLE IF NOT EXISTS users(id INTEGER PRIMARY KEY, hour TEXT DEFAULT '21:00',
    zone INTEGER DEFAULT 180, enabled INTEGER DEFAULT 0, sent TEXT, state TEXT DEFAULT '', nonce TEXT, answers TEXT DEFAULT '', day TEXT);
    CREATE TABLE IF NOT EXISTS proud(id INTEGER PRIMARY KEY, uid INTEGER REFERENCES users(id) ON DELETE CASCADE,
    day TEXT NOT NULL, note TEXT NOT NULL);
    CREATE INDEX IF NOT EXISTS proud_by_user ON proud(uid,day,id);
    CREATE TABLE IF NOT EXISTS entries(uid INTEGER REFERENCES users(id) ON DELETE CASCADE,
    day TEXT, answers TEXT, PRIMARY KEY(uid,day));
    """)

def user(i):
    return db.execute('SELECT * FROM users WHERE id=?',(i,)).fetchone()

def local(u):
    return datetime.now(timezone.utc)+timedelta(minutes=u['zone'])

def show(i,msg,buttons=None,state='',answers='',day=None,picture=False):
    key=secrets.token_hex(5)
    db.execute('UPDATE users SET nonce=?,state=?,answers=?,day=? WHERE id=?',(key,state,answers,day,i))
    db.commit()
    buttons=buttons or []
    if not buttons and not msg.endswith(navigation):
        msg+='\n\n/menu — все команды'
    kb={'inline_keyboard':[[dict(text=t,callback_data=key+'|'+v)] for t,v in buttons]}
    if picture:
        try:return api('sendPhoto',True,chat_id=i,photo='attach://file',caption=msg,**({"reply_markup":kb} if buttons else {}))
        except Exception as exc:print('Приветствие без фото',type(exc).__name__)
    return api('sendMessage',chat_id=i,text=msg,**({"reply_markup":kb} if buttons else {}))

back=[]
def ask(i,day,a=''):
    n=len(a)
    return show(i,f'{n+1} из 4  ·  {day[8:]}.{day[5:7]}\n\n'+questions[n],
        choices_for(n)+back,'ask',a,day)

def factor(a):
    if len(a)<4:return ''
    return a[4:] if a[3]=='6' else options[3][int(a[3])]

def summary(a):
    line=' · '.join(options[j][int(x)] for j,x in enumerate(a[:3]))
    return line+(' · '+factor(a) if factor(a) else '')

def finish(i,u,a,trial):
    if trial:
        return show(i,'Готово! Вот как выглядит запись.\n\n'+summary(a)+'\n\nЭто была проба. Ответы не добавлены в дневник. '+upcoming(u))
    db.execute('INSERT OR REPLACE INTO entries VALUES(?,?,?)',(i,u['day'],a))
    return show(i,'Запись сохранена за '+u['day']+'\n\n'+summary(a)+'\n\nХочешь уделить ещё минуту себе и вспомнить, за что сегодня можно себя похвалить?', [('Да, хочу','write'),('На сегодня всё','skip')],'offer',day=u['day'])

def complete(i,u,a,trial):
    if a[3]!='6':return finish(i,u,a,trial)
    return show(i,'Что повлияло на настроение? Напиши свой вариант одним сообщением до 32 символов.',[('Вернуться к категориям','categories')],'trial_other' if trial else 'other',a,u['day'])

def report(i,d,n):
    from collections import Counter
    from decimal import Decimal, ROUND_HALF_UP
    start=d-timedelta(days=n-1)
    def period(first,last):
        return [r[0] for r in db.execute(
            'SELECT answers FROM entries WHERE uid=? AND day BETWEEN ? AND ? ORDER BY day',
            (i,first.isoformat(),last.isoformat()))]
    current=period(start,d)
    prev_start=start-timedelta(days=n)
    prev_end=start-timedelta(days=1)
    previous=period(prev_start,prev_end)
    title='Динамика за неделю' if n==7 else 'Динамика за месяц'
    out=[title,f'{start:%d.%m} — {d:%d.%m}  ·  Записей {len(current)} из {n}']
    if not current:
        return '\n'.join(out)+'\n\nЗа этот период записей пока нет.\n/today — Сделать запись'
    def fmt(x):
        return str(x.quantize(Decimal('0.1'),rounding=ROUND_HALF_UP)).replace('.',',')
    def avg(rows,j):
        # Numeric storage keys preserve the original three mood choices.
        keys=[key for _,key in choices_for(j)]
        return Decimal(sum(keys.index(a[j]) for a in rows))/len(rows)+(0 if j==2 else 1)
    out.append('\nСредние оценки')
    for j,title in enumerate(labels):
        values=choices_for(j)
        x=avg(current,j)
        idx=int(x.to_integral_value(rounding=ROUND_HALF_UP))-(0 if j==2 else 1)
        out.append(f'{title} — {fmt(x)} · {values[idx][0].lower()}')
    out.append('\nШкалы · настроение 1–5, энергия 1–3, тревога 0–3')
    if previous:
        out.append(f'\nСравнение с {prev_start:%d.%m} — {prev_end:%d.%m} ({len(previous)} из {n} дней)')
        for j,title in enumerate(labels):
            diff=avg(current,j)-avg(previous,j)
            value='без изменений' if fmt(abs(diff))=='0,0' else ('+' if diff>0 else '−')+fmt(abs(diff))
            out.append(title+' · '+value)
    else:
        out.append('\nЗа предыдущий период нет записей для сравнения.')
    names={}
    counts=Counter()
    for a in current:
        item=factor(a)
        if item:
            names.setdefault(item.casefold(),item)
            counts[item.casefold()]+=1
    if counts:
        out.append('\nЧто чаще всего влияло на настроение')
        for key,count in counts.most_common(3):
            word='день' if count in (1,21) else 'дня' if count in (2,3,4,22,23,24) else 'дней'
            out.append(f'{names[key]} — {count} {word}')
    out.append('\nПропущенные дни не учитываются.')
    return '\n'.join(out)

choices=[('В 21:00 по Москве','default'),('Выбрать другое время','custom')]
prompt='Когда напоминать тебе о дневнике?'

def upcoming(u):
    when='сегодня' if local(u).strftime('%H:%M')<=u['hour'] else 'завтра'
    if u['sent']==local(u).date().isoformat():
        return 'Следующее придёт завтра в '+u['hour']+'.'
    return f"Я ещё раз предложу заполнить дневник {when} в {u['hour']}."

def setup(i,hour,zone):
    db.execute('UPDATE users SET enabled=1,hour=?,zone=? WHERE id=?',(hour,zone,i))
    u=user(i)
    now=local(u)
    if now.strftime('%H:%M')>hour:
        db.execute('UPDATE users SET sent=? WHERE id=?',(now.date().isoformat(),i))
    return show(i,'Давай попробуем заполнить дневник. Ответь на четыре вопроса с помощью кнопок. Пробная запись не попадёт в историю и статистику.\n\n'+upcoming(u),[('Попробовать заполнить','demo')],'preview')

def demo(i,a=''):
    n=len(a)
    return show(i,f'Пробная запись  ·  {n+1} из 4\n\n'+questions[n],
                choices_for(n),'demo',a)

def handle(update):
    cb=update.get('callback_query')
    m=cb.get('message') if cb else update.get('message')
    if not m or m['chat']['type']!='private': return
    i=m['chat']['id']
    if (cb or m)['from']['id']!=i:return
    u=user(i)
    raw=m.get('text','').strip()
    cmd=raw.split('@')[0][1:] if raw.startswith('/') else ''
    if cb:
        key,_,cmd=cb.get('data','').partition('|')
        valid=u and (key==u['nonce'] or (cmd=='today' and key=='rem'+local(u).date().isoformat() and u['sent']==key[3:]))
        try: api('answerCallbackQuery',callback_query_id=cb['id'],text='' if valid else 'Кнопка устарела. Открой /menu')
        except Error: pass
        if not valid:return
    elif cmd not in ['start','menu','delete']+[v for _,v in menu]:
        cmd=''
    if not u and cmd!='start':
        return api('sendMessage',chat_id=i,text='Чтобы начать, нажми /start')
    if cmd=='start':
        db.execute('INSERT OR IGNORE INTO users(id) VALUES(?)',(i,))
        if not u or u['state'] in ('choose','custom'):
            return show(i,name+'\n\n'+intro+'\n\n'+privacy+'\n\n'+prompt,choices,'choose',picture=True)
        if u['state'] in ('preview','demo'):return demo(i)
        return show(i,name+'\n\n'+intro+'\n\n'+privacy,picture=True)
    if u['state'] in ('choose','custom') and cmd not in ('delete','erase'):
        if cmd=='default':return setup(i,'21:00',180)
        if cmd=='custom' or (not cmd and u['state']=='custom'):
            match=re.fullmatch(r'([01]?\d|2[0-3]):([0-5]\d)(?: ([+-])(\d\d):([0-5]\d))?',raw)
            if match:
                h,m,sign,zh,zm=match.groups()
                zone=(int(zh)*60+int(zm))*(-1 if sign=='-' else 1) if sign else 180
                if -720<=zone<=840:return setup(i,h.zfill(2)+':'+m,zone)
            return show(i,'Напиши время по Москве, например 22:30. Для другого часового пояса добавь смещение, например 20:30 +05:00.',choices,'custom')
        return show(i,prompt,choices,'choose')
    if u['state'] in ('trial_other','other') and cmd in ('','categories'):
        trial=u['state']=='trial_other'
        if cmd=='categories':
            return demo(i,u['answers'][:3]) if trial else ask(i,u['day'],u['answers'][:3])
        value=' '.join(raw.split())
        if not value or len(value)>32 or value.startswith('/'):
            return complete(i,u,u['answers'],trial)
        return finish(i,u,u['answers']+value,trial)
    if u['state'] in ('demo','preview') and cmd not in ('delete','today','settings'):
        a=u['answers']
        if cb and cmd in map(str,range(len(options[len(a)]))):a+=cmd
        if len(a)<4:return demo(i,a)
        return complete(i,u,a,True)
    d=local(u).date()
    day=d.isoformat()
    if cmd=='proud' or (cb and cmd.startswith('page:')):
        page=int(cmd.split(':')[1]) if cmd!='proud' else 0
        rows=db.execute('SELECT day,note FROM proud WHERE uid=? ORDER BY day DESC,id DESC LIMIT 4 OFFSET ?', (i,3*page)).fetchall()
        msg='Мои маленькие победы'
        for r in rows[:3]:
            msg+='\n\n'+datetime.fromisoformat(r['day']).strftime('%d.%m.%Y')+'\n'+r['note']
        if not rows:msg+='\n\nЗдесь пока нет записей. После четырёх вопросов в /today можно написать, за что хочется себя похвалить.'
        buttons=[]
        if page:buttons.append(('Более новые','page:'+str(page-1)))
        if len(rows)>3:buttons.append(('Более ранние','page:'+str(page+1)))
        return show(i,msg+('\n\n/menu — все команды' if buttons else ''),buttons)
    if cmd=='skip' and u['state'] in ('offer','note'):
        return show(i,'На сегодня всё. Спасибо, что уделяешь себе время!')
    if cmd=='write' and u['state']=='offer':
        return show(i,'Какое маленькое дело тебе удалось сделать сегодня? За что хочется себя похвалить?\n\nМожет быть, получилось выйти на прогулку, ответить на сложное сообщение или дать себе отдохнуть.\n\nНапиши одним сообщением до 600 символов. Я сохраню его в /proud.',[('Пропустить','skip')],'note',day=u['day'])
    if u['state']=='note' and not cmd:
        if not raw or len(raw)>600 or raw.startswith('/'):
            return show(i,'Отправь текст до 600 символов или выбери «Пропустить».',[('Пропустить','skip')],'note',day=u['day'])
        db.execute('INSERT INTO proud(uid,day,note) VALUES(?,?,?)',(i,u['day'],raw))
        return show(i,'Запись добавлена в /proud. Спасибо, что уделяешь себе время. До завтра!')
    if cmd=='today':return ask(i,day)
    if cmd in ('week','month'):return show(i,report(i,d,7 if cmd=='week' else 30))
    if cmd=='privacy':return show(i,privacy)
    if cmd=='delete':return show(i,'Удалить все записи и отключить напоминания? Восстановить дневник не получится.',[('Да, удалить всё','erase'),('Отмена','menu')]+back,'confirm')
    if cmd=='erase' and u['state']=='confirm':
        db.execute('DELETE FROM users WHERE id=?',(i,))
        db.commit()
        return api('sendMessage',chat_id=i,text='Дневник удалён. Начать заново — /start')
    if cmd in ('settings','toggle','clock'):
        if cmd=='toggle':
            db.execute('UPDATE users SET enabled=1-enabled WHERE id=?',(i,))
            u=user(i)
        if cmd=='clock':return show(i,'Введи время и смещение от UTC одним сообщением. Например, для Москвы 21:00 +03:00. При сезонном переводе часов обнови смещение вручную.',back,'clock')
        z=u['zone']
        on=u['enabled']
        return show(i,f"Настройки\n\nНапоминания {'включены' if on else 'выключены'}\n{u['hour']}  UTC{'+' if z>=0 else '-'}{abs(z)//60:02}:{abs(z)%60:02}\n\nЕсли запись уже есть, я пропущу этот день.",
            [('Выключить' if on else 'Включить','toggle'),('Изменить время и включить','clock')]+back)
    if not cmd and u['state']=='clock':
        match=re.fullmatch(r'([01]\d|2[0-3]):([0-5]\d) ([+-])(\d\d):([0-5]\d)',raw)
        if match:
            h,minute,sign,zh,zm=match.groups()
            zone=(int(zh)*60+int(zm))*(1 if sign=='+' else -1)
            if -720<=zone<=840:
                db.execute('UPDATE users SET enabled=1,hour=?,zone=? WHERE id=?',(h+':'+minute,zone,i))
                return show(i,'Напоминания включены. Время — '+raw)
        return show(i,'Проверь формат. Например, 21:00 +03:00',back,'clock')
    if u['state']=='ask' and (not cmd or cmd.isdigit()):
        a=u['answers']
        if not cb or cmd not in map(str,range(len(options[len(a)]))):return ask(i,u['day'],a)
        a+=cmd
        if len(a)<4:return ask(i,u['day'],a)
        return complete(i,u,a,False)
    return show(i,name+'\n\n'+navigation,[],state='')

def reminders():
    for u in db.execute('SELECT * FROM users WHERE enabled=1').fetchall():
        now=local(u)
        day=now.date().isoformat()
        delta=now.hour*60+now.minute-int(u['hour'][:2])*60-int(u['hour'][3:])
        if not 0<=delta<30 or u['sent']==day:continue
        i=u['id']
        if db.execute('SELECT 1 FROM entries WHERE uid=? AND day=?',(i,day)).fetchone():continue
        if u['state'] in ('ask','other') and u['day']==day:continue
        try:
            api('sendMessage',chat_id=i,text='Как прошёл твой день? Пора заполнить дневник настроения.',
                reply_markup={'inline_keyboard':[[{'text':'Заполнить дневник','callback_data':'rem'+day+'|today'}]]})
        except Error as e:
            if e.args[0]==403:db.execute('UPDATE users SET enabled=0 WHERE id=?',(i,))
            else:continue
        db.execute('UPDATE users SET sent=? WHERE id=?',(day,i))
        db.commit()
        time.sleep(.055)

def main():
    os.umask(0o077)
    print('Старт v6. Открываю базу')
    init(os.getenv('DATA_DIR','data'))
    print('Старт v6. Проверяю Telegram')
    me=api('getMe')
    import threading
    def configure():
        def optional(method,**kwargs):
            try:return api(method,**kwargs)
            except Exception as exc:print('Пропускаю настройку',method,type(exc).__name__)

        optional('setMyDescription',description=intro)
        optional('setMyShortDescription',short_description='Четыре вопроса в конце дня и твоя статистика за 7 и 30 дней.')
        optional('setMyCommands',commands=[dict(command=v,description=t) for t,v in commands])
        marker=Path(os.getenv('DATA_DIR','data'))/('green-v5-'+str(me['id']))
        if not marker.exists() and optional('setMyProfilePhoto',upload=True,photo={'type':'static','photo':'attach://file'}):
            marker.touch()
    threading.Thread(target=configure,daemon=True).start()
    print('Готово @'+me['username'])
    offset=0
    check=0
    while True:
        try:
            if time.monotonic()>check:
                reminders()
                check=time.monotonic()+10
            for event in api('getUpdates',offset=offset,timeout=10,allowed_updates=['message','callback_query']):
                try:
                    print('Получено событие Telegram')
                    handle(event)
                    print('Обработка завершена')
                except Exception as e:
                    db.rollback()
                    print('Ошибка обработки',type(e).__name__)
                offset=event['update_id']+1
        except Exception as e:
            print('Ошибка опроса',type(e).__name__)
            time.sleep(5)

if __name__=='__main__':main()
