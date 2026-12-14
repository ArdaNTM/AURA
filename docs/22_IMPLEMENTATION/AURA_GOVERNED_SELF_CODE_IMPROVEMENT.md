# Governed AURA self-code improvement

## Implemented lifecycle

The opt-in idle introspection worker uses the existing local, provider-neutral
JSON completion interface to inspect exact release-identified JAS source files
and produce a small line replacement and regression test plan. This is an
actual source patch, not an external MCP package suggestion.

The initial scope is limited to explicitly enumerated offline research helpers
in self_patch_review.py (citation rendering and range comparison). The updater,
Kernel, registries, PermissionEngine, Gateway, authentication, Owner/attestor,
F2.7, dependencies and release policy remain outside scope. Expanding the
allowlist itself requires a separate human-reviewed release.

Each draft binds the release digest, exact original source SHA-256, candidate
SHA-256 and proposed change to a content-addressed draft ID. AST and line
budgets restrict the change to one allowed function body. These are scope
checks, not proof of safety or correctness. Drafts are non-importable private
JSON outside JAS. GET /api/evolution/self-patches is local Owner-only review
metadata, never approval authority. No model tool can execute a patch, invoke
Git, mint a receipt, update the release lock or promote a release. Existing
external MCP activation/attestation remains unchanged.

## İsteğe bağlı: yerel modelden tek inceleme taslağı

Linux'ta boşta çalışan döngüyü açmadan, bir insan tek bir sabit araştırma
yardımcısı için inceleme isteyebilir. Güvenilir kaynak sürümünün özeti,
mevcut özel inceleme dizini ve operatörün zaten başlattığı loopback Ollama
gerekir. Sadece sabit stok Qwen3 4B Q4 veya mevcut özet-adlı Model Factory
etiketi kabul edilir; araç model indirmez veya bir süreç başlatmaz.

~~~sh
PYTHONPATH="$JAS/core/src" python -B -m aura_core.evolution.operator_patch_proposal \
  --checkout "$JAS" --review-dir "$OZEL_INCELEME" \
  --task kaynakca --port 11439 --expected-release "sha256:$KAYNAK_SHA" \
  --model "$DOGRULANMIS_ETIKET" --expected-model "$OLLAMA_MANIFEST_SHA"
~~~

İkinci sabit görev `--task aralik`. Yalnız seçilen izinli kaynağın metni
127.0.0.1 üzerindeki sabit modele gider. Model özeti istekten önce ve sonra
doğrulanır. Çıktı ya `NO_PROPOSAL` ya da özel dizindeki inceleme dosyasının
kimliğidir. Model metni komut olarak çalışmaz; aday kaynak, sürüm özeti,
yetkilendirme ve onay durumu değişmez. Sonraki insan incelemesi ve ayrı PR
kabulü aşağıdaki gibi devam eder. Taslak kabul edilmiş bir düzeltme değildir.

## Live Windows proposal verification

From the trusted released JAS checkout, use a Core-account-owned independently
provisioned review directory outside JAS and outside attestor key storage.
It must pass require_private_acl on Windows or mode 0700 on POSIX. Never
relax the Owner or attestor ACL.

~~~powershell
$Review = 'D:\AURA\SelfPatchReview'
New-Item -ItemType Directory -Path $Review -ErrorAction Stop
$Sid = [Security.Principal.WindowsIdentity]::GetCurrent().User.Value
icacls.exe $Review /inheritance:r
if ($LASTEXITCODE -ne 0) { throw 'Cannot protect review directory' }
icacls.exe $Review /grant:r ('*' + $Sid + ':(OI)(CI)F') '*S-1-5-18:(OI)(CI)F'
if ($LASTEXITCODE -ne 0) { throw 'Cannot grant review ACL' }
$env:AURA_BACKGROUND_THINKING_ENABLED = '1'
$env:AURA_EVOLUTION_REVIEW_ENABLED = '1'
$env:AURA_EVOLUTION_INTROSPECTION_ENABLED = '1'
$env:AURA_EVOLUTION_SELF_PATCH_ENABLED = '1'
$env:AURA_EVOLUTION_SELF_PATCH_REVIEW_DIR = $Review
$env:AURA_JAS_ROOT = 'D:\AURA\JAS'
$env:AURA_OLLAMA_BASE_URL = 'http://127.0.0.1:11434'
$env:AURA_EVOLUTION_MODEL = 'qwen3'
~~~

Set these in the trusted Core launch environment with local storage and
restart with the existing launcher. Leave Core idle for its configured
evolution cycle. Do not change the independent attestor scheduled task.
Inspect authenticated local GET /api/evolution/status and
GET /api/evolution/self-patches as local_owner, or inspect the private review
directory:

