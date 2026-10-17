"""Architecture.md 6장 데이터 모델."""

import uuid

from sqlalchemy import JSON, Boolean, Float, ForeignKey, Integer, String, Text, Uuid
from sqlalchemy.orm import Mapped, mapped_column

from core.db import Base


def _pk() -> Mapped[uuid.UUID]:
    return mapped_column(Uuid, primary_key=True, default=uuid.uuid4)


class Project(Base):
    __tablename__ = "project"

    id: Mapped[uuid.UUID] = _pk()
    title: Mapped[str] = mapped_column(String)
    audience: Mapped[str | None] = mapped_column(String, nullable=True)
    lecture_minutes: Mapped[int] = mapped_column(Integer, default=4)
    source_path: Mapped[str | None] = mapped_column(String, nullable=True)
    settings: Mapped[dict] = mapped_column(JSON, default=dict)


class SourceSlide(Base):
    __tablename__ = "source_slide"

    id: Mapped[uuid.UUID] = _pk()
    project_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("project.id"))
    index: Mapped[int] = mapped_column(Integer)
    png_path: Mapped[str | None] = mapped_column(String, nullable=True)
    elements: Mapped[list] = mapped_column(JSON, default=list)
    notes: Mapped[str | None] = mapped_column(Text, nullable=True)
    kind: Mapped[str | None] = mapped_column(String, nullable=True)


class Version(Base):
    __tablename__ = "version"

    id: Mapped[uuid.UUID] = _pk()
    project_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("project.id"))
    number: Mapped[int] = mapped_column(Integer, default=1)
    stage: Mapped[str] = mapped_column(String, default="IMPORT")
    total_cost_usd: Mapped[float] = mapped_column(Float, default=0.0)


class Lecture(Base):
    __tablename__ = "lecture"

    id: Mapped[uuid.UUID] = _pk()
    version_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("version.id"))
    order: Mapped[int] = mapped_column(Integer)
    title: Mapped[str | None] = mapped_column(String, nullable=True)
    video_path: Mapped[str | None] = mapped_column(String, nullable=True)
    srt_path: Mapped[str | None] = mapped_column(String, nullable=True)


class Scene(Base):
    __tablename__ = "scene"

    id: Mapped[uuid.UUID] = _pk()
    lecture_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("lecture.id"))
    source_slide_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("source_slide.id"), nullable=True
    )
    order: Mapped[int] = mapped_column(Integer)
    mode: Mapped[str] = mapped_column(String, default="redesign")  # redesign | original
    layout: Mapped[str | None] = mapped_column(String, nullable=True)
    content: Mapped[dict] = mapped_column(JSON, default=dict)
    script: Mapped[str | None] = mapped_column(Text, nullable=True)
    script_hash: Mapped[str | None] = mapped_column(String, nullable=True)
    audio_path: Mapped[str | None] = mapped_column(String, nullable=True)
    duration_sec: Mapped[float | None] = mapped_column(Float, nullable=True)
    timestamps: Mapped[list | None] = mapped_column(JSON, nullable=True)
    cues: Mapped[list | None] = mapped_column(JSON, nullable=True)
    clip_path: Mapped[str | None] = mapped_column(String, nullable=True)
    status: Mapped[str] = mapped_column(String, default="pending")


class Issue(Base):
    __tablename__ = "issue"

    id: Mapped[uuid.UUID] = _pk()
    version_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("version.id"))
    scene_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("scene.id"), nullable=True)
    code: Mapped[str] = mapped_column(String)
    message: Mapped[str] = mapped_column(Text, default="")
    action_taken: Mapped[str | None] = mapped_column(String, nullable=True)
    overridden: Mapped[bool] = mapped_column(Boolean, default=False)


class Job(Base):
    __tablename__ = "job"

    id: Mapped[uuid.UUID] = _pk()
    version_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("version.id"))
    scene_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("scene.id"), nullable=True)
    type: Mapped[str] = mapped_column(String)
    status: Mapped[str] = mapped_column(String, default="queued")
    attempts: Mapped[int] = mapped_column(Integer, default=0)
    error: Mapped[str | None] = mapped_column(Text, nullable=True)
    cost_usd: Mapped[float] = mapped_column(Float, default=0.0)
