# Nirvana: yerel Türkçe akış denemesi

Bu araç çalışma zamanı modeli değiştirmez. Mikrofon, uyandırma, sohbet, ağ
ve cihaz yetkisi kullanmaz. Yalnız açıkça seçilen en fazla 15 saniyelik bir
mono 16 kHz PCM16 WAV dosyasını tek bir Türkçe ASR akışında çözer.

[Sherpa'nın çok dilli Nemotron ONNX sürümleri](https://k2-fsa.github.io/sherpa/onnx/nemo/nemotron-streaming.html)
için yerel test ortamına `sherpa-onnx==2.0.4`, `sherpa-onnx-core==2.0.4` ve
NumPy kurulur. Modeli lisansını inceleyerek edin; depoya model veya test
sesini ekleme. Güvenilir, değişmeyen yerel model kopyasının dört dosyasını
`encoder.int8.onnx`, `decoder.int8.onnx`, `joiner.int8.onnx`, `tokens.txt`
anahtarlarıyla SHA-256 JSON dosyasında sabitle.

```sh
python core/scripts/evaluate_nirvana_stream.py \
  --model-dir MODEL --model-pins model-pins.json --wav EXAMPLE.wav \
  --ack-local-evaluation
```

Her 100 ms'de aynı çözücü durumu korunur. Ölçüm ilk ara metnin hangi ses
konumunda çıktığını, kaç kez değiştiğini ve son çözüm gecikmesini verir.
Yığılma hesabı düzenli paket gelişini varsayar, gerçek mikrofon, ağ veya
ilk duyulur yanıt gecikmesi değildir. Varsayılan çıktı konuşma metnini
içermez; metni yalnız `--include-text` izinli değerlendirmesinde yazdır.

## Oturum içi deney (varsayılan değil)

Yalnız kontrollü, yerel Owner deneyinde `AURA_NIRVANA_ASR=nemotron-tr-experimental` ve
`AURA_NIRVANA_EXPERIMENTAL_TR_STREAMING=1` birlikte seçilebilir. Mevcut Nirvana ses ve
model lisansı onayları, ayrı uyandırma dosyaları ve açık mikrofon onayı korunur.
`AURA_SHERPA_ASR_{TOKENS,ENCODER,DECODER,JOINER}_{PATH,SHA256}` için dört mutlak
yerel dosya ve bağımsız doğrulanmış SHA-256 değerleri gerekir. İki Sherpa
paketinin sürümü de tam olarak 2.0.4 olmalıdır. Özeti hatalı modelle mikrofon açılmaz.

Ara Türkçe metin geçicidir; yalnız son paket bitmiş dökümü üretir. Ses
yerelde işlenir, model otomatik indirilmez. Bu profil uyandırma güvenilirliğini,
fiziksel mikrofonu ya da bir saniyelik uçtan uca yanıtı doğrulamaz.
