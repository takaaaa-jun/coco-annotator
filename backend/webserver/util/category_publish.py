"""Installed as webserver/util/category_publish.py on the COCO backend."""
import uuid

from .category_review import validate_catalog
from .category_sync import fingerprint, validate_blueprint, whitespace_name


def plan(db, data):
    sources, targets = validate_blueprint(data)
    dataset = db.dataset_model.find_one({'_id': data['datasetId'], 'deleted': {'$ne': True}})
    if not dataset or dataset['name'] != data['datasetName']:
        raise ValueError('データセットIDまたは名称が一致しません。')
    old = dataset.get('category_review_catalog') or {}
    if old.get('managedTaxonomy') != data['taxonomy'] or old.get('datasetId') != dataset['_id']:
        raise ValueError('既存の管理対象カタログが必要です。')
    validate_catalog(old)
    previous = {row['managedKey']: row for row in old['targetCategories']}
    if (not set(previous).issubset(targets) or len(previous) != len(old['targetCategories'])
            or set(dataset['categories']) != {row['id'] for row in previous.values()}):
        raise ValueError('有効カテゴリの削除または管理キーの不一致を検出しました。')
    if db.image_model.find_one({'dataset_id': dataset['_id'], 'deleted': {'$ne': True},
                                '$or': [{'annotating.0': {'$exists': True}},
                                        {'category_review_lock': {'$exists': True}}]}):
        raise ValueError('COCOの編集画面を閉じ、保存完了後に再確認してください。')
    changes, updates, missing, ids = [], [], [], {}
    for key, row in targets.items():
        parent = targets.get(row.get('parentKey'), {}).get('name', '')
        marker = dict(taxonomy=data['taxonomy'], key=key, description=row['description'],
                      parentKey=row.get('parentKey'), parentName=parent)
        found = list(db.category_model.find({'metadata.check_annotator.taxonomy': data['taxonomy'],
                                             'metadata.check_annotator.key': key}))
        if key not in previous:
            if found:
                raise ValueError('未登録の管理キーがCOCOで使用中です。' + key)
            if db.category_model.find_one({'name': row['name'], 'creator': 'system',
                                           'metadata.check_annotator.taxonomy': {'$ne': data['taxonomy']}}):
                raise ValueError('同名の管理対象外カテゴリがあります。' + row['name'])
            missing.append((row['name'], marker))
            changes.append(['追加', key, '', row['name'] + ' ' + row['description']])
            continue
        if (len(found) != 1 or found[0].get('deleted') or found[0]['_id'] != previous[key]['id']
                or found[0]['name'] != previous[key]['name']):
            raise ValueError('COCOの管理ID・名称を照合できません。' + key)
        doc = found[0]
        ids[key] = doc['_id']
        before = doc['metadata']['check_annotator']
        if before.get('parentKey') != marker['parentKey']:
            raise ValueError('親の管理キーが異なります。' + key)
        fields = [('名称', doc['name'], row['name']), ('説明', before.get('description', ''), row['description']),
                  ('親名称', doc.get('supercategory', ''), parent)]
        if any(a != b for _, a, b in fields):
            if db.dataset_model.find_one({'_id': {'$ne': dataset['_id']}, 'deleted': {'$ne': True},
                                          'categories': doc['_id']}):
                raise ValueError('他データセットと共有中のカテゴリです。' + doc['name'])
            changes.extend([label, key, a, b] for label, a, b in fields if a != b)
            updates.append((doc, {'name': row['name'], 'supercategory': parent,
                                  'metadata.check_annotator': dict(before, **marker)}))
    links = {r['sourceExternalId']: r.get('candidateTargetKeys', [r['targetKey']]) for r in data['mappings']}
    old_links = {r['sourceCategoryId']: r.get('candidateTargetCategoryIds', [r['targetCategoryId']])
                 for r in old['mappings']}
    names = {r['id']: r['name'] for r in previous.values()}
    resolved, seen = [], set()
    for source in old['sourceCategories']:
        sid = source['id']
        external = source.get('externalIds', [])
        if (not external or not db.category_model.find_one({'_id': sid, 'name': source['name'], 'deleted': {'$ne': True}})
                or any(i not in sources or i in seen or whitespace_name(sources[i]['name']) != whitespace_name(source['name'])
                       for i in external)):
            raise ValueError('元カテゴリのID・名称を照合できません。' + source['name'])
        seen.update(external)
        keys = list(dict.fromkeys(key for i in external for key in links.get(i, [])))
        if keys and (not set(keys).issubset(targets) or any(i not in links for i in external)):
            raise ValueError('統合元の全カテゴリに候補を設定してください。' + source['name'])
        if keys:
            resolved.append((sid, keys))
        prior = old_links.get(sid, [])
        if prior != [ids.get(key) for key in keys]:
            changes.append(['対応', ', '.join(map(str, external)) + ' ' + source['name'],
                            ' / '.join(names[i] for i in prior), ' / '.join(targets[k]['name'] for k in keys)])
    if seen != set(sources):
        raise ValueError('元カテゴリの集合が異なります。')
    if not changes and old['version'] != data['version']:
        changes.append(['対応表の版', dataset['name'], old['version'], data['version']])
    check = fingerprint([old, data['version'], changes, dataset.get('category_review_taxonomy_revision')])
    return dict(changes=changes, confirmation=check, old=old, dataset=dataset,
                ids=ids, missing=missing, updates=updates, resolved=resolved)


