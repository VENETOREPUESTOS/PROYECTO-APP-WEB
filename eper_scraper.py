"""
eper_scraper.py
Scraper para ePER Fiat (eper-ltm.parts.fiat.com)
Mantiene sesión, busca piezas por VIN o descripción.
pip install requests beautifulsoup4 lxml
"""

import requests
from bs4 import BeautifulSoup
import json
import re
import time
import os

BASE_URL = "https://eper-ltm.parts.fiat.com"
SESSION_FILE = os.path.join(os.path.dirname(__file__), "eper_session.json")


class EperScraper:
    def __init__(self):
        self.session = requests.Session()
        self.session.headers.update({
            "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36",
            "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
            "Accept-Language": "es-AR,es;q=0.9,en;q=0.8",
            "Accept-Encoding": "gzip, deflate, br",
        })
        self.logged_in = False
        self.username = ""
        self.password = ""

    # ── AUTENTICACIÓN ──────────────────────────────────────────────────────────

    def login(self, username, password):
        """Inicia sesión en ePER. Retorna True si OK."""
        self.username = username
        self.password = password

        try:
            # 1. GET de la página de login para obtener tokens/cookies
            r = self.session.get(f"{BASE_URL}/login", timeout=15)
            r.raise_for_status()

            soup = BeautifulSoup(r.text, "lxml")

            # Buscar campos hidden del formulario
            form = soup.find("form")
            payload = {}
            if form:
                for inp in form.find_all("input", {"type": "hidden"}):
                    if inp.get("name"):
                        payload[inp["name"]] = inp.get("value", "")

            # Campos de login
            payload["username"] = username
            payload["password"] = password
            payload["authentication"] = "Fiat AUTO/MyUser/Link.e.entry CSPS/ePER"

            # Buscar action del form
            action = form.get("action", "/login") if form else "/login"
            if not action.startswith("http"):
                action = BASE_URL + action

            # 2. POST login
            r2 = self.session.post(action, data=payload, timeout=15, allow_redirects=True)
            r2.raise_for_status()

            # Verificar si hay error de contraseña expirada u otro
            soup2 = BeautifulSoup(r2.text, "lxml")
            
            # Detectar error
            error_msgs = ["password has expired", "senha expirou", "contraseña expiró"]
            page_text = r2.text.lower()
            for msg in error_msgs:
                if msg in page_text:
                    return False, "Contraseña expirada. Actualizá la contraseña en el portal."

            # Detectar login exitoso: debería redirigir a la home/catálogo
            if "login" in r2.url.lower() and r2.url != f"{BASE_URL}/":
                return False, "Credenciales incorrectas o sesión no iniciada."

            self.logged_in = True
            print(f"[ePER] Login OK como {username}")
            return True, "OK"

        except requests.exceptions.RequestException as e:
            return False, f"Error de red: {str(e)}"

    def ensure_logged_in(self):
        """Reintenta login si la sesión expiró."""
        if not self.logged_in:
            ok, msg = self.login(self.username, self.password)
            if not ok:
                raise Exception(f"No se pudo iniciar sesión: {msg}")

    # ── BÚSQUEDA POR VIN ───────────────────────────────────────────────────────

    def buscar_por_vin(self, vin):
        """
        Busca un VIN en ePER.
        Retorna dict con datos del vehículo o error.
        """
        self.ensure_logged_in()
        vin = vin.upper().strip()

        try:
            # ePER usa una URL tipo /searchVin o parámetro GET
            # Explorar endpoints conocidos
            endpoints = [
                f"{BASE_URL}/vehicleSearch?vin={vin}",
                f"{BASE_URL}/parts/searchVin?vin={vin}",
                f"{BASE_URL}/eper/searchVin?vin={vin}&brand=F",
            ]

            for url in endpoints:
                r = self.session.get(url, timeout=15)
                if r.status_code == 200 and vin in r.text.upper():
                    return self._parsear_datos_vehiculo(r.text, vin)

            # Fallback: POST a búsqueda
            r = self.session.post(
                f"{BASE_URL}/parts/search",
                data={"vin": vin, "brand": "F"},
                timeout=15
            )
            if r.status_code == 200:
                return self._parsear_datos_vehiculo(r.text, vin)

            return {"error": f"VIN {vin} no encontrado en ePER"}

        except Exception as e:
            return {"error": str(e)}

    def _parsear_datos_vehiculo(self, html, vin):
        """Extrae datos del vehículo del HTML de ePER."""
        soup = BeautifulSoup(html, "lxml")
        datos = {"vin": vin}

        # ePER típicamente muestra: modelo, versión, año, motor
        # Los selectores exactos se ajustan según la respuesta real
        for label_text in ["modelo", "model", "version", "versión", "motor", "engine", "año", "year"]:
            cell = soup.find(string=re.compile(label_text, re.I))
            if cell:
                parent = cell.parent
                if parent:
                    next_td = parent.find_next_sibling("td")
                    if next_td:
                        datos[label_text] = next_td.get_text(strip=True)

        # Buscar tabla con info del vehículo
        tables = soup.find_all("table")
        for table in tables:
            rows = table.find_all("tr")
            for row in rows:
                cells = row.find_all(["td", "th"])
                if len(cells) >= 2:
                    key = cells[0].get_text(strip=True).lower()
                    val = cells[1].get_text(strip=True)
                    if key and val and len(key) < 30:
                        datos[key] = val

        return datos

    # ── NAVEGACIÓN DEL CATÁLOGO ────────────────────────────────────────────────

    def get_modelos(self, marca="F"):
        """Lista los modelos disponibles para la marca."""
        self.ensure_logged_in()
        try:
            r = self.session.get(f"{BASE_URL}/parts/models?brand={marca}", timeout=15)
            soup = BeautifulSoup(r.text, "lxml")
            modelos = []
            for item in soup.find_all(["option", "li", "a"]):
                txt = item.get_text(strip=True)
                val = item.get("value", item.get("href", ""))
                if txt and val:
                    modelos.append({"nombre": txt, "codigo": val})
            return modelos
        except Exception as e:
            return []

    def get_grupos_funcionales(self, catalogo_id):
        """Retorna los grupos funcionales de un catálogo."""
        self.ensure_logged_in()
        try:
            r = self.session.get(
                f"{BASE_URL}/parts/groups?catalogId={catalogo_id}",
                timeout=15
            )
            soup = BeautifulSoup(r.text, "lxml")
            grupos = []
            for item in soup.find_all(["option", "tr", "li"]):
                txt = item.get_text(strip=True)
                val = item.get("value", "")
                if txt and val and len(txt) > 2:
                    grupos.append({"nombre": txt, "codigo": val})
            return grupos
        except Exception as e:
            return []

    # ── BÚSQUEDA POR CÓDIGO DE PIEZA ───────────────────────────────────────────

    def buscar_por_codigo(self, codigo):
        """
        Busca una pieza por su código/número de parte.
        Retorna lista de resultados con descripción, precio, aplicaciones.
        """
        self.ensure_logged_in()
        codigo = codigo.strip().upper()

        try:
            # Endpoint de búsqueda por código (ajustar según respuesta real)
            urls_a_probar = [
                f"{BASE_URL}/parts/searchByCode?code={codigo}&brand=F",
                f"{BASE_URL}/eper/search?productCode={codigo}",
            ]

            for url in urls_a_probar:
                r = self.session.get(url, timeout=15)
                if r.status_code == 200 and len(r.text) > 100:
                    resultado = self._parsear_resultados_busqueda(r.text, codigo)
                    if resultado:
                        return resultado

            # Intento POST
            r = self.session.post(
                f"{BASE_URL}/parts/search",
                data={"productCode": codigo, "brand": "F", "searchType": "code"},
                timeout=15
            )
            return self._parsear_resultados_busqueda(r.text, codigo)

        except Exception as e:
            return [{"error": str(e)}]

    def _parsear_resultados_busqueda(self, html, codigo_buscado):
        """Extrae resultados de búsqueda del HTML."""
        soup = BeautifulSoup(html, "lxml")
        resultados = []

        # Buscar tablas de resultados (estructura típica de ePER)
        tables = soup.find_all("table")
        for table in tables:
            rows = table.find_all("tr")
            header = []
            for i, row in enumerate(rows):
                cells = row.find_all(["th", "td"])
                texts = [c.get_text(strip=True) for c in cells]
                if i == 0:
                    header = [t.lower() for t in texts]
                    continue
                if len(texts) >= 2:
                    item = {}
                    for j, h in enumerate(header):
                        if j < len(texts):
                            item[h] = texts[j]
                    if any(codigo_buscado in v.upper() for v in item.values()):
                        resultados.append(item)

        # Si no hay tabla, buscar en listas o divs
        if not resultados:
            for div in soup.find_all(["div", "span"], class_=re.compile("part|pieza|result", re.I)):
                txt = div.get_text(strip=True)
                if codigo_buscado in txt.upper():
                    resultados.append({"descripcion": txt, "codigo": codigo_buscado})

        return resultados

    # ── EXPLORACIÓN DE ESTRUCTURA (helper de diagnóstico) ─────────────────────

    def explorar_estructura(self, url_relativa=""):
        """
        Herramienta de diagnóstico: devuelve links y forms de una URL.
        Útil para mapear el sitio tras el login.
        """
        self.ensure_logged_in()
        try:
            url = f"{BASE_URL}/{url_relativa.lstrip('/')}" if url_relativa else BASE_URL
            r = self.session.get(url, timeout=15)
            soup = BeautifulSoup(r.text, "lxml")

            links = []
            for a in soup.find_all("a", href=True):
                href = a["href"]
                if href.startswith("/") or BASE_URL in href:
                    links.append({"texto": a.get_text(strip=True), "href": href})

            forms = []
            for form in soup.find_all("form"):
                fields = []
                for inp in form.find_all(["input", "select"]):
                    fields.append({
                        "name": inp.get("name"),
                        "type": inp.get("type", "select"),
                        "value": inp.get("value", "")
                    })
                forms.append({
                    "action": form.get("action"),
                    "method": form.get("method", "get"),
                    "fields": fields
                })

            iframes = [f.get("src") for f in soup.find_all("iframe") if f.get("src")]

            return {
                "url": url,
                "status": r.status_code,
                "title": soup.title.string if soup.title else "",
                "links": links[:30],
                "forms": forms,
                "iframes": iframes,
            }
        except Exception as e:
            return {"error": str(e)}


# ── SINGLETON GLOBAL ───────────────────────────────────────────────────────────
_scraper = None

def get_scraper():
    global _scraper
    if _scraper is None:
        _scraper = EperScraper()
    return _scraper
