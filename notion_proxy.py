from flask import Flask, jsonify, request, send_file, send_from_directory
import requests
import json
import os

app = Flask(__name__)

CONFIG_FILE = 'finanzas_config.json'
config = {
    'db_id':          '2d61aeabc42c81dfbc9ff2fc8223be53',
    'db_gastos_cat':  '2d61aeabc42c8136bb69e8639fb01642',
    'db_ingreso_cat': '2db1aeabc42c8033a009ee5de9b4d707',
    'db_cuentas':     '2d61aeabc42c81628107d015d4bb989d',
    'db_deudas':      '2d61aeabc42c8187a7defafccbdaa155',
    'db_pagos_hermana': '36b1aeabc42c8056b887fbaa7ebc8a55',
}

if os.path.exists(CONFIG_FILE):
    with open(CONFIG_FILE) as f:
        config.update(json.load(f))


def get_api_key():
    return os.getenv('NOTION_API_KEY', '').strip() or config.get('api_key', '').strip()


def notion_is_configured():
    return bool(get_api_key())

NOTION_VERSION = '2022-06-28'
BASE_URL = 'https://api.notion.com/v1'


def notion_headers():
    api_key = get_api_key()
    return {
        'Authorization': f'Bearer {api_key}',
        'Notion-Version': NOTION_VERSION,
        'Content-Type': 'application/json'
    }


@app.after_request
def add_cors(response):
    response.headers['Access-Control-Allow-Origin'] = '*'
    response.headers['Access-Control-Allow-Headers'] = 'Content-Type'
    response.headers['Access-Control-Allow-Methods'] = 'GET, POST, OPTIONS'
    return response


@app.route('/')
def index():
    return send_file('dashboard.html')


@app.route('/node_modules/<path:filename>')
def node_modules_files(filename):
    return send_from_directory('node_modules', filename)


@app.route('/api/config', methods=['GET', 'POST', 'OPTIONS'])
def api_config():
    if request.method == 'OPTIONS':
        return jsonify({}), 200
    if request.method == 'POST':
        data = request.get_json()
        config['db_id'] = data.get('db_id', config['db_id'])
        config.pop('api_key', None)
        with open(CONFIG_FILE, 'w') as f:
            json.dump(config, f)
        return jsonify({'status': 'ok', 'configured': notion_is_configured()})
    return jsonify({'configured': notion_is_configured(), 'db_id': config['db_id']})


def fetch_db_titles(db_id):
    """Descarga todos los registros de una base de datos y devuelve {page_id: title}."""
    cache = {}
    url = f'{BASE_URL}/databases/{db_id}/query'
    has_more = True
    cursor = None
    while has_more:
        payload = {'page_size': 100}
        if cursor:
            payload['start_cursor'] = cursor
        try:
            resp = requests.post(url, headers=notion_headers(), json=payload, timeout=10)
            if resp.status_code != 200:
                break
            data = resp.json()
            for page in data.get('results', []):
                pid = page['id']
                for prop in page.get('properties', {}).values():
                    if prop.get('type') == 'title':
                        title = ''.join(t['plain_text'] for t in prop.get('title', []))
                        if title:
                            cache[pid] = title
                            break
            has_more = data.get('has_more', False)
            cursor = data.get('next_cursor')
        except Exception:
            break
    return cache


def query_all(db_id):
    """Descarga todas las páginas de una base de datos."""
    url = f'{BASE_URL}/databases/{db_id}/query'
    results = []
    has_more = True
    cursor = None
    while has_more:
        payload = {'page_size': 100}
        if cursor:
            payload['start_cursor'] = cursor
        resp = requests.post(url, headers=notion_headers(), json=payload)
        data = resp.json()
        if resp.status_code != 200:
            return results, data
        results.extend(data.get('results', []))
        has_more = data.get('has_more', False)
        cursor = data.get('next_cursor')
    return results, None


