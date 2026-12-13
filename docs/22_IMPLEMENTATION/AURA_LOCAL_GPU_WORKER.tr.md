# AURA yerel GPU çalışanı (tek metin isteği)

Linux/WSL2’de, daha önce **senin kurduğun yerel** GGUF modeline bir metin
isteği gönderir. Komut bir sunucu açmaz, uzak makineye bağlanmaz ve model
indirmez. Giriş noktası yeni bir AURA cihaz oturumu ya da Oracle’dan
gönderilen bir iş kanalı değildir. Kim yetkiliyse o yerel süreçte çalıştırır.

Ollama’nın yalnızca loopback dinlediğini ve yerel kullanım için
bulut erişiminin devre dışı olduğunu sen doğrula. Yüklediğin modelin
`ad:etiket` değerini ve Ollama model manifestinin SHA-256 değerini
**bağımsız güvenilir kurulum kaydından** al. Bu değer GGUF dosyasının
tek başına SHA-256 değeri değildir. Model değiştiğinde eski özetle
çağrı başarısız olur. Girdi standart girişten UTF-8 tek bir JSON
nesnesidir; gerçek istemi komut satırına veya terminal geçmişine yazma.

```bash
printf '%s\n' '{"message":"Türkçe ve tek cümleyle merhaba de."}' |
  python3 -B scripts/local_gpu_worker.py \
    --model aura-qwen:q4 --digest "$MODELIN_BAGIMSIZ_OLLAMA_SHA256_DEGERI" \
    --context 2048 --max-tokens 256 --min-vram-mib 256
```

Model henüz bellekte değilse ve sen yüklemek istiyorsan `--warmup` ekle.
Çalışan önce sabit modeli `/api/tags`’te ve gereken GPU bellek kullanımını
`/api/ps`’de doğrular. İstekten önce yeterli değer yoksa kullanıcı
metnini göndermez. Açık ısıtma yalnız boş bir konuşma gönderir ve
ardından kontrolü tekrarlar. Yanıttan sonra model özeti ve bellek
yeniden kontrol edilmeden standart çıkışa metin verilmez.

Başarılı çıkış UTF-8 JSON’dur: `ok`, `text`, `finish_reason` ve
`ollama_reported_gpu_mib`. `finish_reason: length` modelin çıktı
sınırına ulaştığını belirtir; metni tam kabul etme. Başarısız çağrı
standart çıkışa hiçbir şey yazmaz, standart hataya sabit bir açıklama
verir ve kod 2 ile biter. Çalışan oturum veya geçmiş tutmaz, araç
çağırmaz, yürütme komutu almaz. Çağıran süreç yanıtı veya istemi
kendi kararıyla kaydedebilir; stdout içeriği yerel kullanıcı verisidir.

Bellek değeri Ollama’nın çağrı öncesi ve sonrası **bildirdiği GPU
kullanımının** küçüğüdür. Tüm katmanların GPU’da çalıştığını, her tokenı
veya donanımın performansını doğrulamaz. Gerçek GPU ve Oracle bağlantısı
bu aşamada sınanmadı.

Kaynaklar: [Ollama çalışan modeller](https://docs.ollama.com/api/ps),
[Ollama metin çağrısı](https://docs.ollama.com/api/chat) ve
[boş sohbetle model yükleme davranışı](https://github.com/ollama/ollama/blob/main/server/routes.go).
