// Small shared helpers. Question sets live on the server (see hooks/useQuestionSets.js).

/** "1 team", "3 teams". */
export const plural = (n, word) => `${n} ${word}${n === 1 ? "" : "s"}`;
export const newId = () => Date.now().toString(36) + Math.random().toString(36).slice(2, 6);

export const fmtDate = (iso) => {
  if (!iso) return "—";
  const d = new Date(iso);
  return Number.isNaN(d.getTime()) ? "—" : d.toLocaleString();
};
