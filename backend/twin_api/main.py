from contextlib import asynccontextmanager

from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import JSONResponse
from pydantic import BaseModel
from sqlalchemy import select, text
from sqlalchemy.exc import SQLAlchemyError

from .db import create_database_engine, database_url, projects


class Project(BaseModel):
    id: str
    name: str
    boundary_ref: str


class ProjectList(BaseModel):
    projects: list[Project]


@asynccontextmanager
async def lifespan(app: FastAPI):
    url = database_url()
    engine = create_database_engine(url) if url is not None else None
    app.state.engine = engine
    try:
        yield
    finally:
        if engine is not None:
            engine.dispose()


app = FastAPI(title="Pangea Digital Twin", lifespan=lifespan)


@app.get("/healthz")
def healthz():
    return {"status": "ok"}


@app.get("/readyz")
def readyz(request: Request):
    engine = request.app.state.engine
    if engine is not None:
        try:
            with engine.connect() as connection:
                connection.execute(text("SELECT postgis_version()"))
            return {"status": "ready"}
        except SQLAlchemyError:
            pass
    return JSONResponse(status_code=503, content={"status": "not_ready"})


@app.get("/api/v1/projects")
def list_projects(request: Request) -> ProjectList:
    engine = request.app.state.engine
    if engine is None:
        raise HTTPException(status_code=503, detail="Database unavailable")
    try:
        with engine.connect() as connection:
            rows = connection.execute(select(projects).order_by(projects.c.id)).mappings()
            return ProjectList(projects=[Project.model_validate(row) for row in rows])
    except SQLAlchemyError:
        raise HTTPException(status_code=503, detail="Database unavailable") from None
