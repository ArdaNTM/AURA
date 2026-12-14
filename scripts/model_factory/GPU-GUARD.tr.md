# A10: yalıtılmış, bütçe pencereli tek sığma denemesi
Bu isteğe bağlı giriş noktası bağımsız, yetkisiz bir Linux Oracle A10 benchmark işçisine yöneliktir. Yerel WSL kurulumunu veya Oracle hesabını değiştirmez. Stok #1088 WSL başlatıcısının yetki sınırı değiştirilmedi. Linux Model Factory ortamı, sabit model ve deterministik eğitim profili ayrıca kurulmuş/doğrulanmış olmalı; #1088'in eski profilini kullanmaz.

Sahibin ayrı Oracle kaynak ve işlem onayı alındıktan sonra mevcut model/lease ve onaylı tek fiziksel A10 UUID ile çalıştırılır:
```bash
/path/to/isolated/venv/bin/python scripts/model_factory/gpu_guard.py \
  --base /path/to/cdbee75f17c01a7cc42f958dc650907174af0554 \
  --trainer-sha256 <approved-trainer-sha256> --gpu-uuid <physical-gpu-uuid> \
  --gpu-lease-dir <existing-private-lease> --max-length 192 \
  --hourly-cost-cents <approved-compute-rate> --max-cost-cents <approved-compute-limit> \
  --max-seconds <approved-fit-window> --report <new-private-file> \
  --approval approved-isolated-oracle-a10-fit
```
`--approval` insanın işlemi bilinçli seçmesini ister; gerçek kişi kimliği denetimi değildir, harici onay yerine geçmez. 192/256/512/1024/2048 tek fiziki CUDA sığma adımıdır; 4096 desteklenmez. Hiçbir eğitim seti kullanılmaz. Kaydı mevcut dosyanın üzerine yazmaz. Geçersiz/eksik telemetri, kaybolan örnekleme, <512 MiB veya süre aşımı yalnız kendi başlattığı fit süreç grubunu sonlandırır. Örneklenen boş VRAM anlık bir alt sınır garantisi değildir; paylaşılan GPU'da kullanma.

Maliyet hesabı, operatörün verdiği sent/saat ve sent bütçesi üzerinden **bu fit işleminin** zaman penceresini sınırlar. Sağlayıcı kaynağını durdurmaz, fatura veya ayrılmış kaynak için azami maliyet garantilemez. Gerçek ücret, eğitim token/s, checkpoint ve resume eşdeğerliği bu komutun kapsamı dışındadır. Raporlanan VRAM `nvidia-smi` cihaz geneli kullanımdır; Torch ayrılan/rezerve edilen sayaçların yerine geçmez.

`python -m unittest discover -s tests/model_factory -p test_gpu_guard.py -v`; Linux'ta sahte CLI süreç ve süreç yaşam döngüsü testleri, fiziksel GPU veya Oracle gerektirmez.

## 512-token başlangıç profili

İlk olarak Model Factory'nin sabit bağımlılık ortamını **ayrı Linux işçisinde**
kurun (mevcut Oracle canlı ortamı değil). Python venv
için mevcut kilidi kullanın:
```bash
uv venv --python python3.12 /path/to/isolated/venv
uv pip sync --require-hashes --no-build --torch-backend cu128 \
  --default-index https://pypi.org/simple --python /path/to/isolated/venv/bin/python \
  scripts/model_factory/train-cu128.lock
```
Model snapshot'ı için `train_local.py snapshot --models-dir ... --revision cdbee75f17c01a7cc42f958dc650907174af0554`;
hazır model tekrar indirilmeye çalışılmaz. Deneysel fit ve eğitim safetensors ve
tokenizer SHA-256'lerini yeniden doğrular. Bu disk okuması sürece dahildir.

**Ayrı onaydan sonra** 512, mikro parti 1 ile başlayın. Ölçüm temizse, aynı
GPU UUID, commit ve fiyat/süre bütçesiyle yalnız `--fit-micro-batch-size`
değerlerini 2, 3, 4 olarak deneyin ve her denemeye ayrı rapor verin.
Oturum veya instance ücreti bu araç tarafından durdurulmaz.
```bash
python scripts/model_factory/gpu_guard.py select-micro-batch \
  --receipt /private/fit512-mb1.json <sha256> \
  --receipt /private/fit512-mb2.json <sha256>
```
Sonuç 512'de arada atlanmamış, fiziksel sığma raporu olan en büyük güvenli mikro
partiyi seçer. Gerçek verideki verim sıralaması değil; eğitim yetkisi vermez.
Bir fit raporunun doğru bir adım, bağlam, revision ve bellek sayaçlarıyla eşleşmesi
zorunludur. Sığma raporları yalnız ölçümün başarıyla çalıştığına kanıt,
tam kalite/deterministik devam veya fatura kanıtı değildir.

Onaylı veri ve ayrı fiziksel benchmark izni olmadan `train` çalıştırmayın.
Betik eğitim başlatmaz veya kaynak oluşturmaz. Eğitim yoluna örnek seçenekler
(Parquet/sha/lisans/lease gibi normal zorunlu seçeneklere ek):
- Referans NF4: `--batch-layout bucketed --training-precision fp16 --training-weights nf4 --max-length 512`.
- Kova bazlı dinamik padding: yukarıdaki profile doğrulanmış `--micro-batch-size 2` (veya seçilen boyut).
- BF16 LoRA: `--batch-layout bucketed --training-precision bf16 --training-weights bf16 --max-length 512`.
- FA2: `--batch-layout pack512-fa2 --training-precision bf16 --training-weights nf4 --max-length 512`; fiziksel mikro parti 1.
- Fused optimizer ablation: `--training-optimizer adamw-torch-fused` yalnız aynı profil ve ayrı kabul ile.
- `pack512-fa2` için [FlashAttention 2.8.3](https://github.com/Dao-AILab/flash-attention/releases/tag/v2.8.3)
  uyumlu, SHA-256 doğrulanmış wheel'i **izole** ortamda ve `--no-deps` ile kurun.
  CUDA/ABI sürümü uymayan wheel için bir başka arka uca sessiz dönüş yoktur.
  Unsloth/Liger bu PR'da etkin değil; ayrı kilit ve fiziksel kabul gerektirir.

Deneysel eğitim toplam kayıpta her mikro partinin ortalamasını değil, birikim
penceresindeki kayıp toplamını gerçek hedef token sayısına böler. İşlem sonunda
`experiment-step-*.json` etkili nonpadding token/s, Torch tepe bellek ve checkpoint
duvar süresini verir. Bu sayılar gerçek fatura değildir; aynı Parquet/model,
aynı eğitim token bütçesi ve bağımsız kalite/tekrarlanabilirlik olmadan sıralamayın.

Maliyet hesabında GPU, disk, aktarım ve varsa diğer gerçek fatura kalemlerini
ayrı kaydedin. **USD / milyon etkili token = toplam doğrulanmış USD × 1.000.000
/ tamamlanan ve kabul edilen padding dışı token sayısı.** Sığma raporunu bu
formülde eğitim verisi olarak kullanmayın. Yarım kalan/boşa geçen ücretli süreyi
gerçek bütçeden çıkarmayın.

Tek-adım sığma raporu geçince ayrı sahibin onayıyla [512-token kapalı
tekrarlanabilirlik koşusunu](A10-REPRO.tr.md) kullanın. Araç aynı sabit tanı
Parquet'iyle iki kesintisiz ve bir SHA bağlı devam yolu çalıştırır; tam eğitimi
başlatmaz ve mevcut Oracle kaynaklarının durumunu değiştirmez.
