#!/usr/bin/env python3
"""Harvest public Fenno-Ugrica OAI metadata. Python 3.10+, standard library."""
import argparse
import gzip
import hashlib
import json
import sys
import time
from datetime import datetime, timezone
from email.utils import parsedate_to_datetime
from pathlib import Path
from urllib.error import HTTPError, URLError
from urllib.parse import urlencode
from urllib.request import Request, urlopen
from xml.etree import ElementTree as ET

ENDPOINT = 'https://fennougrica.kansalliskirjasto.fi/oai/request'
OAI = '{http://www.openarchives.org/OAI/2.0/}'


def xml(data):
    root = ET.fromstring(data)
    if root.tag != OAI + 'OAI-PMH':
        raise ValueError(f'Unexpected XML root {root.tag!r}')
    return root


def get(params, delay, attempts=4):
    url = ENDPOINT + '?' + urlencode(params)
    req = Request(url, headers={'User-Agent': 'Fenno-Ugrica-metadata-inventory/1.0',
                               'Accept': 'application/xml, text/xml', 'Accept-Encoding': 'gzip'})
    for attempt in range(attempts):
        time.sleep(delay)
        try:
            with urlopen(req, timeout=45) as response:
                if response.geturl().split('?')[0] != ENDPOINT:
                    raise ValueError(f'Unexpected redirect to {response.geturl()}')
                data = response.read()
                if response.headers.get('Content-Encoding') == 'gzip':
                    data = gzip.decompress(data)
            xml(data)
            return data
        except (HTTPError, URLError, TimeoutError) as error:
            if isinstance(error, HTTPError) and error.code not in {429, 500, 502, 503, 504}:
                raise
            if attempt + 1 == attempts:
                raise
            wait = 2 ** (attempt + 1)
            value = error.headers.get('Retry-After') if isinstance(error, HTTPError) else None
            if value:
                try:
                    wait = max(wait, int(value))
                except ValueError:
                    date = parsedate_to_datetime(value)
                    wait = max(wait, (date - datetime.now(timezone.utc)).total_seconds())
            print(f'{error} — retry in {wait:.0f}s', file=sys.stderr, flush=True)
            time.sleep(wait)


def save(path, data):
    stage = path.with_suffix(path.suffix + '.tmp')
    stage.write_bytes(data)
    stage.replace(path)


def page(path, params, delay, offline):
    if path.exists():
        data = path.read_bytes()
    elif offline:
        return None
    else:
        data = get(params, delay)
        root = xml(data)
        error = root.find(OAI + 'error')
        if error is not None and error.get('code') not in {'noRecordsMatch', 'noSetHierarchy'}:
            save(path.with_suffix('.error.xml'), data)
            raise ValueError(f'{params}: {error.get("code")}: {error.text}')
        save(path, data)
    root = xml(data)
    request = root.find(OAI + 'request')
    if request is None or request.attrib != params:
        raise ValueError(f'Request mismatch in {path.name}: expected {params}, found '
                         f'{None if request is None else request.attrib}')
    return {'path': path.name, 'sha256': hashlib.sha256(data).hexdigest(), 'size_bytes': len(data),
            'response_date': root.findtext(OAI + 'responseDate'), 'request': params}, root


def sequence(raw, name, verb, delay=0, offline=True):
    params = {'verb': verb}
    result = {'pages': [], 'complete': False, 'count': 0, 'reported_size': None}
    if verb == 'ListRecords':
        params['metadataPrefix'] = 'kk'
    tag = 'record' if verb == 'ListRecords' else 'set'
    seen, tokens = set(), set()
    index = 1
    while True:
        found = page(raw / f'{name}-{index:04d}.xml', params, delay, offline)
        if found is None:
            break
        info, root = found
        error = root.find(OAI + 'error')
        if error is not None:
            if index != 1 or error.get('code') not in {'noRecordsMatch', 'noSetHierarchy'}:
                raise ValueError(f'{info["path"]}: {error.attrib} {error.text}')
            result['pages'].append(info)
            result['complete'] = True
            break
        values = root.findall(f'{OAI}{verb}/{OAI}{tag}')
        id_path = f'{OAI}header/{OAI}identifier' if tag == 'record' else OAI + 'setSpec'
        for value in values:
            identity = value.findtext(id_path)
            if not identity or identity in seen:
                raise ValueError(f'Missing or repeated identifier {identity!r} in {info["path"]}')
            seen.add(identity)
        info['count'] = len(values)
        result['pages'].append(info)
        token = root.find(f'{OAI}{verb}/{OAI}resumptionToken')
        if token is not None and token.get('completeListSize') is not None:
            total = int(token.get('completeListSize'))
            if result['reported_size'] not in (None, total):
                raise ValueError(f'Server total changed in {info["path"]}')
            result['reported_size'] = total
        if token is not None and token.attrib:
            info['token_attributes'] = dict(token.attrib)
        info['next_resumption_token'] = token.text if token is not None else None
        result['count'] += len(values)
        if not offline:
            print(f'{info["path"]}: {result["count"]} / {result["reported_size"]}', flush=True)
        if token is None or not token.text:
            if result['reported_size'] not in (None, result['count']):
                raise ValueError(f'Expected {result["reported_size"]}, got {result["count"]}')
            result['complete'] = True
            break
        if token.text in tokens:
            raise ValueError(f'Repeated resumptionToken in {info["path"]}')
        tokens.add(token.text)
        params = {'verb': verb, 'resumptionToken': token.text}
        index += 1
    return result


def manifest(raw, delay=0.35, offline=True):
    control = []
    for name, verb in [('identify', 'Identify'), ('formats', 'ListMetadataFormats')]:
        entry = page(raw / f'{name}.xml', {'verb': verb}, delay, offline)
        if entry is not None:
            control.append(entry[0])
    return {'schema_version': '1.0', 'source_id': 'fi-nlf-fenno-ugrica',
            'endpoint': ENDPOINT, 'metadata_prefix': 'kk', 'control': control,
            'sets': sequence(raw, 'sets', 'ListSets', delay, offline),
            'records': sequence(raw, 'kk', 'ListRecords', delay, offline)}


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--raw', type=Path, default=Path('raw'))
    parser.add_argument('--delay', type=float, default=0.35)
    parser.add_argument('--offline', action='store_true', help='Validate the saved chain without requests.')
    parser.add_argument('--probe', action='store_true', help='Make one fresh Identify request.')
    args = parser.parse_args()
    if args.delay < 0:
        parser.error('--delay must be nonnegative')
    if args.probe:
        try:
            root = xml(get({'verb': 'Identify'}, 0, attempts=1))
        except (HTTPError, URLError, TimeoutError, ValueError, ET.ParseError) as error:
            raise SystemExit(f'Identify failed: {error}') from None
        name = root.findtext(f'{OAI}Identify/{OAI}repositoryName')
        if not name:
            raise SystemExit('Identify did not return repositoryName.')
        print(f'OK: {name} | {root.findtext(OAI + "responseDate")}')
        sys.exit(0)
    args.raw.mkdir(parents=True, exist_ok=True)
    result = manifest(args.raw, args.delay, args.offline)
    save(args.raw.parent / 'manifest.json', (json.dumps(result, ensure_ascii=False, indent=2) + '\n').encode())
    print(f'KK: {result["records"]["count"]}; complete: {result["records"]["complete"]}')
