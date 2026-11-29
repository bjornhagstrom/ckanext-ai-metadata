"""Migration ai_metadata_001: the review cache table, the extension's only table; the downgrade removes it."""

import importlib

import pytest
import sqlalchemy as sa
from alembic.migration import MigrationContext
from alembic.operations import Operations
from ckan import model

pytestmark = [
    pytest.mark.ckan_config("ckan.plugins", "ai_metadata ai_connector"),
    pytest.mark.usefixtures("with_plugins", "clean_db"),
]

TABLE = "ai_metadata_review_cache"


def _run(step):
    migration = importlib.import_module(
        "ckanext.ai_metadata.migration.ai_metadata.versions.001_create_review_cache")
    with model.meta.engine.begin() as connection:
        with Operations.context(MigrationContext.configure(connection)):
            getattr(migration, step)()


def _has_table():
    return sa.inspect(model.meta.engine).has_table(TABLE)


def _tables():
    return {name for name in sa.inspect(model.meta.engine).get_table_names() if name.startswith("ai_metadata_")}


def test_the_upgrade_creates_the_review_cache_and_the_downgrade_removes_it(migrate_db_for):
    migrate_db_for("ai_metadata")
    assert _has_table()
    assert _tables() == {TABLE, "ai_metadata_alembic_version"}
    indexes = {index["name"] for index in sa.inspect(model.meta.engine).get_indexes(TABLE)}
    assert "idx_ai_metadata_review_cache_package" in indexes

    _run("downgrade")
    assert not _has_table()

    _run("upgrade")
    assert _has_table()