~~~powershell
Get-ChildItem -LiteralPath $Review -Filter '*.patch-review.json'
~~~

The model may decline, return invalid output, or time out; no draft in a
particular cycle is not proof of failure. A staged draft is NEEDS_OWNER_REVIEW,
authorization_granted=false, execution_performed=false, tests_passed=false.
Verify the live checkout is unchanged and existing MCP providers remain active.

## Independent release handoff (human operator only)

1. Read the exact draft JSON, full draft digest and proposed assertions.
   Reject side effects, weakened checks and unrelated changes. A model summary
   is never approval.
2. Provision an isolated disposable clone from the official JAS repository at
   the independently selected full base commit corresponding to the draft
   release digest. Use a low-privilege release/test environment without
   production credentials, Owner secrets, attestor keys or production data.
3. Verify the unchanged base release lock. Use a dedicated self-patch/* branch,
   never main. Stage the selected draft with the trusted operator script.
   It checks the exact base SHA, draft digest, source identity, JAS origin,
   clean separate clone and patch applicability. It does not execute code.

~~~powershell
$Live = 'D:\AURA\JAS'
$Lab = 'D:\AURA\JAS-selfpatch-lab'
$Base = '<full reviewed 40-character Git SHA>'
$Id = '<full reviewed 64-character draft digest>'
$Draft = Join-Path $Review "$Id.patch-review.json"
git clone --no-checkout https://github.com/ArdaNTM/JAS.git $Lab
git -C $Lab switch --detach $Base
git -C $Lab switch -c "self-patch/$($Id.Substring(0,12))"
Push-Location "$Lab\core"
try {
    uv sync --frozen --group dev
    if ($LASTEXITCODE -ne 0) { throw 'Dependency sync failed' }
    uv run --frozen python scripts/verify_final_lock.py
    if ($LASTEXITCODE -ne 0) { throw 'Base lock failed' }
} finally { Pop-Location }
Push-Location "$Live\core"
try {
    uv run --frozen python scripts/stage_self_patch.py --checkout $Lab --draft $Draft --expected-base $Base --approve-draft-id $Id
    if ($LASTEXITCODE -ne 0) { throw 'Patch staging failed' }
} finally { Pop-Location }
git -C $Lab diff --cached
~~~

The digest selection is not a WebAuthn receipt and does not grant deployment
authority. A separate operator must receive a private copy of the review
artifact under their account without granting Core any attestor key access.

4. A human reviewer adds actual positive/negative regression tests, reviews
   the diff, and runs the full test suite in an isolated disposable runner
   without production secrets. Do not execute model-generated code on the
   production host. After staging the reviewed tests and approved changes,
   regenerate and verify the release lock using existing scripts:

~~~powershell
# In the independent test clone, after source review:
cd <isolated-clone>\core
uv run --frozen pytest -q --tb=short
if ($LASTEXITCODE -ne 0) { throw 'Tests failed' }
uv run --frozen python scripts/generate_final_lock.py
if ($LASTEXITCODE -ne 0) { throw 'Lock generation failed' }
uv run --frozen python scripts/verify_final_lock.py
if ($LASTEXITCODE -ne 0) { throw 'Release lock failed' }
~~~

5. The independent release operator commits/pushes the reviewed branch and
   opens a PR. Require Core Assurance, F2.7 and all applicable CI gates.
   Only explicit human Owner approval may merge/promote. Deployment/rollback
   follows existing JAS release governance; retain the prior trusted release.
   There is no unattended merge, deployment or GitHub credential in Core.

## Acceptance and limitations

Regressions exercise actual patch creation, protected targets, stale/tampered
reviews, malformed model response, idle/opt-in behavior and real Git staging in
a temporary standalone repository. Model transport is inert in tests, not a
live Ollama benchmark. The model's proposed improvement is not certified.
Human testing, PR review, merge and deployment are deliberately independent.

## Optional private review packet and disposition

An independent operator can inspect the exact proposed BEFORE/AFTER lines and
suggested test plan before any staging. Select both the draft ID and the
trusted base release digest from an independent release record, not from the
draft. Use a preprovisioned private operator directory distinct from the
checkout and the drafts directory. On Windows use the existing private ACL
provisioning procedure; on POSIX use mode 0700.

~~~powershell
$Evidence = 'D:\AURA\Private\OperatorReview'
$TrustedRelease = 'sha256:<independently verified release digest>'
$ReviewArgs = @('--checkout', $Lab, '--drafts', $Review, '--records', $Evidence,
                '--expected-draft', $Id, '--expected-release', $TrustedRelease)
uv run --frozen python -m aura_core.evolution.operator_patch_review @ReviewArgs prepare
# Inspect <packet-id>.operator-review.json as plain text in the private folder.
# The displayed test plan comes from the proposal, not the independent reviewer.
$ReviewedPacket = '<digest of the exact packet inspected>'
# Optional: render a private, inert HTML view of the exact reviewed packet.
uv run --frozen python -m aura_core.evolution.operator_patch_review @ReviewArgs render --expected-packet $ReviewedPacket
uv run --frozen python -m aura_core.evolution.operator_patch_review @ReviewArgs defer --expected-packet $ReviewedPacket --reason 'Independent regression case still required'
~~~

Open the generated `.operator-review.html` locally. It shows the exact changed
lines, before/after, input digests, and untrusted proposed tests without scripts
or external resources. It grants no approval and leaves the checkout unchanged.

Use `reject` instead of `defer` when the selected proposal should not proceed.
Record one disposition per packet; it will not overwrite a previous record,
alter the model's draft, or notify Core. These records are local operator
evidence, not signed Owner approvals and not a substitute for the independent
release process. Keep both artifacts private; do not enter secrets in the
reason, execute the suggested plan as a command, or treat a matching digest as
proof that the proposal is safe or that tests passed.

### Bağımsız, çevrimdışı incelemeye teslim

Öneriyi hazırlayan kişi, önceki **prepare** ve **render** adımlarına ek olarak:

```powershell
uv run --frozen python -m aura_core.evolution.operator_patch_review @ReviewArgs handoff --expected-packet $ReviewedPacket
```

Bu komut özel kayıt klasöründe, üzerine yazılmayan bir
`<SHA-256>.operator-handoff.json` oluşturur. Dosyayı paylaşmak ayrı bir
operatör işlemidir; AURA dosyayı yüklemez. İnceleyen kişi sürüm, taslak, paket
ve teslim özetlerini **dosyanın içinden değil**, güvendiği bağımsız kaynaktan alır.
Kendi doğrulanmış checkout'unu, özel gelen dosya klasörünü ve ayrı özel çıktı
klasörünü kullanır; ilk operatörün taslak kuyruğuna ihtiyaç duymaz:

```powershell
uv run --frozen python -m aura_core.evolution.operator_patch_review `
  --checkout $VerifiedCheckout --records $PrivateOutput `
  --expected-release $PinnedRelease --expected-draft $ReviewedDraft `
  inspect-handoff --incoming $PrivateIncomingFile `
  --expected-digest $PinnedHandoffSha256 --expected-packet $ReviewedPacket
```

İnceleyen tarafın baz sürümünden aynı değişiklik ve paket yeniden hesaplanır.
Kaynak, teklif veya beklenen özetlerden biri farklıysa HTML oluşturulmaz.
Başarılı işlem yalnız yerel, çalıştırılamayan HTML üretir; onay, test çalıştırma,
kod uygulama, gönderim veya dağıtım yapmaz. Teslim dosyası şifreli değildir.

### Bir öneriyi yeni sürümde tekrar incele

Başka bir değişiklik ana sürümü ilerlettiyse ancak önerinin hedef dosyası bayt
bayt aynıysa, yeni model çağrısı yapmadan aynı öneriyi yeni sürümde yeniden
incelemeye alabilirsin. İki checkout'u ve iki tam sürüm özetini bağımsız olarak
doğrula; çıktı klasörünü checkout ve gelen dosya klasörlerinden ayrı tut.

```powershell
uv run --frozen python -m aura_core.evolution.operator_patch_review `
  --checkout $VerifiedOldCheckout --records $PrivateNewOutput `
  --expected-release $PinnedOldRelease --expected-draft $ReviewedDraft `
  carry-handoff --incoming $PrivateIncomingFile `
  --expected-digest $PinnedHandoffSha256 --expected-packet $ReviewedPacket `
  --next-checkout $VerifiedNewCheckout --expected-next-release $PinnedNewRelease
```

Komut yeni SHA-256, taslak ve paket kimliklerini bildirir. Hedef dosyadaki
tek bayt farkında bile durur; farklı bir konuma otomatik yama uygulamaz.
Yeni dosyayı bu kimliklerle `inspect-handoff` üzerinden incele. Önceki sürümün
kararları ve test sonuçları taşınmaz; yeni sürümde yeniden onay ve test gerekir.
İki checkout'ta da kaynak yazılmaz, çalıştırılmaz veya dağıtılmaz.

### İnceleme sırasında küçük bir düzeltmeyi öneriye geri ver

Yalnızca seçili önerinin değiştirdiği satırların yerine yeni satırlar
yazabilirsin. Özgün hedef dosyası, sürüm özeti ve değiştirilen eski satırlar
sabit kalır. Yeni öneri için model çağrısı yapma veya JAS dosyalarını düzenleme
gerekmez. Düzeltme dosyasını kaynak, taslak ve çıktı klasörlerinin dışında
yalnız senin erişebildiğin bir klasöre kaydet. UTF-8 JSON, örneğin:

```json
{
  "summary": "Alt çizgi kaçışını düzelt",
  "replacement": "    return value.replace('_', r'\\_')",
  "test_plan": "Metin içinde alt çizginin kaçışını ve normal metnin korunduğunu denetle."
}
```

```powershell
$RevisionSha = (Get-FileHash -LiteralPath $PrivateRevisionFile -Algorithm SHA256).Hash.ToLowerInvariant()
uv run --frozen python -m aura_core.evolution.operator_patch_review @ReviewArgs `
  revise --expected-packet $ReviewedPacket --revision $PrivateRevisionFile --expected-revision $RevisionSha
```

Çıktı yeni teslim dosyasının SHA-256, taslak ve paket kimliklerini verir.
Bağımsız inceleyen kişi bunları `inspect-handoff` ile doğrulayabilir. Önceki
öneri ve karar aynı kalır. Yeni teslim dosyası onay veya test sonucu değildir;
hiçbir kaynak dosyası değiştirilmez, kod çalıştırılmaz veya dosya gönderilmez.

### Tek komutla özel hazırlık alanı (Linux)

Güvenilir JAS kopyasının doğrulanmış commit'i ve insanın inceleyip seçtiği taslak özetiyle,
sahibi olduğun 0700 bir geçici üst dizinde yeni inceleme kopyası oluşturabilirsin:

```bash
PYTHONPATH=core/src python -B core/scripts/stage_self_patch.py \
  --prepare-under /guvenli/ozel-gecici-dizin --draft /guvenli/taslak.patch-review.json \
  --expected-base <tam-commit-hex> --approve-draft-id <tam-taslak-sha256>
```

Aracın JSON çıktısı çalışma yolu, hedef dosya, temel commit, incelenen taslak özeti ve
staged Git tree kimliğini içerir. Kaynak checkout değişmez. Yeni çalışma alanı ağdan
çekme yapmaz, Git kancası çalıştırmaz, bağımsız nesneler kullanır ve uzak bağlantısı
çıkarılır. Yanlış özet veya başarısız hazırlık yeni kopyayı temizler. Çıktı bir Owner
onayı değildir; aday kod çalıştırılmaz, commit/PR veya dağıtım yapılmaz.

### Hazırlanan değişikliği özel kopyada geri al

Hazırlık çıktısındaki çalışma yolu, temel commit, taslak özeti ve staged tree kimliğini
bağımsız sakla. Yalnız bu onaylı değişikliği geri almak istediğinde:

```bash
PYTHONPATH=core/src python -B core/scripts/stage_self_patch.py \
  --rollback-checkout <hazirlanan-ozel-checkout> --draft /guvenli/taslak.patch-review.json \
  --expected-base <tam-commit-hex> --approve-draft-id <tam-taslak-sha256> \
  --expected-staged-tree <hazirlik-ciktisindaki-staged-tree>
```

Araç güvenilir kaynaktan taslağı yeniden doğrular ve geçerli kopyanın yalnız bu değişikliği
taşıdığını denetler. Başka düzenleme veya uyuşmayan kimlik varsa hiçbir değişikliği geri almaz.
Başarıda özel kopya temiz temel commit içeriğine döner; kopya silinmez. Canlı kaynak, Git ref'leri
ve uzak depo değiştirilmez; aday kod çalıştırılmaz.

### Hazırlanan değişikliği bağımsız inceleyiciye verme

Operatör, özel çalışma kopyasındaki değişikliği uygulamadan veya yayımlamadan
tek bir taşınabilir JSON kaydı olarak alabilir. Önce hazırlama makbuzundaki tam
`base_commit`, `draft_id` ve `staged_tree` değerlerini seç. Komutu yalnızca
güvenilen kaynak kopyadan çalıştır:

```bash
PYTHONPATH=core/src python -B core/scripts/stage_self_patch.py \
  --export-checkout <hazirlanan-ozel-checkout> --draft /guvenli/taslak.patch-review.json \
  --expected-base <base_commit> --approve-draft-id <draft_id> \
  --expected-staged-tree <staged_tree>
```

Standart çıktıda `review_handoff_only` kaydı, tek hedefin bağımsız doğrulanmış
diff'i ve diff'in UTF-8 SHA-256 özeti bulunur; yerel çalışma yolu, kullanıcı
kimliği veya anahtar eklenmez. Ek dosya, değişmiş indeks ya da yanlış makbuz
varsa çıktı üretilmez. Kayıt yalnızca inceleme verisidir: özeti bütünlük
kontrolüdür, imza veya sahip onayı değildir. Diff kaynak kodu içerdiği için
yalnız yetkili alıcıyla paylaşılmalıdır. Komut dosya değişikliğini uygulamaz,
aday kodu/test çalıştırmaz veya ağa bağlantı kurmaz.

Bağımsız bir inceleme sonucunu aynı değişiklikle eşleştirmek için iki taraf da
hazırlama makbuzuyla yukarıdaki komutu kullanabilir. İnceleyen,
`--record-review-disposition changes_requested` ekler; diğer değerler
`no_findings` ve `deferred`. Çıkan JSON yalnızca varsa bulgu durumunu ve tam
inceleme kaydının özetini içerir, yamayı tekrar içermez. Teslim alan, kendi
doğrulanmış çalışma kopyasında aynı komuta `--compare-review-disposition`
ekler ve dönen JSON'u standart girdiye verir. Başka taslağa veya ağaca ait
kayıt reddedilir. Eşleşme, **aynı içeriğe ait görüş** demektir; inceleyicinin
kimliğini doğrulamaz, değişiklik yetkisi vermez, testi veya Owner onayını
atlamaz. Görüşü yalnızca güvenilir ve önceden yetkilendirilmiş kanaldan kabul et.

For quick independent triage before reading the full diff, run
`stage_self_patch.py --inspect-checkout <workspace> --expected-staged-tree <tree>`
with the same draft, base and selected-digest options as the export. This
revalidates the exact staged snapshot and prints added, removed and structurally
changed top-level Python definitions, plus a separate flag for other module
statements. The output is pinned to the same patch digest and contains neither
source nor an absolute workspace path. This is a static syntax comparison:
comments and formatting may not appear in these fields, and a clean summary is
not proof of behavioral equivalence, safety or approval. No code is imported
from the candidate; continue to inspect the full diff and use existing review gates.

Use the normal `--export-checkout` invocation with `--compare-review-handoff`
and redirect the received handoff JSON into stdin before relying on its contents.
The command independently regenerates the exact staged snapshot and checks the
entire artifact (including patch bytes); it prints only a match status and digest.
It accepts the compact/default export wire format, not a larger pretty-printed
document. A match proves neither sender identity nor authorization to apply.

Use `--check-checkout` instead of `--inspect-checkout` with the same exact
staged-tree receipt for fixed static checks. It compiles the corresponding
Python as data without importing or executing it and counts newly added
trailing-whitespace lines. Status 1 reports a check finding, not a rejected
identity. A passing result is not behavior verification or approval.

Use `--plan-rollback-checkout` with the same exact base, draft, and staged-tree
pins to check reverse applicability before deciding whether to roll back.
This runs only a Git check, returns the current and would-be restored file
digests, and does not change staged or working bytes, or authorize rollback.

For a local full-context side-by-side review, replace `--export-checkout` with
`--export-source-pair` and provide the same workspace path and exact reviewed
identities. The command prints only the verified target's base and staged text
as JSON, with separate UTF-8 byte lengths and SHA-256 digests. This is useful
when three lines of diff context do not show enough of the surrounding code.
Keep this output private by default: it contains the whole reviewed source
file, not just the changed lines. The command does not create a file, run the
candidate, issue an approval, or change the staged contents.

Bu JSON'u yerelde yan yana açmak için standart çıktıyı sahibi olduğun özel
bir dosyaya yönlendir ve o dosyanın tam SHA-256 değerini güvenilir kanaldan
ayrı aktar (örneğin Linux'ta `sha256sum`, Windows'ta `Get-FileHash`).
AURA'nın yerel **Yama incelemesi → Hazırlanan kaynağı yan yana incele**
bölümünde dosya ile beklenen özeti seç. Araç dosya baytlarını ve içerideki
iki kaynağın özetini tarayıcıda doğrular; baştaki ve sondaki ortak satırları
ayırıp ortadaki değişiklik bölgesini gösterir. Gerekirse «Tüm dosyayı göster»i
işaretle. Bu karşılaştırma paketin kaynağına güven veya Owner onayı vermez;
yalnız önceden güvenilen özetle aynı baytları açar. Sekme gizlenince seçim
ve okunan kaynak temizlenir. Dosya gönderilmez ve hiçbir kod çalıştırılmaz.
