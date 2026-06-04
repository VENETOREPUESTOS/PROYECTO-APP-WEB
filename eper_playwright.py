import os
import threading
import queue
import time
from playwright.sync_api import sync_playwright

_request_queue = queue.Queue()
_response_queue = queue.Queue()
_daemon_started = False

def _start_daemon():
    global _daemon_started
    if not _daemon_started:
        threading.Thread(target=_playwright_worker, daemon=True).start()
        _daemon_started = True

def execute_action(action, **kwargs):
    """
    Punto de entrada principal. Envía la tarea al worker de Playwright 
    que mantiene la ventana abierta indefinidamente.
    """
    _start_daemon()
    _request_queue.put({"action": action, **kwargs})
    return _response_queue.get()

def test_login_eper(usuario, password):
    """Mantiene compatibilidad con el endpoint anterior."""
    return execute_action("login", usuario=usuario, password=password)

def verify_vin_eper(usuario, password, vin):
    """Ingresa un VIN y le da Próxima."""
    return execute_action("verify_vin", usuario=usuario, password=password, vin=vin)

def verify_parts_eper(usuario, password, vin, parts):
    """Verifica si los códigos de pieza existen en las láminas especificadas en ePER."""
    return execute_action("verify_parts", usuario=usuario, password=password, vin=vin, parts=parts)


def navigate_lamina_eper(usuario, password, vin, lamina):
    """Navega a una lámina específica y deja la ventana ahí."""
    return execute_action("navigate_lamina", usuario=usuario, password=password, vin=vin, lamina=lamina)


def _playwright_worker():
    while True:
        try:
            with sync_playwright() as p:
                browser = p.chromium.launch(
                    headless=False,
                    args=['--no-sandbox', '--disable-dev-shm-usage', '--disable-blink-features=AutomationControlled']
                )
                context = browser.new_context(
                    viewport={"width": 1400, "height": 900},
                    user_agent="Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36"
                )
                page = context.new_page()
                page.add_init_script("Object.defineProperty(navigator, 'webdriver', {get: () => undefined})")
                
                while True:
                    task = _request_queue.get()
                    if task is None:
                        return # Exit completely
                        
                    try:
                        action = task["action"]
                        if action == "login":
                            res = _do_login(page, task)
                            _response_queue.put((res["ok"], res["mensaje"]))
                        elif action == "verify_vin":
                            res = _do_verify_vin(page, task)
                            _response_queue.put((res["ok"], res["mensaje"]))
                        elif action == "verify_parts":
                            res = _do_verify_parts(page, task)
                            _response_queue.put(res)
                        elif action == "navigate_lamina":
                            res = _do_navigate_lamina(page, task)
                            _response_queue.put((res["ok"], res["mensaje"]))
                        else:
                            _response_queue.put((False, "Acción desconocida"))
                    except Exception as e:
                        error_msg = str(e)
                        _response_queue.put((False, f"Error interno: {error_msg}"))
                        # Si el navegador o la página fue cerrado, rompemos el bucle interno para recrearlo
                        if "closed" in error_msg.lower() or "target page" in error_msg.lower():
                            print("  [!] Navegador cerrado o desconectado. Reiniciando instancia...")
                            break 
        except Exception as e:
            print(f"  [!] Error fatal en Playwright worker: {e}")
            import time
            time.sleep(2)

def _do_login(page, task):
    usuario = task["usuario"]
    password = task["password"]
    
    # 1. Si ya estamos logueados (vemos el fVIN o no estamos en la página de login)
    if "login" not in page.url.lower():
        # Buscar en frames
        for frame in page.frames:
            if frame.locator("input[id='fVIN']").count() > 0:
                return {"ok": True, "mensaje": "Ya estabas logueado y la ventana sigue activa."}
    
    page.goto("https://eper-ltm.parts.fiat.com/login", wait_until="networkidle")
    page.wait_for_timeout(3000)

    print("  Seleccionando tipo de autenticación...")
    if page.locator("select[name='loginType']").count() > 0:
        page.locator("select[name='loginType']").select_option(value="Fiat AUTO/MyUser/Link.e.entry")
    
    page.wait_for_timeout(1000)
    
    print("  Escribiendo usuario y contraseña...")
    if page.locator("input[name='username']").count() > 0:
        page.locator("input[name='username']").fill(usuario)
        
    if page.locator("input[name='password']").count() > 0:
        page.locator("input[name='password']").fill(password)

    page.wait_for_timeout(1000)
    print("  Haciendo click en iniciar sesión...")
    
    btn = page.locator("button[type='submit'], input[type='submit'], input[value*='og'], button:has-text('Log')").first
    if btn.count() > 0:
        btn.click()
    else:
        page.locator("input[name='password']").press("Enter")

    page.wait_for_timeout(8000)
    
    if page.locator("input[name='password']").is_visible():
        return {"ok": False, "mensaje": f"El formulario sigue ahí. URL: {page.url}"}
        
    page.wait_for_timeout(4000)
    return {"ok": True, "mensaje": f"Login exitoso. URL: {page.url}"}

