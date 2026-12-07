#!/usr/bin/env python3
"""Build CSV and JSON from saved Fenno-Ugrica KK metadata, without network access."""
import argparse
import csv
import json
import re
import unicodedata
from collections import Counter
from contextlib import ExitStack
from pathlib import Path
from urllib.parse import unquote, urlsplit
from xml.etree import ElementTree as ET

from harvest import ENDPOINT, OAI, manifest, save, xml

KK = '{http://kk/1.0}'
SOURCE = 'fi-nlf-fenno-ugrica'
WORD_LIST_SET = 'com_10024_70677'
WORD_LIST_KOMI = {'col_10024_70701': 'koi', 'col_10024_70702': 'kpv'}
ALIASES = {
    'kpv': {'komisyrjääni', 'komi zyrian', 'komi zyryan', 'zyrian komi',
            'коми зырянский язык', 'коми зырянский', 'коми зырянский кыв'},
    'koi': {'komipermjakki', 'komi permyak', 'komi permjak', 'permyak komi',
            'коми пермяцкий язык', 'коми пермяцкий', 'коми пермяцкӧй кыв'},
    'kom': {'komi', 'коми', 'коми язык', 'коми кыв'},
}


def compact(value):
    return json.dumps(value, ensure_ascii=False, separators=(',', ':'))


def normalized(value):
    return ' '.join(re.sub(r'[\u2010-\u2015−-]', ' ',
                           unicodedata.normalize('NFKC', value).casefold()).split())


def split_labels(value):
    return [frag.split('=', 1)[-1] for frag in value.split('|') if frag.strip()]


def detect_languages(fields, sets):
    raw_codes = []
    evidence = []
    for field in fields:
        if field.get('element') != 'language' or not field.get('value'):
            continue
        raw = field['value']
        if field.get('qualifier') == 'iso':
            raw_codes.append(raw)
        for label in split_labels(raw):
            label = normalized(label)
            for code, aliases in ALIASES.items():
                expected = {code, *aliases}
                if code == 'kom':
                    expected.add('kv')
                if label in expected:
                    evidence.append({'code': code, 'source': 'dc.language', 'value': raw,
                                     'qualifier': field.get('qualifier')})
    for name in sets:
        if name in WORD_LIST_KOMI:
            evidence.append({'code': WORD_LIST_KOMI[name], 'source': 'word_list_set', 'value': name})
    return raw_codes, sorted({entry['code'] for entry in evidence}), evidence


def file_info(element, record_key, index, word_list):
    raw = dict(element.attrib)
    filename = raw.get('name') or raw.get('originalName') or unquote(urlsplit(raw.get('href', '')).path)
    extension = Path(filename).suffix.lower().lstrip('.')
    desc = raw.get('description', '').casefold()
    bundle = raw.get('bundle', '').upper()
    roles = []
    if word_list or re.search(r'\bword\s*list\b|\bsanalista', desc):
        if bundle not in {'LICENSE', 'THUMBNAIL'}:
            roles.append('word_list')
    if extension == 'zip' and re.search(r'\b(?:txt|alto|hocr|ocr|full[ -]text)\b', desc):
        roles.append('ocr_package_declared')
    if extension in {'txt', 'text', 'epub'} and bundle not in {'LICENSE', 'THUMBNAIL'} and 'word_list' not in roles:
        roles.append('text_file_listed')
    if bundle == 'TEXT' or extension in {'alto', 'hocr'} or re.search(r'\b(?:ocr|alto|hocr)\b', desc):
        roles.append('ocr_or_extracted_text_listed')
    if extension == 'pdf':
        roles.append('pdf_text_layer_unknown')
    return {'record_key': record_key, 'file_key': f'{record_key}#file:{raw.get("sequence") or index}',
            'filename': filename, 'extension': extension, 'url': raw.get('href'),
            'mime_type': raw.get('type'), 'size_bytes': int(raw['size']) if raw.get('size', '').isdigit() else None,
            'roles': roles, 'source_attributes': raw}


