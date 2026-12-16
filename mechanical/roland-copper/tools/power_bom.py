"""Дополнение BOM по двум netlist и кабельной карте. Новых исследований наличия нет."""
import collections
import csv
import json
from pathlib import Path
import sys

PROJECT=Path(__file__).resolve().parents[3]
sys.path.insert(0,str(PROJECT/'mechanical/power/tools'))
import netlist
from cable_geometry import tile_cables

COLS=['board','refs','value','qty','mpn','maker','distributor','distributor_pn','stock','price','price_qty','url','source']


def rows():
    parts=json.loads((PROJECT/'mechanical/power/parts.json').read_text())
    candidates=json.loads((PROJECT/'mechanical/roland-copper/candidates.json').read_text())
    result=[]
    def add(board,refs,value,key,qty=1,override=None):
        p=dict(parts.get(key,{}))
        source='mechanical/power/parts.json; ' + p.get('source', 'сохранённый снимок')
        if p.get('notes'): source += '; ' + p['notes']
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
            key=c['MPN']
            if not key and ref.startswith(('R','C')):
                matches=[k for k,p in parts.items() if
                         {'value':c['value'],'footprint':c['footprint']} in p.get('fits',[])]
                if len(matches)!=1:
                    raise ValueError(f'{board} {ref}: expected one exact value/footprint match: {matches}')
                key=matches[0]
            add(board,ref,c['value'],key)
    cables=json.loads((PROJECT/'mechanical/power/cables.json').read_text())
    for c in cables:
        for side in ('from','to'):
            if c[side+'_housing']:
                add('Кабели',c['name']+' / '+side,'Корпус Mini-PV',c[side+'_housing'])
        contacts=len(c['pairs'])*sum(bool(c[s+'_housing']) for s in ('from','to'))
        add('Кабели',c['name'],'Обжимной контакт Mini-PV','47457-000LF',contacts)
    add('Кабели','Все жгуты и перемычки J15','Провод 26 AWG, катушка 100 ft (30,5 м)','26AWG_WIRE')
    add('Внешнее питание','Адаптер','12 В, 1,5 А, плюс в центре','GST18A12-P1J')
    add('Внешнее питание','Сетевой шнур','SI-32 → C13','cord')
    add('Механика 1U','RV_VOL1, RV_PORT1','Ручки; зазор 2,0 / 0,7 мм','OEJL-50-4-7',2)
    add('Механика 1U','H1','Стойка M3, 13,0 мм','970130321')
    add('Механика 1U','H1, сторона платы','Нейлоновая шайба M3, 0,51 мм','M3 washer')
    add('Механика 1U','H1, лицевая сторона и 6 отверстий к шинам','Чёрный винт ISO 7380 M3×6','ISO 7380 M3×6',7,
        dict(source='Решение пользователя: любой магазин крепежа; MPN и наличие не проверены'))
    add('Механика 1U','H1, сторона платы','Винт M3×6','RM3X6MM 2701',1,
        dict(mpn='RM3X6MM 2701',maker='APM Hexseal',distributor='Mouser',
             distributor_pn='608-RM3X6MM2701',stock=19951,price=0.404,price_qty=25,
             url='https://www.mouser.com/ProductDetail/APM-HEXSEAL/RM3X6MM-2701',
             source='bom.md: Винты M3 × 6 мм платы и стоек; снимок 7 ноября 2026; цена @25'))
    add('Механика питания','H1–H4','Распорка 6 мм, нейлон','905-6MM',4)
    add('Механика питания','H1–H4','Шуруп 3 × 16 или винт M3 × 16 в пилотные отверстия ⌀2,5 дна','Шуруп 3 × 16 / винт M3 × 16',4,
        dict(source='Любой магазин крепежа (исключение из правила трёх магазинов, решение пользователя 29 ноября 2026), наличие не проверено. Плата 1,6 мм + распорка 6 мм + 8,4 мм в дереве дна 12 мм.',distributor='любой магазин крепежа'))
    add('Монтаж','C1/C8','Стяжка разгрузки проводов','CABLE_TIE',1)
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
    cables=json.loads((PROJECT/'mechanical/power/cables.json').read_text())
    lines+=['','### Расход провода (информация, не отдельные покупки)','',
            '| Кабель | Жилы × длина | Метры |','|---|---|---:|']
    for c in cables:
        lines.append(f"| {c['name']} | {len(c['pairs'])} × {c['length_mm']} мм | {len(c['pairs'])*c['length_mm']/1000:g} |")
    total=sum(len(c['pairs'])*c['length_mm'] for c in cables)/1000
    tile=tile_cables();tile_m=sum(len(c['pairs'])*c['length_mm'] for c in tile)/1000
    num=lambda v:f'{v:g}'.replace('.',',')
    lines+=['',f'Всего {num(total)} м без запаса; две короткие паяные перемычки J15 — из той же катушки, по месту. '
            'Сырые шины свить тройкой, питание ОУ, POWER и звук (Сигнал 4) парами. Катушка 30,5 м покрывает расход и запас.','',
            f'Кабели плитки CABLE-A и CABLE-B теперь по {tile[0]["length_mm"]} мм, а не около 70 мм, как в разделах выше: '
            f'плитка с 16 декабря 2026 стоит правее панели I/O. Нужно 16 отрезков, всего {num(tile_m)} м; при основном плоском '
            f'проводе 3801/08 — два отрезка по {tile[0]["length_mm"]} мм. Вместе с кабелями этого раздела {num(total+tile_m)} м.','',
            '1,5k и 47k: LCSC, минимум заказа 50 шт., корпус 6,5 мм в footprint 6,3 мм. '
            '10u 50YXM10MEFR5X11 и 2,2u EEU-FC1H2R2: выводы 2,0 мм на площадках 2,5 мм, развести вручную.','']
    alt=json.loads((PROJECT/'mechanical/power/parts.json').read_text())['26AWG_WIRE']['alt']
    lines += ["Провод основной: DigiKey Marketplace, сторонний продавец, не склад DigiKey (решение пользователя 9 ноября 2026).",
              f"Альтернатива со склада DigiKey: {alt['maker']} {alt['mpn']}, {alt['distributor_pn']}; катушка 100 ft, "
              f"остаток {alt['stock']}, ${alt['price']} / {alt['price_qty']}, чтение {alt['date']}. "
              "Это альтернатива, повторно не заказывать.", '']
    return '\n'.join(lines)


def write_csv(data,path):
    with path.open('w',newline='') as f:
        w=csv.DictWriter(f,fieldnames=COLS,lineterminator='\n');w.writeheader();w.writerows(data)
