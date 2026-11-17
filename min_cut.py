"""
Min cut sobre el grafo de cables submarinos (grafo.json).

Algoritmo: Edmonds–Karp (Ford–Fulkerson con BFS) para el flujo máximo.
Por el teorema max-flow / min-cut, el valor del flujo máximo entre s y t
es igual a la capacidad del corte mínimo que separa s de t.

Dos modelos de falla (ver EXPLICACION.md):
  - "tramos": cada arista es un tramo físico de cable (capacidad = nº de
              tramos en paralelo). Un corte = cortes físicos en el mar.
  - "cables": cada cable es un nodo con capacidad 1. Un corte = cables que
              fallan COMPLETOS. Responde literalmente "¿cuántos cables?".

Uso:  python3 min_cut.py        (primero: python3 construir_grafo.py)
"""

import json
from collections import defaultdict, deque

from construir_grafo import cargar_grafo

INF = float("inf")
FUENTE, SUMIDERO = "__S__", "__T__"

LATAM = ["Ecuador", "Colombia", "Peru", "Chile", "Argentina", "Uruguay",
         "Brazil", "Venezuela", "Panama", "Mexico"]
EEUU = "United States"


# ---------------------------------------------------------------------------
# 1. Red de flujo
# ---------------------------------------------------------------------------

class Red:
    """Grafo dirigido con capacidades: cap[u][v]."""

    def __init__(self):
        self.cap = defaultdict(dict)

    def arco(self, u, v, c):
        """Arco dirigido u->v con capacidad c (y su reverso residual en 0)."""
        self.cap[u][v] = self.cap[u].get(v, 0) + c
        self.cap[v].setdefault(u, 0)

    def arista(self, u, v, c):
        """Arista NO dirigida = dos arcos de capacidad c."""
        self.arco(u, v, c)
        self.arco(v, u, c)


def red_por_tramos(adj):
    """Modelo 'tramos': la red es directamente el grafo construido."""
    red = Red()
    for u in adj:
        for v, c in adj[u].items():
            if u < v:
                red.arista(u, v, c)
    return red


def red_por_cables(ruta="grafo.json"):
    """
    Modelo 'cables': cada cable es un nodo partido en dos (entrada -> salida)
    con capacidad 1 entre ambos. Cada ciudad que toca el cable se conecta con
    capacidad infinita: ciudad -> entrada y salida -> ciudad.
    Cortar el arco entrada->salida = ese cable falla completo (cuesta 1).
    """
    with open(ruta, encoding="utf-8") as f:
        datos = json.load(f)
    tipo = {n["id"]: n["tipo"] for n in datos["nodos"]}
    ciudades_de = defaultdict(set)
    for e in datos["aristas"]:
        for t in e["tramos"]:
            for x in (e["u"], e["v"]):
                if tipo[x] == "ciudad":
                    ciudades_de[t["cable"]].add(x)
    red = Red()
    for cable, ciudades in ciudades_de.items():
        entrada, salida = ("in", cable), ("out", cable)
        red.arco(entrada, salida, 1)
        for c in ciudades:
            red.arco(c, entrada, INF)
            red.arco(salida, c, INF)
    return red


def conectar_extremos(red, origen, destino):
    """Superfuente -> cada ciudad de origen; cada ciudad de destino -> supersumidero."""
    for c in origen:
        red.arco(FUENTE, c, INF)
    for c in destino:
        red.arco(c, SUMIDERO, INF)


# ---------------------------------------------------------------------------
# 2. Edmonds–Karp
# ---------------------------------------------------------------------------

def flujo_maximo(red, s, t):
    """
    Devuelve (valor del flujo máximo, conjunto S alcanzable desde s en la
    red residual final). S es el lado de la fuente del corte mínimo.
    """
    flujo = defaultdict(lambda: defaultdict(int))
    total = 0
    while True:
        # BFS en la red residual: solo arcos con capacidad sobrante > 0
        padre = {s: None}
        cola = deque([s])
        while cola and t not in padre:
            u = cola.popleft()
            for v, c in red.cap[u].items():
                if v not in padre and c - flujo[u][v] > 0:
                    padre[v] = u
                    cola.append(v)
        if t not in padre:
            return total, set(padre)   # no hay más caminos: terminamos

        # Cuello de botella del camino encontrado
        cuello, v = INF, t
        while padre[v] is not None:
            u = padre[v]
            cuello = min(cuello, red.cap[u][v] - flujo[u][v])
            v = u

        # Empujar flujo (y descontarlo en sentido contrario)
        v = t
        while padre[v] is not None:
            u = padre[v]
            flujo[u][v] += cuello
            flujo[v][u] -= cuello
            v = u
        total += cuello


def arcos_del_corte(red, S):
    """Arcos originales (cap > 0) que van de S hacia fuera de S."""
    return [(u, v) for u in S for v, c in red.cap[u].items()
            if v not in S and c > 0]


