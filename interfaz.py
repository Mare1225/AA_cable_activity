"""
Interfaz gráfica para probar el min cut entre cualquier par de países.

Uso:
    python3 interfaz.py
y abrir http://localhost:8000 en el navegador.

El servidor usa TU código: construir_grafo.cargar_grafo() y
min_cut.corte_minimo(). La página solo dibuja los resultados.
"""

import json
import os
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urlparse

import min_cut
from construir_grafo import cargar_grafo

PUERTO = 8000
CARPETA = os.path.dirname(os.path.abspath(__file__))

nodos, adj = cargar_grafo()
with open(os.path.join(CARPETA, "grafo.json"), encoding="utf-8") as f:
    aristas = json.load(f)["aristas"]

PAISES = sorted({a["pais"] for a in nodos.values() if a["tipo"] == "ciudad" and a.get("pais")})
RESTO = "__RESTO_DEL_MUNDO__"


def datos_grafo():
    """Nodos y aristas en un formato liviano para dibujarlos en el mapa."""
    return {
        "nodos": {n: [a["lon"], a["lat"], a["tipo"], a["nombre"], a.get("pais")]
                  for n, a in nodos.items()},
        "aristas": [[e["u"], e["v"], [t["cable"] for t in e["tramos"]]] for e in aristas],
        "paises": PAISES,
    }


def consultar(origen, destino, modelo):
    origen = set(origen)
    if RESTO in destino:
        destino = set(PAISES) - origen
    else:
        destino = set(destino) - origen
    if not origen or not destino:
        return {"error": "Elige al menos un país de origen y uno de destino distintos."}

    valor, cortados = min_cut.corte_minimo(nodos, adj, origen, destino, modelo)
    cables = sorted({c["cable"] for c in cortados})

    # Qué aristas resaltar en el mapa
    if modelo == "tramos":
        resaltar = [list(c["entre"]) for c in cortados]
        detalle = [{"cable": c["cable"], "desde": nodos[c["entre"][0]]["nombre"],
                    "hasta": nodos[c["entre"][1]]["nombre"], "km": c["km"]} for c in cortados]
    else:  # en el modelo cables falla el cable completo: se resaltan todos sus tramos
        cs = set(cables)
        resaltar = [[e["u"], e["v"]] for e in aristas if cs & {t["cable"] for t in e["tramos"]}]
        detalle = [{"cable": c} for c in cables]

    return {
        "valor": valor,
        "cables": cables,
        "detalle": detalle,
        "resaltar": resaltar,
        "origen": min_cut.ciudades_de(nodos, origen),
        "destino": min_cut.ciudades_de(nodos, destino),
    }


class Manejador(BaseHTTPRequestHandler):
    def responder(self, codigo, cuerpo, tipo):
        datos = cuerpo.encode("utf-8") if isinstance(cuerpo, str) else cuerpo
        self.send_response(codigo)
        self.send_header("Content-Type", tipo)
        self.send_header("Content-Length", str(len(datos)))
        self.end_headers()
        self.wfile.write(datos)

    def do_GET(self):
        url = urlparse(self.path)
        if url.path == "/":
            with open(os.path.join(CARPETA, "interfaz.html"), "rb") as f:
                self.responder(200, f.read(), "text/html; charset=utf-8")
        elif url.path == "/api/grafo":
            self.responder(200, json.dumps(datos_grafo()), "application/json")
        elif url.path == "/api/corte":
            q = parse_qs(url.query)
            origen = [p for p in q.get("origen", [""])[0].split("|") if p]
            destino = [p for p in q.get("destino", [""])[0].split("|") if p]
            modelo = q.get("modelo", ["cables"])[0]
            if modelo not in ("cables", "tramos"):
                modelo = "cables"
            self.responder(200, json.dumps(consultar(origen, destino, modelo)), "application/json")
        else:
            self.responder(404, "No encontrado", "text/plain; charset=utf-8")

    def log_message(self, *args):
        pass  # sin ruido en la terminal


if __name__ == "__main__":
    print(f"Interfaz lista en http://localhost:{PUERTO}  (Ctrl+C para salir)")
    ThreadingHTTPServer(("127.0.0.1", PUERTO), Manejador).serve_forever()
