"""
fedpat_scraper.py
Lee y completa formularios en FedPat (Federación Patronal) usando Playwright.
Se integra con etka_server.py como modulo.
"""

import time
import json
import re
import os
from playwright.sync_api import sync_playwright

URL_BASE      = "https://online.fedpat.com.ar"
URL_LOGIN     = "https://online.fedpat.com.ar/Repuestos/"
URL_REPUESTOS = "https://online.fedpat.com.ar/Repuestos/repuestosPorProveedor.do?pageSize=-1&page=0"

STATE_FILE = os.path.join(os.path.dirname(os.path.abspath(__file__)), "fedpat_state.json")

def create_page(p, headless=False):
    """Crea un navegador aislado por hilo (thread-safe) cargando sesión si existe."""
    browser = p.chromium.launch(
        headless=headless, 
        args=['--no-sandbox', '--disable-dev-shm-usage', '--disable-blink-features=AutomationControlled']
    )
    
    context_args = {
        "viewport": {"width": 1400, "height": 900},
        "user_agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36"
    }
    
    if os.path.exists(STATE_FILE):
        context_args["storage_state"] = STATE_FILE
        
    context = browser.new_context(**context_args)
    page = context.new_page()
    page.add_init_script("Object.defineProperty(navigator, 'webdriver', {get: () => undefined})")
    return browser, context, page


# ─── LOGIN ─────────────────────────────────────────────────────────────────────

def esta_logueado(page):
    """Verifica si la sesión está activa."""
    try:
        if page.locator("a:has-text('Logout'), a:has-text('logout'), [href*='logout']").count() > 0:
            return True
            
        # Si vemos el campo de usuario de login, definitivamente no estamos logueados
        if page.locator("input[name='username'], input[name='usuario'], input[name='user'], input[name='cuit']").count() > 0:
            return False
            
        # Para evitar falsos positivos con páginas de error
        if page.locator("table").count() > 0:
            return True
            
    except:
        pass
    
    return False

def hacer_login(page, usuario, password):
    """Hace login en FedPat, buscando inputs tanto en el contexto principal como en iframes."""
    print(f"  Haciendo login en FedPat...")
    log_path = os.path.join(os.path.dirname(os.path.abspath(__file__)), "diagnostico_login.txt")
    
    with open(log_path, "w", encoding="utf-8") as log:
        log.write("=== DIAGNOSTICO DE LOGIN FEDPAT (PLAYWRIGHT) ===\n")
        try:
            page.goto(URL_LOGIN, wait_until="networkidle")
            page.wait_for_timeout(2000)
            
            log.write(f"URL cargada: {page.url}\n")
            log.write(f"Título: {page.title()}\n")
            
            user_locator = None
            pass_locator = None
            btn_locator = None

            if page.locator("input[name='username'], input[name='usuario'], input[name='user'], input[name='cuit']").count() > 0:
                user_locator = page.locator("input[name='username'], input[name='usuario'], input[name='user'], input[name='cuit']").first
            
            if page.locator("input[type='password'], input[name='password']").count() > 0:
                pass_locator = page.locator("input[type='password'], input[name='password']").first
                
            if page.locator("input[name='Aceptar'], button[name='Aceptar'], input[value*='ngres'], input[value*='nicio'], button:has-text('ngres'), button:has-text('Aceptar')").count() > 0:
                btn_locator = page.locator("input[name='Aceptar'], button[name='Aceptar'], input[value*='ngres'], input[value*='nicio'], button:has-text('ngres'), button:has-text('Aceptar')").first
                
            if not (user_locator and pass_locator and btn_locator):
                for i, frame in enumerate(page.frames):
                    if frame == page.main_frame:
                        continue
                    if frame.locator("input[name='username'], input[name='usuario'], input[name='user'], input[name='cuit']").count() > 0:
                        user_locator = frame.locator("input[name='username'], input[name='usuario'], input[name='user'], input[name='cuit']").first
                        pass_locator = frame.locator("input[type='password'], input[name='password']").first
                        btn_locator = frame.locator("input[name='Aceptar'], button[name='Aceptar'], input[value*='ngres'], input[value*='nicio'], button:has-text('ngres'), button:has-text('Aceptar')").first
                        if user_locator and pass_locator and btn_locator:
                            break

            if not user_locator or not pass_locator or not btn_locator:
                raise Exception("No se encontraron los campos de usuario y contraseña.")

            log.write(f"Completando credenciales...\n")
            user_locator.fill(usuario)
            pass_locator.fill(password)
            
            log.write("Haciendo click en botón de login...\n")
            btn_locator.click()
            
            # Aumentamos los tiempos para poder ver en vivo qué ocurre
            page.wait_for_load_state("networkidle")
            page.wait_for_timeout(5000)
            
            log.write(f"URL después de login: {page.url}\n")
            
            if 'login' in page.url.lower():
                raise Exception("Login fallido — verificá tu usuario y contraseña en Configuración.")
                
            page.context.storage_state(path=STATE_FILE)
            log.write("✓ Login exitoso y verificado.\n")
            print("  ✓ Login exitoso")
            return True

        except Exception as ex:
            log.write(f"FATAL: Error durante hacer_login: {ex}\n")
            raise ex


