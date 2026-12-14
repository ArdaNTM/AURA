# Hey AURA: seçili kayıtlarla çevrimdışı inceleme

Bu araç, AURA’nın kullandığı gerçek yerel akustik algılayıcının **sizin seçtiğiniz** örneklerde ne yaptığını gösterir. Mikrofon açmaz, dinleme oturumu kurmaz, komut yürütmez ve hiçbir kayıt yüklemez ya da saklamaz. Uyandırma özelliğini etkinleştirmez. Model veya algılama eşiği değiştirmez.

1. Mevcut AURA Core Python ortamını ve sahibi tarafından kurulmuş Sherpa modelini kullan. Mevcut `AURA_SHERPA_MODEL_LICENSE_ACCEPTED=1` onayını ve beş mutlak `AURA_SHERPA_KWS_{TOKENS,ENCODER,DECODER,JOINER,KEYWORDS}_PATH` yolunu aynen kullan. Bir ASR modeli veya açık Nirvana oturumu gerekmez.
2. Ayrı WAV örnekleri seç: “Hey AURA” dediğin kayıtlar **pozitif**; normal Türkçe konuşma, “AURA” gibi benzer ama eksik ifadeler ve ortam sesleri **negatif**. Yalnızca test için kullanmaya iznin olan kayıtları kullan. İfade sonundaki doğal duraklamayı kayıtta bırak. Girdi normal, 16 kHz tek kanal 16 bit PCM WAV olmalı; kayıt başına üst sınır 10 sn, grup başına 24 kayıt. Aynı ses verisi iki kez sayılmaz.
3. Mevcut AURA Core ortamında çalıştır (yollar örnektir):

   ```sh
   python -m aura_core.voice.wake_review \
     --positive ./hey-aura-yakin.wav --positive ./hey-aura-uzak.wav \
     --negative ./normal-konusma.wav --negative ./yalniz-aura.wav
   ```

JSON çıktısında `wake_detected` / `wake_missed` ve `false_wake` / `no_wake_correct` sayılarını, grup içindeki örnek sırasını ve kullanılan beş model dosyasının SHA-256 değerlerini görürsün. Raporda ses, yazıya döküm ve dosya yolları bulunmaz. `audio_ms_to_detect`, kaydın başından algılamanın gerçekleştiği ses parçasına kadar geçen **ses süresidir**; hesaplama, hoparlör ya da konuşmaya yanıt gecikmesi değildir. Kaçan kayıt için değer boştur. Ölçüm sırasında model dosyaları değişirse rapor üretilmez.

Bu sonuç, yalnız seçilen WAV’ların sonucudur. İyi sonuç bile fiziksel mikrofon, gürültülü ortam, gerçek zamanlı konuşma veya canlı uyandırma kabulü değildir. Fiziksel kabul için [sahip kabul sırasına](AURA_OWNER_ACCEPTANCE.tr.md) dön.
