# A10 512-token kapalı, kısa tekrarlanabilirlik kabulü
İzole, yetkisiz Linux GPU işçisi ve yalnız ayrı onaydan sonra. Windows/WSL, Oracle API, GPU kiralama ve bulut dağıtımı yoktur. Bu komut ürün kalitesini ya da gerçek faturayı kabul etmez.

Önceden doğrulanmış Model Factory/env ile `python scripts/model_factory/a10_repro.py pins`; kod ve çalışma ortamı kimliklerini incele/onay kaydına bağla. Ortam SHA'sı Python çalıştırılabilir dosyası, sürümü ve kurulu dağıtım isim/sürümlerinden oluşur; GPU sürücü ya da tüm çevre dosyalarının byte attestation'ı değildir. Yalnız doğrulanmış özel dummy 512 token veri paketi (8/2/2; LicenseRef-AURA-Benchmark-Only) ayrı onaya bağlanır. Veri/kimlik SHA'ları üretim datası ya da onay yerine geçmez.

```bash
python scripts/model_factory/a10_repro.py run \
 --base /absolute/path/cdbee75f17c01a7cc42f958dc650907174af0554 \
 --dataset /absolute/path/probe-512.parquet --dataset-sha256 <approved-sha> \
 --factory-sha256 <approved-source-pin> --trainer-sha256 <approved-trainer-pin> \
 --environment-sha256 <approved-env-pin> --gpu-lease-dir /existing-private-lease \
 --gpu-uuid <physical-A10-uuid> --run-root /new/private-a10-run \
 --hourly-cost-cents <approved-compute-rate> --max-cost-cents <approved-compute-budget> \
 --max-seconds <approved-duration-1-to-600> --approval-reference <operator-approval-id> \
 --approval approved-isolated-oracle-a10-512-repro
```

Arka arkaya iki tam altı güncelleme ve ayrı bir 2. checkpoint duraklaması, Model Factory plan-resume ve SHA bağlı üçüncü tamamlama. Sabit NF4/FP16, tek mikro örnek, iki birikim, bucketed. Koruyucu sadece kendi süreç grubunu denetler; maliyet penceresi **tüm** akışta paylaşılır ve sağlayıcı saatini/faturayı otomatik durdurmaz. Adım 2/4/6 adapter, optimizer, scheduler, RNG, scaler ham dosya SHA'ları; final adapter üç yolda da birebir, gerçek non-padding sayaç toplamı 18.432 beklenir. Arşiv ambalajı deterministik değilse bit düzeyinde sıkı kabulden düşebilir; sessiz gevşetme yapılmaz. Fiziksel çalıştırma yoksa hız veya kabul iddia edilmez. CPU testleri gerçek dummy çocuk süreci ve yapay telemetri/fixture kanıtı kullanır.

Sabit tanı Parquet SHA-256: `95359619443cf66af439d24c01ead79e47d6310b3813308dbcf298eba3d2fabd`.
Önceki tanı paketinde `gpu/probe-512.parquet`; komut diğer veri SHA'larını
reddeder. Ayrı onay alınmadan gerçek A10 üzerinde çalıştırılmaz.

Kapalı referans koşusu yalnız standart NF4/FP16 içindir. Sonuç diğer hız
profillerine veya model kalitesine aktarılmaz. Ayrı FA2, BF16, Unsloth ve
Liger kabulü aynı özellikleri bağımsız olarak göstermelidir.

## Karşılaştırma profilleri
Her çağrı **tek** `--profile` kabul eder; önceki varsayılan `nf4-fp16-reference` değişmedi. Aynı 512-token, 12 satırlık kapalı tanı paketi, aynı seed, iki giriş satırı/güncelleme ve altı güncelleme geçerlidir; her profil kendi içinde üç koşuda doğrulanır. Farklı profil veya precision arasında checkpoint eşitliği aranmaz ve fiyat/kalite eşdeğerliği iddia edilmez.

- `nf4-fp16-reference`: NF4 QLoRA, FP16, 1×2 mikro parti/birikim, paged AdamW 8-bit.
- `bf16-lora`: BF16 ağırlıkla LoRA, BF16, 1×2, Torch AdamW; scaler yokluğu doğrulanır.
- `nf4-fp16-fa2-pack`: sabit FA2 paketleme yolu, 1×2. Bu **tek uzunluklu 512 profilde her paket bir örnek** içerdiğinden çoklu örnek paketleme kazancı ölçülmez. FA2 paketlerinin/sürücünün gerçek uyumluluğu ayrı fiziksel kabul gerektirir.
- `nf4-fp16-micro2`: NF4 QLoRA, FP16, 2×1, paged AdamW 8-bit.
- `nf4-bf16-fused-micro2`: NF4 ağırlık, BF16 hesap, 2×1, Torch fused AdamW; aynı anda birden çok değişken değişir, tek optimizasyonun etkisi sayılmaz.