@app.route('/api/transactions', methods=['GET', 'OPTIONS'])
def get_transactions():
    if request.method == 'OPTIONS':
        return jsonify({}), 200
    if not notion_is_configured():
        return jsonify({'error': 'No API key configured'}), 401

    # 1. Cargar catálogos de categorías en paralelo
    cat_gastos  = fetch_db_titles(config['db_gastos_cat'])
    cat_ingresos = fetch_db_titles(config['db_ingreso_cat'])
    rel_cache = {**cat_gastos, **cat_ingresos}

    # 2. Cargar transacciones principales
    all_results, err = query_all(config['db_id'])
    if err:
        return jsonify(err), 400

    # 3. Resolver nombres de relaciones inyectando _name
    rel_fields = ['Fuente de Gasto', 'Fuente de Ingreso', 'Cuenta']
    for page in all_results:
        for field in rel_fields:
            prop = page.get('properties', {}).get(field, {})
            if prop.get('type') == 'relation' and prop.get('relation'):
                first_id = prop['relation'][0]['id']
                name = rel_cache.get(first_id, '')
                # Si no está en el catálogo, intentar fetch individual
                if not name:
                    try:
                        r = requests.get(f'{BASE_URL}/pages/{first_id}', headers=notion_headers(), timeout=5)
                        if r.status_code == 200:
                            for p2 in r.json().get('properties', {}).values():
                                if p2.get('type') == 'title':
                                    name = ''.join(t['plain_text'] for t in p2.get('title', []))
                                    rel_cache[first_id] = name
                                    break
                    except Exception:
                        pass
                prop['_name'] = name

    return jsonify({'results': all_results})


@app.route('/api/transaction', methods=['POST', 'OPTIONS'])
def create_transaction():
    if request.method == 'OPTIONS':
        return jsonify({}), 200
    if not notion_is_configured():
        return jsonify({'error': 'No API key configured'}), 401
    data = request.get_json()
    url = f'{BASE_URL}/pages'
    resp = requests.post(url, headers=notion_headers(), json={
        'parent': {'database_id': config['db_id']},
        'properties': data['properties']
    })
    return jsonify(resp.json()), resp.status_code


@app.route('/api/cuentas', methods=['GET', 'OPTIONS'])
def get_cuentas():
    if request.method == 'OPTIONS':
        return jsonify({}), 200
    if not notion_is_configured():
        return jsonify({'error': 'No API key configured'}), 401
    results, err = query_all(config['db_cuentas'])
    if err:
        return jsonify(err), 400
    return jsonify({'results': results})


@app.route('/api/deudas', methods=['GET', 'OPTIONS'])
def get_deudas():
    """Obtiene todas las deudas de Notion."""
    if request.method == 'OPTIONS':
        return jsonify({}), 200
    if not notion_is_configured():
        return jsonify({'error': 'No API key configured'}), 401
    results, err = query_all(config['db_deudas'])
    if err:
        return jsonify(err), 400

    deudas = []
    for page in results:
        props = page.get('properties', {})

        # Nombre (título)
        name = ''
        for v in props.values():
            if v.get('type') == 'title':
                name = ''.join(t['plain_text'] for t in v.get('title', []))
                break

        # Saldo pendiente (fórmula Σ primero, si no Importe Total)
        saldo = _formula_num(props, 'Saldo Pendiente') \
             or _num(props, ['Importe Total', 'Monto (Base)', 'Monto'])

        # Pago mensual = Monto (cuota individual)
        pago = _num(props, ['Monto', 'Pago Vigente', 'Importe a cobrar hoy'])

        # Número de cuotas
        cuotas = _num(props, ['Nº de Cuotas', 'N° de Cuotas', 'Cuotas Pendientes'])

        # Ciclo (select)
        ciclo = _sel(props, ['Ciclo', 'Tipo de Pago']) or 'Mensual'

        # Siguiente pago (date)
        sig_pago = _date_val(props, ['Siguiente Pago', 'Fecha de Inicio'])

        # Estado pagado (checkbox)
        pagado = _chk(props, ['Estado', 'Pagado', 'Pago', 'Check'])

        deudas.append({
            'id':           page['id'],
            'name':         name,
            'saldo':        saldo,
            'pago':         pago,
            'cuotas':       int(cuotas) if cuotas else 0,
            'ciclo':        ciclo,
            'siguiente_pago': sig_pago,
            'pagado':       pagado,
            'tasa':         0,
        })

    return jsonify({'results': [d for d in deudas if d['name']]})


