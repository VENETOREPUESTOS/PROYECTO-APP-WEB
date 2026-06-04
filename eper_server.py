"""
eper_server.py — Cotizador Fiat VENETO
Servidor Flask que:
  1. Hace scraping de ePER (web de Fiat) para buscar piezas por VIN / código
  2. Cruza con lista de precios local (CSV)
  3. Expone API REST para el frontend web
pip install flask flask-cors requests beautifulsoup4 lxml
"""

import os, csv, json, re
from flask import Flask, jsonify, request, make_response
from flask_cors import CORS
from eper_scraper import get_scraper

app = Flask(__name__)
CORS(app)

PRICE_LIST_CSV = os.path.join(os.path.dirname(os.path.abspath(__file__)), "precios.csv")
PORT = 5100   # puerto distinto al cotizador VW (5000)

# ── CORS ───────────────────────────────────────────────────────────────────────

@app.after_request
def after_request(response):
    response.headers['Access-Control-Allow-Origin'] = '*'
    response.headers['Access-Control-Allow-Headers'] = 'Content-Type,Authorization'
    response.headers['Access-Control-Allow-Methods'] = 'GET,POST,PUT,DELETE,OPTIONS'
    return response

@app.before_request
def handle_options():
    if request.method == 'OPTIONS':
        resp = make_response('', 200)
        resp.headers['Access-Control-Allow-Origin'] = '*'
        resp.headers['Access-Control-Allow-Headers'] = 'Content-Type,Authorization'
        resp.headers['Access-Control-Allow-Methods'] = 'GET,POST,PUT,DELETE,OPTIONS'
        return resp


# ── PRECIOS CSV ────────────────────────────────────────────────────────────────

_precios_cache = {}

def cargar_precios():
    global _precios_cache
    precios = {}
    if not os.path.exists(PRICE_LIST_CSV):
        return precios
    try:
        with open(PRICE_LIST_CSV, newline='', encoding='utf-8-sig') as f:
            reader = csv.DictReader(f)
            for row in reader:
                # Columnas esperadas: parte, descripcion, precio
                codigo = row.get('parte', row.get('codigo', '')).strip().upper()
                if codigo:
                    precios[codigo] = {
                        'codigo': codigo,
                        'descripcion': row.get('descripcion', ''),
                        'precio': float(row.get('precio', 0) or 0),
                    }
    except Exception as e:
        print(f"[precios] Error cargando CSV: {e}")
    _precios_cache = precios
    print(f"[precios] {len(precios)} productos cargados")
    return precios

def buscar_precio(codigo):
    if not _precios_cache:
        cargar_precios()
    codigo = codigo.upper().strip()
    return _precios_cache.get(codigo)


# ── ENDPOINTS ──────────────────────────────────────────────────────────────────

@app.route('/api/health')
def health():
    scraper = get_scraper()
    return jsonify({
        'ok': True,
        'servidor': 'Cotizador Fiat VENETO',
        'version': '1.0',
        'sesion_activa': scraper.logged_in,
        'precios_cargados': len(_precios_cache),
    })


@app.route('/api/login', methods=['POST'])
def login():
    """Inicia sesión en ePER con las credenciales provistas."""
    data = request.json or {}
    usuario = data.get('usuario', '').strip()
    password = data.get('password', '').strip()

    if not usuario or not password:
        return jsonify({'error': 'Usuario y contraseña requeridos'}), 400

    scraper = get_scraper()
    ok, msg = scraper.login(usuario, password)

    if ok:
        return jsonify({'ok': True, 'mensaje': f'Sesión iniciada como {usuario}'})
    else:
        return jsonify({'ok': False, 'error': msg}), 401

@app.route('/api/eper/test_login', methods=['POST'])
def eper_test_login():
    """Ejecuta un script de prueba de login en ePER con Playwright (Headless=False)"""
    data = request.json or {}
    usuario = data.get('usuario', 'RA-0081630.D032')
    password = data.get('password', 'Mayo.2026a')
    
    try:
        from eper_playwright import test_login_eper
        ok, msg = test_login_eper(usuario, password)
        return jsonify({'ok': ok, 'mensaje': msg})
    except Exception as e:
        return jsonify({'ok': False, 'mensaje': str(e)}), 500

