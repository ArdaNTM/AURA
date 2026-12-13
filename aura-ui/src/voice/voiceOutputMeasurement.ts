/** Audio-ready and interruption events belong only to the matching active session. */
export function speechEventMatchesSession(
  active: string | null, eventSession: unknown,
): active is string {
  return active !== null && active.length > 0 && active === eventSession;
}

/** Fixed clock/window for the browser output proxy; no raw audio leaves the browser here. */
export function browserOutputDelay(receivedAt: number, signalAt: number): number | null {
  const delay = signalAt - receivedAt;
  return Number.isFinite(receivedAt) && receivedAt >= 0
    && Number.isFinite(delay) && delay >= 0 && delay <= 600_000 ? delay : null;
}
