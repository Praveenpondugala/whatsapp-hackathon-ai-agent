// Team limits, mirroring backend schemas.py (problem statements and feedback).
export const PROBLEM_TITLE_MAX = 120;
export const PROBLEM_DESCRIPTION_MAX = 2000;
export const FEEDBACK_MAX = 3000;
export const SCORE_MAX = 100;
export const LIVE_MESSAGE_MAX = 1000; // the go-live message (schemas.LiveIn)
export const MAX_TEAMS_PER_PROBLEM = 1000; // schemas.MAX_TEAMS_PER_PROBLEM
export const REJECT_REASON_MAX = 500; // schemas.REJECT_REASON_MAX

// How teams get a problem statement (backend teams.PROBLEM_MODES).
export const PROBLEM_MODES = [
  { value: "admin", title: "Organisers assign", text: "You choose each team's problem statement on its team card. Teams see it by sending problem." },
  { value: "pick", title: "Leaders pick from your list", text: "After creating their team (or by sending problem), the leader picks one of your problem statements on WhatsApp." },
  { value: "propose", title: "Teams propose their own", text: "The leader sends a title and description on WhatsApp. You approve or decline it here." },
  { value: "pick_or_propose", title: "Pick or propose", text: "The leader picks one of yours or proposes the team's own idea for your approval." },
];
export const leadersChoose = (mode) => mode !== "admin";
