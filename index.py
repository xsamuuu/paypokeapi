from flask import Flask, render_template, request, url_for
import requests
from functools import lru_cache
from math import ceil
from urllib.parse import urlencode

app = Flask(__name__)
POKEAPI_BASE = "https://pokeapi.co/api/v2/"

# IDs por generación (Gen 1–9)
GEN_ID_RANGES = {
    1: (1, 151),
    2: (152, 251),
    3: (252, 386),
    4: (387, 493),
    5: (494, 649),
    6: (650, 721),
    7: (722, 809),
    8: (810, 898),   # puedes ampliar a 905 si deseas
    9: (906, 1025),
}

TYPE_OPTIONS = [
    "normal","fire","water","grass","electric","ice","fighting","poison","ground","flying",
    "psychic","bug","rock","ghost","dragon","dark","steel","fairy"
]

PER_PAGE_DEFAULT = 60
PER_PAGE_MAX = 120

# Reutiliza conexiones HTTP
SESSION = requests.Session()

def sprite_url(poke_id: int) -> str:
    return f"https://raw.githubusercontent.com/PokeAPI/sprites/master/sprites/pokemon/{poke_id}.png"

def extract_id_from_url(url: str) -> int:
    return int(url.rstrip("/").split("/")[-1])

def safe_get(url: str):
    try:
        r = SESSION.get(url, timeout=12)
        if r.status_code == 200:
            return r.json()
    except requests.RequestException:
        pass
    return None

@lru_cache(maxsize=4096)
def get_pokemon_data(poke_id: int):
    return safe_get(f"{POKEAPI_BASE}pokemon/{poke_id}")

@lru_cache(maxsize=4096)
def get_species_data(poke_id: int):
    return safe_get(f"{POKEAPI_BASE}pokemon-species/{poke_id}")

@lru_cache(maxsize=256)
def get_type_ids(type_name: str) -> set:
    """IDs de Pokémon que tienen el tipo dado."""
    data = safe_get(f"{POKEAPI_BASE}type/{type_name.lower()}")
    if not data:
        return set()
    ids = set()
    for entry in data.get("pokemon", []):
        ids.add(extract_id_from_url(entry["pokemon"]["url"]))
    return ids

def gen_ids(gen: int) -> set:
    lo, hi = GEN_ID_RANGES[gen]
    return set(range(lo, hi + 1))

def is_legendary_or_mythical(poke_id: int) -> bool:
    sp = get_species_data(poke_id)
    return bool(sp and (sp.get("is_legendary") or sp.get("is_mythical")))

def build_grid_items(ids) -> list:
    """Recibe una lista (ya paginada) de IDs y construye name + sprite."""
    out = []
    for pid in ids:
        data = get_pokemon_data(pid)
        if not data:
            continue
        out.append({"id": pid, "name": data["name"], "image": sprite_url(pid)})
    return out

def base_all_ids() -> set:
    """IDs conocidos hasta Gen 9."""
    s = set()
    for lo, hi in GEN_ID_RANGES.values():
        s.update(range(lo, hi + 1))
    return s

def build_page_urls(page: int, total_pages: int, per_page: int):
    """Construir URLs seguras para paginación (sin **kwargs en Jinja)."""
    base_args = request.args.to_dict(flat=True)
    base_args["limit"] = per_page

    def make_url(new_page: int):
        new_args = dict(base_args)
        new_args["page"] = new_page
        return f"{url_for('index')}?{urlencode(new_args)}"

    prev_url = make_url(page - 1) if page > 1 else None
    next_url = make_url(page + 1) if page < total_pages else None
    return prev_url, next_url

@app.route('/')
def index():
    # Lee filtros
    q_type = request.args.get("type", "").strip().lower()
    q_legend = request.args.get("legendary", "").strip().lower()  # '', 'true', 'false'
    q_gen = request.args.get("generation", "").strip()

    # Paginación
    per_page_raw = request.args.get("limit", "").strip()
    per_page = int(per_page_raw) if per_page_raw.isdigit() else PER_PAGE_DEFAULT
    per_page = max(1, min(per_page, PER_PAGE_MAX))

    page_raw = request.args.get("page", "").strip()
    page = int(page_raw) if page_raw.isdigit() and int(page_raw) > 0 else 1

    # ¿Hay filtros activos?
    has_filters = bool(q_type or (q_legend in ("true", "false")) or q_gen.isdigit())

    # SIN FILTROS -> camino rápido con /pokemon?limit&offset
    if not has_filters:
        offset = (page - 1) * per_page
        data = safe_get(f"{POKEAPI_BASE}pokemon?limit={per_page}&offset={offset}") or {}
        results = data.get("results", [])
        total = int(data.get("count", 0))
        pokemon_list = []
        for item in results:
            pid = extract_id_from_url(item["url"])
            pokemon_list.append({"id": pid, "name": item["name"], "image": sprite_url(pid)})
        total_pages = max(1, ceil(total / per_page))
        prev_url, next_url = build_page_urls(page, total_pages, per_page)
        return render_template(
            'index.html',
            pokemon_list=pokemon_list,
            type_options=TYPE_OPTIONS,
            gen_options=list(range(1, 10)),
            page=page,
            total_pages=total_pages,
            per_page=per_page,
            total=total,
            prev_url=prev_url,
            next_url=next_url
        )

    # CON FILTROS -> armar candidatos y luego paginar
    candidates = base_all_ids()

    # Generación
    if q_gen.isdigit():
        gen = int(q_gen)
        if gen in GEN_ID_RANGES:
            candidates &= gen_ids(gen)
        else:
            candidates = set()

    # Tipo
    if q_type and q_type in TYPE_OPTIONS:
        candidates &= get_type_ids(q_type)

    # Legendario / mítico
    if q_legend in ("true", "false"):
        want_legend = (q_legend == "true")
        candidates = {pid for pid in candidates if is_legendary_or_mythical(pid) == want_legend}

    # Ordenar y paginar
    sorted_ids = sorted(candidates)
    total = len(sorted_ids)
    total_pages = max(1, ceil(total / per_page))
    if page > total_pages:
        page = total_pages

    start = (page - 1) * per_page
    end = start + per_page
    page_ids = sorted_ids[start:end]
    pokemon_list = build_grid_items(page_ids)

    prev_url, next_url = build_page_urls(page, total_pages, per_page)

    return render_template(
        'index.html',
        pokemon_list=pokemon_list,
        type_options=TYPE_OPTIONS,
        gen_options=list(range(1, 10)),
        page=page,
        total_pages=total_pages,
        per_page=per_page,
        total=total,
        prev_url=prev_url,
        next_url=next_url
    )

@app.route('/pokemon/<int:pokemon_id>')
def pokemon_detail(pokemon_id):
    data = get_pokemon_data(pokemon_id)
    if not data:
        return render_template('pokemon.html', pokemon=None), 404
    pokemon = {
        'id': data['id'],
        'name': data['name'],
        'height': data['height'],
        'weight': data['weight'],
        'types': [t['type']['name'] for t in data.get('types', [])],
        'abilities': [a['ability']['name'] for a in data.get('abilities', [])],
        'stats': {s['stat']['name']: s['base_stat'] for s in data.get('stats', [])},  # ← CORREGIDO: cierra con }
        'image': (data.get('sprites', {}).get('other', {}).get('official-artwork', {}).get('front_default')
                  or data.get('sprites', {}).get('front_default')),
    }
    return render_template('pokemon.html', pokemon=pokemon)

if __name__ == '__main__':
    app.run(debug=True)