def _do_verify_vin(page, task):
    vin = task["vin"]
    usuario = task["usuario"]
    password = task["password"]
    
    print(f"  Verificando VIN {vin}...")
    
    # 1. Asegurar login
    for frame in page.frames:
        if frame.locator("input[name='password']").is_visible():
            login_res = _do_login(page, {"usuario": usuario, "password": password})
            if not login_res["ok"]:
                return login_res
            break
            
    # 2. Buscar fVIN en los iframes (esperamos hasta 15 segundos)
    fvin_locator = None
    print("  Buscando casilla de VIN...")
    for _ in range(15):
        for frame in page.frames:
            if frame.locator("input[id='fVIN']").count() > 0:
                fvin_locator = frame.locator("input[id='fVIN']").first
                break
        if fvin_locator is not None:
            break
        page.wait_for_timeout(1000)
                
    if fvin_locator is None:
        return {"ok": False, "mensaje": "No se encontró la casilla para ingresar el VIN (input id='fVIN') después de esperar. Verifica que el login haya sido exitoso."}

    # 3. Ingresar VIN
    print("  Ingresando VIN...")
    fvin_locator.fill(vin)
    fvin_locator.press("Enter")
    
    page.wait_for_timeout(3000)
    
    # 4. Buscar botón Próxima >>
    btn_proxima = None
    for frame in page.frames:
        loc = frame.locator("input.searchFormButton[value*='Próxima'], input.searchFormButton[value*='Next'], input[value*='Próxima']")
        if loc.count() > 0:
            btn_proxima = loc.first
            break
            
    if btn_proxima:
        print("  Haciendo click en Próxima >>...")
        btn_proxima.click()
        page.wait_for_timeout(3000)
        return {"ok": True, "mensaje": f"VIN {vin} verificado correctamente."}
    else:
        return {"ok": False, "mensaje": f"Se ingresó el VIN pero no se encontró el botón 'Próxima >>'."}

def _navigate_to_lamina_ui(page, lam):
    if len(lam) != 8:
        return False, f"Lámina {lam} inválida. Debe tener 8 caracteres."
        
    l1 = lam[0:3]
    l2 = lam[0:5]
    l3 = f"{lam[0:5]}-{lam[5:8]}"
    
    # Buscar el frame del sidebar
    sidebar_frame = None
    for frame in page.frames:
        if frame.locator("span.SideBar-Codice").count() > 0:
            sidebar_frame = frame
            break
            
    if not sidebar_frame:
        page.wait_for_timeout(3000)
        for frame in page.frames:
            if frame.locator("span.SideBar-Codice").count() > 0:
                sidebar_frame = frame
                break
                
    if not sidebar_frame:
        return False, "No se encontró el sidebar."
        
    try:
        # Click nivel 1
        print(f"    Click en {l1}...")
        loc1 = sidebar_frame.locator(f"span.SideBar-Codice:has-text('{l1}')").first
        if loc1.count() > 0:
            loc1.click()
            page.wait_for_timeout(1500)
            
        # Click nivel 2
        print(f"    Click en {l2}...")
        loc2 = sidebar_frame.locator(f"span.SideBar-Codice:has-text('{l2}')").first
        if loc2.count() > 0:
            loc2.click()
            page.wait_for_timeout(1500)
            
        # Click nivel 3
        print(f"    Click en {l3}...")
        loc3 = sidebar_frame.locator(f"span.SideBar-Codice:has-text('{l3}')").first
        if loc3.count() > 0:
            loc3.click()
            page.wait_for_timeout(4000) # Esperar a que cargue la tabla a la derecha
            return True, "Lámina navegada correctamente"
        else:
            return False, f"No se encontró el nivel 3 ({l3})"
            
    except Exception as e:
        return False, f"Error navegando lámina {lam}: {e}"

def _do_navigate_lamina(page, task):
    vin = task["vin"]
    usuario = task["usuario"]
    password = task["password"]
    lam = task["lamina"]
    
    print(f"  Navegando a lámina {lam} para VIN {vin}...")
    
    # 1. Asegurar login y reiniciar VIN (para resetear el sidebar)
    vin_res = _do_verify_vin(page, {"usuario": usuario, "password": password, "vin": vin})
    if not vin_res["ok"]:
        return vin_res
        
    # 2. Navegar en la UI
    ok, msg = _navigate_to_lamina_ui(page, lam)
    return {"ok": ok, "mensaje": msg}

def _do_verify_parts(page, task):
    vin = task["vin"]
    usuario = task["usuario"]
    password = task["password"]
    parts = task.get("parts", [])
    
    print(f"  Verificando piezas para VIN {vin}...")
        
    # 1. Asegurar login y que el VIN esté ingresado UNA VEZ
    vin_res = _do_verify_vin(page, {"usuario": usuario, "password": password, "vin": vin})
    if not vin_res["ok"]:
        return {"ok": False, "mensaje": vin_res["mensaje"], "results": []}
        
    results = []
    
    # 2. Agrupar piezas por lámina
    laminas_dict = {}
    for p in parts:
        lam = str(p.get("lamina", "")).strip()
        if lam:
            if lam not in laminas_dict:
                laminas_dict[lam] = []
            laminas_dict[lam].append(p)
            
    # 3. Navegar cada lámina
    for lam, pts in laminas_dict.items():
        print(f"  Navegando a lámina {lam}...")
        if len(lam) != 8:
            print(f"  Lámina {lam} inválida. Debe tener 8 caracteres (ej: 55401030).")
            for p in pts:
                results.append({"code": p.get("code"), "lamina": lam, "found": False})
            continue
            
        ok, msg = _navigate_to_lamina_ui(page, lam)
        if not ok:
            print(f"  {msg}")
            for p in pts:
                results.append({"code": p.get("code"), "lamina": lam, "found": False})
            continue
                
        # Buscar códigos en el contenido de todos los frames
        htmls = [f.content() for f in page.frames]
        
        for p in pts:
            code = str(p.get("code", "")).strip()
            if not code:
                continue
                
            found = False
            for html in htmls:
                if code in html:
                    found = True
                    break
                    
            results.append({"code": code, "lamina": lam, "found": found})
            
        # Volver atrás 3 veces para resetear el árbol y quedar listos para la siguiente lámina
        print("  Volviendo atrás 3 veces para la próxima lámina...")
        for _ in range(3):
            page.go_back()
            page.wait_for_timeout(1000)
                
    return {"ok": True, "mensaje": "Verificación completada.", "results": results}