@app.route('/api/eper/verify_vin', methods=['POST'])
def eper_verify_vin():
    """Ingresa un VIN en ePER en la sesión activa y verifica."""
    data = request.json or {}
    vin = data.get('vin', '').strip().upper()
    usuario = data.get('usuario', 'RA-0081630.D032')
    password = data.get('password', 'Mayo.2026a')
    
    if not vin:
        return jsonify({'ok': False, 'mensaje': 'El VIN es requerido'}), 400
        
    try:
        from eper_playwright import verify_vin_eper
        ok, msg = verify_vin_eper(usuario, password, vin)
        return jsonify({'ok': ok, 'mensaje': msg})
    except Exception as e:
        return jsonify({'ok': False, 'mensaje': str(e)}), 500

@app.route('/api/eper/verify_parts', methods=['POST'])
def eper_verify_parts():
    """Verifica códigos de piezas en las láminas de ePER."""
    data = request.json or {}
    vin = data.get('vin', '').strip().upper()
    usuario = data.get('usuario', 'RA-0081630.D032')
    password = data.get('password', 'Mayo.2026a')
    parts = data.get('parts', [])
    
    if not vin:
        return jsonify({'ok': False, 'mensaje': 'El VIN es requerido'}), 400
    if not parts:
        return jsonify({'ok': False, 'mensaje': 'No hay piezas para verificar'}), 400
        
    try:
        from eper_playwright import verify_parts_eper
        result = verify_parts_eper(usuario, password, vin, parts)
        if isinstance(result, dict):
            return jsonify(result)
        # Fallback tuple
        ok, msg = result
        return jsonify({'ok': ok, 'mensaje': msg, 'results': []})
    except Exception as e:
        return jsonify({'ok': False, 'mensaje': str(e), 'results': []}), 500

@app.route('/api/eper/navigate_lamina', methods=['POST'])
def eper_navigate_lamina():
    """Navega en la UI de ePER hasta la lámina especificada."""
    data = request.json or {}
    vin = data.get('vin', '').strip().upper()
    usuario = data.get('usuario', 'RA-0081630.D032')
    password = data.get('password', 'Mayo.2026a')
    lamina = data.get('lamina', '')
    
    if not vin or not lamina:
        return jsonify({'ok': False, 'mensaje': 'VIN y lámina requeridos'}), 400
        
    try:
        from eper_playwright import navigate_lamina_eper
        result = navigate_lamina_eper(usuario, password, vin, lamina)
        if isinstance(result, dict):
            return jsonify(result)
        ok, msg = result
        return jsonify({'ok': ok, 'mensaje': msg})
    except Exception as e:
        return jsonify({'ok': False, 'mensaje': str(e)}), 500


@app.route('/api/diagnostico', methods=['POST'])
def diagnostico():
    """
    Explora la estructura del sitio ePER tras login.
    Útil durante el desarrollo para mapear endpoints reales.
    POST { "url": "/ruta/opcional" }
    """
    scraper = get_scraper()
    if not scraper.logged_in:
        return jsonify({'error': 'No hay sesión activa. Hacé login primero.'}), 401

    data = request.json or {}
    url = data.get('url', '')
    resultado = scraper.explorar_estructura(url)
    return jsonify(resultado)


@app.route('/api/vin', methods=['POST'])
def buscar_vin():
    """
    Busca un VIN en ePER y retorna datos del vehículo.
    POST { "vin": "ZFA..." }
    """
    data = request.json or {}
    vin = data.get('vin', '').strip().upper()

    if not vin or len(vin) != 17:
        return jsonify({'error': 'VIN debe tener 17 caracteres'}), 400

    scraper = get_scraper()
    if not scraper.logged_in:
        return jsonify({'error': 'No hay sesión activa en ePER'}), 401

    resultado = scraper.buscar_por_vin(vin)
    return jsonify(resultado)


@app.route('/api/pieza/<codigo>')
def buscar_pieza_codigo(codigo):
    """
    Busca una pieza por código en ePER y cruza con precios locales.
    GET /api/pieza/77364535
    Funciona aunque no haya sesión ePER (retorna precio local si existe).
    """
    scraper = get_scraper()

    resultados_eper = []
    if scraper.logged_in:
        resultados_eper = scraper.buscar_por_codigo(codigo)

    # Cruzar con precios locales (siempre disponible)
    precio_local = buscar_precio(codigo)

    return jsonify({
        'codigo': codigo,
        'eper': resultados_eper,
        'precio_local': precio_local,
    })


