"""One pagination helper for every list endpoint (Task 18).

List endpoints keep returning a plain JSON list; the paging information travels in response headers:
X-Total-Count, X-Page, X-Page-Size. Query parameters: ?page=1&page_size=100 (page_size is capped at 500)."""
from dataclasses import dataclass

from fastapi import Query, Response
from sqlalchemy import func, select
from sqlalchemy.orm import Session

MAX_PAGE_SIZE = 500


@dataclass
class PageParams:
    page: int
    page_size: int

    @property
    def offset(self) -> int:
        return (self.page - 1) * self.page_size


def page_params(page: int = Query(1, ge=1, description="Page number, starting at 1"),
                page_size: int = Query(100, ge=1, le=MAX_PAGE_SIZE, description="Rows per page (max 500)")) -> PageParams:
    return PageParams(page, page_size)


def _headers(response: Response, total: int, p: PageParams) -> None:
    response.headers["X-Total-Count"] = str(total)
    response.headers["X-Page"] = str(p.page)
    response.headers["X-Page-Size"] = str(p.page_size)


def paginate_select(db: Session, stmt, p: PageParams, response: Response, scalars: bool = True):
    """stmt must already be ordered. Runs one COUNT and one LIMIT/OFFSET query."""
    total = db.scalar(select(func.count()).select_from(stmt.order_by(None).subquery()))
    q = stmt.limit(p.page_size).offset(p.offset)
    rows = db.scalars(q).all() if scalars else db.execute(q).all()
    _headers(response, total, p)
    return rows


def paginate_list(items: list, p: PageParams, response: Response) -> list:
    _headers(response, len(items), p)
    return items[p.offset : p.offset + p.page_size]
