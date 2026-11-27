"""Inspect Cloze APKG and package reviewed MCQs using the bundled Anki note type.

Usage: inspect SOURCE.apkg MANIFEST.json
       build SOURCE.apkg MANIFEST.json MCQS.json OUTPUT.apkg
No third-party Python packages are required.
"""
import hashlib
import html
import json
import re
import sqlite3
import sys
import tempfile
import time
import zipfile
from pathlib import Path

HERE = Path(__file__).resolve().parent.parent
MODEL_PATH = HERE / 'assets' / 'mcq-model.json'
CLOZE = re.compile(r'\{\{c(\d+)::(.*?)(?:::.*?)?\}\}', re.S | re.I)
FIELDS = ['Question', 'Option A', 'Option B', 'Option C', 'Option D', 'Correct',
          'Back Extra', 'Glosario', 'Archivo', 'Pagina', 'Fecha', 'Creator']


def open_package(path, work):
    archive = zipfile.ZipFile(path)
    dbname = 'collection.anki21' if 'collection.anki21' in archive.namelist() else 'collection.anki2'
    dbpath = work / dbname
    dbpath.write_bytes(archive.read(dbname))
    db = sqlite3.connect(dbpath)
    db.row_factory = sqlite3.Row
    return archive, db, dbname, dbpath


def clean(text):
    return html.unescape(re.sub(r'<[^>]*>', '', text)).strip()


def inspect(source):
    with tempfile.TemporaryDirectory() as td:
        archive, db, _, _ = open_package(source, Path(td))
        col = db.execute('select models,decks from col').fetchone()
        models = json.loads(col['models'])
        decks = json.loads(col['decks'])
        notes, warnings = [], []
        for note in db.execute('select * from notes'):
            model = models.get(str(note['mid']))
            if not model or model.get('type') != 1 or not any(f['name'] == 'Text' for f in model['flds']):
                continue
            fields = dict(zip((f['name'] for f in model['flds']), note['flds'].split('\x1f')))
            matches = list(CLOZE.finditer(fields['Text']))
            cards = {r['ord']: dict(r) for r in db.execute('select * from cards where nid=?', (note['id'],))}
            segments = []
            for index, match in enumerate(matches):
                ord_ = int(match.group(1)) - 1
                if ord_ < 0 or ord_ not in cards:
                    warnings.append(f"Nota {note['id']}: c{ord_+1} sem cartão correspondente")
                    continue
                segments.append({'source_ord': ord_, 'segment_index': index,
                                 'answer': clean(match.group(2)), 'cloze': match.group(0)})
            notes.append({'source_nid': note['id'], 'text': fields['Text'],
                          'image_html': fields.get('Imagem', ''), 'extra': fields.get('Extra', ''),
                          'glosario': fields.get('Glosario', ''),
                          'archivo': fields.get('Archivo', ''), 'pagina': fields.get('Pagina', ''),
                          'fecha': fields.get('Fecha', ''), 'creator': fields.get('Creator', ''),
                          'tags': note['tags'].split(), 'segments': segments,
                          'cards': {str(ord_): {'suspended': r['queue'] == -1,
                                                'flags': r['flags'],
                                                'deck': decks[str(r['did'])]['name']}
                                    for ord_, r in cards.items()}})
        result = {'source': Path(source).name, 'notes': notes, 'warnings': warnings,
                  'cloze_segments': sum(len(n['segments']) for n in notes),
                  'media_count': len(json.loads(archive.read('media'))) if 'media' in archive.namelist() else 0}
        db.close(); archive.close()
        return result


