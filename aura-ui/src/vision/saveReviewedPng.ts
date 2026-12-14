// Fixed local sink for already-reviewed pixels. No recapture and no network.
export function saveReviewedPng(encoded: string) {
  const bytes = Uint8Array.from(atob(encoded), character => character.charCodeAt(0));
  const signature = [137, 80, 78, 71, 13, 10, 26, 10];
  if (!signature.every((byte, index) => bytes[index] === byte)) throw new Error("Geçersiz PNG.");
  const url = URL.createObjectURL(new Blob([bytes], { type: "image/png" }));
  const anchor = document.createElement("a");
  anchor.href = url;
  anchor.download = "aura-incelenmis-alan.png";
  try {
    document.body.append(anchor);
    anchor.click();
  } finally {
    anchor.remove();
    window.setTimeout(() => URL.revokeObjectURL(url), 1000);
  }
}