def asegurar_sesion(page, usuario, password):
    """Garantiza que hay sesión activa, navegando a repuestos para verificar."""
    page.goto(URL_REPUESTOS)
    page.wait_for_timeout(5000)
    if 'login' in page.url.lower() or not esta_logueado(page):
        hacer_login(page, usuario, password)
        page.goto(URL_REPUESTOS)
        page.wait_for_timeout(5000)


# ─── LEER SINIESTROS ───────────────────────────────────────────────────────────

def leer_siniestros(usuario, password):
    """
    Lee todos los siniestros pendientes de FedPat y los retorna
    agrupados por VIN.
    """
    with sync_playwright() as p:
        browser, context, page = create_page(p, headless=False)
        try:
            print("  Navegando a repuestos y verificando sesión...")
            asegurar_sesion(page, usuario, password)

            try:
                page.wait_for_selector('table', timeout=30000)
            except:
                raise Exception("La tabla de repuestos no cargó — sesión expirada o error de red")

            filas_raw = extraer_filas_tabla(page)
            print(f"  {len(filas_raw)} filas encontradas en la tabla")

            siniestros = agrupar_por_vin(filas_raw)
            print(f"  {len(siniestros)} siniestros únicos")

            return siniestros
        finally:
            browser.close()


def extraer_filas_tabla(page, max_retries=3):
    """Extrae todas las filas de la tabla de repuestos usando JavaScript."""
    for attempt in range(max_retries):
        try:
            script = """
                () => {
                    var resultados = [];
                    var filas = document.querySelectorAll('tr');
                    for (var i = 0; i < filas.length; i++) {
                        var celdas = filas[i].children;
                        var textos = [];
                        var cb_id = '';
                        var cb_val = '';
                        var hasCheckbox = false;
                        var tdCount = 0;
                        
                        for (var j = 0; j < celdas.length; j++) {
                            if (celdas[j].tagName.toLowerCase() === 'td') {
                                tdCount++;
                                textos.push(celdas[j].textContent.trim());
                                
                                var cb = celdas[j].querySelector('input[type="checkbox"]');
                                if (cb) {
                                    hasCheckbox = true;
                                    cb_id = cb.id || cb.name || '';
                                    cb_val = cb.value || '';
                                }
                            }
                        }
                        
                        if (tdCount >= 5 && hasCheckbox) {
                            resultados.push({ textos: textos, checkbox_id: cb_id, checkbox_value: cb_val });
                        }
                    }
                    return resultados;
                }
            """
            filas_raw_js = page.evaluate(script)
            
            filas = []
            for row in filas_raw_js:
                textos = row['textos']
                
                vin = None
                for texto in textos:
                    partes = texto.split()
                    for parte in partes:
                        if len(parte) == 17 and parte.isalnum():
                            vin = parte.upper()
                            break
                    if vin:
                        break
                
                if not vin:
                    continue
                
                fila_data = {
                    'repuesto': textos[0] if len(textos) > 0 else '',
                    'vehiculo': textos[1] if len(textos) > 1 else '',
                    'anio': textos[2] if len(textos) > 2 else '',
                    'localidad': textos[3] if len(textos) > 3 else '',
                    'centro': textos[4] if len(textos) > 4 else '',
                    'vin': vin,
                    'inspector': textos[6] if len(textos) > 6 else '',
                    'fecha_solicitud': textos[7] if len(textos) > 7 else '',
                    'fecha_entrega': textos[8] if len(textos) > 8 else '',
                    'checkbox_id': row['checkbox_id'],
                    'checkbox_value': row['checkbox_value'],
                }
                filas.append(fila_data)
                
            return filas

        except Exception as e:
            if attempt < max_retries - 1:
                page.wait_for_timeout(2000)
                continue
            else:
                print(f"  Error extrayendo filas: {e}")
                return []
    return []


