"""
Construye el grafo de cables submarinos para usarlo con min cut.

Especificaciones del grafo:
  1. Una arista = un tramo físico de cable (algo que se corta una vez).
  2. Nodos = ciudades (landing points) + branching units (BU).
  3. Peso de la arista = capacidad (1 por tramo). Los km se guardan aparte.
  4. Aristas paralelas (dos tramos que unen los mismos nodos) se SUMAN.
  5. Los cables planeados (is_planned) se excluyen por defecto.

Fuente de datos: TeleGeography, submarinecablemap.com (CC BY-NC-SA 3.0).

Uso:
  python3 construir_grafo.py                       # sin cables planeados
  python3 construir_grafo.py --incluir-planeados   # con cables planeados

Salida: grafo.json  (o grafo_con_planeados.json)
"""

import json
import math
import os
import sys
import urllib.request
from collections import defaultdict
from concurrent.futures import ThreadPoolExecutor

BASE = "https://www.submarinecablemap.com/api/v3"
CARPETA_DATOS = "data"

SNAP_KM = 5   # una ciudad a más de 5 km del trazado de su cable se descarta
UNIR_KM = 2   # extremos de línea a menos de 2 km se consideran el mismo punto
REPARAR_KM = 300  # máx. distancia para conectar una línea que termina en el mar


# ---------------------------------------------------------------------------
# 1. Descarga de datos (una sola vez; después se leen del disco)
# ---------------------------------------------------------------------------

def descargar(url, ruta):
    """Descarga url a ruta solo si el archivo todavía no existe."""
    if not os.path.exists(ruta):
        os.makedirs(os.path.dirname(ruta), exist_ok=True)
        urllib.request.urlretrieve(url, ruta)
    with open(ruta, encoding="utf-8") as f:
        return json.load(f)


def cargar_datos():
    lista = descargar(f"{BASE}/cable/all.json", f"{CARPETA_DATOS}/all.json")
    puntos = descargar(f"{BASE}/landing-point/landing-point-geo.json",
                       f"{CARPETA_DATOS}/landing-point-geo.json")
    trazados = descargar(f"{BASE}/cable/cable-geo.json",
                         f"{CARPETA_DATOS}/cable-geo.json")

    # Detalle de cada cable (714 archivos). 8 descargas en paralelo.
    def detalle(c):
        return descargar(f"{BASE}/cable/{c['id']}.json",
                         f"{CARPETA_DATOS}/cables/{c['id']}.json")
    with ThreadPoolExecutor(8) as ex:
        detalles = {d["id"]: d for d in ex.map(detalle, lista)}

    return puntos, trazados, detalles


# ---------------------------------------------------------------------------
# 2. Utilidades geométricas
# ---------------------------------------------------------------------------

def haversine(a, b):
    """Distancia en km entre dos puntos [lon, lat] sobre la Tierra."""
    lon1, lat1, lon2, lat2 = map(math.radians, (*a, *b))
    h = (math.sin((lat2 - lat1) / 2) ** 2
         + math.cos(lat1) * math.cos(lat2) * math.sin((lon2 - lon1) / 2) ** 2)
    return 2 * 6371 * math.asin(math.sqrt(min(1.0, h)))


def llave(p):
    """Punto -> tupla redondeada (~1 m), para usarla como nodo."""
    return (round(p[0], 5), round(p[1], 5))


# ---------------------------------------------------------------------------
# 3. Grafo geométrico de UN cable: cada punto del dibujo es un nodo
# ---------------------------------------------------------------------------

def grafo_geometrico(lineas):
    """adj[u][v] = km entre dos puntos consecutivos del trazado."""
    adj = defaultdict(dict)
    for linea in lineas:
        for a, b in zip(linea, linea[1:]):
            ka, kb = llave(a), llave(b)
            if ka != kb:
                adj[ka][kb] = adj[kb][ka] = haversine(a, b)

    # Unir huecos pequeños entre extremos de líneas distintas.
    extremos = list({llave(l[0]) for l in lineas} | {llave(l[-1]) for l in lineas})
    for i in range(len(extremos)):
        for j in range(i + 1, len(extremos)):
            u, v = extremos[i], extremos[j]
            if v not in adj[u]:
                d = haversine(u, v)
                if d < UNIR_KM:
                    adj[u][v] = adj[v][u] = d
    return adj


