import os

from alembic import context
from sqlalchemy import create_engine

from config import Settings
from database.models import Base

config = context.config
db_path = config.attributes.get("db_path") or os.environ.get("ALEMBIC_DB") or str(Settings().db_file)
os.makedirs(os.path.dirname(os.path.abspath(db_path)), exist_ok=True)
engine = create_engine(f"sqlite:///{db_path}")

with engine.connect() as connection:
    context.configure(connection=connection, target_metadata=Base.metadata, render_as_batch=True,
                      include_object=lambda obj, name, type_, *_:
                      not (type_ == "table" and name.startswith("knowledge_fts")))
    with context.begin_transaction():
        context.run_migrations()
engine.dispose()
