"""Дополнение BOM по двум netlist и кабельной карте. Новых исследований наличия нет."""
import collections
import csv
import json
from pathlib import Path
import sys

PROJECT=Path(__file__).resolve().parents[3]
sys.path.insert(0,str(PROJECT/'mechanical/power/tools'))
import netlist

COLS=['board','refs','value','qty','mpn','maker','distributor','distributor_pn','stock','price','price_qty','url','source']


def rows():
    parts=json.loads((PROJECT/'mechanical/power/parts.json').read_text())
    candidates=json.loads((PROJECT/'mechanical/roland-copper/candidates.json').read_text())
    result=[]
    def add(board,refs,value,key,qty=1,override=None):
        p=dict(parts.get(key,{}))
        source='mechanical/power/parts.json; снимок 8–9 ноября 2026'
        if isinstance(p.get('stock'),str) and 'see panels/' in p['stock']:
            match=next(c for c in candidates if c['rank']=='main' and (c['mpn']==key or c['mpn'].startswith(key+'(')))
            p=dict(match);source='mechanical/roland-copper/candidates.json и bom.md; '+match['checked']
        if override:p.update(override)
        mpn=p.get('order_mpn') or p.get('mpn') or key or 'не выбран'
        row=dict(board=board,refs=refs,value=value,qty=qty,mpn=mpn,maker=p.get('maker') or 'не выбран',
                 distributor=p.get('distributor') or 'не выбран',distributor_pn=p.get('distributor_pn') or 'не прочитан',
                 stock=p.get('stock') if isinstance(p.get('stock'),(int,float)) else 'не проверено',
                 price=p.get('price') if p.get('price') is not None else 'не прочитана',price_qty=p.get('price_qty',1),
                 url=p.get('url') or '',source=source if p else 'Схема: MPN отсутствует; подбор и наличие не проверены')
        if override and 'source' in override:row['source']=override['source']
        result.append(row)
    for board in ('sh101-power','sh101-io-1u'):
        for ref,c in netlist.components(PROJECT/board/(board+'.kicad_sch')).items():
            add(board,ref,c['value'],c['MPN'])
    cables=json.loads((PROJECT/'mechanical/power/cables.json').read_text())
    for c in cables:
        for side in ('from','to'):
            if c[side+'_housing']:
                add('Кабели',c['name']+' / '+side,'Корпус Mini-PV',c[side+'_housing'])
        contacts=len(c['pairs'])*sum(bool(c[s+'_housing']) for s in ('from','to'))
        add('Кабели',c['name'],'Обжимной контакт Mini-PV','47457-000LF',contacts)
        add('Кабели',c['name'],f"Провод 26 AWG: {len(c['pairs'])} × {c['length_mm']} мм",'',
            len(c['pairs'])*c['length_mm']/1000,dict(mpn='26 AWG',source='cables.json; количество в метрах жилы, без закупочного запаса; наличие не проверено'))
    add('Внешнее питание','Адаптер','12 В, 1,5 А, плюс в центре','GST18A12-P1J')
    add('Внешнее питание','Сетевой шнур','SI-32 → C13','cord')
    add('Механика 1U','RV_VOL1, RV_PORT1','Ручки; зазор 0,7 мм','OEJL-50-4-7',2,
        dict(maker='Kilo International',distributor='DigiKey',distributor_pn='226-4092-ND',stock=1266,
             url='https://www.digikey.com/en/products/detail/kilo-international/OEJL-50-4-7/710650',
             source='panels/knobs.md; страница товара прочитана 7 ноября 2026'))
    add('Механика 1U','H1','Стойка M3, 13,0 мм','970130321')
    add('Механика 1U','H1, сторона платы','Нейлоновая шайба M3, 0,51 мм','M3 washer')
    add('Механика 1U','H1, лицевая сторона и 6 отверстий к шинам','Чёрный винт ISO 7380 M3×6','ISO 7380 M3×6',7,
        dict(source='Решение пользователя: любой магазин крепежа; MPN и наличие не проверены'))
    add('Механика 1U','H1, сторона платы','Винт M3×6','',1,
        dict(mpn='M3×6',source='Отдельный винт с обратной стороны стойки; наличие не проверено'))
    add('Монтаж','C1/C8','Стяжка разгрузки проводов','',1,
        dict(mpn='стяжка',source='Спецификация, ручной монтаж; размер по месту; наличие не проверено'))
    add('Монтаж','J15.1–2, J15.5–6','Две паяные перемычки','',2,
        dict(mpn='перемычка',source='Спецификация; отрезки монтажного провода по месту, наличие не проверено'))
    return result


def markdown(data):
    lines=['## Питание и плата 1U — дополнение 9 ноября 2026','',
           'Сформировано `tools/make_bom.py` по `netlist.components` обеих схем и `mechanical/power/cables.json`. '
           'Дополнительная таблица заказа: `power-bom.csv` (количество, MPN, изготовитель, поставщик/PN, склад, цена, ссылка). '
           'Старая таблица `bom.csv` относится к прежним разделам. Снимки наличия сохранены из исходных файлов; '
           'нового чтения страниц не было. Цены в USD за указанное количество, не сумма строки. '
           '«Не проверено» и «не прочитана» означают открытый подбор, а не нулевой остаток.','',
           'Гнездо адаптера FC681473 уже учтено в `mechanical/case/bom.md`; здесь повторно не заказывать. '
           'LM337 остаётся запасным вариантом и в закупку не входит.','',
           '| Узел | Позиции | Номинал / описание | Кол-во | MPN | Производитель | Дистрибьютор | PN дистрибьютора | Склад | Цена USD / кол-во | Источник |',
           '|---|---|---|---:|---|---|---|---|---|---|---|']
    for r in data:
        mpn=f"[{r['mpn']}]({r['url']})" if r['url'] else r['mpn']
        cells=[r['board'],r['refs'],r['value'],str(r['qty']),mpn,r['maker'],r['distributor'],r['distributor_pn'],str(r['stock']),f"{r['price']} / {r['price_qty']}",r['source']]
        lines.append('| '+' | '.join(v.replace('|','/') for v in cells)+' |')
    lines+=['','### Сводка кабельных материалов','',
            '| Материал | Всего без запаса |','|---|---:|']
    counts=collections.Counter()
    for r in data:
        if r['board']=='Кабели': counts[r['mpn']]+=r['qty']
    for mpn,qty in sorted(counts.items()):lines.append(f'| {mpn} | {qty:g}'+(' м жилы' if mpn=='26 AWG' else ' шт.')+' |')
    lines+=['','Провод 26 AWG — отдельные жилы; сырые шины свить тройкой, питание ОУ парой. '
            'Для J15 нужны ещё два коротких отрезка по месту. Сумма длин — минимальная заготовка; '
            'запас на пробные обжимы и ошибки закупается отдельно.','']
    return '\n'.join(lines)


def write_csv(data,path):
    with path.open('w',newline='') as f:
        w=csv.DictWriter(f,fieldnames=COLS,lineterminator='\n');w.writeheader();w.writerows(data)