def normalizar_descripcion(descripcion):
    """
    Normaliza la descripción de una pieza usando reglas y sinónimos.
    Retorna (descripcion_normalizada, nivel_confianza)
    """
    desc = descripcion.upper().strip()

    sinonimos = {
        'PARAGOLPE DELANTERO': ('paragolpe delantero', 'verde'),
        'PARAGOLPES DELANTERO': ('paragolpe delantero', 'verde'),
        'PARAGOLPE DEL': ('paragolpe delantero', 'verde'),
        'PARAGOLPES DEL': ('paragolpe delantero', 'verde'),
        'P/GOLPE DEL': ('paragolpe delantero', 'verde'),
        'PARACHOQUES DEL': ('paragolpe delantero', 'verde'),
        'PARAGOLPE TRASERO': ('paragolpe trasero', 'verde'),
        'PARAGOLPES TRASERO': ('paragolpe trasero', 'verde'),
        'PARAGOLPE TRA': ('paragolpe trasero', 'verde'),
        'PARAGOLPES TRA': ('paragolpe trasero', 'verde'),
        'P/GOLPE TRA': ('paragolpe trasero', 'verde'),
        'PARACHOQUES TRA': ('paragolpe trasero', 'verde'),

        'CAPO': ('capo', 'verde'),
        'CAPOT': ('capo', 'verde'),
        'CAPÓ': ('capo', 'verde'),
        'TAPA MOTOR': ('capo', 'verde'),

        'FARO DELANTERO DERECHO': ('faro delantero derecho', 'verde'),
        'FARO DD': ('faro delantero derecho', 'verde'),
        'FARO DEL DER': ('faro delantero derecho', 'verde'),
        'OPTICA DD': ('faro delantero derecho', 'verde'),
        'OPTICA DEL DER': ('faro delantero derecho', 'verde'),
        'OPTICA DELANTERA DERECHA': ('faro delantero derecho', 'verde'),
        'FARO DELANTERO IZQUIERDO': ('faro delantero izquierdo', 'verde'),
        'FARO DI': ('faro delantero izquierdo', 'verde'),
        'FARO DEL IZQ': ('faro delantero izquierdo', 'verde'),
        'OPTICA DI': ('faro delantero izquierdo', 'verde'),
        'OPTICA DEL IZQ': ('faro delantero izquierdo', 'verde'),
        'OPTICA DELANTERA IZQUIERDA': ('faro delantero izquierdo', 'verde'),

        'FARO TRASERO DERECHO': ('faro trasero derecho', 'verde'),
        'FARO TD': ('faro trasero derecho', 'verde'),
        'FARO TRA DER': ('faro trasero derecho', 'verde'),
        'OPTICA TD': ('faro trasero derecho', 'verde'),
        'OPTICA TRA DER': ('faro trasero derecho', 'verde'),
        'STOP DERECHO': ('faro trasero derecho', 'verde'),
        'FARO TRASERO IZQUIERDO': ('faro trasero izquierdo', 'verde'),
        'FARO TI': ('faro trasero izquierdo', 'verde'),
        'FARO TRA IZQ': ('faro trasero izquierdo', 'verde'),
        'OPTICA TI': ('faro trasero izquierdo', 'verde'),
        'OPTICA TRA IZQ': ('faro trasero izquierdo', 'verde'),
        'STOP IZQUIERDO': ('faro trasero izquierdo', 'verde'),

        'ALETA DELANTERA DERECHA': ('aleta delantera derecha', 'verde'),
        'GUARDABARRO DD': ('aleta delantera derecha', 'verde'),
        'GUARDABARROS DD': ('aleta delantera derecha', 'verde'),
        'ALETA DD': ('aleta delantera derecha', 'verde'),
        'GUARDABARRO DER': ('aleta delantera derecha', 'verde'),
        'ALETA DELANTERA IZQUIERDA': ('aleta delantera izquierda', 'verde'),
        'GUARDABARRO DI': ('aleta delantera izquierda', 'verde'),
        'GUARDABARROS DI': ('aleta delantera izquierda', 'verde'),
        'ALETA DI': ('aleta delantera izquierda', 'verde'),
        'GUARDABARRO IZQ': ('aleta delantera izquierda', 'verde'),

        'PUERTA DELANTERA DERECHA': ('puerta delantera derecha', 'verde'),
        'PUERTA DD': ('puerta delantera derecha', 'verde'),
        'PUERTA DEL DER': ('puerta delantera derecha', 'verde'),
        'PUERTA DELANTERA IZQUIERDA': ('puerta delantera izquierda', 'verde'),
        'PUERTA DI': ('puerta delantera izquierda', 'verde'),
        'PUERTA DEL IZQ': ('puerta delantera izquierda', 'verde'),
        'PUERTA TRASERA DERECHA': ('puerta trasera derecha', 'verde'),
        'PUERTA TD': ('puerta trasera derecha', 'verde'),
        'PUERTA TRA DER': ('puerta trasera derecha', 'verde'),
        'PUERTA TRASERA IZQUIERDA': ('puerta trasera izquierda', 'verde'),
        'PUERTA TI': ('puerta trasera izquierda', 'verde'),
        'PUERTA TRA IZQ': ('puerta trasera izquierda', 'verde'),

        'PARABRISAS': ('parabrisas', 'verde'),
        'PARABRISA': ('parabrisas', 'verde'),
        'LUNETA TRASERA': ('luneta trasera', 'verde'),
        'LUNETA': ('luneta trasera', 'verde'),
        'VIDRIO PUERTA DD': ('vidrio puerta delantera derecha', 'verde'),
        'VIDRIO PUERTA DI': ('vidrio puerta delantera izquierda', 'verde'),
        'VIDRIO PUERTA TD': ('vidrio puerta trasera derecha', 'verde'),
        'VIDRIO PUERTA TI': ('vidrio puerta trasera izquierda', 'verde'),
        'CRISTAL PUERTA DD': ('vidrio puerta delantera derecha', 'verde'),
        'CRISTAL PUERTA DI': ('vidrio puerta delantera izquierda', 'verde'),

        'ESPEJO EXT DD': ('retrovisor exterior derecho', 'verde'),
        'ESPEJO EXT DI': ('retrovisor exterior izquierdo', 'verde'),
        'RETROVISOR DD': ('retrovisor exterior derecho', 'verde'),
        'RETROVISOR DI': ('retrovisor exterior izquierdo', 'verde'),
        'ESPEJO EXTERIOR DERECHO': ('retrovisor exterior derecho', 'verde'),
        'ESPEJO EXTERIOR IZQUIERDO': ('retrovisor exterior izquierdo', 'verde'),

        'PORTON TRASERO': ('porton trasero', 'verde'),
        'TAPA BAUL': ('porton trasero', 'verde'),
        'BAUL': ('porton trasero', 'verde'),
        'TAPA PORTA EQUIPAJE': ('porton trasero', 'verde'),

        'CALANDRA': ('calandra', 'verde'),
        'REJILLA DELANTERA': ('calandra', 'verde'),
        'PARRILLA CENTRAL': ('calandra', 'verde'),
        'MASCARA': ('calandra', 'verde'),

        'AMORTIGUADOR DD': ('amortiguador delantero derecho', 'verde'),
        'AMORTIGUADOR DI': ('amortiguador delantero izquierdo', 'verde'),
        'AMORTIGUADOR TD': ('amortiguador trasero derecho', 'verde'),
        'AMORTIGUADOR TI': ('amortiguador trasero izquierdo', 'verde'),

        'RADIADOR AGUA': ('radiador', 'verde'),
        'RADIADOR': ('radiador', 'verde'),

        'DISCO FRENO DEL': ('disco freno delantero', 'verde'),
        'DISCO FRENO DELANTERO': ('disco freno delantero', 'verde'),
        'DISCO FRENO TRA': ('disco freno trasero', 'verde'),
        'DISCO FRENO TRASERO': ('disco freno trasero', 'verde'),
        'PASTILLAS FRENO DEL': ('pastillas delanteras', 'verde'),
        'PASTILLAS FRENO TRA': ('pastillas traseras', 'verde'),

        'FARO': (None, 'amarillo'),
        'OPTICA': (None, 'amarillo'),
        'PUERTA': (None, 'amarillo'),
        'VIDRIO': (None, 'amarillo'),
        'AMORTIGUADOR': (None, 'amarillo'),
        'ESPEJO': (None, 'amarillo'),
        'RETROVISOR': (None, 'amarillo'),
        'DISCO': (None, 'amarillo'),
        'PARAGOLPE': (None, 'amarillo'),
    }

    if desc in sinonimos:
        return sinonimos[desc]

    modificadores = [
        'ALMA', 'SOPORTE', 'GUIA', 'REJILLA', 'GRILLA', 'DEFLECTOR', 
        'MOLDURA', 'SENSOR', 'EMBELLECEDOR', 'CIERRE', 'LOGO', 
        'SPOILER', 'PISADERA', 'FENDER', 'CACHA', 'CRISTAL', 'VIDRIO',
        'BISAGRA', 'CERRADURA', 'SEDE', 'COLIZA', 'TAPIZADO',
        'GUARDAPLAST', 'PANEL', 'ABSORBEDOR', 'CINTURON', 'MANGUERA'
    ]
    for mod in modificadores:
        if re.search(rf'\b{mod}\b', desc):
            return (None, 'amarillo')

    mejor = None
    mejor_len = 0
    for termino, resultado in sinonimos.items():
        if termino in desc and len(termino) > mejor_len:
            mejor = resultado
            mejor_len = len(termino)

    if mejor:
        return mejor

    return (None, 'rojo')


