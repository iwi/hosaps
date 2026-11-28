export function stars(rating: number | null | undefined): string {
  if (rating == null) return "";
  const r = Number(rating);
  return "★".repeat(Math.floor(r)) + (r % 1 ? "½" : "");
}

export function formatDate(iso: string | null | undefined): string {
  if (!iso) return "—";
  return new Date(iso + (iso.length === 10 ? "T00:00:00" : "")).toLocaleDateString("en-GB", {
    day: "numeric", month: "short", year: "numeric",
  });
}

export const plural = (n: number, word: string, many = word + "s") => `${n.toLocaleString()} ${n === 1 ? word : many}`;
