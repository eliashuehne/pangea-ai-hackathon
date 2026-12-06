"""Read a single imported revision through the normal PostGIS data interface."""

from sqlalchemy import literal, select
from sqlalchemy.engine import Engine
from sqlalchemy.exc import SQLAlchemyError

from ..db import revision_assets, revision_city_parts, revisions
from ..sources import PostGISSource, SourceUnavailable


class RevisionSource(PostGISSource):
    def __init__(self, engine: Engine, project_id: str, revision: int) -> None:
        super().__init__(engine)
        self.project_id = project_id
        self.revision = revision

    def _project_row(self, connection, project_id: str):
        if project_id != self.project_id:
            return None
        return connection.execute(
            select(revisions.c.project_id.label("id"), literal(self.revision).label("current_revision"))
            .where(revisions.c.project_id == project_id, revisions.c.revision == self.revision),
        ).first()

    def list_projects(self):
        return [
            project.model_copy(update={"revision": self.revision})
            for project in super().list_projects() if project.id == self.project_id
        ]

    def _asset_rows(self, connection, project_id: str, key: str | None = None):
        query = select(revision_assets).where(
            revision_assets.c.project_id == project_id,
            revision_assets.c.project_id == self.project_id,
            revision_assets.c.revision == self.revision,
        ).order_by(revision_assets.c.key)
        if key is not None:
            query = query.where(revision_assets.c.key == key)
        return connection.execute(query).mappings()

    def get_city(self, project_id: str, part: str) -> bytes | None:
        if project_id != self.project_id:
            return None
        try:
            with self.engine.connect() as connection:
                return connection.scalar(select(revision_city_parts.c.body).where(
                    revision_city_parts.c.project_id == project_id,
                    revision_city_parts.c.revision == self.revision,
                    revision_city_parts.c.part == part,
                ))
        except SQLAlchemyError:
            raise SourceUnavailable("database unavailable") from None
