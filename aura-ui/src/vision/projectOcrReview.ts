type Box = { x: number; y: number; width: number; height: number };
type Size = Pick<Box, "width" | "height">;

function inside(box: Box, size: Size) {
  return [box.x, box.y, box.width, box.height, size.width, size.height].every(Number.isSafeInteger) &&
    box.x >= 0 && box.y >= 0 && box.width > 0 && box.height > 0 &&
    box.width <= size.width - box.x && box.height <= size.height - box.y;
}

/** Translate read-only OCR geometry. Never returns an OS coordinate. */
export function projectOcrReview(frame: Size, crop: Box, line: Box): Box | null {
  if (!inside(crop, frame) || !inside(line, crop)) return null;
  return { x: crop.x + line.x, y: crop.y + line.y, width: line.width, height: line.height };
}
