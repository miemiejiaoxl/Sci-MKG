from sqlalchemy import (
    Column, BigInteger, Integer, SmallInteger, String, Text, DateTime,
    ForeignKey, Index, UniqueConstraint, func,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import DeclarativeBase, relationship


class Base(DeclarativeBase):
    pass


class Batch(Base):
    __tablename__ = "batches"

    id = Column(Integer, primary_key=True, autoincrement=True)
    name = Column(String(255))
    tag = Column(String(100), nullable=True)
    status = Column(String(20), nullable=False, default="queued")
    priority = Column(SmallInteger, nullable=False, default=2)
    source_type = Column(String(20), nullable=False, default="upload")
    source_path = Column(String(500))
    file_bucket = Column(String(100), nullable=False)
    total_files = Column(Integer, default=0)
    processed_files = Column(Integer, default=0)
    skipped_files = Column(Integer, default=0)
    failed_files = Column(Integer, default=0)
    last_processed_chunk = Column(Integer, default=0)
    created_by = Column(String(50))
    created_at = Column(DateTime, nullable=False, server_default=func.now())
    updated_at = Column(DateTime, nullable=False, server_default=func.now(), onupdate=func.now())

    batch_files = relationship("BatchFile", back_populates="batch", cascade="all, delete-orphan")


class LiteratureMetadata(Base):
    __tablename__ = "literature_metadata"

    id = Column(BigInteger, primary_key=True, autoincrement=True)
    name = Column(String(255))
    original_file_format = Column(String(50))
    original_file_hash = Column(String(128), unique=True, nullable=False)
    file_bucket = Column(String(100), nullable=False)
    original_file_object_name = Column(String(500))
    text_md_object_name = Column(String(500))
    content_list_object_name = Column(String(500))
    content_list_local_path = Column(String(500))
    images_dir_local_path = Column(String(500))
    literature_type = Column(String(200), default="journal_article")
    identifier_doi = Column(String(100))
    identifier_isbn = Column(String(20))
    sensitivity_level = Column(SmallInteger, default=0)
    importance_tag = Column(SmallInteger, default=0)
    access_count = Column(Integer, default=0)
    created_at = Column(DateTime, nullable=False, server_default=func.now())
    updated_at = Column(DateTime, nullable=False, server_default=func.now(), onupdate=func.now())

    batch_files = relationship("BatchFile", back_populates="file")
    images = relationship("Image", back_populates="file", cascade="all, delete-orphan")
    project_sources = relationship("ProjectSource", back_populates="file")


class BatchFile(Base):
    __tablename__ = "batch_files"
    __table_args__ = (
        Index(
            "uq_batch_file",
            "batch_id", "file_id",
            unique=True,
            postgresql_where=Column("file_id").isnot(None),
        ),
    )

    id = Column(Integer, primary_key=True, autoincrement=True)
    batch_id = Column(Integer, ForeignKey("batches.id", ondelete="CASCADE"), nullable=False)
    file_id = Column(BigInteger, ForeignKey("literature_metadata.id", ondelete="SET NULL"), nullable=True)
    filename = Column(String(255))
    status = Column(String(20), nullable=False)
    error_message = Column(Text)
    created_at = Column(DateTime, nullable=False, server_default=func.now())

    batch = relationship("Batch", back_populates="batch_files")
    file = relationship("LiteratureMetadata", back_populates="batch_files")


class Image(Base):
    __tablename__ = "images"

    id = Column(Integer, primary_key=True, autoincrement=True)
    file_id = Column(BigInteger, ForeignKey("literature_metadata.id", ondelete="CASCADE"), nullable=False)
    image_name = Column(String(255))
    image_object_name = Column(String(512), nullable=False)
    local_path = Column(String(500))
    created_at = Column(DateTime, nullable=False, server_default=func.now())

    file = relationship("LiteratureMetadata", back_populates="images")


class GraphProject(Base):
    __tablename__ = "graph_projects"

    id = Column(Integer, primary_key=True, autoincrement=True)
    name = Column(String(255), nullable=False)
    description = Column(Text)
    working_dir = Column(String(500))
    status = Column(String(20), nullable=False, default="created")
    llm_config = Column(JSONB)
    embedding_config = Column(JSONB)
    vision_config = Column(JSONB)
    entity_types = Column(JSONB)
    language = Column(String(50), default="English")
    node_count = Column(Integer, default=0)
    edge_count = Column(Integer, default=0)
    build_progress = Column(JSONB)
    error_message = Column(Text)
    created_by = Column(String(50))
    created_at = Column(DateTime, nullable=False, server_default=func.now())
    updated_at = Column(DateTime, nullable=False, server_default=func.now(), onupdate=func.now())

    sources = relationship("ProjectSource", back_populates="project", cascade="all, delete-orphan")


class ProjectSource(Base):
    __tablename__ = "project_sources"
    __table_args__ = (
        UniqueConstraint("project_id", "file_id", name="uq_project_file"),
    )

    id = Column(Integer, primary_key=True, autoincrement=True)
    project_id = Column(Integer, ForeignKey("graph_projects.id", ondelete="CASCADE"), nullable=False)
    source_type = Column(String(20), nullable=False)
    batch_id = Column(Integer, ForeignKey("batches.id", ondelete="SET NULL"), nullable=True)
    file_id = Column(BigInteger, ForeignKey("literature_metadata.id", ondelete="CASCADE"), nullable=False)
    insert_status = Column(String(20), nullable=False, default="pending")
    error_message = Column(Text)
    created_at = Column(DateTime, nullable=False, server_default=func.now())

    project = relationship("GraphProject", back_populates="sources")
    file = relationship("LiteratureMetadata", back_populates="project_sources")
