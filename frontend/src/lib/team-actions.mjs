export function teamChange(name, rpm) {
  const cleaned = name.trim();
  if (
    !cleaned ||
    cleaned.length > 150 ||
    !/^\d+$/.test(rpm) ||
    +rpm > 2147483647
  )
    throw new Error("Enter a team name and a valid whole-number RPM.");
  return { name: cleaned, rpm: Number(rpm) };
}

export function keyPath(teamId, keyId, action) {
  const uuid =
    /^[a-f0-9]{8}-[a-f0-9]{4}-[a-f0-9]{4}-[a-f0-9]{4}-[a-f0-9]{12}$/i;
  if (
    !uuid.test(teamId) ||
    !uuid.test(keyId) ||
    !["rotate", "revoke", "rename"].includes(action)
  )
    throw new Error("Invalid key action.");
  return (
    "teams/" +
    teamId +
    "/keys/" +
    keyId +
    (action === "rename" ? "" : "/" + action)
  );
}

export function keyMetadata(value, teamId) {
  const { id, name, key_prefix, is_active, created_at, last_used_at, team_id } =
    value;
  if (team_id !== teamId) throw new Error("Team mismatch");
  return { id, name, key_prefix, is_active, created_at, last_used_at, team_id };
}