Her işlemde mevcut sabit kaynak, çevre ve tanı veri pinlerinin yanı sıra resume kimliği seçilen profile ve optimizer/parti düzenine doğrulanır. Trainer sağlarsa CUDA olay penceresi, her prosesin ilk iki güncellemesini ve doğrulama/checkpoint sürelerini dışarıda bırakarak ayrıca raporlanır; boş pencere için hız `null`, eski trainer kaydında yoksa sonuç `null`. Bu pencere, başlatma/duraklama/tekrarlı kabul içeren suite duvar süresinin veya ücretli sürenin yerine geçmez.

- `nf4-fp16-liger-ce`: yalnız fused çapraz entropi, referansla aynı model/precision/parti.
  Doğrulanmış Liger 0.6.4 wheel'i `--liger-wheel /private/liger_kernel-0.6.4-py3-none-any.whl`
  ile verilir. SHA-256 `77b041f97cca2afaaef3b71f2e4d2978bf12b75c75f1de64ca557acfc4e3dc55`.
  Ayrı ortamda hash doğrulandıktan sonra bağımlılıkları değiştirmeden kurulur.
  Liger, Torch 2.8.0+cu128 ve Triton 3.4.0 eşleşmeli. LM head birleşmez.
  Mevcut trainer devamı yeniden planladığında aynı wheel yolu ayrıca verilir;
  dosya yolu kaydedilmez, wheel SHA kimliğe bağlıdır. CUDA sonucu henüz yok.
  Pozitif CPU testi kayıp ve gradyanı doğrular, hız/VRAM iddiası vermez.

`experiment-step-*.json` iki farklı süre verir: validation/checkpoint dahil
Trainer duvar süresi ve ilk iki başarılı optimizer adımı atlanarak hesaplanan
CUDA adım penceresi. İkinci ölçüm yalnız ölçülen adımların gerçek padding dışı
tokenlarını böler; doğrulama, model yükleme ve checkpoint araları dahil değildir.
Bağımsız bir süreçte devam edince ısınma sayacı sıfırlanır; yeterli adım yoksa
steady-state hız alanı boştur. Faturada cihazın tüm açık kalma süresi ayrıca sayılır.

Unsloth 2025.11.6 metadata temel sürümlerle kesişiyor, ancak import sırasında
Transformers Trainer davranışını değiştiriyor ve yükleyici istenen attention
yöntemini kendi seçimiyle değiştirebiliyor. Bu PR, onu mevcut deterministik kabul
yolunda açmaz. Ayrı işlemde çevrimdışı, loss/mask ve resume eşdeğerliği gereklidir.

### İki örnekli paket karşılaştırması

Varsayılan sabit 512 işi değişmez. Ayrı onayla `--workload paired-192-320`
işini seçin: `nf4-fp16-reference` (mikro 2, birikim 2; SDPA uzunluk kovası)
veya `nf4-fp16-fa2-pack` (mikro 1, birikim 2; paket başına iki örnek).
Her adım dört özgün örnek işler ve altı optimizer adımı iki tam eğitim turudur.
Her tam yol 6.144 padding dışı token işler. Ara checkpoint token sayaçları
kovalardaki kısa/uzun örnek oranına göre değişebilir. Koşucu bunları seçilen
yük için denetler; ısınma sonrası örnekleri sabit 1.024 varsaymak yerine
checkpoint farkından doğrular. Aynı profil içinde hash'ler eşleşmeli;
profiller arasında aynı optimizer grubu veya kalite sonucu beklenmez.

```bash
python scripts/model_factory/generate_a10_mixed.py \
  --tokenizer-dir /path/to/verified/snapshot \
  --output /private/A10-Mixed-512-Probe.parquet
```

PyArrow 21.0.0 ile SHA-256:
`cbcdcd8f126d309849a86c0ae23a6b880b2c4f20cd0c3344becbc4f572bdec23`.
Bu tanı 12 eğitim, 2 doğrulama, 2 test satırıdır; ürün eğitimi veya kalite
değerlendirmesinde kullanılmaz. Paketli ve kovalanmış yolları aynı token
bütçesinde karşılaştırmaya yarar; tek başına hız veya fiyat sonucu vermez.

### Eşleştirilmiş 512-token performans makbuzlarını karşılaştırma

Bu komut yalnızca iki mevcut makbuzu okur; GPU işi, OCI API çağrısı veya
faturalama başlatmaz. Yeni runner sürümünden aynı fiziksel GPU ve sabit
ortamla üretilmiş iki makbuz gerekir. Digest'leri güvenilir iş çıktısı veya
operatör kayıtlarından alın:

```sh
python -B scripts/model_factory/a10_compare.py \
  --reference /private/reference/a10-repro-receipt.json --reference-sha256 "$REF_SHA" \
  --packed /private/packed/a10-repro-receipt.json --packed-sha256 "$PACKED_SHA"
```

Kararlı pencere ve tam çalışma süresi oranları ayrıdır. Kararlı pencerede
her koşunun gerçek dolgu dışı token sayısı ayrı kullanılır; referanstaki
karışık uzunluklar ısınmadaki token sayısını değiştirebilir. Donanım/ortam
kimliği makbuzlardan okunur, sağlayıcı tarafından doğrulanmış kabul edilmez.
Bu sonuç model kalitesini, üretim kabulünü veya gerçekleşen faturayı göstermez.
