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
