import json

from fastapi import APIRouter, Depends, HTTPException, UploadFile, File
from sqlalchemy.orm import Session

from app.database.db import get_db
from app.integrations.catalog_parser import parse_catalog
from app.models.property import CatalogUpload, Property

router = APIRouter()

ALLOWED_EXTENSIONS = {"csv", "xlsx", "xls", "json", "txt"}
MAX_FILE_SIZE = 5 * 1024 * 1024  # 5 MB


@router.post("/catalog/upload")
async def upload_catalog(
    file: UploadFile = File(...),
    db: Session = Depends(get_db),
):
    """
    Upload a property catalog. Replaces the previous active catalog.
    Accepts: CSV, XLSX, JSON, TXT — any column names.
    """
    ext = file.filename.rsplit(".", 1)[-1].lower() if file.filename and "." in file.filename else "txt"
    if ext not in ALLOWED_EXTENSIONS:
        raise HTTPException(
            status_code=400,
            detail=f"Formato no soportado: .{ext}. Usá CSV, XLSX, JSON o TXT.",
        )

    content = await file.read()
    if len(content) > MAX_FILE_SIZE:
        raise HTTPException(status_code=400, detail="El archivo supera el límite de 5 MB.")

    fmt, properties = parse_catalog(file.filename or "catalog.txt", content)

    if not properties:
        raise HTTPException(
            status_code=422,
            detail="No se pudieron extraer propiedades del archivo. "
                   "Verificá que tenga contenido válido.",
        )

    # Deactivate all previous catalogs
    db.query(CatalogUpload).update({"is_active": False})
    db.commit()

    # Create new catalog upload record
    upload = CatalogUpload(
        filename=file.filename or "catalog",
        file_format=fmt,
        total_properties=len(properties),
        is_active=True,
    )
    db.add(upload)
    db.commit()
    db.refresh(upload)

    # Delete old properties and insert new ones
    db.query(Property).filter(
        Property.catalog_id.in_(
            db.query(CatalogUpload.id).filter(CatalogUpload.id != upload.id)
        )
    ).delete(synchronize_session=False)

    for prop_data in properties:
        raw = prop_data.pop("raw_data", None)
        prop = Property(**prop_data, catalog_id=upload.id, raw_data=raw)
        db.add(prop)

    db.commit()

    return {
        "status": "ok",
        "catalog_id": upload.id,
        "filename": upload.filename,
        "format": fmt,
        "total_properties": len(properties),
        "message": f"Catálogo cargado correctamente con {len(properties)} propiedades.",
    }


@router.get("/catalog")
def list_catalog(db: Session = Depends(get_db)):
    """List all properties from the active catalog."""
    active = db.query(CatalogUpload).filter(CatalogUpload.is_active == True).first()
    if not active:
        return {"total": 0, "properties": [], "message": "No hay catálogo activo."}

    props = db.query(Property).filter(Property.catalog_id == active.id).all()

    return {
        "catalog_id": active.id,
        "filename": active.filename,
        "uploaded_at": active.uploaded_at.isoformat(),
        "total": len(props),
        "properties": [_prop_to_dict(p) for p in props],
    }


@router.get("/catalog/uploads")
def list_uploads(db: Session = Depends(get_db)):
    """History of all catalog uploads."""
    uploads = db.query(CatalogUpload).order_by(CatalogUpload.uploaded_at.desc()).all()
    return [
        {
            "id": u.id,
            "filename": u.filename,
            "format": u.file_format,
            "total_properties": u.total_properties,
            "is_active": u.is_active,
            "uploaded_at": u.uploaded_at.isoformat(),
        }
        for u in uploads
    ]


def _prop_to_dict(p: Property) -> dict:
    raw = {}
    if p.raw_data:
        try:
            raw = json.loads(p.raw_data)
        except Exception:
            pass
    return {
        "id": p.id,
        "property_type": p.property_type,
        "zone": p.zone,
        "price": p.price,
        "currency": p.currency,
        "bedrooms": p.bedrooms,
        "bathrooms": p.bathrooms,
        "size_m2": p.size_m2,
        "description": p.description,
        "is_available": p.is_available,
        "raw_data": raw,
    }
