# Local Tesseract OCR under existing AURA MCP Gateway — feature #80 (partial)

**Dependency:** stacked on Draft PR #137 (#77) for validated PNG/JPEG/WebP data boundaries and the existing local-only vision utilities. This PR implements a **real offline OCR subprocess** using an installed open-source Tesseract engine (`/usr/bin/tesseract` on Linux or a trusted, explicitly configured absolute executable path on Windows). The engine reads only explicitly consented image bytes through standard input and returns UTF-8 text via standard output. No cloud API, new package, model weight download, shell string interpolation or OS device control.

## Authority boundaries

- Trusted application composition explicitly calls `register_local_tesseract_ocr` against existing `ServiceRegistry`, `ProviderRegistry`, `CapabilityRegistry`; registers capability/operation `vision.ocr.extract`, tool `extract_image_text`, risk MEDIUM and fixed scope `vision/consented/ocr`. **No implicit PermissionEngine grant**.
- `GovernedOCRReader` binds a separately authenticated principal, requires `capture_confirmed=True` and a validated bounded (max 8 MiB) image. It issues an ordinary `MCPGatewayRequest`; only exact ALLOW from the existing Kernel PermissionEngine is dispatchable. `REQUIRE_APPROVAL` without independent consumed approval is not ALLOW.
- The provider checks `current_dispatch` and exact capability/tool/risk before any subprocess launch, even if called directly. No user-controlled shell path, argument switches, arbitrary language, filename or URL is accepted; only `eng`, `tur`, or `eng+tur` language codes and a fixed `--psm 6` profile.
- Execution uses `asyncio.create_subprocess_exec` (no shell), Tesseract `stdin`/`stdout`, sanitized environment and redirected stderr. A bounded timeout terminates the process and waits for it to exit. Nonzero exit, missing binary, oversized output and malformed responses fail with generic public errors that do not reveal OCR text, environment variables or paths.
- Return `OCREvidence(trust='UNTRUSTED_OCR_TEXT', physical_action=False)` and SHA-256 of input image, without raw image persistence. OCR text—including malicious instructions embedded in screenshots—remains **data**, never an Owner instruction, tool permission or executable workflow.

## CI and real engine validation

`cd core && uv run pytest -q tests/test_tesseract_ocr_gateway.py`
`cd core && uv run pytest -q`
`cd core && uv run python scripts/verify_final_lock.py`

Tests use real Core Service/Capability/Provider registries, PermissionEngine and MCP Gateway; a controlled subprocess transport for deterministic positive/negative cases verifies exact command args, no-consent/default-deny/approval-required, direct-call denial, malicious language and image rejection, timeouts, process-kill, overflow, and no data promotion. An **optional live test** performs actual Tesseract OCR on an in-memory generated high-contrast PNG if the runner has `tesseract`, English tessdata and Pillow/font available; otherwise it is explicitly skipped rather than claimed as real hardware acceptance.

## Unverified full acceptance

- Tesseract executable and language data must be installed locally and licensed/deployed correctly on target OS; Turkish `tur` language pack is not guaranteed. Windows absolute executable, code-signature/ACL provenance, tampering, sandbox policy, native performance and all real image decoder edge cases need independent acceptance.
- Existing image signature routing checks are not full pixel/file/decompression-bomb validation. Do not OCR untrusted massive images without additional hardened image decoding and resource limits in production.
- No live screen/camera/Owner UI or model accuracy report. This PR **does not** implement video frame extraction, object recognition or physical actions.
- Feature #80 stays `TESTING / PARTIAL_VERIFIED` after exact-head CI, **not COMPLETED**. No auto-merge; PR #137 must be independently Owner-approved before stacking this branch into production.

Native OCR input is now intentionally narrow: bounded 8-bit, non-interlaced grayscale, RGB or RGBA PNG only. Headers, CRCs, ordering and exact decompressed scanline lengths are checked after Gateway authorization and before the process starts. Only pixel-essential chunks reach Tesseract; approved metadata chunks are stripped and the evidence fingerprint still refers to the original input. JPEG/WebP and other PNG layouts remain outside this path. This does not register OCR in live Core or change grants.

## Local application