def record_data(record, page_info, ordinal):
    header = record.find(OAI + 'header')
    native_id = header.findtext(OAI + 'identifier')
    key = f'{SOURCE}:{native_id}'
    sets = [item.text for item in header.findall(OAI + 'setSpec')]
    metadata = record.find(f'{OAI}metadata/{KK}metadata')
    status = header.get('status', 'active')
    if metadata is None and status != 'deleted':
        raise ValueError(f'Active record without KK payload: {native_id}')
    meta = [] if metadata is None else list(metadata)
    fields = [dict(e.attrib) for e in meta if e.tag == KK + 'field']
    handles = [e.get('value') for e in meta if e.tag == KK + 'identifier' and e.get('type') == 'handle']
    links = [e.get('href') for e in meta if e.tag == KK + 'link']
    word_list = WORD_LIST_SET in sets or any(name in WORD_LIST_KOMI for name in sets)
    files = [file_info(e, key, i, word_list) for i, e in enumerate(meta, 1) if e.tag == KK + 'file']
    file_keys = Counter(f['file_key'] for f in files)
    for i, f in enumerate(files, 1):
        if file_keys[f['file_key']] > 1:
            f['file_key'] += f':{i}'
    raw_codes, komi_codes, evidence = detect_languages(fields, sets)
    titles = [f for f in fields if f.get('element') == 'title']
    title = next((f.get('value') for f in titles if not f.get('qualifier') and f.get('value')), None)
    rights = [f for f in fields if f.get('element') == 'rights' or 'license' in (f.get('element') or '')]
    ids = [{'scheme': 'oai', 'value': native_id}]
    ids.extend({'scheme': 'handle', 'value': v} for v in handles if v)
    ids.extend({'scheme': f.get('qualifier') or 'dc.identifier', 'value': f.get('value')}
               for f in fields if f.get('element') == 'identifier')
    return {'schema_version': '1.0', 'source_id': SOURCE, 'record_key': key, 'native_id': native_id,
            'oai_datestamp': header.findtext(OAI + 'datestamp'), 'status': status,
            'set_specs': sets, 'handle': next((v for v in handles if v), None),
            'record_url': next((v for v in links if v), None), 'identifiers': ids,
            'title': title, 'titles': titles,
            'contributors': [f for f in fields if f.get('element') in {'contributor', 'creator'}],
            'dates_issued': [f.get('value') for f in fields if f.get('element') == 'date' and f.get('qualifier') == 'issued'],
            'resource_types': [f.get('value') for f in fields if f.get('element') == 'type'],
            'language_codes_raw': raw_codes,
            'language_fields': [f for f in fields if f.get('element') == 'language'],
            'komi_codes': komi_codes, 'komi_evidence': evidence, 'rights_fields': rights,
            'bibliographic_fields': fields,
            'files': files, 'word_list_record': word_list,
            'provenance': {'endpoint': ENDPOINT, 'metadata_prefix': 'kk', 'raw_page': page_info['path'],
                           'ordinal_1_based': ordinal, 'response_date': page_info['response_date'],
                           'page_sha256': page_info['sha256']}}


class Export:
    def __init__(self, stack, output, name, columns):
        self.first = True
        self.json = stack.enter_context((output / f'{name}.json').open('w', encoding='utf-8', newline='\n'))
        self.json.write('[\n')
        stack.callback(self.finish)
        file = stack.enter_context((output / f'{name}.csv').open('w', encoding='utf-8-sig', newline=''))
        self.csv = csv.DictWriter(file, fieldnames=columns, extrasaction='ignore')
        self.csv.writeheader()

    def write(self, entry):
        if not self.first:
            self.json.write(',\n')
        self.json.write(compact(entry))
        self.first = False
        self.csv.writerow({k: compact(v) if isinstance(v, (list, dict, bool)) else v for k, v in entry.items()})

    def finish(self):
        self.json.write('\n]\n')