def agrupar_por_vin(filas):
    """Agrupa las filas por VIN y normaliza las descripciones."""
    grupos = {}
    id_counter = 1

    for fila in filas:
        vin = fila['vin']
        if vin not in grupos:
            grupos[vin] = {
                'id': f'SIN{id_counter:04d}',
                'vin': vin,
                'vehiculo': fila['vehiculo'],
                'anio': fila['anio'],
                'localidad': fila['localidad'],
                'inspector': fila['inspector'],
                'fecha_solicitud': fila['fecha_solicitud'],
                'estado': 'pendiente',
                'piezas': [],
            }
            id_counter += 1

        nombre_original = fila['repuesto']
        nombre_norm, confianza = normalizar_descripcion(nombre_original)

        pieza = {
            'nombre_original': nombre_original,
            'nombre_normalizado': nombre_norm,
            'confianza': confianza,
            'estado': 'pendiente' if confianza == 'verde' else confianza,
            'codigo': None,
            'denominacion': None,
            'precio': None,
            'costo': None,
            'deposito': None,
            'checkbox_id': fila.get('checkbox_id', ''),
            'checkbox_value': fila.get('checkbox_value', ''),
        }
        grupos[vin]['piezas'].append(pieza)

        if confianza in ('amarillo', 'rojo'):
            grupos[vin]['estado'] = 'atencion_previa'

    return list(grupos.values())