def ubicar_ciudades(adj, ciudades, coords, avisos):
    """
    Asigna cada ciudad al punto del trazado más cercano.
    Devuelve terminal[punto] = id_ciudad.
    """
    puntos = list(adj)
    terminal = {}
    for c in ciudades:
        if c["id"] not in coords:
            avisos["ciudad_sin_coordenadas"] += 1
            continue
        pos = coords[c["id"]]
        p = min(puntos, key=lambda q: haversine(pos, q))
        d = haversine(pos, p)
        if d > SNAP_KM:
            avisos["ciudad_lejos_del_trazado"] += 1
            continue
        if p in terminal:
            # Dos ciudades caen en el mismo punto: la segunda se cuelga
            # de ese punto con un nodo propio, ubicado en sus coordenadas.
            nuevo = llave(pos)
            while nuevo in adj:      # (si coincide con un punto existente, se corre ~1 m)
                nuevo = (round(nuevo[0] + 0.00001, 5), nuevo[1])
            d = max(d, haversine(nuevo, p))
            adj[nuevo][p] = adj[p][nuevo] = d
            p = nuevo
        terminal[p] = c["id"]
    return terminal


def piezas(adj):
    """pieza[punto] = número de la pieza (componente conexa) del dibujo."""
    pieza = {}
    for s in adj:
        if s in pieza:
            continue
        pieza[s] = s
        pila = [s]
        while pila:
            u = pila.pop()
            for v in adj[u]:
                if v not in pieza:
                    pieza[v] = s
                    pila.append(v)
    return pieza


def proyectar(p, a, b):
    """Punto del segmento a-b más cercano a p (aproximación plana en grados)."""
    dx, dy = b[0] - a[0], b[1] - a[1]
    largo2 = dx * dx + dy * dy
    t = 0.0 if largo2 == 0 else ((p[0] - a[0]) * dx + (p[1] - a[1]) * dy) / largo2
    t = max(0.0, min(1.0, t))
    return (a[0] + t * dx, a[1] + t * dy)


def reparar_extremos(adj, terminal, avisos):
    """
    Un cable real no termina en medio del mar. Si una línea termina en un
    punto suelto (grado 1, que no es ciudad), el dibujo está incompleto:
    se conecta al segmento más cercano de OTRA pieza del mismo cable,
    creando ahí un punto nuevo (que normalmente será una branching unit).
    Se repara primero el hueco más pequeño y se repite.
    """
    while True:
        pieza = piezas(adj)
        segmentos = [(u, v) for u in adj for v in adj[u] if u < v]
        mejor = None  # (km, extremo, u, v, punto_proyectado)
        for e in adj:
            if len(adj[e]) != 1 or e in terminal:
                continue
            for u, v in segmentos:
                if pieza[u] == pieza[e]:
                    continue
                q = proyectar(e, u, v)
                d = haversine(e, q)
                if d <= REPARAR_KM and (mejor is None or d < mejor[0]):
                    mejor = (d, e, u, v, q)
        if mejor is None:
            return
        d, e, u, v, q = mejor
        q = llave(q)
        if q not in (u, v):          # partir el segmento u-v en q
            del adj[u][v], adj[v][u]
            adj[u][q] = adj[q][u] = haversine(u, q)
            adj[q][v] = adj[v][q] = haversine(q, v)
        adj[e][q] = adj[q][e] = d
        avisos["extremo_reparado"] += 1


def podar_colas(adj, terminal):
    """
    Quita repetidamente los puntos de grado <= 1 que no son ciudades:
    son colas del dibujo que no llevan a ninguna parte.
    """
    pendientes = [u for u in adj if len(adj[u]) <= 1 and u not in terminal]
    while pendientes:
        u = pendientes.pop()
        if u not in adj or u in terminal or len(adj[u]) > 1:
            continue
        for v in list(adj[u]):
            del adj[v][u]
            if len(adj[v]) <= 1 and v not in terminal:
                pendientes.append(v)
        del adj[u]


def tramos_del_cable(adj, terminal):
    """
    Contrae el trazado: los nodos importantes son las ciudades y las
    branching units (grado >= 3). Cada cadena de puntos de grado 2 entre
    dos nodos importantes se convierte en UN tramo con sus km sumados.
    Devuelve (lista de tramos (u, v, km), conjunto de BUs).
    """
    bus = {u for u in adj if len(adj[u]) >= 3 and u not in terminal}
    importantes = set(terminal) | bus
    usadas = set()  # aristas del dibujo ya recorridas
    tramos = []
    for inicio in importantes:
        for siguiente in adj[inicio]:
            if frozenset((inicio, siguiente)) in usadas:
                continue
            anterior, actual = inicio, siguiente
            km = adj[inicio][siguiente]
            usadas.add(frozenset((anterior, actual)))
            while actual not in importantes:
                # actual tiene grado 2: seguir por el vecino que no es anterior
                proximo = next(v for v in adj[actual] if v != anterior)
                km += adj[actual][proximo]
                usadas.add(frozenset((actual, proximo)))
                anterior, actual = actual, proximo
            if actual != inicio:  # un lazo de vuelta al mismo nodo no se corta
                tramos.append((inicio, actual, km))
    return tramos, bus