@app.route('/api/buscar', methods=['POST'])
def buscar_piezas():
    """
    Búsqueda integrada: VIN + lista de piezas.
    POST {
        "vin": "ZFA...",
        "piezas": ["paragolpe delantero", "capot", "faro derecho"]
    }
    Retorna cada pieza con código ePER + precio local.
    """
    data = request.json or {}
    vin = data.get('vin', '').strip().upper()
    piezas_desc = data.get('piezas', [])

    if not vin or len(vin) != 17:
        return jsonify({'error': 'VIN debe tener 17 caracteres'}), 400
    if not piezas_desc:
        return jsonify({'error': 'Ingresá al menos una pieza'}), 400

    scraper = get_scraper()
    if not scraper.logged_in:
        return jsonify({'error': 'No hay sesión activa en ePER'}), 401

    # Datos del vehículo
    vehiculo = scraper.buscar_por_vin(vin)

    # Buscar cada pieza
    resultados = []
    for desc in piezas_desc:
        resultado = {
            'descripcion': desc,
            'codigo': None,
            'descripcion_oficial': None,
            'precio': None,
            'fuente': None,
            'error': None,
        }

        # Buscar en ePER por descripción (cuando esté mapeado)
        eper_resultado = scraper.buscar_por_codigo(desc)  # ajustar a búsqueda por descripción
        if eper_resultado and not eper_resultado[0].get('error'):
            primer = eper_resultado[0]
            codigo = primer.get('codigo') or primer.get('part number') or primer.get('numero')
            resultado['codigo'] = codigo
            resultado['descripcion_oficial'] = primer.get('descripcion') or primer.get('description')
            resultado['fuente'] = 'eper'

            # Cruzar con precio local
            if codigo:
                precio_local = buscar_precio(codigo)
                if precio_local:
                    resultado['precio'] = precio_local['precio']
                    resultado['fuente'] = 'precio_local'
        else:
            resultado['error'] = 'No encontrado en ePER'

        resultados.append(resultado)

    return jsonify({
        'vin': vin,
        'vehiculo': vehiculo,
        'piezas': resultados,
    })


@app.route('/api/precios/upload', methods=['POST'])
def upload_precios():
    """Sube un CSV de precios. Formato: parte,descripcion,precio"""
    if 'file' not in request.files:
        return jsonify({'error': 'No se envió archivo'}), 400
    file = request.files['file']
    try:
        content = file.read().decode('utf-8-sig')
        with open(PRICE_LIST_CSV, 'w', encoding='utf-8-sig', newline='') as f:
            f.write(content)
        cargar_precios()
        return jsonify({'ok': True, 'mensaje': f'{len(_precios_cache)} precios cargados'})
    except Exception as e:
        return jsonify({'error': str(e)}), 500


# ── FEDPAT ─────────────────────────────────────────────────────────────────────

@app.route('/api/fedpat/siniestros', methods=['POST'])
def fedpat_siniestros():
    """Lee los siniestros pendientes de FedPat."""
    data = request.json or {}
    usuario = data.get('user', '')
    password = data.get('pass', '')
    if not usuario or not password:
        return jsonify({'error': 'Credenciales de FedPat requeridas. Configuralas en la sección Configuración.'}), 400
    try:
        from fedpat_scraper import leer_siniestros
        siniestros = leer_siniestros(usuario, password)
        return jsonify({'siniestros': siniestros, 'total': len(siniestros)})
    except Exception as e:
        return jsonify({'error': str(e)}), 500

@app.route('/api/fedpat/enviar', methods=['POST'])
def fedpat_enviar():
    """Envía una oferta a FedPat tras confirmación del usuario."""
    data = request.json or {}
    usuario = data.get('user', '')
    password = data.get('pass', '')
    vin = data.get('vin', '')
    piezas = data.get('piezas', [])
    margen = float(data.get('margen', 30))
    flete = float(data.get('flete', 0))
    con_iva = bool(data.get('conIva', False))
    if not usuario or not password:
        return jsonify({'error': 'Credenciales requeridas'}), 400
    if not piezas:
        return jsonify({'error': 'No hay piezas para enviar'}), 400
    try:
        from fedpat_scraper import enviar_oferta
        resultado = enviar_oferta(usuario, password, vin, piezas, margen, flete, con_iva)
        return jsonify(resultado)
    except Exception as e:
        return jsonify({'error': str(e)}), 500


# ── MAIN ───────────────────────────────────────────────────────────────────────

if __name__ == '__main__':
    print("=" * 60)
    print("  Cotizador Fiat VENETO — ePER Server v1.0")
    print("=" * 60)
    print(f"  Puerto : {PORT}")
    print(f"  Precios: {PRICE_LIST_CSV}")
    print("=" * 60)
    cargar_precios()
    print(f"\n[OK] Servidor listo → http://localhost:{PORT}\n")
    print("  NOTA: Hacé login desde la app web antes de buscar piezas.")
    print("  URL login: POST http://localhost:5100/api/login\n")
    app.run(host='0.0.0.0', port=PORT, debug=False)
