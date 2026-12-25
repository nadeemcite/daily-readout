const DAYS = ["Sunday", "Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday"];
const MONTHS = ["January", "February", "March", "April", "May", "June", "July", "August", "September", "October", "November", "December"];

/** No locale data, so the server and the browser always agree. */
export function longDate(iso: string) {
  const d = new Date(`${iso}T12:00:00Z`);
  return `${DAYS[d.getUTCDay()]}, ${d.getUTCDate()} ${MONTHS[d.getUTCMonth()]} ${d.getUTCFullYear()}`;
}
export function shortDate(iso: string) {
  const d = new Date(`${iso}T12:00:00Z`);
  return { week: DAYS[d.getUTCDay()].slice(0, 3), day: `${d.getUTCDate()} ${MONTHS[d.getUTCMonth()].slice(0, 3)}` };
}