def build(raw, output, allow_partial):
    snap = manifest(raw)
    if not snap['records']['complete'] and not allow_partial:
        raise ValueError('Incomplete KK harvest. Use --allow-partial for preview exports.')
    external = json.loads(Path(__file__).with_name('komi_external_links.json').read_text(encoding='utf-8'))
    ext_by_handle = {}
    for entry in external['rows']:
        path = entry['plain_text_repository_path']
        entry['text_url'] = f'https://github.com/langdoc/kpv-lit/blob/master/{path}' if path else None
        ext_by_handle.setdefault(entry['handle'], []).append(entry)
    output.mkdir(parents=True, exist_ok=True)
    counts, codes, formats, bundles, file_roles = (Counter() for _ in range(5))
    cols = ('source_id record_key native_id status oai_datestamp handle record_url title titles contributors '
            'dates_issued resource_types language_codes_raw language_fields komi_codes komi_evidence rights_fields identifiers '
            'set_specs word_list_record external_texts file_count file_formats provenance').split()
    file_cols = 'record_key file_key filename extension url mime_type size_bytes roles source_attributes'.split()
    with ExitStack() as stack:
        groups = {name: Export(stack, output, name, cols) for name in
                  ('records', 'komi_zyrian', 'komi_permyak', 'komi_unspecified', 'word_lists')}
        files = Export(stack, output, 'files', file_cols)
        text_files = Export(stack, output, 'text_and_ocr_files', file_cols)
        sets = Export(stack, output, 'sets', 'set_spec set_name set_description_xml'.split())
        ext = Export(stack, output, 'komi_external_texts', list(external['rows'][0]))
        for value in external['rows']:
            ext.write(value)
        for info in snap['sets']['pages']:
            for item in xml((raw / info['path']).read_bytes()).findall(f'{OAI}ListSets/{OAI}set'):
                description = item.find(OAI + 'setDescription')
                sets.write({'set_spec': item.findtext(OAI + 'setSpec'), 'set_name': item.findtext(OAI + 'setName'),
                            'set_description_xml': ET.tostring(description, encoding='unicode') if description is not None else None})
        for info in snap['records']['pages']:
            for i, item in enumerate(xml((raw / info['path']).read_bytes()).findall(f'{OAI}ListRecords/{OAI}record'), 1):
                r = record_data(item, info, i)
                r['file_count'] = len(r['files'])
                r['file_formats'] = sorted({f['extension'] for f in r['files'] if f['extension']})
                r['external_texts'] = ext_by_handle.get(r['handle'], [])
                counts[r['status']] += 1
                counts['records_linked_to_external_txt'] += any(e['plain_text_repository_path'] for e in r['external_texts'])
                groups['records'].write(r)
                if r['word_list_record']:
                    groups['word_lists'].write(r)
                    counts['word_list_records'] += 1
                for code, group in [('kpv', 'komi_zyrian'), ('koi', 'komi_permyak'), ('kom', 'komi_unspecified')]:
                    if code in r['komi_codes'] and (code != 'kom' or not {'kpv', 'koi'} & set(r['komi_codes'])):
                        groups[group].write(r)
                        counts[group] += 1
                codes.update({x.strip().lower() for value in r['language_codes_raw'] for x in split_labels(value) if x.strip()})
                for f in r['files']:
                    files.write(f)
                    formats[f['extension'] or '(none)'] += 1
                    bundles[f['source_attributes'].get('bundle', '(none)')] += 1
                    file_roles.update(f['roles'])
                    counts['files'] += 1
                    if any(role != 'pdf_text_layer_unknown' for role in f['roles']):
                        text_files.write(f)
    result = {'schema_version': '1.0', 'snapshot_complete': snap['records']['complete'],
              'records': snap['records']['count'], 'server_reported_records': snap['records']['reported_size'],
              'sets': snap['sets']['count'], 'sets_complete': snap['sets']['complete'],
              'counts': {key: counts[key] for key in ('active', 'deleted', 'files', 'word_list_records',
                                                      'komi_zyrian', 'komi_permyak', 'komi_unspecified',
                                                      'records_linked_to_external_txt')},
              'source_language_code_frequency': dict(codes.most_common()),
              'file_extensions': dict(formats.most_common()), 'file_bundles': dict(bundles.most_common()),
              'file_role_frequency': dict(file_roles.most_common()),
              'external_table_rows': len(external['rows']),
              'external_rows_with_txt': sum(bool(x['plain_text_repository_path']) for x in external['rows']),
              'external_handles_with_txt': len({x['handle'] for x in external['rows'] if x['plain_text_repository_path']})}
    for name, data in [('stats', result), ('manifest', snap)]:
        save(output / f'{name}.json', (json.dumps(data, ensure_ascii=False, indent=2) + '\n').encode())
    print(f'Exported {result["records"]} records. Complete: {result["snapshot_complete"]}')


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--raw', type=Path, default=Path('raw'))
    parser.add_argument('--out', type=Path, default=Path('catalog'))
    parser.add_argument('--allow-partial', action='store_true')
    options = parser.parse_args()
    build(options.raw, options.out, options.allow_partial)