def build(source, manifest, records, output):
    if Path(source).resolve() == Path(output).resolve():
        raise ValueError('A saída deve ser diferente do pacote original')
    expected = {(n['source_nid'], s['source_ord'], s['segment_index'])
                for n in manifest['notes'] for s in n['segments']}
    if manifest['warnings'] or not expected:
        raise ValueError('Entrada incompleta ou sem Clozes: ' + '; '.join(manifest['warnings']))
    by_note = {n['source_nid']: n for n in manifest['notes']}
    seen = set()
    model = json.loads(MODEL_PATH.read_text(encoding='utf-8'))
    if [f['name'] for f in model['flds']] != FIELDS:
        raise ValueError('O modelo MCQ não possui os 12 campos esperados')
    for row in records:
        key = (row['source_nid'], row['source_ord'], row['segment_index'])
        if key not in expected:
            raise ValueError(f'Origem inexistente: {key}')
        seen.add(key)
        opts = row['options']
        if len(opts) != 4 or not all(isinstance(x, str) and clean(x) for x in opts):
            raise ValueError(f'Quatro opções não vazias exigidas: {key}')
        if len({clean(x).casefold() for x in opts}) != 4 or row['correct'] not in 'ABCD' or len(row['correct']) != 1:
            raise ValueError(f'Chave/opções inválidas: {key}')
        if not clean(row['question']) or not clean(row['back_extra']):
            raise ValueError(f'Pergunta ou explicação vazia: {key}')
        if any(token in value for value in [row['question'], *opts, row['back_extra']] for token in ('`', '${', '</script>')):
            raise ValueError(f'HTML incompatível com o template MCQ: {key}')
    if seen != expected:
        raise ValueError(f'Faltam {len(expected-seen)} ocorrências Cloze: {sorted(expected-seen)}')

    with tempfile.TemporaryDirectory() as td:
        archive, db, dbname, dbpath = open_package(source, Path(td))
        col = db.execute('select models,decks from col').fetchone()
        models = json.loads(col['models'])
        decks = json.loads(col['decks'])
        mid = str(model['id'])
        if mid in models and models[mid]['name'] != model['name']:
            raise ValueError('Conflito de ID de modelo Anki')
        models[mid] = model
        now = int(time.time())
        used_ids = {r[0] for r in db.execute('select id from notes union select id from cards')}
        next_id = max(int(time.time()*1000), max(used_ids, default=0)+1)
        def unique_id():
            nonlocal next_id
            next_id += 1
            return next_id
        original_cards = {(r['nid'], r['ord']): dict(r) for r in db.execute('select * from cards')}
        db.execute('delete from revlog')
        db.execute('delete from graves')
        db.execute('delete from cards')
        db.execute('delete from notes')
        created_decks = {}
        for number, row in enumerate(records, 1):
            n = by_note[row['source_nid']]
            c = original_cards[(row['source_nid'], row['source_ord'])]
            deck_name = n['cards'][str(row['source_ord'])]['deck'] + '::MCQ'
            if deck_name not in created_decks:
                existing = next((int(d['id']) for d in decks.values() if d['name'] == deck_name), None)
                did = existing or unique_id()
                if not existing:
                    parent = json.loads(json.dumps(decks[str(c['did'])]))
                    parent.update({'id': did, 'name': deck_name, 'mod': now, 'usn': -1})
                    decks[str(did)] = parent
                created_decks[deck_name] = did
            nid, cid = unique_id(), unique_id()
            images = n['image_html'].strip()
            explanation = row['back_extra'].strip()
            back = (images + '<br><br>' if images else '') + explanation
            values = [row['question'], *row['options'], row['correct'], back,
                      row.get('glosario') or n['glosario'], n['archivo'], n['pagina'], n['fecha'], n['creator']]
            joined = '\x1f'.join(values)
            sfld = clean(values[0])
            csum = int(hashlib.sha1(sfld.encode('utf-8')).hexdigest()[:8], 16)
            guid = hashlib.sha256(f"{row['source_nid']}:{row['source_ord']}:{row['segment_index']}:{number}:MCQv2".encode()).hexdigest()[:12]
            tags = ' ' + ' '.join(n['tags']) + ' ' if n['tags'] else ' '
            db.execute('insert into notes values (?,?,?,?,?,?,?,?,?,?,?)',
                       (nid, guid, model['id'], now, -1, tags, joined, sfld, csum, 0, ''))
            db.execute('insert into cards values (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)',
                       (cid, nid, created_decks[deck_name], 0, now, -1, 0,
                        -1 if c['queue'] == -1 else 0, number, 0, 0, 0, 0, 0, 0, 0,
                        c['flags'], ''))
        db.execute('update col set models=?,decks=?,mod=?,scm=?',
                   (json.dumps(models, ensure_ascii=False), json.dumps(decks, ensure_ascii=False), now, now))
        db.commit()
        if db.execute('pragma integrity_check').fetchone()[0] != 'ok':
            raise ValueError('Falha de integridade SQLite')
        checks = db.execute('select count(*),sum(queue=-1),sum((flags & 7)=1) from cards').fetchone()
        db.close()
        output = Path(output)
        output.parent.mkdir(parents=True, exist_ok=True)
        with zipfile.ZipFile(output, 'w', zipfile.ZIP_DEFLATED) as dst:
            for entry in archive.infolist():
                dst.writestr(entry, dbpath.read_bytes() if entry.filename == dbname else archive.read(entry.filename))
            if dbname == 'collection.anki2' and 'collection.anki21' not in archive.namelist():
                pass
        archive.close()
        with zipfile.ZipFile(output) as verify:
            if verify.testzip() is not None:
                raise ValueError('Falha de integridade ZIP')
        return {'output': str(output.resolve()), 'mcq_count': checks[0],
                'suspended': checks[1] or 0, 'red_flags': checks[2] or 0,
                'subdecks': list(created_decks)}


def main(argv):
    if len(argv) == 4 and argv[1] == 'inspect':
        data = inspect(argv[2])
        Path(argv[3]).write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding='utf-8')
        review = dict(data)
        review['notes'] = [{**n, 'image_html': None, 'has_image': bool(n['image_html'])} for n in data['notes']]
        review_path = str(Path(argv[3]).with_suffix('.review.json'))
        Path(review_path).write_text(json.dumps(review, ensure_ascii=False, indent=2), encoding='utf-8')
        print(json.dumps({'manifest': argv[3], 'review': review_path, 'notes': len(data['notes']),
                          'cloze_segments': data['cloze_segments'], 'warnings': data['warnings']}, ensure_ascii=False))
    elif len(argv) == 6 and argv[1] == 'build':
        data = json.loads(Path(argv[3]).read_text(encoding='utf-8'))
        rows = json.loads(Path(argv[4]).read_text(encoding='utf-8'))
        print(json.dumps(build(argv[2], data, rows, argv[5]), ensure_ascii=False))
    else:
        raise SystemExit(__doc__)


if __name__ == '__main__':
    main(sys.argv)