@app.route('/api/pagos_hermana', methods=['GET', 'OPTIONS'])
def get_pagos_hermana():
    """Obtiene la suma de pagos marcados como realizados en la tabla Pagos Hermana."""
    if request.method == 'OPTIONS':
        return jsonify({}), 200
    if not notion_is_configured():
        return jsonify({'error': 'No API key configured'}), 401

    results, err = query_all(config['db_pagos_hermana'])
    if err:
        return jsonify(err), 400

    total = 0
    count = 0
    checked_count = 0
    items = []
    for page in results:
        props = page.get('properties', {})
        name = ''
        for v in props.values():
            if v.get('type') == 'title':
                name = ''.join(t['plain_text'] for t in v.get('title', []))
                break

        monto = _num(props, ['Monto'])
        pagado = _chk(props, ['Estado'])
        total += monto
        count += 1
        if pagado:
            checked_count += 1
        items.append({'id': page['id'], 'name': name, 'monto': monto, 'pagado': pagado})

    return jsonify({'total': total, 'count': count, 'checked_count': checked_count, 'results': items})


@app.route('/api/deuda', methods=['POST', 'OPTIONS'])
def create_deuda():
    """Crea una nueva deuda en Notion con las columnas correctas."""
    if request.method == 'OPTIONS':
        return jsonify({}), 200
    if not notion_is_configured():
        return jsonify({'error': 'No API key configured'}), 401

    data = request.get_json()
    name   = data.get('name', 'Sin nombre')
    saldo  = float(data.get('saldo', 0))
    pago   = float(data.get('pago', 0))
    cuotas = int(data.get('cuotas', 0))

    properties = {
        'Nombre':        {'title': [{'text': {'content': name}}]},
        'Importe Total': {'number': saldo},
        'Monto':         {'number': pago},
    }
    if cuotas:
        properties['Nº de Cuotas'] = {'number': cuotas}

    resp = requests.post(
        f'{BASE_URL}/pages',
        headers=notion_headers(),
        json={'parent': {'database_id': config['db_deudas']}, 'properties': properties}
    )
    result = resp.json()
    result['_local_id'] = data.get('id', '')
    return jsonify(result), resp.status_code


@app.route('/api/deuda/<page_id>', methods=['DELETE', 'OPTIONS'])
def delete_deuda(page_id):
    """Archiva (elimina) una deuda de Notion."""
    if request.method == 'OPTIONS':
        return jsonify({}), 200
    if not notion_is_configured():
        return jsonify({'error': 'No API key configured'}), 401
    resp = requests.patch(
        f'{BASE_URL}/pages/{page_id}',
        headers=notion_headers(),
        json={'archived': True}
    )
    return jsonify(resp.json()), resp.status_code


# ── Helpers de columnas ──────────────────────────────────────
def _num(props, candidates):
    """Busca el primer número entre columnas candidatas."""
    for c in candidates:
        if c in props:
            v = props[c]
            if v.get('type') == 'number' and v.get('number') is not None:
                return v.get('number')
    return 0

def _formula_num(props, col_name):
    """Lee el valor numérico de una columna de tipo fórmula."""
    v = props.get(col_name, {})
    if v.get('type') == 'formula':
        f = v.get('formula', {})
        if f.get('type') == 'number':
            return f.get('number') or 0
        if f.get('type') == 'string':
            try:
                import re
                nums = re.findall(r'[\d.]+', f.get('string', ''))
                return float(nums[0]) if nums else 0
            except Exception:
                return 0
    return 0