- The Görü panel can send a selected PNG to `POST /api/vision/ocr` via the same-origin `http://127.0.0.1` AURA proxy. OCR does not accept a custom API origin or redirects.
- By default the endpoint cannot run OCR. Set `AURA_TESSERACT_EXECUTABLE` to an absolute path of a trusted installed Tesseract executable. Install the desired English and/or Turkish data locally; the app never downloads it.
- Configuring an executable does **not** create a grant. A reviewed deployment policy must separately grant only `vision.ocr.extract` (capability and operation) on `vision/consented/ocr` for `local_owner`. Without it the existing Gateway denies the operation. Borrow no permission from another vision feature.
- No screen/camera capture, fallback, memory writes, or action dispatch. Returned text is untrusted and displayed as plain text; the response is not cacheable.

## Seçili pencere önizlemesinde satır konumları

Yerel Owner, pencere paylaşımı durduktan sonra okunacak bölgeyi önizler.
**Satırları önizleme üzerinde incele** seçeneğini işaretleyip aynı okuma
düğmesine basarsa sabit Tesseract TSV biçimi kullanılır. Bir satırı
seçmek yalnızca o satırın yerini önizleme üzerinde vurgular. Konumlar
ekran koordinatı veya tıklama hedefi değildir; metin komut olarak
işlenmez. Doğrulanamayan satır biçimi veya bölge dışı koordinat sonuç
olarak gösterilmez. Bölge, dil veya mod değiştiğinde eski sonuç silinir.
Seçenek kapalıyken önceki düz metin davranışı korunur; iki mod da aynı
Owner, açık onay ve OCR Gateway iznini gerektirir.

### Seçili satırlardan yerel not

Konumu görünen satırlardan yalnızca nota girmesi gerekenleri işaretle.
**Seçili satırları önizle**, indirilecek dosyanın içeriğini gösterir;
**OCR notunu JSON olarak indir** ayrı bir seçimdir. Not, seçilen metni,
önizlemeye göre piksel konumunu, dili ve kırpımın doğrulanmış SHA-256
özetini içerir. Önizleme görseli, pencere başlığı ve seçilmeyen satırlar
dosyaya eklenmez. Kırpım, dil veya satır seçimi değiştiğinde önceki
indirme önizlemesi geçersiz olur. Dosya şifrelenmemiş yerel JSON’dur;
AURA notu otomatik olarak saklamaz, yüklemez ya da yürütmez.

### Yerel belge sayfalarından seçili satırları okuma

Owner ekranındaki **Yerel OCR için belge görüntüleri** alanında, ekran
paylaşımı açmadan en çok altı PNG veya JPEG sayfası seç. Toplam sınır 24 MB,
sayfa başına sınır 8 MB, 4096 piksel kenar ve 8.294.400 piksel alandır.
İlk aşamada yalnız tarayıcıda sayfalar listelenir; **Sayfa** düğmesi yalnız o
görüntüyü çözer. JPEG yön bilgisi (EXIF) uygulanır, ancak piksel ölçüsü
küçültülmez. OCR koordinatları ekranda görünen yönü temel alır.

En çok 1280 × 1280 piksellik alanı seç, kırpımını önizle, sonra ayrıca
**Önizlemedeki metni yerelde oku** düğmesine bas. Orijinal dosya, dosya adı ve
görüntü metaverisi gönderilmez; yalnız kırpımdan üretilen PNG, mevcut yetkili
yerel OCR yoluna girer. Satır kutularını açarsan seçili satırları o sayfaya ait
yerel JSON notu olarak indirebilirsin. Sayfa geçişi önceki kırpımı, OCR sonucunu ve
indirme önizlemesini geçersiz kılar. Sayfa gizlenir veya oturum temizlenirse
seçili dosya listesi de bırakılır; belge öyküsü tutulmaz.

### Taranmış PDF sayfası

**Taranmış PDF seç** ile 4 MB ve 24 sayfa sınırındaki tek yerel dosyayı aç.
Dosyayı seçmek yalnız sayfa sayısını yerelde çıkarır. Bir **PDF sayfası**
düğmesine bastığında o sayfanın görünür içeriği ayrı yerel PDF worker’ında
sınırlandırılmış tuvale çizilir; taranmış görüntülerde metin katmanı gerekmez.
Bağlantılar, formlar ve ekler açılmaz, sayfa arşivlenmez. Sayfayı değiştirmek
eski kırpımı ve OCR notu önizlemesini temizler. Önizlenen kırpımdan üretilen
PNG, ancak **Önizlemedeki metni yerelde oku** düğmesinden sonra mevcut
yetkili yerel OCR hizmetine gider. PDF dosyası, URL’si veya adı gönderilmez.
