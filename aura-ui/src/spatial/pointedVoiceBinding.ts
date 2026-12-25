type Target = object;
export type PointedVoiceTicket = { target: Target; epoch: number; issued: number };
const FRESH_SAMPLE = 400;
const MAX_TICKET = 20_000;

/** Ephemeral identity for one mounted scene/revision, never a desktop target. */
export function createPointedVoiceBinding(clock = () => performance.now()) {
  let target: Target | null = null;
  let observed = -Infinity;
  let epoch = 0;
  function clear() { target = null; observed = -Infinity; epoch++; }
  return {
    clear,
    observe(current: Target, hit: boolean) {
      const now = clock();
      if (!hit || !Number.isFinite(now)) { if (target !== null) clear(); return; }
      if (target !== current || now - observed > FRESH_SAMPLE || now < observed) { clear(); target = current; }
      observed = now;
    },
    ticket(current: Target): PointedVoiceTicket | null {
      const now = clock();
      if (target !== current || now < observed || now - observed > FRESH_SAMPLE) return null;
      return { target: current, epoch, issued: now };
    },
    canUse(ticket: PointedVoiceTicket, current: Target) {
      const now = clock();
      return ticket.target === current && target === current && ticket.epoch === epoch
        && now >= observed && now - observed <= FRESH_SAMPLE && now >= ticket.issued && now - ticket.issued <= MAX_TICKET;
    },
  };
}

const SMALL_NUMBERS: Readonly<Record<string, string>> = {
  bir: "1", iki: "2", üç: "3", dört: "4", beş: "5", altı: "6", yedi: "7", sekiz: "8", dokuz: "9", on: "10",
};

export function normalizePointedVoiceText(value: string) {
  return value.normalize("NFC").toLocaleLowerCase("tr").trim()
    .replace(/^(?:aura[,.:]?\s+)?(?:bu modelin|bunun)\s+/, "")
    .replace(/(?<![\p{L}\p{N}])(bir|iki|üç|dört|beş|altı|yedi|sekiz|dokuz|on)\s+(milimetre|santimetre)(?![\p{L}\p{N}])/gu,
      (_, number: string, unit: string) => SMALL_NUMBERS[number] + (unit === "milimetre" ? " mm" : " cm"))
    .replace(/(\d)\s+(milimetre|santimetre)(?![\p{L}\p{N}])/gu,
      (_, lastDigit: string, unit: string) => lastDigit + (unit === "milimetre" ? " mm" : " cm"));
}
