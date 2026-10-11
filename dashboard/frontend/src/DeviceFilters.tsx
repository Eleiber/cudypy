import { Search } from 'lucide-react';
import { Dropdown } from './ui';

export default function DeviceFilters({
  search,
  setSearch,
  filter,
  setFilter,
  sort,
  setSort,
}: {
  search: string;
  setSearch: (value: string) => void;
  filter: string;
  setFilter: (value: string) => void;
  sort: string;
  setSort: (value: string) => void;
}) {
  return (
    <div className="table-controls">
      <label className="search">
        <Search size={17} />
        <input
          placeholder="Search name, IP, or MAC"
          aria-label="Search devices"
          value={search}
          onChange={(event) => setSearch(event.target.value)}
        />
      </label>
      <Dropdown aria-label="Filter devices" value={filter} onValueChange={setFilter}>
        <option value="all">All devices</option>
        <option value="present">In client list</option>
        <option value="wifi">Wi-Fi</option>
        <option value="ethernet">Ethernet</option>
      </Dropdown>
      <Dropdown aria-label="Sort devices" value={sort} onValueChange={setSort}>
        <option value="name">Sort: name</option>
        <option value="down">Sort: download</option>
        <option value="up">Sort: upload</option>
        <option value="last_seen">Sort: last seen</option>
      </Dropdown>
    </div>
  );
}
