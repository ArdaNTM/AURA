# AURA Owner kabul kuyruğu

Bu kuyruk fiziksel veya canlı kabul içindir. CI ve yalıtılmış yerel testler
bu satırların yerine geçmez. Yalnız Owner'ın onayladığı ortam ve veriyle
çalıştır; tatbikatlar ana kurulumu değiştirmez. Komutlar ilgili kılavuzda
tanımlanan doğrulanmış değişken ve özel dosyaları kullanır.

| Kabul | Gerekli ortam ve giriş | Beklenen çıktı, geçme ölçütü | Hata ve geri dönüş |
| --- | --- | --- | --- |
| 4B CUDA eğitimi ve GGUF | D: üzerindeki ayrı WSL2 AURA-Model-Factory, NVIDIA erişimi, sabit model ve onaylı Parquet. [Model Factory komutları](../../scripts/model_factory/README.tr.md): `model-factory.sh cuda-fit --max-length 128` ile giriş, sonra onaylı gerçek `train` ve aynı üretim kılavuzundaki `gguf from-run`. | Fiziksel CUDA/NF4 adımı, gerçek Parquet, yazılmış checkpoint; kesilip devam ettirilen adım doğru envanterle sürer. BF16, Q4_K_M/Q5_K_M ve SHA-256 aktarım; model kabulü ayrı gerçek değerlendirmeyle. | OOM'da tekrar tekrar başlatma: son geçerli checkpoint'i ve hata noktasını kaydet, kart/dizi boyutunu incele. Mevcut Windows, Hyper-V, Docker ve veri dizinlerine dokunma. |
| Oracle A1 ve cihaz oturumu | Owner onaylı Oracle ARM64 A1, özel ağ/TLS, iki ayrı v1 cihaz anahtarı; [A1 kılavuzundaki `oci_a1_install_pair.py check-release`](../../core/deployment/oci/CANDIDATE.tr.md) yalıtılmış giriş. Ardından yalnız onaylı kurulumda PC, iPhone ve iPad. | Gerçek yerel modelden Türkçe yanıt, aynı hesaptaki seçili klip/görevler, cihaz iptalinde diğer cihaz çalışır. Kopya hedefe şifreli geri yükleme geçer; Core/Ollama/Owner dışarı açılmaz. | Uyuşmazlıkta canlıya geçme. Önceki doğrulanmış paket için kontrollü rollback; PostgreSQL'i değiştirmeden yalnız özel geri yükleme hedefini bırak. |
| Fiziksel kamera ve görsel zekâ | Onaylı cihaz ve sabitlenmiş yerel CPU nesne modeli (veya açıkça seçilmiş yerel VLM); A1 kılavuzundaki `--device-vision-config` ile `/cihaz → Ürün fotoğrafını incele`. | Ürün fotoğrafı işletim sistemi seçicisinde çekilir; onaydan önce ağda resim yok, sonra desteklenen ürüne Türkçe nesne etiketi verir; düşük güvende etiket vermez. Red/iptal veya oturum kaybında yeni işlem açılmaz. | Seçici yoksa kamerayı ayrıca açma; yerel dosya yoluyla doğrula. Özelliği kapatmak için önceki üniteyi veya yapılandırmadan bu seçeneğin çıkarıldığı adayı kullan. |
| Türkçe mikrofon ve konuşma | PC/telefonun fiziksel mikrofonu ve hoparlörü, onaylı Türkçe test cümleleri; HTTPS `/cihaz` mikrofon ve sesli okuma ile giriş. Uyandırma ve barge-in ayrıca Nirvana cihaz kipinde. | Kaydı ayrı onayla çözer; cihaz anahtarı veya sekme kapanınca yakalama durur. İlk gerçek duyulabilir yanıt, kullanıcı konuşmayı bitirdiğinden itibaren ölçülür; hedef yaklaşık 1 sn, sentetik ölçü kabul değildir. | Kullanıcı izin vermiyorsa kayıt yok. Başarısız örnekte STT, model ve TTS sürelerini ayır; cihaz mikrofon seçeneğini kapatıp yazılı adayla devam et. |
| Yerel GPU ve onaylı uzak teklifler | Owner tarafından kurulmuş özel yerel tüneller, birbirinden ayrı onaylı plan satırları, fiziksel GPU ve sabit Ollama modeli. [GPU komutları](AURA_LOCAL_GPU_WORKER.tr.md): `local_gpu_exchange.py pull-batch`. | En fazla sekiz yetkili teklif, gerçek modelin GPU ölçümü ve her işin ayrı teslim makbuzu. Yeniden çalıştırma yalnız henüz çekilmemiş ve iptal edilmemiş işleri alır; tamamlanan veya çekilmesine başlanmış iş yeniden açılmaz. | Kesilen işi aynı veriyi yeniden göndermeden yerel durumdan incele; bağımsız özeti doğrulanmış sonucu tekli kurtarma akışıyla teslim et. Kapalı kanalı ve anahtarı iptal et; dinleyici veya servis otomatik açılmaz. |

### Kısa Türkçe ses modeli ön seçimi (fiziksel kabul değildir)

Ağ erişimi kapalı, yalnızca loopback dinleyen operatör Ollama örneğinde iki modeli
önceden yükle ve tam manifest özetlerini bağımsız olarak doğrula. AURA Core’un
kurulu Python ortamında şu komutu çalıştır:

```bash
python -m aura_core.acceptance.voice_model_compare \
  --ollama http://127.0.0.1:11434 \
  --baseline-tag "$BASELINE_TAG" --baseline-sha256 "$BASELINE_SHA256" \
  --candidate-tag "$CANDIDATE_TAG" --candidate-sha256 "$CANDIDATE_SHA256" \
  --rounds 2
```

Araç beş sabit, kamuya açık Türkçe soruyu Core'un mevcut `voice_short` akışıyla
sorar. Model sırası değiştirilir, ısınma süreleri karşılaştırmaya katılmaz.
Tamamlanmış, kısa ve bilinen yanıtla eşleşen **aynı vakalar** için ilk görünür
metne ve tamamlanmaya kadar olan süre farkını verir. Eşleşen çift yoksa süre
farkı raporlanmaz. Model yükleme/boşaltma etkisini azaltmak için mümkünse iki
modeli aynı kapalı örnekte tut; ölçüm ortamını ve aynı anda çalışan işleri not et.
Çıkış 0: aday bu dar bilinen-yanıt denetimini geçti. Çıkış 2: en az bir aday
vakası geçmedi. Çıkış 1: kimlik veya bağlantı doğrulanamadı. Bu sonuç bir modeli
etkinleştirmez. Türkçe doğallık, STT hataları, ilk duyulabilir ses, fiziksel cihaz
ve 1 saniye hedefi için gerçek ses kabulünü ayrı çalıştır. Kabul edilmeyen fakat
dilbilgisel olarak geçerli yanıtlar olabilir; bu yüzden skor genel kalite puanı
olarak kullanılmamalı.
