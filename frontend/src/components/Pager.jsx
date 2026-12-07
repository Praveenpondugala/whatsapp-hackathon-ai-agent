import { useEffect } from "react";

export const pageCount = (total, pageSize) => Math.max(1, Math.ceil(total / pageSize));

/**
 * Previous / Next for a server-paged list, with "51–100 of 1234". Hidden when everything fits on one page.
 * If the current page no longer exists (rows deleted, a filter changed), it moves to the last one.
 */
export default function Pager({ page, pageSize, total, onPage }) {
  const pages = pageCount(total, pageSize);
  useEffect(() => {
    if (page >= pages) onPage(pages - 1);
  }, [page, pages, onPage]);
  if (total <= pageSize) return null;
  const first = page * pageSize;
  return (
    <nav className="pager" aria-label="Pages">
      <button className="btn small" onClick={() => onPage(page - 1)} disabled={page === 0}>← Previous</button>
      <span className="muted small">{first + 1}–{Math.min(first + pageSize, total)} of {total}</span>
      <button className="btn small" onClick={() => onPage(page + 1)} disabled={page >= pages - 1}>Next →</button>
    </nav>
  );
}
