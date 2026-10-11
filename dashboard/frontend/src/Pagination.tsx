import { useEffect, useState } from 'react';
import { ChevronLeft, ChevronRight } from 'lucide-react';
import { Dropdown } from './ui';

export function usePagination(total: number, initialSize = 10, resetKey = '') {
  const [page, setPage] = useState(0);
  const [size, setSize] = useState(initialSize);
  useEffect(() => {
    setPage(0);
  }, [resetKey]);
  const pages = Math.max(1, Math.ceil(total / size));
  useEffect(() => {
    setPage((previous) => Math.min(previous, pages - 1));
  }, [pages]);
  const current = Math.min(page, pages - 1);
  return { page: current, setPage, size, setSize, pages, total, offset: current * size };
}
export default function Pagination({
  pager,
  label,
}: {
  pager: ReturnType<typeof usePagination>;
  label: string;
}) {
  return (
    <div className="pagination" aria-label={`${label} pagination`}>
      <span className="muted" aria-live="polite">
        {pager.total
          ? `${pager.offset + 1}–${Math.min(pager.total, pager.offset + pager.size)} of ${pager.total}`
          : `0 ${label}`}
      </span>
      <div className="pagination-controls">
        <label>
          Per page
          <Dropdown
            aria-label={`${label} per page`}
            value={String(pager.size)}
            onValueChange={(value) => {
              pager.setSize(Number(value));
              pager.setPage(0);
            }}
          >
            {[5, 10, 25, 50].map((size) => (
              <option key={size} value={String(size)}>
                {size}
              </option>
            ))}
          </Dropdown>
        </label>
        <button
          className="icon-button"
          aria-label={`Previous ${label.toLowerCase()} page`}
          disabled={pager.page === 0}
          onClick={() => pager.setPage(pager.page - 1)}
        >
          <ChevronLeft size={18} />
        </button>
        <span>
          Page {pager.page + 1} of {pager.pages}
        </span>
        <button
          className="icon-button"
          aria-label={`Next ${label.toLowerCase()} page`}
          disabled={pager.page + 1 === pager.pages}
          onClick={() => pager.setPage(pager.page + 1)}
        >
          <ChevronRight size={18} />
        </button>
      </div>
    </div>
  );
}
