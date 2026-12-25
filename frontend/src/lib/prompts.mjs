/** @param {number | null} [latest] */
export function draft(slug, system_template, user_template, latest = null) {
  if (!user_template.trim()) throw Error("Enter a user template.")
  const names = new Set()
  for (const text of [system_template, user_template]) {
    if (text.includes("\0") || [...text].length > 16384) throw Error("Invalid template length or character.")
    const rest = text.replace(/\{\{[ \t]*([A-Za-z_][A-Za-z_0-9]{0,63})[ \t]*\}\}/g, (_, name) => {
      names.add(name)
      return ""
    })
    if (["{{", "}}", "{%", "%}", "{#", "#}"].some(x => rest.includes(x)))
      throw Error("Use plain placeholders such as {{order_id}}.")
  }
  if (names.size > 32) throw Error("Use at most 32 distinct variables.")
  const fields = {system_template, user_template}
  if (latest !== null) return {...fields, expected_latest: latest}
  if (!/^[a-z][a-z0-9_-]{0,63}$/.test(slug)) throw Error("Start with a lowercase letter. Use up to 64 lowercase letters, numbers, underscores or hyphens.")
  return {...fields, slug}
}

export function release(version, active) {
  if (!Number.isSafeInteger(version) || version < 1 || version === active)
    throw Error("Choose a different saved version.")
  return {version, expected_active: active}
}