def _sel(props, candidates):
    """Lee el valor de una columna select."""
    for c in candidates:
        if c in props:
            v = props[c]
            if v.get('type') == 'select' and v.get('select'):
                return v['select'].get('name', '')
    return ''

def _date_val(props, candidates):
    """Lee la fecha de inicio de una columna date."""
    for c in candidates:
        if c in props:
            v = props[c]
            if v.get('type') == 'date' and v.get('date'):
                return v['date'].get('start', '')
    return ''

def _chk(props, candidates):
    """Lee el valor booleano de una columna checkbox."""
    for c in candidates:
        if c in props:
            v = props[c]
            if v.get('type') == 'checkbox':
                return bool(v.get('checkbox'))
    return False

def _find_col(schema, candidates):
    """Devuelve el primer nombre de columna que coincida (case-insensitive)."""
    schema_lower = {k.lower(): k for k in schema}
    for c in candidates:
        if c.lower() in schema_lower:
            return schema_lower[c.lower()]
    return None

def _find_col_type(schema, col_type):
    """Devuelve el nombre de la primera columna del tipo indicado."""
    for name, prop in schema.items():
        if prop.get('type') == col_type:
            return name
    return None


@app.route('/api/debug/deudas', methods=['GET'])
def debug_deudas():
    """Devuelve el schema y primeros registros crudos de la DB de deudas."""
    if not notion_is_configured():
        return jsonify({'error': 'No API key'}), 401
    # Schema
    schema_resp = requests.get(
        f'{BASE_URL}/databases/{config["db_deudas"]}',
        headers=notion_headers(), timeout=10
    )
    schema_data = schema_resp.json() if schema_resp.status_code == 200 else {'error': schema_resp.text}
    columns = list(schema_data.get('properties', {}).keys()) if 'properties' in schema_data else []

    # Primeros 5 registros
    rows_resp = requests.post(
        f'{BASE_URL}/databases/{config["db_deudas"]}/query',
        headers=notion_headers(), json={'page_size': 5}, timeout=10
    )
    rows_data = rows_resp.json() if rows_resp.status_code == 200 else {'error': rows_resp.text}
    rows = rows_data.get('results', [])

    # Simplificar filas para leer fácil
    simple_rows = []
    for r in rows:
        row = {}
        for k, v in r.get('properties', {}).items():
            t = v.get('type')
            if t == 'title':
                row[k] = ''.join(x['plain_text'] for x in v.get('title', []))
            elif t == 'number':
                row[k] = v.get('number')
            elif t == 'select':
                row[k] = v.get('select', {}).get('name')
            elif t == 'rich_text':
                row[k] = ''.join(x['plain_text'] for x in v.get('rich_text', []))
            else:
                row[k] = f'[{t}]'
        simple_rows.append(row)

    return jsonify({
        'db_id':   config['db_deudas'],
        'columns': columns,
        'total':   rows_data.get('results', []) and len(rows_data.get('results', [])),
        'rows':    simple_rows
    })


@app.route('/api/database', methods=['GET', 'OPTIONS'])
def get_database():
    if request.method == 'OPTIONS':
        return jsonify({}), 200
    if not notion_is_configured():
        return jsonify({'error': 'No API key configured'}), 401
    url = f'{BASE_URL}/databases/{config["db_id"]}'
    resp = requests.get(url, headers=notion_headers())
    return jsonify(resp.json()), resp.status_code


if __name__ == '__main__':
    print('=' * 55)
    print('   Dashboard de Finanzas Personales')
    print('=' * 55)
    print('   Abre tu navegador en: http://localhost:5000')
    print('   Presiona Ctrl+C para detener el servidor')
    print('=' * 55)
    app.run(debug=False, port=5000, host='0.0.0.0')