# ---------------------------------------------------------------------------
# 4. Grafo global
# ---------------------------------------------------------------------------

def construir(incluir_planeados=False):
    puntos, trazados, detalles = cargar_datos()

    coords = {f["properties"]["id"]: f["geometry"]["coordinates"]
              for f in puntos["features"]}

    # Un cable puede venir partido en varias features: se juntan sus líneas.
    lineas_por_cable = defaultdict(list)
    for f in trazados["features"]:
        lineas_por_cable[f["properties"]["id"]] += f["geometry"]["coordinates"]

    nodos = {}                     # id -> atributos
    aristas = {}                   # (u, v) con u < v -> {capacidad, tramos}
    avisos = defaultdict(int)

    for cid, lineas in lineas_por_cable.items():
        det = detalles.get(cid)
        if det is None:
            avisos["cable_sin_detalle"] += 1
            continue
        if det.get("is_planned") and not incluir_planeados:
            avisos["cable_planeado_excluido"] += 1
            continue

        adj = grafo_geometrico(lineas)
        terminal = ubicar_ciudades(adj, det["landing_points"], coords, avisos)
        if not terminal:
            avisos["cable_sin_ciudades_ubicadas"] += 1
            continue
        reparar_extremos(adj, terminal, avisos)
        podar_colas(adj, terminal)
        tramos, bus = tramos_del_cable(adj, terminal)

        # Nombre global de cada nodo importante de este cable.
        nombre = {}
        for p, ciudad in terminal.items():
            nombre[p] = ciudad
            if ciudad not in nodos:
                info = next(c for c in det["landing_points"] if c["id"] == ciudad)
                lon, lat = coords[ciudad]
                nodos[ciudad] = {"tipo": "ciudad", "nombre": info["name"],
                                 "pais": info.get("country"), "lon": lon, "lat": lat}
        # Las BUs pertenecen a un solo cable: dos cables que se cruzan
        # en el mapa NO están conectados en ese cruce.
        for k, p in enumerate(sorted(bus)):
            nombre[p] = f"bu:{cid}:{k}"
            nodos[nombre[p]] = {"tipo": "bu", "nombre": f"BU {k} de {det['name']}",
                                "cable": cid, "lon": p[0], "lat": p[1]}

        for u, v, km in tramos:
            a, b = sorted((nombre[u], nombre[v]))
            arista = aristas.setdefault((a, b), {"capacidad": 0, "tramos": []})
            arista["capacidad"] += 1                     # paralelas se SUMAN
            arista["tramos"].append({"cable": det["name"], "km": round(km, 1)})

    return nodos, aristas, avisos


def guardar(nodos, aristas, ruta):
    datos = {
        "fuente": "TeleGeography, submarinecablemap.com (CC BY-NC-SA 3.0)",
        "nodos": [{"id": n, **attr} for n, attr in sorted(nodos.items())],
        "aristas": [{"u": u, "v": v, **attr} for (u, v), attr in sorted(aristas.items())],
    }
    with open(ruta, "w", encoding="utf-8") as f:
        json.dump(datos, f, ensure_ascii=False, indent=1)


def cargar_grafo(ruta="grafo.json"):
    """
    Lee el grafo guardado y devuelve (nodos, adj) donde
    adj[u][v] = capacidad (no dirigido: adj[u][v] == adj[v][u]).
    Esto es lo que tu algoritmo de min cut va a recibir.
    """
    with open(ruta, encoding="utf-8") as f:
        datos = json.load(f)
    nodos = {n["id"]: n for n in datos["nodos"]}
    adj = defaultdict(dict)
    for e in datos["aristas"]:
        adj[e["u"]][e["v"]] = e["capacidad"]
        adj[e["v"]][e["u"]] = e["capacidad"]
    return nodos, adj


if __name__ == "__main__":
    con_planeados = "--incluir-planeados" in sys.argv
    nodos, aristas, avisos = construir(con_planeados)
    salida = "grafo_con_planeados.json" if con_planeados else "grafo.json"
    guardar(nodos, aristas, salida)

    n_ciudades = sum(1 for n in nodos.values() if n["tipo"] == "ciudad")
    print(f"Nodos: {len(nodos)} ({n_ciudades} ciudades, {len(nodos) - n_ciudades} branching units)")
    print(f"Aristas: {len(aristas)} (capacidad total {sum(a['capacidad'] for a in aristas.values())})")
    print("Avisos:", dict(avisos))
    print(f"Guardado en {salida}")
