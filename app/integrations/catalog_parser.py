"""
Universal catalog parser — supports CSV, XLSX, JSON and plain text.

Column name detection is fuzzy: it looks for keywords in each column header
so it works regardless of how the agency named their columns.
"""
import csv
import io
import json
import logging

logger = logging.getLogger(__name__)

# ── Keyword maps for flexible column detection ────────────────────────────────
_FIELD_KEYWORDS: dict[str, list[str]] = {
    "property_type": ["tipo", "type", "propiedad", "property", "inmueble", "categoria"],
    "zone":          ["zona", "barrio", "neighborhood", "ubicacion", "location",
                      "ciudad", "localidad", "sector", "direccion", "address"],
    "price":         ["precio", "price", "valor", "value", "costo", "cost", "importe", "monto"],
    "currency":      ["moneda", "currency", "divisa"],
    "bedrooms":      ["ambientes", "habitaciones", "rooms", "bedrooms", "dormitorios",
                      "cuartos", "amb", "dorm"],
    "bathrooms":     ["baños", "banos", "bathrooms", "wc", "sanitarios"],
    "size_m2":       ["m2", "metros", "superficie", "area", "size", "tamaño", "metraje"],
    "description":   ["descripcion", "description", "detalle", "detail",
                      "caracteristicas", "observaciones", "info", "notas"],
    "is_available":  ["disponible", "available", "estado", "status", "activo", "active"],
}

# ── Type normalisation ────────────────────────────────────────────────────────
_TYPE_NORM: dict[str, str] = {
    "casa": "house", "house": "house", "chalet": "house", "vivienda": "house",
    "departamento": "apartment", "apartment": "apartment", "depto": "apartment",
    "piso": "apartment", "flat": "apartment",
    "local": "commercial", "comercial": "commercial", "commercial": "commercial",
    "oficina": "commercial", "office": "commercial",
    "terreno": "land", "land": "land", "lote": "land", "parcela": "land",
}

_AVAILABLE_NORM: dict[str, bool] = {
    "si": True, "yes": True, "true": True, "1": True, "disponible": True, "available": True,
    "no": False, "false": False, "0": False, "vendido": False, "sold": False,
    "reservado": False, "reserved": False,
}


def _detect_column(header: str) -> str | None:
    """Return the standard field name that best matches a column header, or None."""
    h = header.lower().strip().replace(" ", "").replace("_", "")
    for field, keywords in _FIELD_KEYWORDS.items():
        for kw in keywords:
            if kw.replace("_", "") in h or h in kw.replace("_", ""):
                return field
    return None


def _build_column_map(headers: list[str]) -> dict[str, str]:
    """Returns {original_header: standard_field} for recognised columns."""
    mapping: dict[str, str] = {}
    for h in headers:
        field = _detect_column(h)
        if field and field not in mapping.values():
            mapping[h] = field
    return mapping


def _normalise_row(row: dict, col_map: dict[str, str]) -> dict:
    """Convert a raw row dict to a normalised property dict."""
    norm: dict = {
        "property_type": None, "zone": None, "price": None, "currency": "USD",
        "bedrooms": None, "bathrooms": None, "size_m2": None,
        "description": None, "is_available": True,
        "raw_data": json.dumps(row, ensure_ascii=False),
    }

    for orig_col, field in col_map.items():
        val = str(row.get(orig_col, "") or "").strip()
        if not val:
            continue

        if field == "property_type":
            norm["property_type"] = _TYPE_NORM.get(val.lower(), val.lower())
        elif field == "zone":
            norm["zone"] = val
        elif field == "price":
            # Strip currency symbols and separators
            cleaned = val.replace("$", "").replace(".", "").replace(",", ".").strip()
            try:
                norm["price"] = float(cleaned)
            except ValueError:
                pass
        elif field == "currency":
            norm["currency"] = val.upper()[:3]
        elif field == "bedrooms":
            try:
                norm["bedrooms"] = int(float(val))
            except ValueError:
                pass
        elif field == "bathrooms":
            try:
                norm["bathrooms"] = int(float(val))
            except ValueError:
                pass
        elif field == "size_m2":
            try:
                norm["size_m2"] = float(val.replace(",", "."))
            except ValueError:
                pass
        elif field == "description":
            norm["description"] = val
        elif field == "is_available":
            norm["is_available"] = _AVAILABLE_NORM.get(val.lower(), True)

    return norm


# ── Format parsers ────────────────────────────────────────────────────────────

def parse_csv(content: bytes) -> list[dict]:
    text = content.decode("utf-8-sig", errors="replace")
    reader = csv.DictReader(io.StringIO(text))
    headers = reader.fieldnames or []
    col_map = _build_column_map(list(headers))
    return [_normalise_row(dict(row), col_map) for row in reader]


def parse_xlsx(content: bytes) -> list[dict]:
    import openpyxl
    wb = openpyxl.load_workbook(io.BytesIO(content), read_only=True, data_only=True)
    ws = wb.active
    rows = list(ws.iter_rows(values_only=True))
    if not rows:
        return []
    headers = [str(h or "").strip() for h in rows[0]]
    col_map = _build_column_map(headers)
    result = []
    for row in rows[1:]:
        raw = {headers[i]: row[i] for i in range(len(headers))}
        result.append(_normalise_row(raw, col_map))
    return result


def parse_json(content: bytes) -> list[dict]:
    data = json.loads(content.decode("utf-8"))
    if isinstance(data, dict):
        data = data.get("properties", data.get("propiedades", list(data.values())))
    if not data or not isinstance(data[0], dict):
        return []
    headers = list(data[0].keys())
    col_map = _build_column_map(headers)
    return [_normalise_row(item, col_map) for item in data]


def parse_txt(content: bytes) -> list[dict]:
    """
    Plain text: each non-empty line is treated as a property description.
    No structured fields can be extracted, so everything goes to 'description'.
    """
    lines = content.decode("utf-8", errors="replace").splitlines()
    result = []
    for line in lines:
        line = line.strip()
        if line:
            result.append({
                "property_type": None, "zone": None, "price": None, "currency": "USD",
                "bedrooms": None, "bathrooms": None, "size_m2": None,
                "description": line, "is_available": True,
                "raw_data": json.dumps({"text": line}, ensure_ascii=False),
            })
    return result


def parse_catalog(filename: str, content: bytes) -> tuple[str, list[dict]]:
    """
    Main entry point.
    Returns (detected_format, list_of_normalised_property_dicts).
    """
    ext = filename.rsplit(".", 1)[-1].lower() if "." in filename else "txt"

    parsers = {
        "csv": parse_csv,
        "xlsx": parse_xlsx,
        "xls": parse_xlsx,
        "json": parse_json,
        "txt": parse_txt,
        "text": parse_txt,
    }

    parser = parsers.get(ext, parse_txt)
    try:
        properties = parser(content)
        # Filter out completely empty rows
        properties = [p for p in properties if any(
            p.get(f) for f in ["description", "zone", "price", "property_type"]
        )]
        return ext, properties
    except Exception as exc:
        logger.error("Catalog parse error (%s): %s", ext, exc)
        return ext, []
