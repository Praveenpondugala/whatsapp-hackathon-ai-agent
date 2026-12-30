import { useCallback, useEffect, useState } from "react";
import { api, AuthError } from "../api.js";
import { fmtDate } from "../store.js";

const PAGE_SIZE = 10;
const VIEW_KEY = "hackathon:leaderboard-view";
const MEDALS = ["🥇", "🥈", "🥉"];

const fmtTime = (s) => {
  if (s < 60) return `${Math.round(s)}s`;
  const m = Math.floor(s / 60);
  if (m < 60) return `${m}m ${Math.round(s % 60)}s`;
  return `${Math.floor(m / 60)}h ${m % 60}m`;
};

/**
 * Ranks participants by correct answers to Questions-page questions; ties go to whoever answered faster.
 * Also shows, per question, how many answered and how many got it right.
 */
export default function LeaderboardPage({ onLogout }) {
  const [setId, setSetId] = useState("");
  const [page, setPage] = useState(1);
  const [data, setData] = useState(null);
  const [sets, setSets] = useState([]);
  const [error, setError] = useState("");

  const load = useCallback(async () => {
    try {
      const r = await api.leaderboard(setId, page, PAGE_SIZE);
      setData(r);
      if (r.sets) setSets(r.sets);
      if (page > r.pages) setPage(r.pages);
      setError("");
    } catch (err) {
      if (err instanceof AuthError) onLogout?.();
      else setError(err.message);
    }
  }, [setId, page, onLogout]);

  useEffect(() => {
    load();
    const t = setInterval(load, 10000);
    return () => clearInterval(t);
  }, [load]);

  const scored = data?.questions.filter((q) => q.scored) || [];

  // Overview (one row per question) or graph cards. Many questions read best as the overview; a choice the
  // admin makes is remembered.
  const [savedView, setSavedView] = useState(() => localStorage.getItem(VIEW_KEY));
  const view = savedView || ((data?.questions.length || 0) > 6 ? "list" : "cards");
  const chooseView = (v) => {
    localStorage.setItem(VIEW_KEY, v);
    setSavedView(v);
  };

  return (
    <div className="page">
      <div className="page-head">
        <h2>Leaderboard</h2>
        <span className="muted small">updates every 10s</span>
        <span className="spacer" />
        <select
          value={setId}
          onChange={(e) => {
            setSetId(e.target.value);
            setPage(1);
          }}
          aria-label="Question set"
        >
          <option value="">All question sets</option>
          {sets.map((s) => (
            <option key={s.id} value={s.id}>{s.title || `Untitled (sent ${fmtDate(s.sent_at)})`}</option>
          ))}
        </select>
        <button className="btn small" onClick={load}>Refresh</button>
      </div>
      {error && <div className="error">{error}</div>}

      <section className="card">
        <div className="qsection-head">
          <h3>Answers per question</h3>
          <div className="legend small">
            <span><i className="swatch answered" /> Answered</span>
            <span><i className="swatch correct" /> Answered correctly</span>
          </div>
          <span className="spacer" />
          {data?.questions.length > 0 && (
            <div className="seg" role="tablist" aria-label="How to show questions">
              {[["list", "Overview"], ["cards", "Graphs"]].map(([v, label]) => (
                <button key={v} role="tab" aria-selected={view === v} className={view === v ? "on" : ""} onClick={() => chooseView(v)}>
                  {label}
                </button>
              ))}
            </div>
          )}
        </div>
        {!data ? (
          <p className="muted small">Loading…</p>
        ) : !data.questions.length ? (
          <p className="muted small">No questions sent yet.</p>
        ) : (
          <QuestionBars questions={data.questions} showSet={!setId} view={view} />
        )}
        {data && data.questions.length > 0 && !scored.length && (
          <p className="hint">
            None of these questions has a correct answer marked, so nobody can score yet. Mark the correct option when you create questions.
          </p>
        )}
      </section>

      <section className="card">
        <h3>Ranking</h3>
        <p className="muted small">
          Ranked by number of correct answers. Ties go to whoever answered faster (total time from when each question was sent to them).
        </p>
        {!data ? (
          <p className="muted small">Loading…</p>
        ) : !data.rows.length ? (
          <p className="muted empty">No answers yet.</p>
        ) : (
        <div className="table-wrap">
          <table>
            <thead>
              <tr>
                <th>Rank</th>
                <th>Name</th>
                <th>Phone No</th>
                <th>Email</th>
                <th>Team</th>
                <th>Correct</th>
                <th>Answered</th>
                <th>Time taken</th>
                <th>Last answer</th>
              </tr>
            </thead>
            <tbody>
              {data.rows.map((p) => (
                <tr key={p.user_id} className={p.rank <= 3 ? "podium" : ""}>
                  <td className="rank">{MEDALS[p.rank - 1] || `#${p.rank}`}</td>
                  <td><strong>{p.name || "—"}</strong></td>
                  <td className="mono">+{p.phone}</td>
                  <td>{p.email || <span className="muted">—</span>}</td>
                  <td>{p.team || <span className="muted">—</span>}</td>
                  <td><strong>{p.correct}</strong>{scored.length ? <span className="muted"> / {scored.length}</span> : null}</td>
                  <td>{p.answered}</td>
                  <td>{p.correct ? fmtTime(p.time_seconds) : <span className="muted">—</span>}</td>
                  <td className="small">{fmtDate(p.last_answer_at)}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
        )}
        {data && data.pages > 1 && <Pagination page={data.page} pages={data.pages} total={data.total} onPage={setPage} />}
      </section>
    </div>
  );
}

const pctOf = (q) => (n) => (q.answered ? Math.round((n / q.answered) * 100) : 0);

/** Questions with options: one column per option. Typed answers: answered (and correct, if scored). */
function columnsFor(q) {
  return q.options
    ? [
        ...q.options.map((o) => ({ label: o.option, count: o.count, correct: o.correct })),
        ...(q.other ? [{ label: "Other", count: q.other, other: true }] : []),
      ]
    : [
        { label: "Answered", count: q.answered },
        ...(q.scored ? [{ label: "Correct", count: q.correct, correct: true }] : []),
      ];
}

function Totals({ q }) {
  const pct = pctOf(q);
  return (
    <>
      {q.answered} answered
      {q.scored && q.answered ? ` · ${q.correct} correct (${pct(q.correct)}%)` : ""}
      {q.type === "multi" ? " · several options can be picked" : ""}
    </>
  );
}

const keyOf = (q) => `${q.set_id}:${q.question_id}`;
const correctPct = (q) => (q.scored && q.answered ? q.correct / q.answered : null);

const SORTS = {
  order: { label: "Question order", fn: () => 0 },
  hardest: { label: "Hardest first", fn: (a, b) => (correctPct(a) ?? 2) - (correctPct(b) ?? 2) },
  answered: { label: "Most answered", fn: (a, b) => b.answered - a.answered },
};

function QuestionBars({ questions, showSet, view }) {
  const [openKey, setOpenKey] = useState(null); // question shown full screen
  const [sort, setSort] = useState("order");
  const shown = sort === "order" ? questions : [...questions].sort(SORTS[sort].fn);
  // Looked up on every render, so the open graph follows the 10-second refresh.
  const openIdx = openKey ? shown.findIndex((q) => keyOf(q) === openKey) : -1;
  const step = (d) => setOpenKey(keyOf(shown[(openIdx + d + shown.length) % shown.length]));
  const label = (q) => (showSet ? `${q.set_title || "Untitled"} · Q${q.number}` : `Q${q.number}`);

  return (
    <>
      <QuestionSummary questions={questions} onOpen={(q) => setOpenKey(keyOf(q))} label={label} />
      {questions.length > 1 && (
        <div className="qtools">
          <label className="small muted">
            Sort{" "}
            <select value={sort} onChange={(e) => setSort(e.target.value)}>
              {Object.entries(SORTS).map(([k, s]) => <option key={k} value={k}>{s.label}</option>)}
            </select>
          </label>
          <span className="muted small">Click a question to see its graph full screen. Use ← → there to move between questions.</span>
        </div>
      )}
      {view === "list" ? (
        <ol className="qlist">
          {shown.map((q) => (
            <QuestionRow key={keyOf(q)} q={q} max={Math.max(1, ...questions.map((x) => x.answered))} label={label(q)} showSet={showSet} onOpen={() => setOpenKey(keyOf(q))} />
          ))}
        </ol>
      ) : (
        <QuestionCards questions={shown} showSet={showSet} onOpen={(q) => setOpenKey(keyOf(q))} />
      )}
      {openIdx >= 0 && (
        <GraphFullscreen
          q={shown[openIdx]}
          showSet={showSet}
          position={`${openIdx + 1} of ${shown.length}`}
          onPrev={shown.length > 1 ? () => step(-1) : null}
          onNext={shown.length > 1 ? () => step(1) : null}
          onClose={() => setOpenKey(null)}
        />
      )}
    </>
  );
}

/** Headline numbers across the questions shown: how many, average % correct, hardest and easiest. */
function QuestionSummary({ questions, onOpen, label }) {
  const rated = questions.filter((q) => correctPct(q) !== null);
  const avg = rated.length ? Math.round((rated.reduce((s, q) => s + correctPct(q), 0) / rated.length) * 100) : null;
  const byPct = [...rated].sort((a, b) => correctPct(a) - correctPct(b));
  const hardest = byPct[0];
  const easiest = byPct.length > 1 ? byPct[byPct.length - 1] : null;
  const answers = questions.reduce((s, q) => s + q.answered, 0);
  const Tile = ({ title, value, sub, q }) => (
    <button type="button" className="qsum-tile" onClick={q ? () => onOpen(q) : undefined} disabled={!q} title={q ? q.text : undefined}>
      <span className="qsum-title">{title}</span>
      <strong className="qsum-value">{value}</strong>
      {sub && <span className="qsum-sub">{sub}</span>}
    </button>
  );
  return (
    <div className="qsum">
      <Tile title="Questions" value={questions.length} sub={`${answers} answers in total`} />
      <Tile title="Average correct" value={avg === null ? "—" : `${avg}%`} sub={rated.length ? `across ${rated.length} scored question${rated.length === 1 ? "" : "s"}` : "no scored answers yet"} />
      {hardest && <Tile title="Hardest" value={`${Math.round(correctPct(hardest) * 100)}%`} sub={`${label(hardest)} · ${hardest.text}`} q={hardest} />}
      {easiest && <Tile title="Easiest" value={`${Math.round(correctPct(easiest) * 100)}%`} sub={`${label(easiest)} · ${easiest.text}`} q={easiest} />}
    </div>
  );
}

/** One slim row per question: answered (grey) with the correct part (accent colour) inside, and the % correct. */
function QuestionRow({ q, max, label, showSet, onOpen }) {
  const pct = correctPct(q);
  const tone = pct === null ? "" : pct >= 0.7 ? "good" : pct >= 0.4 ? "mid" : "low";
  return (
    <li>
      <button type="button" className="qrow" onClick={onOpen} title="Show this question's graph full screen">
        <span className="qrow-num">{showSet ? label : `Q${q.number}`}</span>
        <span className="qrow-text">{q.text}</span>
        <span className="qrow-bar" aria-hidden>
          <span className="qrow-answered" style={{ width: `${(q.answered / max) * 100}%` }}>
            {q.scored && <span className="qrow-correct" style={{ width: `${q.answered ? (q.correct / q.answered) * 100 : 0}%` }} />}
          </span>
        </span>
        <span className="qrow-stats">
          {q.scored ? <>{q.correct}/{q.answered}</> : <>{q.answered} answered</>}
        </span>
        <span className={`qrow-pct ${tone}`}>{pct === null ? (q.scored ? "—" : "not scored") : `${Math.round(pct * 100)}%`}</span>
      </button>
    </li>
  );
}

function QuestionCards({ questions, showSet, onOpen }) {
  return (
    <div className="qbars">
      {questions.map((q) => (
        <article key={keyOf(q)} className="qbar">
          <div className="qbar-head">
            <div className="qbar-label">
              <span className="qbar-num-tag">Q{q.number}</span>
              <span className="qbar-text">{q.text}</span>
            </div>
            <button className="btn small qbar-toggle" onClick={() => onOpen(q)} title="Show this graph full screen">
              ⤢ Expand
            </button>
          </div>
          <div className="muted small qbar-meta">
            {showSet && q.set_title && <>{q.set_title} · </>}
            <Totals q={q} />
            {!q.scored && <span className="badge">not scored</span>}
          </div>
          {q.answered ? (
            <Columns cols={columnsFor(q)} pct={pctOf(q)} total={q.answered} />
          ) : (
            <p className="muted small qbar-empty">No answers yet.</p>
          )}
        </article>
      ))}
    </div>
  );
}

/** One question's bar graph over the whole screen. Closes with the button, Esc or a click outside;
 * ← / → (or the Prev / Next buttons) step through the questions, for presenting them one by one. */
function GraphFullscreen({ q, showSet, position, onPrev, onNext, onClose }) {
  useEffect(() => {
    const onKey = (e) => {
      if (e.key === "Escape") onClose();
      else if (e.key === "ArrowLeft" && onPrev) onPrev();
      else if (e.key === "ArrowRight" && onNext) onNext();
    };
    window.addEventListener("keydown", onKey);
    const overflow = document.body.style.overflow;
    document.body.style.overflow = "hidden"; // no page scrolling behind it
    return () => {
      window.removeEventListener("keydown", onKey);
      document.body.style.overflow = overflow;
    };
  }, [onClose, onPrev, onNext]);
  return (
    <div className="graph-full-backdrop" onMouseDown={(e) => e.target === e.currentTarget && onClose()}>
      <div className="graph-full" role="dialog" aria-modal="true" aria-labelledby="graph-full-title">
        <div className="graph-full-head">
          <div>
            <h2 id="graph-full-title"><span className="muted">Q{q.number}.</span> {q.text}</h2>
            <div className="muted">
              {showSet && q.set_title && <>{q.set_title} · </>}
              <Totals q={q} />
            </div>
          </div>
          <div className="graph-full-nav">
            {onPrev && <button className="btn" onClick={onPrev} aria-label="Previous question">← Prev</button>}
            {position && <span className="muted small">{position}</span>}
            {onNext && <button className="btn" onClick={onNext} aria-label="Next question">Next →</button>}
            <button className="btn" onClick={onClose} autoFocus aria-label="Close">✕ Close</button>
          </div>
        </div>
        <Columns cols={columnsFor(q)} pct={pctOf(q)} total={q.answered} big />
        {q.scored && !q.options && <div className="muted">Correct: {q.correct_answers.join(" / ")}</div>}
      </div>
    </div>
  );
}

/** Vertical column chart: count and % on top, label (✅ for a correct option) underneath.
 * A bar's height is its share of everyone who answered (`total`): 50% fills half the track, 100% all of it. */
function Columns({ cols, pct, total, big = false }) {
  const height = (n) => (total ? Math.min(100, (n / total) * 100) : 0);
  return (
    <div className={`vcols ${big ? "big" : ""}`}>
      {cols.map((c, i) => (
        <div key={i} className="vcol" title={`${c.label}: ${c.count}`}>
          <span className="vcol-num">
            {c.count}
            <span className="muted"> ({pct(c.count)}%)</span>
          </span>
          <div className="vcol-track">
            <div className={`vcol-fill ${c.correct ? "correct" : "answered"}`} style={{ height: `${height(c.count)}%` }} />
          </div>
          <span className={`vcol-label ${c.other ? "muted" : ""}`}>
            {c.correct && c.label !== "Correct" && <span aria-label="correct answer">✅ </span>}
            {c.label}
          </span>
        </div>
      ))}
    </div>
  );
}

function Pagination({ page, pages, total, onPage }) {
  // Show first, last and a window around the current page.
  const nums = [...new Set([1, page - 1, page, page + 1, pages])].filter((n) => n >= 1 && n <= pages).sort((a, b) => a - b);
  return (
    <div className="pagination">
      <span className="muted small">
        {(page - 1) * PAGE_SIZE + 1}–{Math.min(page * PAGE_SIZE, total)} of {total}
      </span>
      <span className="spacer" />
      <button className="btn small" disabled={page === 1} onClick={() => onPage(page - 1)}>‹ Prev</button>
      {nums.map((n, i) => (
        <span key={n}>
          {i > 0 && n - nums[i - 1] > 1 && <span className="muted"> … </span>}
          <button className={`btn small ${n === page ? "primary" : ""}`} onClick={() => onPage(n)}>{n}</button>
        </span>
      ))}
      <button className="btn small" disabled={page === pages} onClick={() => onPage(page + 1)}>Next ›</button>
    </div>
  );
}