# ─── ENVIAR OFERTA ─────────────────────────────────────────────────────────────

def enviar_oferta(usuario, password, vin, piezas, margen, flete, con_iva):
    """
    Completa y envía la oferta en FedPat para un siniestro.
    Solo se llama después de la confirmación del usuario.
    """
    with sync_playwright() as p:
        browser, context, page = create_page(p, headless=False)
        try:
            print(f"  Enviando oferta para VIN {vin}...")
            asegurar_sesion(page, usuario, password)

            errores = []
            enviados = 0

            for pieza in piezas:
                if not pieza.get('codigo'):
                    continue

                try:
                    checkbox_id = pieza.get('checkbox_id', '')
                    if checkbox_id:
                        try:
                            cb = page.locator(f"id={checkbox_id}")
                            if cb.count() > 0 and not cb.is_checked():
                                cb.check()
                            page.wait_for_timeout(300)
                        except:
                            try:
                                cb = page.locator(f"input[type='checkbox'][value='{pieza.get('checkbox_value','')}']")
                                if cb.count() > 0 and not cb.is_checked():
                                    cb.check()
                            except:
                                pass

                except Exception as e:
                    errores.append(f"{pieza['nombre_original']}: {e}")

            try:
                btn_oferta = page.locator("input[value='Realizar Oferta'], button:has-text('Realizar Oferta'), a:has-text('Realizar Oferta')").first
                btn_oferta.click()
                page.wait_for_timeout(2000)
            except Exception as e:
                raise Exception(f"No se encontró el botón 'Realizar Oferta': {e}")

            for pieza in piezas:
                if not pieza.get('codigo'):
                    continue
                try:
                    completar_fila_oferta(page, pieza, margen, flete, con_iva, piezas)
                    enviados += 1
                except Exception as e:
                    errores.append(f"{pieza['nombre_original']}: {e}")

            try:
                btn_completar = page.locator("input[value='Completar Ofertas'], button:has-text('Completar Ofertas')").first
                btn_completar.click()
                page.wait_for_timeout(2000)
                print(f"  ✓ Oferta enviada: {enviados} piezas")
            except Exception as e:
                raise Exception(f"Error al completar ofertas: {e}")

            return {
                'ok': True,
                'enviados': enviados,
                'errores': errores,
            }
        finally:
            browser.close()


