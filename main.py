# main.py
from datetime import date, datetime
from typing import List, Optional

from fastapi import FastAPI, HTTPException, Depends
from pydantic import BaseModel, Field
from sqlmodel import SQLModel, Field as SQLField, create_engine, Session, select, UniqueConstraint

DATABASE_URL = "sqlite:///./weights.db"

engine = create_engine(DATABASE_URL, echo=False)


# --------- MODELOS ---------
class MeasurementBase(SQLModel):
    date_measurement: date = SQLField(index=True)
    weight_kg: float
    waist_cm: float
    notes: Optional[str] = None


class Measurement(MeasurementBase, table=True):
    id: Optional[int] = SQLField(default=None, primary_key=True)

    __table_args__ = (
        UniqueConstraint("date_measurement", name="uix_date"),
    )


class MeasurementCreate(BaseModel):
    date_measurement: date = Field(default_factory=date.today)
    weight_kg: float
    waist_cm: float
    notes: Optional[str] = None


class MeasurementRead(BaseModel):
    id: int
    date_measurement: date
    weight_kg: float
    waist_cm: float
    notes: Optional[str]


class MovingAveragePoint(BaseModel):
    date: date
    weight_avg_kg: float
    waist_avg_cm: float


# --------- DB UTILS ---------
def create_db_and_tables():
    SQLModel.metadata.create_all(engine)


def get_session():
    with Session(engine) as session:
        yield session


# --------- APP ---------
app = FastAPI(title="Weight & Waist Tracker")


@app.on_event("startup")
def on_startup():
    create_db_and_tables()


# --------- ENDPOINTS ---------
@app.post("/measurements", response_model=MeasurementRead)
def create_or_replace_measurement(
    payload: MeasurementCreate,
    session: Session = Depends(get_session),
):
    # ¿ya existe una medición para esa fecha?
    existing = session.exec(
        select(Measurement).where(Measurement.date_measurement == payload.date_measurement)
    ).first()

    if existing:
        # si existe, la actualizamos (comportamiento tipo "upsert")
        existing.weight_kg = payload.weight_kg
        existing.waist_cm = payload.waist_cm
        existing.notes = payload.notes
        session.add(existing)
        session.commit()
        session.refresh(existing)
        return existing

    m = Measurement(
        date_measurement=payload.date_measurement,
        weight_kg=payload.weight_kg,
        waist_cm=payload.waist_cm,
        notes=payload.notes,
    )
    session.add(m)
    session.commit()
    session.refresh(m)
    return m


@app.get("/measurements", response_model=List[MeasurementRead])
def list_measurements(
    from_date: Optional[date] = None,
    to_date: Optional[date] = None,
    session: Session = Depends(get_session),
):
    query = select(Measurement)

    if from_date:
        query = query.where(Measurement.date_measurement >= from_date)
    if to_date:
        query = query.where(Measurement.date_measurement <= to_date)

    query = query.order_by("date_measurement")
    measurements = session.exec(query).all()
    return measurements


@app.get("/stats/moving-average", response_model=List[MovingAveragePoint])
def moving_average(
    window_days: int = 7,
    from_date: Optional[date] = None,
    to_date: Optional[date] = None,
    session: Session = Depends(get_session),
):
    if window_days <= 0:
        raise HTTPException(status_code=400, detail="window_days debe ser > 0")

    query = select(Measurement).order_by("date_measurement")
    if from_date:
        query = query.where(Measurement.date_measurement >= from_date)
    if to_date:
        query = query.where(Measurement.date_measurement <= to_date)

    measurements = session.exec(query).all()
    if not measurements:
        return []

    # Simple media móvil: para cada medición, tomar todas las mediciones de los últimos N días
    result: List[MovingAveragePoint] = []
    for i, m in enumerate(measurements):
        cutoff = m.date_measurement.toordinal() - window_days + 1
        window_items = [
            x for x in measurements
            if cutoff <= x.date_measurement.toordinal() <= m.date_measurement.toordinal()
        ]

        weight_avg = sum(x.weight_kg for x in window_items) / len(window_items)
        waist_avg = sum(x.waist_cm for x in window_items) / len(window_items)

        result.append(
            MovingAveragePoint(
                date=m.date_measurement,
                weight_avg_kg=round(weight_avg, 2),
                waist_avg_cm=round(waist_avg, 2),
            )
        )

    return result
