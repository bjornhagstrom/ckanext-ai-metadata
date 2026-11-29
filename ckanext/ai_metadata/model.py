"""The assistant's table: the latest AI review per dataset (see ``cache``).

Created by migration ``ai_metadata_001`` (``ckan db upgrade -p ai_metadata``).
"""

from datetime import datetime, timezone

from ckan.plugins import toolkit
from sqlalchemy import Column, DateTime, String, Text


def _now():
    return datetime.now(timezone.utc).replace(tzinfo=None)


class ReviewCache(toolkit.BaseModel):
    """The latest AI review of a dataset, kept so it is paid for once (see ``cache``).

    The key is a digest of everything the AI was given (the texts, the guidelines, the instruction, the
    model), so an edit of any of them is a miss. Only the latest review per dataset is kept.
    """

    __tablename__ = "ai_metadata_review_cache"

    digest = Column(String(64), primary_key=True)
    package_id = Column(String(36), nullable=False, index=True)
    result = Column(Text, nullable=False)
    created = Column(DateTime, nullable=False, default=_now)