def completar_fila_oferta(page, pieza, margen, flete, con_iva, todas_las_piezas):
    """Completa los campos de una fila en el formulario de oferta usando eval JS para mayor fiabilidad."""
    costo = pieza.get('costo', 0) or 0
    precio_con_margen = costo * (1 + margen / 100)
    precio_final = precio_con_margen * 1.21 if con_iva else precio_con_margen

    total_piezas = sum((p.get('costo', 0) or 0) for p in todas_las_piezas if p.get('codigo'))
    flete_pieza = (costo / total_piezas * flete) if total_piezas > 0 and flete > 0 else 0
    precio_total = precio_final + flete_pieza

    tiene_stock = bool(pieza.get('deposito'))
    codigo = pieza.get('codigo', '')
    nota = codigo if not tiene_stock else ''
    if not tiene_stock:
        nota = f"{codigo} no disponible"

    nombre = pieza['nombre_original']
    precio_str = f"{precio_total:.2f}".replace('.', ',')

    script = f"""
        () => {{
            var trs = document.querySelectorAll('tr');
            var fila = null;
            for (var i = 0; i < trs.length; i++) {{
                if (trs[i].textContent.includes('{nombre[:20]}')) {{
                    fila = trs[i];
                    break;
                }}
            }}
            if (!fila) throw new Error("Fila no encontrada");

            var inputs = fila.querySelectorAll('input[type="text"]');
            if (inputs.length > 0) {{
                inputs[0].value = '{precio_str}';
            }}

            var selects = fila.querySelectorAll('select');
            if (selects.length >= 1) selects[0].selectedIndex = 1; // Origen Original
            if (selects.length >= 2) selects[1].selectedIndex = 1; // Tipo
            if (selects.length >= 3) {{
                // Stock
                var selStock = selects[2];
                var targetText = '{ "SI" if tiene_stock else "NO" }';
                for (var j=0; j<selStock.options.length; j++) {{
                    if (selStock.options[j].text.toUpperCase().includes(targetText)) {{
                        selStock.selectedIndex = j;
                        break;
                    }}
                }}
            }}

            if ('{nota}') {{
                var obs = fila.querySelector('input[name*="nota"], input[name*="obs"], textarea');
                if (obs) obs.value = '{nota}';
            }}
            return true;
        }}
    """
    try:
        page.evaluate(script)
        page.wait_for_timeout(200)
    except Exception as e:
        raise Exception(f"Error completando fila: {e}")


if __name__ == '__main__':
    pass