# ---------------------------------------------------------------------------
# 3. Consulta: país(es) origen vs país(es) destino
# ---------------------------------------------------------------------------

def ciudades_de(nodos, paises):
    return [n for n, a in nodos.items() if a["tipo"] == "ciudad" and a.get("pais") in paises]


def corte_minimo(nodos, adj, origen, destino, modelo="tramos", detalle=False):
    """
    origen, destino: conjuntos de países.
    Devuelve (valor, lista de cables del corte).
    """
    red = red_por_tramos(adj) if modelo == "tramos" else red_por_cables()
    o, d = ciudades_de(nodos, origen), ciudades_de(nodos, destino)
    conectar_extremos(red, o, d)
    valor, S = flujo_maximo(red, FUENTE, SUMIDERO)

    cortados = []
    for u, v in arcos_del_corte(red, S):
        if modelo == "cables":
            cortados.append({"cable": u[1]})
        else:
            for t in tramo_info[(min(u, v), max(u, v))]:
                cortados.append({"cable": t["cable"], "entre": (u, v), "km": t["km"]})
    return valor, cortados


# Información de los tramos para poder decir QUÉ se corta.
with open("grafo.json", encoding="utf-8") as _f:
    tramo_info = {(e["u"], e["v"]): e["tramos"] for e in json.load(_f)["aristas"]}


def nombre(nodos, n):
    return nodos[n]["nombre"] if n in nodos else n


# ---------------------------------------------------------------------------
# 4. Los tres casos
# ---------------------------------------------------------------------------

def caso_ecuador(nodos, adj):
    print("=" * 70)
    print("CASO 0. Ecuador -> Estados Unidos")
    print("=" * 70)
    for modelo in ("tramos", "cables"):
        valor, cortados = corte_minimo(nodos, adj, {"Ecuador"}, {EEUU}, modelo)
        print(f"\nModelo '{modelo}': corte mínimo = {valor}")
        for c in cortados:
            if modelo == "tramos":
                a, b = c["entre"]
                print(f"  - {c['cable']}: tramo {nombre(nodos, a)} -- {nombre(nodos, b)} ({c['km']} km)")
            else:
                print(f"  - {c['cable']}")


def caso_ranking(nodos, adj):
    print("\n" + "=" * 70)
    print("CASO 1. Ranking de resiliencia (América Latina)")
    print("=" * 70)
    filas = []
    for p in LATAM:
        t_us, cab_us = corte_minimo(nodos, adj, {p}, {EEUU}, "tramos")
        c_us, _ = corte_minimo(nodos, adj, {p}, {EEUU}, "cables")
        resto = {a.get("pais") for a in nodos.values() if a["tipo"] == "ciudad"} - {p}
        c_mundo, _ = corte_minimo(nodos, adj, {p}, resto, "cables")
        filas.append((p, c_us, t_us, c_mundo, sorted({c["cable"] for c in cab_us})))
    filas.sort(key=lambda f: (-f[1], -f[3], f[0]))
    print(f"\n{'País':<11}{'cables→EE.UU.':>14}{'tramos→EE.UU.':>15}{'cables→mundo':>14}")
    for p, c_us, t_us, c_mundo, _ in filas:
        print(f"{p:<11}{c_us:>14}{t_us:>15}{c_mundo:>14}")
    return filas


def caso_mundo(nodos, adj):
    print("\n" + "=" * 70)
    print("CASO 2. País más resiliente del mundo")
    print("=" * 70)
    paises = sorted({a.get("pais") for a in nodos.values() if a["tipo"] == "ciudad"} - {None})
    res = []
    for p in paises:
        resto = set(paises) - {p}
        c_mundo, _ = corte_minimo(nodos, adj, {p}, resto, "cables")
        c_us = None if p == EEUU else corte_minimo(nodos, adj, {p}, {EEUU}, "cables")[0]
        res.append((p, c_mundo, c_us, len(ciudades_de(nodos, {p}))))
    print("\nTop 10 por cables -> resto del mundo:")
    for p, cm, cu, n in sorted(res, key=lambda r: -r[1])[:10]:
        print(f"  {p:<22} {cm:>4} cables   (hacia EE.UU.: {cu}, ciudades costeras: {n})")
    print("\nTop 10 por cables -> EE.UU.:")
    for p, cm, cu, n in sorted([r for r in res if r[2] is not None], key=lambda r: -r[2])[:10]:
        print(f"  {p:<22} {cu:>4} cables   (hacia el mundo: {cm})")
    print("\nPaíses con corte 0 hacia el mundo (aislados en el modelo):",
          [p for p, cm, _, _ in res if cm == 0])
    return res


if __name__ == "__main__":
    nodos, adj = cargar_grafo()
    caso_ecuador(nodos, adj)
    caso_ranking(nodos, adj)
    caso_mundo(nodos, adj)