def run(db, data, confirmation, create):
    if not confirmation:
        report = plan(db, data)
        if 'category_sync_lock' in report['dataset']:
            raise ValueError('同期中です。')
        return {key: report[key] for key in ('changes', 'confirmation')}
    token = uuid.uuid4().hex
    selector = {'_id': data['datasetId'], 'category_sync_lock': {'$exists': False}}
    if not db.dataset_model.update_one(selector, {'$set': {'category_sync_lock': token}}).modified_count:
        raise ValueError('他の同期処理が実行中です。')
    lock = {'_id': data['datasetId'], 'category_sync_lock': token}
    undo = []
    release = True
    try:
        p = plan(db, data)
        if confirmation != p['confirmation'] or not p['changes']:
            raise ValueError('差分が変わりました。再確認してください。')
        ids = p['ids']
        for name, marker in p['missing']:
            identifier = create(name, marker)
            ids[marker['key']] = identifier
            undo.append(({'_id': identifier, 'metadata.check_annotator': marker}, None))
        for doc, fields in p['updates']:
            before = {'name': doc['name'], 'supercategory': doc.get('supercategory', ''),
                      'metadata.check_annotator': doc['metadata']['check_annotator']}
            if not db.category_model.update_one(doc, {'$set': fields}).modified_count:
                raise ValueError('カテゴリが変更されました。')
            undo.append((dict(fields, _id=doc['_id']), before))
        by_key = {t['key']: t['name'] for t in data['targetCategories']}
        past = {t['managedKey']: t for t in p['old']['targetCategories']}
        targets = []
        for row in data['targetCategories']:
            key = row['key']
            targets.append(dict(id=ids[key], name=row['name'], managedKey=key,
                                aliases=past.get(key, {}).get('aliases', []),
                                parentName=by_key.get(row.get('parentKey'), ''), description=row['description']))
        catalog = dict(p['old'], version=data['version'], targetCategories=targets,
                       mappings=[dict(sourceCategoryId=sid, targetCategoryId=ids[keys[0]],
                          candidateTargetCategoryIds=[ids[k] for k in keys], requiresChoice=len(keys) > 1)
                     for sid, keys in p['resolved']])
        validate_catalog(catalog)
        match = dict(lock, category_review_catalog=p['old'], categories=p['dataset']['categories'])
        fields = {'categories': sorted(ids.values()), 'category_review_catalog': catalog,
                  'category_review_taxonomy_revision': fingerprint(catalog)}
        release = False  # An ambiguous network error during activation needs manual inspection.
        result = db.dataset_model.update_one(match, {'$set': fields})
        release = True
        if result.matched_count != 1:
            raise ValueError('データセットが変更されました。')
        return {'applied': True, 'version': data['version']}
    except Exception:
        if release:
            release = False
            for match, before in reversed(undo):
                count = (db.category_model.delete_one(match).deleted_count if before is None else
                         db.category_model.update_one(match, {'$set': before}).matched_count)
                if count != 1:
                    raise RuntimeError('Category rollback needs manual inspection')
            release = True
        raise
    finally:
        if release:
            db.dataset_model.update_one(lock, {'$unset': {'category_sync_lock': ''}})
