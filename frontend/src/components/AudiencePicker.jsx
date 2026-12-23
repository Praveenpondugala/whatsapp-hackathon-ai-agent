import { useEffect, useMemo, useState } from "react";
import { api } from "../api.js";
import useCandidates, { USERS_PAGE_DEFAULT } from "../hooks/useCandidates.js";

// Mirrors backend schemas.AudienceIn.
export const ALL = { kind: "all", user_ids: [], team_ids: [], set_id: null };

const KINDS = [
  { kind: "all", label: "Everyone" },
  { kind: "users", label: "Chosen candidates" },
  { kind: "teams", label: "Teams" },
  { kind: "no_team", label: "Without a team" },
  { kind: "not_answered", label: "Haven't finished a set" },
];

const toggle = (list, id) => (list.includes(id) ? list.filter((x) => x !== id) : [...list, id]);

/**
 * A searchable list of checkboxes. Filters `items` itself, unless the parent searches (onSearch given), as
 * for candidates, who are searched on the server.
 */
function CheckList({ items, selected, onChange, placeholder, search: outerSearch, onSearch, note }) {
  const [ownSearch, setOwnSearch] = useState("");
  const search = onSearch ? outerSearch : ownSearch;
  const term = search.trim().toLowerCase();
  const shown = onSearch ? items : items.filter((i) => !term || i.search.includes(term));
  return (
    <div className="audience-list">
      <input type="search" value={search} onChange={(e) => (onSearch || setOwnSearch)(e.target.value)} placeholder={placeholder} aria-label={placeholder} />
      {note && <p className="muted small">{note}</p>}
      <div className="audience-options">
        {shown.map((i) => (
          <label key={i.id} className="check">
            <input type="checkbox" checked={selected.includes(i.id)} onChange={() => onChange(toggle(selected, i.id))} />
            <span>{i.label}</span>
          </label>
        ))}
        {!shown.length && <p className="muted small">No matches.</p>}
      </div>
    </div>
  );
}

const candidateLabel = (c) => `${c.name || c.phone}${c.teamName ? ` · ${c.teamName}` : ""}`;

/** Registered candidates to tick, searched on the server one page at a time. Chosen ones stay listed first. */
function CandidateCheckList({ selected, onChange }) {
  const [search, setSearch] = useState("");
  const { candidates, total, loading } = useCandidates({ search, pageSize: USERS_PAGE_DEFAULT, poll: false });
  const [labels, setLabels] = useState({}); // id -> label of everyone seen, so chosen people keep their names
  useEffect(() => {
    setLabels((prev) => ({ ...prev, ...Object.fromEntries(candidates.map((c) => [c.id, candidateLabel(c)])) }));
  }, [candidates]);
  const listed = new Set(candidates.map((c) => c.id));
  const items = [
    ...selected.filter((id) => !listed.has(id)).map((id) => ({ id, label: labels[id] || `#${id}` })),
    ...candidates.map((c) => ({ id: c.id, label: candidateLabel(c) })),
  ];
  if (loading && !candidates.length && !selected.length) return <p className="muted small">Loading candidates…</p>;
  return (
    <CheckList items={items} selected={selected} onChange={onChange} placeholder="Search name, phone, email, ID…"
      search={search} onSearch={setSearch}
      note={total > candidates.length ? `Showing ${candidates.length} of ${total}. Search to find others.` : null} />
  );
}

/**
 * Who a send goes to (always registered candidates only), with a live count of how many it reaches.
 * fixedSetId: for "haven't finished" on a question set page, the set is already known.
 */
export default function AudiencePicker({ value, onChange, fixedSetId = null, announcement = false }) {
  const [teams, setTeams] = useState(null);
  const [sets, setSets] = useState(null);
  const [count, setCount] = useState(null);
  const [optedOut, setOptedOut] = useState(0);
  const set = (patch) => onChange({ ...value, ...patch });

  // Lists are loaded the first time their option is chosen.
  useEffect(() => {
    if (value.kind === "teams" && !teams) api.teams().then(setTeams).catch(() => setTeams([]));
    if (value.kind === "not_answered" && !fixedSetId && !sets) api.questionSets("sent").then(setSets).catch(() => setSets([]));
  }, [value.kind, teams, sets, fixedSetId]);

  useEffect(() => {
    if (fixedSetId && value.kind === "not_answered" && value.set_id !== fixedSetId) onChange({ ...value, set_id: fixedSetId });
  }, [fixedSetId, value, onChange]);

  // Live count; an incomplete choice (no one picked yet) has no count.
  useEffect(() => {
    setCount(null);
    const t = setTimeout(() => api.audienceCount(value).then((r) => { setCount(r.count); setOptedOut(r.opted_out || 0); }).catch(() => setCount(null)), 250);
    return () => clearTimeout(t);
  }, [value]);

  const teamItems = useMemo(
    () => (teams || []).map((t) => ({ id: t.id, label: `${t.name} (${t.size})`, search: t.name.toLowerCase() })),
    [teams]
  );

  return (
    <div className="audience">
      <div className="seg" role="radiogroup" aria-label="Send to">
        {KINDS.map((k) => (
          <button type="button" key={k.kind} className={value.kind === k.kind ? "on" : ""} role="radio"
            aria-checked={value.kind === k.kind} onClick={() => set({ kind: k.kind })}>
            {k.label}
          </button>
        ))}
      </div>
      {value.kind === "users" && <CandidateCheckList selected={value.user_ids} onChange={(ids) => set({ user_ids: ids })} />}
      {value.kind === "teams" && (teams
        ? <CheckList items={teamItems} selected={value.team_ids} onChange={(ids) => set({ team_ids: ids })} placeholder="Search teams…" />
        : <p className="muted small">Loading teams…</p>)}
      {value.kind === "not_answered" && !fixedSetId && (
        <label className="field">
          Question set
          <select value={value.set_id || ""} onChange={(e) => set({ set_id: e.target.value || null })}>
            <option value="">Choose a sent set…</option>
            {(sets || []).map((s) => <option key={s.id} value={s.id}>{s.title || "Untitled set"}</option>)}
          </select>
        </label>
      )}
      <p className="muted small" aria-live="polite">
        {count === null ? "Choose who to send to." : `Reaches ${count} registered candidate${count === 1 ? "" : "s"}.`}
        {announcement && count !== null && optedOut > 0 && ` ${optedOut} opted out and won't get it.`}
      </p>
    </div>
  );
}
